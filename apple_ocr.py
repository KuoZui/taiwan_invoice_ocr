#!/usr/bin/env python3
"""使用 macOS 內建的 Apple Vision 框架辨識圖片中的文字。

- 完全在本機執行，不需下載模型，也不會連網
- 只能在 macOS 上執行（需安裝 pyobjc-framework-Vision）

範例：
    python apple_ocr.py image.png
    python apple_ocr.py images/ --min-conf 0.5
    python apple_ocr.py receipt.jpg --json result.json --annotate out/
    python apple_ocr.py doc.png --lang ja-JP en-US
    python apple_ocr.py --list-langs
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from pathlib import Path

import Vision
from Foundation import NSData
from PIL import Image, ImageDraw, ImageFont, ImageOps

from text_order import add_arguments, arrange

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".heic", ".gif"}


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


def make_request(langs: list[str], fast: bool, correction: bool):
    """建立文字辨識請求。"""
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelFast if fast
                             else Vision.VNRequestTextRecognitionLevelAccurate)
    req.setRecognitionLanguages_(langs)
    req.setUsesLanguageCorrection_(correction)
    return req


def supported_languages(fast: bool = False) -> list[str]:
    req = make_request(["en-US"], fast, True)
    langs, _ = req.supportedRecognitionLanguagesAndReturnError_(None)
    return list(langs)


def recognize(img: Image.Image, req) -> list[dict]:
    """對圖片執行文字辨識，回傳文字、信心值與四角像素座標。"""
    # 把（已轉正的）圖片編碼成 PNG 交給 Vision，確保座標跟這張圖完全對應
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    data = NSData.dataWithBytes_length_(buf.getvalue(), len(buf.getvalue()))
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(f"Vision 辨識失敗：{err}")

    w, h = img.size

    def to_px(pt):
        # Vision 的座標是 0～1 的比例，且原點在「左下角」；轉成原點在左上角的像素座標
        return [round(pt.x * w), round((1 - pt.y) * h)]

    results = []
    for obs in req.results() or []:
        cand = obs.topCandidates_(1)
        if not cand:
            continue
        best = cand[0]
        results.append({
            "text": str(best.string()),
            "confidence": round(float(best.confidence()), 4),
            "box": [to_px(obs.topLeft()), to_px(obs.topRight()),
                    to_px(obs.bottomRight()), to_px(obs.bottomLeft())],
        })
    return results


def annotate(img: Image.Image, results: list[dict], src: Path, out_dir: Path) -> Path:
    """在圖片上畫出辨識框與編號，存到 out_dir。"""
    img = img.copy()
    draw = ImageDraw.Draw(img)
    size = max(14, img.width // 60)
    font = ImageFont.load_default(size=size)
    for i, r in enumerate(results, 1):
        pts = [tuple(p) for p in r["box"]]
        draw.polygon(pts, outline=(0, 200, 0), width=max(2, size // 7))
        x = min(p[0] for p in pts)
        y = min(p[1] for p in pts) - size - 2
        draw.text((max(x, 0), max(y, 0)), str(i), fill=(255, 0, 0), font=font)

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{src.stem}_apple.png"
    img.save(out_path)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Apple Vision 文字辨識工具（僅限 macOS）")
    parser.add_argument("inputs", nargs="*", help="圖片檔或資料夾")
    parser.add_argument("--lang", nargs="+", default=["zh-Hant", "en-US"],
                        help="辨識語言，依優先順序排列（預設：zh-Hant en-US）")
    parser.add_argument("--fast", action="store_true", help="快速模式：速度較快但準確度較低")
    parser.add_argument("--no-correction", action="store_true",
                        help="關閉語言校正（辨識代碼、序號、網址等非一般文字時較準）")
    add_arguments(parser)
    parser.add_argument("--min-conf", type=float, default=0.0,
                        help="最低信心值，低於此值的結果會被過濾（注意：Vision 的信心值很粗略，不建議使用）")
    parser.add_argument("--json", metavar="FILE", help="將結果輸出為 JSON 檔")
    parser.add_argument("--annotate", metavar="DIR", help="輸出畫上辨識框的圖片到此資料夾")
    parser.add_argument("--list-langs", action="store_true", help="列出這台 Mac 支援的語言後結束")
    args = parser.parse_args()

    if args.list_langs:
        print(" ".join(supported_languages(args.fast)))
        return 0
    if not args.inputs:
        parser.error("請指定圖片檔或資料夾")

    unsupported = [l for l in args.lang if l not in supported_languages(args.fast)]
    if unsupported:
        hint = "--fast 模式只支援少數拉丁語系語言，中文請拿掉 --fast" if args.fast \
            else "用 --list-langs 查看可用語言"
        print(f"[錯誤] 不支援的語言：{', '.join(unsupported)}（{hint}）", file=sys.stderr)
        return 2

    images = collect_images(args.inputs)
    if not images:
        print("沒有可處理的圖片。", file=sys.stderr)
        return 1

    # Apple Vision 的模型在作業系統裡，沒有模型檔要載入；這裡量的是建立請求物件的時間。
    # 系統第一次辨識時要初始化，所以第一張圖的辨識時間會比後面的長。
    t0 = time.perf_counter()
    req = make_request(args.lang, args.fast, not args.no_correction)
    load_s = time.perf_counter() - t0
    print(f"[時間] 模型載入：{load_s:.2f} 秒（Apple Vision 由系統提供，不需載入模型檔）")
    total_s = 0.0

    all_results: dict[str, list[dict]] = {}
    for img_path in images:
        print(f"\n=== {img_path} ===")
        try:
            # 依 EXIF 轉正（手機照片常帶有旋轉資訊）
            img = ImageOps.exif_transpose(Image.open(img_path)).convert("RGB")
            t0 = time.perf_counter()
            results = [r for r in recognize(img, req) if r["confidence"] >= args.min_conf]
            ocr_s = time.perf_counter() - t0
            total_s += ocr_s
        except Exception as e:  # 單張圖失敗不影響其他圖
            print(f"[錯誤] {e}", file=sys.stderr)
            continue

        results = arrange(results, args.order, args.merge_lines)

        if not results:
            print("  （未偵測到文字）")
        for i, r in enumerate(results, 1):
            print(f"{i:>3}. [{r['confidence']:.2f}] {r['text']}")
        all_results[str(img_path)] = results
        print(f"[時間] 辨識：{ocr_s:.2f} 秒")

        if args.annotate:
            out = annotate(img, results, img_path, Path(args.annotate))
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
