#!/usr/bin/env python3
"""使用 EasyOCR 辨識圖片中的文字。

範例：
    python ocr.py image.png
    python ocr.py images/ --lang ch_tra en --min-conf 0.4
    python ocr.py receipt.jpg --json result.json --annotate out/
    python ocr.py product.jpg --barcode
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from text_order import add_arguments, arrange

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}


def collect_images(inputs: list[str]) -> list[Path]:
    """展開輸入參數：可以是單一檔案或資料夾。"""
    images: list[Path] = []
    for item in inputs:
        p = Path(item)
        if p.is_dir():
            images.extend(sorted(f for f in p.rglob("*") if f.suffix.lower() in IMAGE_EXTS))
        elif p.is_file():
            images.append(p)
        else:
            print(f"[警告] 找不到檔案：{p}", file=sys.stderr)
    return images


def load_image(image_path: Path):
    """讀取圖片為 BGR numpy 陣列。用 imdecode 避免中文路徑讀取失敗。"""
    import cv2
    import numpy as np

    img = cv2.imdecode(np.fromfile(str(image_path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"無法讀取圖片：{image_path}")
    return img


def load_reader(langs=("ch_tra", "en"), gpu: bool = False):
    """載入 EasyOCR 模型，回傳 Reader 物件（第一次執行會自動下載模型到 ~/.EasyOCR）。"""
    import easyocr  # 延後匯入：載入 torch 較慢

    # verbose=False：關掉模型下載時印到 stdout 的大量進度條，避免污染輸出
    return easyocr.Reader(list(langs), gpu=gpu, verbose=False)


def recognize(img, reader, paragraph: bool = False, min_conf: float = 0.0, max_side: int = 0) -> list[dict]:
    """辨識一張圖（BGR numpy 陣列），回傳 [{"text", "confidence", "box"}, …]。資料全程在記憶體。

    不直接呼叫 reader.readtext(img)，而是分成「找文字位置」「認字」兩步，各給它正確的圖：
        - 找位置的模型是用 RGB 順序的彩色圖訓練的 → 給 RGB
        - 認字的模型吃灰階圖 → 由 BGR 正確換算成灰階
    原因：readtext 收到像素陣列時，會把陣列原封不動（BGR）交給找位置的模型，等於紅藍互換；
    只有給「檔案路徑」時它才會自己讀成 RGB。分兩步呼叫，結果才會跟給檔案路徑一致，又不必寫暫存檔。
    兩個函式的其他參數都用預設值，跟 readtext 的預設值相同。

    max_side > 0 而且圖的長邊超過它時，先等比例縮小再辨識，回傳的座標會換算回原圖。
    辨識時間和記憶體用量大致跟像素數成正比，手機原尺寸的照片不縮小的話尖峰記憶體會到好幾 GB。
    """
    import cv2

    scale = 1.0
    if max_side and max(img.shape[:2]) > max_side:
        scale = max_side / max(img.shape[:2])
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # reformat=False：圖已經是它要的格式，不要再讓它自己猜一次
    horizontal, free = reader.detect(rgb, reformat=False)
    items = reader.recognize(grey, horizontal[0], free[0], paragraph=paragraph, reformat=False)

    results = []
    for item in items:
        # paragraph=True 時只回傳 (box, text)，沒有信心值
        box, text = item[0], item[1]
        conf = float(item[2]) if len(item) > 2 else None
        if conf is not None and conf < min_conf:
            continue
        results.append({
            "text": text,
            "confidence": round(conf, 4) if conf is not None else None,
            "box": [[int(x / scale), int(y / scale)] for x, y in box],
        })
    return results


def read_barcodes(img) -> list[dict]:
    """解析圖片中的一維碼與二維碼（QR、EAN-13、Code128、DataMatrix、PDF417 等）。"""
    import zxingcpp

    barcodes = []
    for b in zxingcpp.read_barcodes(img):
        p = b.position
        barcodes.append({
            "format": b.format.name,
            "text": b.text,
            "box": [[p.top_left.x, p.top_left.y], [p.top_right.x, p.top_right.y],
                    [p.bottom_right.x, p.bottom_right.y], [p.bottom_left.x, p.bottom_left.y]],
        })
    return barcodes


def annotate(image_path: Path, img, results: list[dict], barcodes: list[dict], out_dir: Path) -> Path:
    """在圖片上畫出辨識框與編號，存到 out_dir。文字為綠框，條碼為藍框（編號前綴 B）。"""
    import cv2
    import numpy as np

    img = img.copy()
    groups = [(results, (0, 200, 0), ""), (barcodes, (255, 120, 0), "B")]
    for items, color, prefix in groups:
        for i, r in enumerate(items, 1):
            pts = np.array(r["box"], dtype=np.int32)
            cv2.polylines(img, [pts], isClosed=True, color=color, thickness=2)
            x, y = pts[0]
            cv2.putText(img, f"{prefix}{i}", (int(x), max(int(y) - 5, 12)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{image_path.stem}_ocr{image_path.suffix}"
    ok, buf = cv2.imencode(image_path.suffix or ".png", img)
    if ok:
        buf.tofile(str(out_path))
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="EasyOCR 文字辨識工具")
    parser.add_argument("inputs", nargs="+", help="圖片檔或資料夾")
    parser.add_argument("--lang", nargs="+", default=["ch_tra", "en"],
                        help="辨識語言（預設：ch_tra en；簡中用 ch_sim，日文 ja）")
    parser.add_argument("--gpu", action="store_true", help="使用 GPU（需安裝 CUDA 版 PyTorch）")
    parser.add_argument("--min-conf", type=float, default=0.0, help="最低信心值，低於此值的結果會被過濾")
    parser.add_argument("--max-side", type=int, default=0, metavar="PX",
                        help="圖片長邊超過這個像素數就先縮小再辨識（省時間與記憶體）。預設 0 = 不縮小")
    add_arguments(parser)
    parser.add_argument("--paragraph", action="store_true", help="將相鄰文字合併成段落")
    parser.add_argument("--barcode", action="store_true",
                        help="同時解析一維碼與二維碼（QR Code、EAN-13、Code128 等）")
    parser.add_argument("--json", metavar="FILE", help="將結果輸出為 JSON 檔")
    parser.add_argument("--annotate", metavar="DIR", help="輸出畫上辨識框的圖片到此資料夾")
    args = parser.parse_args()

    images = collect_images(args.inputs)
    if not images:
        print("沒有可處理的圖片。", file=sys.stderr)
        return 1

    print(f"載入模型 {args.lang} ...（第一次執行會自動下載模型）", file=sys.stderr)
    t0 = time.perf_counter()
    reader = load_reader(args.lang, args.gpu)
    load_s = time.perf_counter() - t0
    print(f"[時間] 模型載入：{load_s:.2f} 秒")
    total_s = 0.0

    all_results: dict[str, list[dict] | dict] = {}
    for img_path in images:
        print(f"\n=== {img_path} ===")
        try:
            img = load_image(img_path)
            t0 = time.perf_counter()
            results = recognize(img, reader, args.paragraph, args.min_conf, args.max_side)
            ocr_s = time.perf_counter() - t0
            total_s += ocr_s
        except Exception as e:  # 單張圖失敗不影響其他圖
            print(f"[錯誤] {e}", file=sys.stderr)
            continue

        results = arrange(results, args.order, args.merge_lines)

        if args.barcode:
            print("[文字]")
        for i, r in enumerate(results, 1):
            conf_str = f"{r['confidence']:.2f}" if r["confidence"] is not None else "-"
            print(f"{i:>3}. [{conf_str}] {r['text']}")

        barcodes: list[dict] = []
        if args.barcode:
            barcodes = read_barcodes(img)
            print("[條碼]")
            if not barcodes:
                print("  （未偵測到條碼）")
            for i, b in enumerate(barcodes, 1):
                print(f"{i:>3}. {b['format']:<12}: {b['text']}")
            # 開啟 --barcode 時，JSON 改為 {"texts": [...], "barcodes": [...]}
            all_results[str(img_path)] = {"texts": results, "barcodes": barcodes}
        else:
            all_results[str(img_path)] = results

        print(f"[時間] 辨識：{ocr_s:.2f} 秒")

        if args.annotate:
            out = annotate(img_path, img, results, barcodes, Path(args.annotate))
            print(f"標註圖已存到：{out}")

    if args.json:
        Path(args.json).write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nJSON 結果已存到：{args.json}")

    n = len(all_results)
    print(f"\n[時間] 模型載入 {load_s:.2f} 秒｜辨識 {n} 張共 {total_s:.2f} 秒"
          + (f"（平均每張 {total_s / n:.2f} 秒）" if n else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
