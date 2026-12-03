#!/bin/sh
# 在本機（不經過 Docker）同時啟動 REST API 與 Demo 網頁。
# 在 Mac 上這樣跑才用得到 Apple Vision；Docker 容器裡是 Linux，沒有 Apple Vision。
#
# 用法：sh scripts/run_local.sh        （先建立好 .venv，見 README）
set -e
cd "$(dirname "$0")/.."
PY=.venv/bin/python
[ -x "$PY" ] || { echo "找不到 .venv，請先依 README 建立環境"; exit 1; }

API_PORT="${PORT:-8000}"
UI_PORT="${UI_PORT:-8501}"
# Demo 用：啟動時就把所有可用引擎的模型載入好，第一次辨識才不必等載入。
# 想改成只載入預設引擎：PRELOAD_ENGINES=default
export PRELOAD_ENGINES="${PRELOAD_ENGINES:-all}"

"$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" &
API_PID=$!
UI_PID=""
# 按 Ctrl+C 或這支腳本被結束時，把 API 和網頁都停掉
cleanup() { kill "$API_PID" $UI_PID 2>/dev/null; }
trap cleanup EXIT
trap 'exit 0' INT TERM

echo "等待 REST API 啟動（含載入模型）…"
until "$PY" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$API_PORT/health', timeout=2)" 2>/dev/null; do
    kill -0 "$API_PID" 2>/dev/null || { echo "REST API 啟動失敗"; exit 1; }
    sleep 1
done
echo "REST API：http://localhost:$API_PORT/docs"

echo "Demo 網頁：http://localhost:$UI_PORT 　（按 Ctrl+C 結束）"

# 網頁也放到背景再用 wait 等它：這樣腳本收到結束訊號時才能立刻處理
API_URL="http://127.0.0.1:$API_PORT" "$PY" -m streamlit run ui/streamlit_app.py \
    --server.port "$UI_PORT" --server.address 127.0.0.1 --server.headless true \
    --browser.gatherUsageStats false &
UI_PID=$!
wait "$UI_PID"
