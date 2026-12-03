#!/usr/bin/env python3
"""使用 PaddleOCR（3.x）辨識圖片中的文字。

注意：PaddleOCR 是中國大陸百度的產品，政府專案不得使用，這支程式只當對照組。
      PaddlePaddle 支援 Python 3.9～3.13（需另外安裝 requirements-paddle.txt）。

範例：
    python paddle_ocr.py image.png
    python paddle_ocr.py images/ --min-conf 0.5
    python paddle_ocr.py receipt.jpg --json result.json --annotate out/
    python paddle_ocr.py photo.jpg --orientation      # 圖片可能倒轉或文字直排時
    python paddle_ocr.py doc.png --lang en            # 換語言模型
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# 略過每次啟動時的模型伺服器連線檢查（模型已下載過就不需要），加快啟動速度
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

from text_order import add_arguments, arrange

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}


def collect_images(inputs: list[str]) -> list[Path]:
    """展開輸入參數：可以是單一檔案或資料夾（會遞迴搜尋子資料夾）。"""
    images: list[Path] = []
    for item in inputs:
        p = Path(item).expanduser()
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


def load_model(lang: str | None = None, ocr_version: str | None = None, device: str | None = None,
               orientation: bool = False):
    """載入 PaddleOCR 模型，回傳模型物件（第一次執行會自動下載模型到 ~/.paddlex）。"""
    from paddleocr import PaddleOCR  # 延後匯入：載入 paddle 較慢

    kwargs = {
        # 這三個前處理模組預設會開啟；一般掃描檔、截圖不需要，關掉可以加快速度
        "use_doc_orientation_classify": orientation,
        "use_doc_unwarping": False,
        "use_textline_orientation": orientation,
    }
    if lang:
        kwargs["lang"] = lang
    if ocr_version:
        kwargs["ocr_version"] = ocr_version
    if device:
        kwargs["device"] = device
    return PaddleOCR(**kwargs)


def predict(img, ocr, max_side: int = 0):
    """執行辨識，回傳 (PaddleOCR 的原始結果, 實際交給模型的圖, 縮放倍率)。

    max_side > 0 而且圖的長邊超過它時，先等比例縮小再辨識：辨識時間大致跟像素數成正比。
    """
    scale = 1.0
    small = img
    if max_side and max(img.shape[:2]) > max_side:
        import cv2

        scale = max_side / max(img.shape[:2])
        small = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return ocr.predict(small)[0], small, scale


def to_results(res, scale: float = 1.0, min_conf: float = 0.0) -> list[dict]:
    """把 PaddleOCR 的原始結果轉成 [{"text", "confidence", "box"}, …]，座標換算回原圖。"""
    results = []
    for text, score, poly in zip(res["rec_texts"], res["rec_scores"], res["rec_polys"]):
        if score < min_conf:
            continue
        results.append({
            "text": text,
            "confidence": round(float(score), 4),
            "box": [[int(x / scale), int(y / scale)] for x, y in poly],
        })
    return results


def recognize(img, ocr, max_side: int = 0, min_conf: float = 0.0) -> list[dict]:
    """辨識一張圖（BGR numpy 陣列），回傳 [{"text", "confidence", "box"}, …]。資料全程在記憶體。"""
    res, _, scale = predict(img, ocr, max_side)
    return to_results(res, scale, min_conf)


def annotate(image_path: Path, img, results: list[dict], out_dir: Path) -> Path:
    """在圖片上畫出辨識框與編號，存到 out_dir。"""
    import cv2
    import numpy as np

    img = img.copy()
    for i, r in enumerate(results, 1):
        pts = np.array(r["box"], dtype=np.int32)
        cv2.polylines(img, [pts], isClosed=True, color=(0, 200, 0), thickness=2)
        x, y = pts[0]
        cv2.putText(img, str(i), (int(x), max(int(y) - 5, 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{image_path.stem}_paddle{image_path.suffix}"
    ok, buf = cv2.imencode(image_path.suffix or ".png", img)
    if ok:
        buf.tofile(str(out_path))
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="PaddleOCR 文字辨識工具")
    parser.add_argument("inputs", nargs="+", help="圖片檔或資料夾")
    parser.add_argument("--lang", default=None,
                        help="語言模型（預設：中英文混合，含繁體）；例如 en、japan、korean、chinese_cht")
    parser.add_argument("--ocr-version", default=None,
                        help="模型版本，例如 PP-OCRv5、PP-OCRv4（預設：最新版）")
    parser.add_argument("--device", default=None, help="推論裝置，例如 cpu、gpu:0（預設：自動）")
    parser.add_argument("--orientation", action="store_true",
                        help="啟用整張圖方向校正與文字行方向判斷（適合倒轉、旋轉的照片，速度較慢）")
    add_arguments(parser)
    parser.add_argument("--max-side", type=int, default=0, metavar="PX",
                        help="長邊超過這個像素數就先等比例縮小再辨識（0＝不縮小，預設）。"
                             "手機原尺寸的照片辨識很慢，縮小可以大幅加快；回傳的座標仍是原圖座標")
    parser.add_argument("--min-conf", type=float, default=0.0, help="最低信心值，低於此值的結果會被過濾")
    parser.add_argument("--json", metavar="FILE", help="將結果輸出為 JSON 檔")
    parser.add_argument("--annotate", metavar="DIR", help="輸出畫上辨識框的圖片到此資料夾")
    args = parser.parse_args()

    images = collect_images(args.inputs)
    if not images:
        print("沒有可處理的圖片。", file=sys.stderr)
        return 1

    print("載入模型 ...（第一次執行會自動下載模型）", file=sys.stderr)
    t0 = time.perf_counter()
    ocr = load_model(args.lang, args.ocr_version, args.device, args.orientation)
    load_s = time.perf_counter() - t0
    print(f"[時間] 模型載入：{load_s:.2f} 秒")
    total_s = 0.0

    all_results: dict[str, list[dict]] = {}
    for img_path in images:
        print(f"\n=== {img_path} ===")
        try:
            img = load_image(img_path)
            t0 = time.perf_counter()
            res, small, scale = predict(img, ocr, args.max_side)
            ocr_s = time.perf_counter() - t0
            total_s += ocr_s
        except Exception as e:  # 單張圖失敗不影響其他圖
            print(f"[錯誤] {e}", file=sys.stderr)
            continue

        results = to_results(res, scale, args.min_conf)

        results = arrange(results, args.order, args.merge_lines)

        if not results:
            print("  （未偵測到文字）")
        for i, r in enumerate(results, 1):
            print(f"{i:>3}. [{r['confidence']:.2f}] {r['text']}")

        all_results[str(img_path)] = results
        print(f"[時間] 辨識：{ocr_s:.2f} 秒")

        if args.annotate:
            # 開啟 --orientation 時座標是對應「轉正後」的圖，所以要畫在轉正後的圖上
            base = img if scale == 1.0 else small
            if scale != 1.0:  # 標註圖畫在縮小後的圖上，座標要換算回縮小後的
                results_draw = [{**r, "box": [[int(x * scale), int(y * scale)] for x, y in r["box"]]} for r in results]
            else:
                results_draw = results
            pre = res.get("doc_preprocessor_res")
            if args.orientation and pre is not None and pre.get("output_img") is not None:
                base = pre["output_img"]
            out = annotate(img_path, base, results_draw, Path(args.annotate))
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
