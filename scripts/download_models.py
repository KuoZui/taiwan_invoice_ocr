"""預先下載 OCR 模型（Docker build 時執行，讓 image 可以離線使用）。

做法就是把每個可用的引擎載入一次：EasyOCR、PaddleOCR 第一次載入時會自動下載模型。
Apple Vision 的模型在 macOS 裡，不需要下載。

本機第一次使用前也可以手動執行：python scripts/download_models.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import engines  # noqa: E402

for name, engine in engines.ENGINES.items():
    reason = engine.unavailable_reason()
    if reason:
        print(f"[略過] {name}：{reason}")
        continue
    seconds = engine.load()
    print(f"[完成] {name}：模型已就緒（載入 {seconds:.1f} 秒）")
