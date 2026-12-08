#!/bin/sh
# 在一台新的 Mac 上建立執行環境（不經過 Docker，才用得到 Apple Vision）。
#
# 用法：
#   sh scripts/setup_mac.sh            安裝 Apple Vision + EasyOCR + API + Demo 網頁
#   sh scripts/setup_mac.sh --paddle   另外安裝 PaddleOCR（中國大陸產品，不合規，僅對照／展示用）
#
# 裝好之後用 sh scripts/run_local.sh 啟動。
# 需要連網（下載套件與模型，共約 1～2 GB），第一次約需 5～15 分鐘。
set -e
cd "$(dirname "$0")/.."

# 找 Python 3.13
PY313=""
for c in python3.13 /opt/homebrew/bin/python3.13 /usr/local/bin/python3.13; do
    if command -v "$c" >/dev/null 2>&1; then PY313="$c"; break; fi
done
if [ -z "$PY313" ]; then
    echo "找不到 Python 3.13。請先安裝："
    echo "    brew install python@3.13"
    echo "（沒有 Homebrew 的話，先到 https://brew.sh 安裝，或到 https://www.python.org/downloads/ 下載 Python 3.13）"
    exit 1
fi

echo "==> 建立虛擬環境 .venv（$("$PY313" --version)）"
[ -d .venv ] || "$PY313" -m venv .venv
PY=.venv/bin/python
"$PY" -m pip install -q --upgrade pip

echo "==> 安裝套件（EasyOCR、Apple Vision、REST API、Demo 網頁）"
"$PY" -m pip install -q -r requirements.txt -r requirements-api.txt -r requirements-ui.txt

if [ "$1" = "--paddle" ]; then
    echo "==> 安裝 PaddleOCR（不合規，僅對照／展示用）"
    "$PY" -m pip install -q paddlepaddle==3.2.2 paddleocr
fi

echo "==> 下載模型（之後啟動就不必再下載）"
"$PY" scripts/download_models.py

echo
echo "完成。啟動方式："
echo "    sh scripts/run_local.sh"
echo "然後打開 http://localhost:8501"
