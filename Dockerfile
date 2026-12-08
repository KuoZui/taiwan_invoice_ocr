# 台灣統一發票 OCR — 一個 Dockerfile，兩個 image：
#
#   REST API only ： docker build --target api -t taiwan-invoice-ocr-api .
#   API + Demo 網頁： docker build -t taiwan-invoice-ocr-demo .        （預設 target）
#
# 中間的階段（base、models、runtime-…）只是為了讓 image 不帶多餘的東西，不需要直接指定。
#
# 容器裡是 Linux，沒有 Apple Vision；可用的引擎是 EasyOCR，以及選用的 PaddleOCR。
# PaddleOCR 是中國大陸的產品，預設「不」安裝；要當對照組時加 --build-arg WITH_PADDLE=1。

# 選用：NVIDIA GPU（--build-arg WITH_GPU=…）。只適用 x86 的 Linux／Windows（WSL2）主機，執行時要加 --gpus all。
#   0（預設）：都用 CPU
#   easyocr  ：EasyOCR 用 GPU，PaddleOCR 用 CPU
#   paddle   ：PaddleOCR 用 GPU，EasyOCR 用 CPU（要同時加 WITH_PADDLE=1）
#   all      ：兩個都用 GPU（要同時加 WITH_PADDLE=1）
# 填其他的值，build 會在一開始就失敗（找不到 runtime-… 這個階段）。
ARG WITH_GPU=0
ARG WITH_PADDLE=0
# all 用的 PyTorch：CUDA 12.9 版，跟 paddlepaddle-gpu 用同一套 CUDA 套件。
# 兩套不同的 CUDA 套件裝在一起會互相覆蓋檔案，PyTorch 會載入失敗。
ARG TORCH_CU129="torch==2.9.0 torchvision==0.24.0 --index-url https://download.pytorch.org/whl/cu129"

# ───────────────── 共用的底：系統函式庫、PyTorch、EasyOCR、API 的套件 ─────────────────
FROM python:3.13-slim AS base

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
ARG WITH_GPU
ARG WITH_PADDLE
ARG TORCH_CU129
RUN case "$WITH_GPU" in \
        paddle|all) [ "$WITH_PADDLE" = "1" ] || { echo "WITH_GPU=$WITH_GPU 要同時加 WITH_PADDLE=1"; exit 1; } ;; \
    esac

# PyTorch（EasyOCR 用）
#   CPU 版：x86 上可以省掉約 2GB 的 CUDA 套件
#   easyocr：CUDA 13.0 版（支援 RTX 50 系列）
#   all    ：CUDA 12.9 版（原因見檔案開頭）
RUN case "$WITH_GPU" in \
        easyocr) pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cu130 ;; \
        all)     pip install --no-cache-dir $TORCH_CU129 ;; \
        *)       pip install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu ;; \
    esac && \
    pip install --no-cache-dir -r requirements.txt -r requirements-api.txt
# auto：裝的是 CUDA 版 PyTorch 而且執行時看得到顯示卡，EasyOCR 才用 GPU；否則用 CPU
ENV EASYOCR_GPU=auto

# 選用：PaddleOCR（不合規，僅對照）。只裝辨識需要的套件，不裝 paddle_vl.py 用的 doc-parser。
# 這裡只裝 paddleocr；paddlepaddle 本身（CPU 版或 GPU 版）在後面的階段才裝。
RUN if [ "$WITH_PADDLE" = "1" ]; then pip install --no-cache-dir paddleocr; fi

# ───────────────── 下載模型（build 時有網路，存進 image，執行時不需要連網） ─────────────────
# 這個階段裝的是 CPU 版的 paddlepaddle：GPU 版沒有顯示卡驅動程式就無法載入（libcuda.so.1），而 build 的時候沒有顯示卡。
FROM base AS models
ARG WITH_PADDLE
RUN if [ "$WITH_PADDLE" = "1" ]; then pip install --no-cache-dir paddlepaddle==3.2.2; fi
COPY engines.py ocr.py paddle_ocr.py apple_ocr.py scan_barcode.py text_order.py ./
COPY scripts/download_models.py scripts/download_models.py
RUN python scripts/download_models.py

# ───────────────── PaddleOCR 用 CPU（WITH_GPU=0、easyocr）：直接用上面那個階段 ─────────────────
FROM models AS runtime-0
FROM models AS runtime-easyocr

# ───────────────── PaddleOCR 用 GPU（WITH_GPU=paddle、all） ─────────────────
# 從共用的底重新開始，只裝 GPU 版的 paddlepaddle，模型從 models 階段複製過來；這樣 CPU 版的 paddlepaddle 不會留在 image 裡。
# GPU 版不在 PyPI 上，要從 Paddle 自己的套件來源安裝（cu129 = CUDA 12.9）。
# all：共用的 CUDA 套件用 PyTorch 已經裝好的那一份（實測 paddlepaddle-gpu 3.2.2 用這一份可以正常執行）。
#      所以 paddlepaddle-gpu 用 --no-deps 安裝，不讓它把 CUDA 套件換成自己要的版本（換掉再換回來，image 會多出約 4GB），
#      它其餘的相依套件另外列出來裝。
FROM base AS runtime-paddle-gpu
ARG WITH_GPU
RUN if [ "$WITH_GPU" = "all" ]; then \
        pip install --no-cache-dir --no-deps paddlepaddle-gpu==3.2.2 -i https://www.paddlepaddle.org.cn/packages/stable/cu129/ && \
        pip install --no-cache-dir httpx networkx numpy opt_einsum Pillow protobuf safetensors typing_extensions nvidia-cuda-cccl-cu12; \
    else \
        pip install --no-cache-dir paddlepaddle-gpu==3.2.2 -i https://www.paddlepaddle.org.cn/packages/stable/cu129/; \
    fi
COPY --from=models /root/.EasyOCR /root/.EasyOCR
COPY --from=models /root/.paddlex /root/.paddlex
COPY engines.py ocr.py paddle_ocr.py apple_ocr.py scan_barcode.py text_order.py ./
COPY scripts/download_models.py scripts/download_models.py

FROM runtime-paddle-gpu AS runtime-paddle
FROM runtime-paddle-gpu AS runtime-all

# ───────────────────────────── REST API ─────────────────────────────
FROM runtime-${WITH_GPU} AS api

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
