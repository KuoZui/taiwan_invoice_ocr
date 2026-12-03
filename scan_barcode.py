#!/usr/bin/env python3
"""掃描圖片中的一維碼與二維碼（不需載入 OCR 模型，速度快）。

支援格式：QR Code、Micro QR、DataMatrix、PDF417、Aztec、
          EAN-13、EAN-8、UPC-A、UPC-E、Code128、Code39、Code93、ITF、Codabar 等

範例：
    python scan_barcode.py photo.jpg
    python scan_barcode.py images/ --json result.json
    python scan_barcode.py label.png --format QRCode,EAN13
    python scan_barcode.py photo.jpg --annotate out/
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import zxingcpp
from PIL import Image, ImageDraw, ImageFont, ImageOps

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif"}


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


def load_image(path: Path) -> Image.Image:
    """讀取圖片，並依 EXIF 資訊轉正（手機照片常有旋轉資訊）。"""
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    return img.convert("RGB")


BINARIZERS = (zxingcpp.Binarizer.LocalAverage, zxingcpp.Binarizer.GlobalHistogram)


def _repair_variants(img: Image.Image):
    """產生「修補列印瑕疵」的圖，給解碼失敗的 QR Code 重試用。回傳 [(圖, 縮放倍率), …]。

    熱感紙印的 QR Code 常有兩種相反的瑕疵，都會讓黑白格讀錯：
        - 印字頭有壞點 → 直向的細白縫穿過黑格 → 把黑色「水平加粗」填起來
        - 墨點暈開     → 黑格吃掉旁邊的白格   → 把黑色「削細」
    兩種修法相反，所以各做一張。先縮小一半：雜訊變少，處理也比較快。

    注意：加粗、削細的幅度是固定的像素數，是照 3024x4032 的手機照片
    （QR Code 寬約 600 像素）調的；解析度差很多的圖可能要調整。
    """
    import cv2
    import numpy as np

    scale = 0.5
    gray = cv2.resize(np.array(img.convert("L")), None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return [
        # 灰階圖取「範圍內最暗的值」= 黑色變粗；1x5 表示只往左右加粗
        (cv2.erode(gray, np.ones((1, 5), np.uint8)), scale),
        # 取「範圍內最亮的值」= 黑色變細
        (cv2.dilate(gray, np.ones((3, 3), np.uint8)), scale),
    ]


def scan(img: Image.Image, formats=None) -> list[dict]:
    """解析圖片中的所有條碼，回傳格式、內容與四角座標。

    分兩步：
        1. 原圖用兩種二值化方法各解一次（處理反光、陰影、對比低）
        2. 如果有 QR Code「定位到了但解碼失敗」，再用修補過的圖重試（處理列印瑕疵）
    第 2 步只在需要時才做，也只找 QR Code，所以一般的圖不會變慢。
    """
    kwargs = {"formats": formats} if formats is not None else {}
    results = []
    seen = set()

    def add(b, scale: float = 1.0) -> None:
        """加入一筆解碼結果（重複的略過）；座標除以縮放倍率，換算回原圖。"""
        key = (b.format.name, b.text)
        if key in seen:
            return
        seen.add(key)
        p = b.position
        results.append({
            "format": b.format.name,
            "text": b.text,
            "box": [[round(pt.x / scale), round(pt.y / scale)]
                    for pt in (p.top_left, p.top_right, p.bottom_right, p.bottom_left)],
        })

    # ---- 1. 原圖，兩種二值化各試一次 ----
    # 熱感紙照片（例如電子發票）常常只有其中一種解得出來。
    # return_errors=True：連「定位到但解碼失敗」的也回報（valid 為 False），用來決定要不要做第 2 步
    qr_failed = False
    for binarizer in BINARIZERS:
        for b in zxingcpp.read_barcodes(img, binarizer=binarizer, return_errors=True, **kwargs):
            if b.valid:
                add(b)
            elif b.format == zxingcpp.BarcodeFormat.QRCode:
                qr_failed = True

    # ---- 2. 有 QR Code 解碼失敗 → 用修補過的圖重試 ----
    if qr_failed:
        for variant, scale in _repair_variants(img):
            for binarizer in BINARIZERS:
                for b in zxingcpp.read_barcodes(variant, binarizer=binarizer,
                                                formats=zxingcpp.BarcodeFormat.QRCode):
                    add(b, scale)
    return results


def annotate(img: Image.Image, results: list[dict], src: Path, out_dir: Path) -> Path:
    """在圖片上畫出條碼位置與編號。"""
    img = img.copy()
    draw = ImageDraw.Draw(img)
    size = max(14, img.width // 50)
    font = ImageFont.load_default(size=size)
    for i, r in enumerate(results, 1):
        pts = [tuple(pt) for pt in r["box"]]
        draw.polygon(pts, outline=(0, 120, 255), width=max(2, size // 6))
        # 標籤放在框的左上方，並避免超出圖片邊界
        label = f"{i} {r['format']}"
        label_w = draw.textlength(label, font=font)
        x = min(min(p[0] for p in pts), img.width - label_w)
        y = min(p[1] for p in pts) - size - 4
        draw.text((max(x, 0), max(y, 0)), label, fill=(255, 0, 0), font=font)

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{src.stem}_barcode.png"
    img.save(out_path)
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="一維碼 / 二維碼掃描工具")
    parser.add_argument("inputs", nargs="+", help="圖片檔或資料夾")
    parser.add_argument("--format", metavar="FORMATS",
                        help="只掃描指定格式，以逗號分隔，例如 QRCode,EAN13,Code128（預設：全部）")
    parser.add_argument("--json", metavar="FILE", help="將結果輸出為 JSON 檔")
    parser.add_argument("--annotate", metavar="DIR", help="輸出標出條碼位置的圖片到此資料夾")
    parser.add_argument("-q", "--quiet", action="store_true",
                        help="只輸出條碼內容（每行一筆），方便給其他程式使用")
    args = parser.parse_args()

    formats = None
    if args.format:
        try:
            formats = zxingcpp.barcode_formats_from_str(args.format)
        except ValueError as e:
            print(f"[錯誤] 格式名稱不正確：{e}", file=sys.stderr)
            return 2

    images = collect_images(args.inputs)
    if not images:
        print("沒有可處理的圖片。", file=sys.stderr)
        return 1

    all_results: dict[str, list[dict]] = {}
    total = 0
    total_s = 0.0
    for img_path in images:
        try:
            img = load_image(img_path)
            t0 = time.perf_counter()
            results = scan(img, formats)
            scan_s = time.perf_counter() - t0
            total_s += scan_s
        except Exception as e:  # 單張圖失敗不影響其他圖
            print(f"[錯誤] {img_path}：{e}", file=sys.stderr)
            continue

        all_results[str(img_path)] = results
        total += len(results)

        if args.quiet:
            for r in results:
                print(r["text"])
        else:
            print(f"\n=== {img_path} ===")
            if not results:
                print("  （未偵測到條碼）")
            for i, r in enumerate(results, 1):
                print(f"{i:>3}. {r['format']:<12}: {r['text']}")
            print(f"[時間] 掃描：{scan_s:.2f} 秒")

        if args.annotate:
            out = annotate(img, results, img_path, Path(args.annotate))
            if not args.quiet:
                print(f"標註圖已存到：{out}")

    if args.json:
        Path(args.json).write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding="utf-8")
        if not args.quiet:
            print(f"\nJSON 結果已存到：{args.json}")

    if not args.quiet:
        print(f"\n共 {len(all_results)} 張圖片，找到 {total} 個條碼。")
        # 條碼掃描不需要載入模型
        print(f"[時間] 模型載入 0.00 秒（條碼掃描不需要模型）｜掃描共 {total_s:.2f} 秒")
    return 0


if __name__ == "__main__":
    sys.exit(main())
