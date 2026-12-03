#!/usr/bin/env python3
"""使用 PaddleOCR-VL 解析文件圖片或 PDF，輸出 Markdown（含標題、段落、表格結構）。

PaddleOCR-VL 是視覺語言模型（0.9B 參數），會先做版面分析，再逐區塊辨識，
適合報告、表單、論文、書頁等「有結構」的文件。速度比 paddle_ocr.py 慢很多
（Apple Silicon CPU 上一頁約 20 秒以上）。

注意：需另外安裝 requirements-paddle.txt（含 paddleocr[doc-parser]）。PaddleOCR 是中國大陸的產品，僅供對照。

範例：
    python paddle_vl.py report.png                    # 直接印出 Markdown
    python paddle_vl.py report.png -o out/            # 存成 Markdown + JSON
    python paddle_vl.py scan.pdf -o out/ --word       # PDF 多頁合併，另存 Word
    python paddle_vl.py photo.jpg --orientation       # 圖片可能倒轉時
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

# 略過每次啟動時的模型伺服器連線檢查（模型已下載過就不需要），加快啟動速度
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

INPUT_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".pdf"}


def collect_inputs(inputs: list[str]) -> list[Path]:
    """展開輸入參數：可以是圖片、PDF 或資料夾（會遞迴搜尋子資料夾）。"""
    files: list[Path] = []
    for item in inputs:
        p = Path(item).expanduser()
        if p.is_dir():
            files.extend(sorted(f for f in p.rglob("*") if f.suffix.lower() in INPUT_EXTS))
        elif p.is_file():
            files.append(p)
        else:
            print(f"[警告] 找不到檔案：{p}", file=sys.stderr)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="PaddleOCR-VL 文件解析工具（輸出 Markdown）")
    parser.add_argument("inputs", nargs="+", help="圖片、PDF 或資料夾")
    parser.add_argument("-o", "--out", metavar="DIR",
                        help="輸出資料夾：每個檔案會存成 Markdown 與 JSON（未指定則只印在畫面上）")
    parser.add_argument("--word", action="store_true", help="另外輸出 Word 檔（需搭配 -o）")
    parser.add_argument("--orientation", action="store_true",
                        help="啟用整張圖方向校正（適合倒轉、旋轉的照片）")
    parser.add_argument("--device", default="cpu",
                        help="推論裝置（預設 cpu；Apple Silicon 只支援 cpu，NVIDIA 顯示卡可用 gpu:0）")
    parser.add_argument("-q", "--quiet", action="store_true", help="不在畫面上印出 Markdown 內容")
    args = parser.parse_args()

    if args.word and not args.out:
        parser.error("--word 需要搭配 -o 指定輸出資料夾")

    files = collect_inputs(args.inputs)
    if not files:
        print("沒有可處理的檔案。", file=sys.stderr)
        return 1

    from paddleocr import PaddleOCRVL  # 延後匯入：載入 paddle 較慢，先確認參數正確

    print("載入模型 ...（第一次執行會自動下載約 2GB 的模型）", file=sys.stderr)
    t0 = time.time()
    pipeline = PaddleOCRVL(device=args.device, use_doc_orientation_classify=args.orientation)
    print(f"模型載入完成（{time.time() - t0:.1f} 秒）", file=sys.stderr)

    out_dir = Path(args.out) if args.out else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    failed = 0
    for path in files:
        print(f"\n處理中：{path}", file=sys.stderr)
        t0 = time.time()
        try:
            pages = list(pipeline.predict(str(path)))
            # PDF 會有多頁：合併成一份，並把跨頁的表格接起來、統一標題層級
            if len(pages) > 1:
                results = pipeline.restructure_pages(pages, merge_tables=True,
                                                     relevel_titles=True, concatenate_pages=True)
            else:
                results = pages
        except Exception as e:  # 單一檔案失敗不影響其他檔案
            print(f"[錯誤] {path}：{e}", file=sys.stderr)
            failed += 1
            continue
        print(f"完成：{len(pages)} 頁，耗時 {time.time() - t0:.1f} 秒", file=sys.stderr)

        if not args.quiet:
            print(f"\n=== {path} ===\n")
            for res in results:
                print(res.markdown["markdown_texts"])

        if out_dir:
            # 每個輸入檔各自一個子資料夾，避免同名檔案或內嵌圖片互相覆蓋
            target = out_dir / path.stem
            target.mkdir(parents=True, exist_ok=True)
            try:
                for res in results:
                    res.save_to_markdown(save_path=str(target))
                    res.save_to_json(save_path=str(target))
                    if args.word:
                        res.save_to_word(save_path=str(target))  # 需要 python-docx
            except Exception as e:
                print(f"[錯誤] 存檔失敗 {path}：{e}", file=sys.stderr)
                failed += 1
                continue
            print(f"結果已存到：{target}/", file=sys.stderr)

    return 1 if failed == len(files) else 0


if __name__ == "__main__":
    sys.exit(main())
