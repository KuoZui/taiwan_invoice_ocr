# 台灣統一發票 OCR — 一個 Dockerfile，兩個 image：
#
#   REST API only ： docker build --target api -t taiwan-invoice-ocr-api .
#   API + Demo 網頁： docker build -t taiwan-invoice-ocr-demo .        （預設 target）
#
# 容器裡是 Linux，沒有 Apple Vision；可用的引擎是 EasyOCR，以及選用的 PaddleOCR。
# PaddleOCR 是中國大陸的產品，預設「不」安裝；要當對照組時加 --build-arg WITH_PADDLE=1。

# ───────────────────────────── REST API ─────────────────────────────
FROM python:3.13-slim AS api

WORKDIR /app

# 容器時區設為台北時間（發票日期「不得晚於今天」的檢查會用到今天的日期）
ENV TZ=Asia/Taipei \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# OpenCV 與 PyTorch 執行時需要的系統函式庫
RUN apt-get update && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 libgl1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt requirements-api.txt requirements-paddle.txt ./
# 先裝 CPU 版 PyTorch（x86 上可以省掉約 2GB 的 CUDA 套件），再裝其餘依賴
RUN pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu && \
    pip install --no-cache-dir -r requirements.txt -r requirements-api.txt

# 選用：PaddleOCR（不合規，僅對照）。只裝辨識需要的套件，不裝 paddle_vl.py 用的 doc-parser
ARG WITH_PADDLE=0
RUN if [ "$WITH_PADDLE" = "1" ]; then pip install --no-cache-dir paddlepaddle paddleocr; fi

# 下載模型（build 時有網路，存進 image，執行時不需要連網）
COPY engines.py ocr.py paddle_ocr.py apple_ocr.py scan_barcode.py text_order.py ./
COPY scripts/download_models.py scripts/download_models.py
RUN python scripts/download_models.py

COPY invoice_extract.py ./
COPY app/ app/

# Log 檔的位置。要保留 log 檔，執行時掛載：-v ./logs:/app/logs
# （放在這裡而不是檔案開頭：改這一行不會讓前面下載套件與模型的步驟重跑）
ENV LOG_DIR=/app/logs

EXPOSE 8000

# 只用 1 個 worker：每個 worker 都會各自載入一份模型
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers ${WORKERS:-1}"]

# ───────────────────────── API + Demo 網頁 ─────────────────────────
FROM api AS demo

COPY requirements-ui.txt ./
RUN pip install --no-cache-dir -r requirements-ui.txt

COPY ui/ ui/
COPY scripts/start_demo.sh scripts/start_demo.sh

EXPOSE 8000 8501

CMD ["sh", "scripts/start_demo.sh"]
