#!/bin/sh
# Demo image 的啟動指令：在同一個容器裡啟動 REST API 與 Streamlit 網頁。
#   REST API   → :8000（模型載入在這個行程，只載入一次）
#   Demo 網頁  → :8501（透過 HTTP 呼叫上面的 API）
set -e

API_PORT="${PORT:-8000}"
UI_PORT="${UI_PORT:-8501}"
# Demo 用：啟動時就把所有可用引擎的模型載入好，第一次辨識才不必等載入。
# 想改成只載入預設引擎：PRELOAD_ENGINES=default
export PRELOAD_ENGINES="${PRELOAD_ENGINES:-all}"

uvicorn app.main:app --host 0.0.0.0 --port "$API_PORT" &
API_PID=$!

# 等 API 啟動完成（含預先載入模型）再開網頁，最多等 5 分鐘
echo "等待 REST API 啟動（含載入模型）…"
i=0
until python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$API_PORT/health', timeout=2)" 2>/dev/null; do
    i=$((i + 1))
    if ! kill -0 "$API_PID" 2>/dev/null; then echo "REST API 啟動失敗"; exit 1; fi
    if [ "$i" -ge 150 ]; then echo "REST API 逾時未就緒"; exit 1; fi
    sleep 2
done
echo "REST API 已就緒：http://localhost:$API_PORT/docs"
echo "Demo 網頁：http://localhost:$UI_PORT"

# 網頁也放到背景再用 wait 等它：容器被停止（docker stop）時，腳本才能立刻把兩個服務都停掉
UI_PID=""
cleanup() { kill "$API_PID" $UI_PID 2>/dev/null; }
trap cleanup EXIT
trap 'exit 0' INT TERM
API_URL="http://127.0.0.1:$API_PORT" streamlit run ui/streamlit_app.py \
    --server.port "$UI_PORT" --server.address 0.0.0.0 \
    --server.headless true --browser.gatherUsageStats false &
UI_PID=$!
wait "$UI_PID"
