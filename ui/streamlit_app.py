"""台灣統一發票 OCR — Streamlit Demo 網頁。

這個網頁只是 REST API 的用戶端：上傳的圖片用 HTTP 送給 API，把回傳的 JSON 顯示出來。
OCR 模型載入在 API 的行程裡，整個服務只載入一次；
網頁重新整理、換圖片、開多個分頁，都不會重新載入模型。

啟動（先啟動 API）：
    uvicorn app.main:app --port 8000
    streamlit run ui/streamlit_app.py
API 不在 http://localhost:8000 時，用環境變數 API_URL 指定。
"""

from __future__ import annotations

import io
import json
import os
import threading

import requests
import streamlit as st
from PIL import Image, ImageOps

API_URL = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")

st.set_page_config(page_title="台灣統一發票 OCR", page_icon="🧾", layout="wide")


# ttl=5：引擎狀態（模型載入了沒）最多 5 秒更新一次，避免每次互動都打 API
@st.cache_data(ttl=5, show_spinner=False)
def fetch_engines() -> dict:
    resp = requests.get(f"{API_URL}/api/v1/engines", timeout=10)
    resp.raise_for_status()
    return resp.json()


# PDFium 不能多個執行緒同時使用，而 Streamlit 每個瀏覽器分頁是一個執行緒，所以用一把共用的鎖排隊
@st.cache_resource
def pdf_lock() -> threading.Lock:
    return threading.Lock()


def load_preview(data: bytes) -> tuple[Image.Image, int]:
    """把上傳的檔案變成可以顯示的圖，回傳 (圖, 總頁數)。PDF、GIF 動畫只顯示第一頁。"""
    if b"%PDF-" in data[:1024]:
        import pypdfium2 as pdfium

        with pdf_lock():
            pdf = pdfium.PdfDocument(data)
            try:
                page = pdf[0]
                img = page.render(scale=2).to_pil()  # 預覽用，144 DPI 就夠
                page.close()
                return img, len(pdf)
            finally:
                pdf.close()
    img = Image.open(io.BytesIO(data))
    pages = getattr(img, "n_frames", 1) if img.format in ("GIF", "TIFF") else 1
    # 依 EXIF 轉正，顯示的方向才會跟辨識時一致
    return ImageOps.exif_transpose(img), pages


def error_message(resp: requests.Response) -> str:
    """把 API 的錯誤回應 {"error": {"code", "message"}} 轉成一行文字。"""
    try:
        err = resp.json()["error"]
        return f"{err['message']}（{err['code']}，HTTP {resp.status_code}）"
    except Exception:
        return f"HTTP {resp.status_code}：{resp.text[:200]}"


st.title("🧾 台灣統一發票 OCR 欄位擷取")
st.caption("上傳一張發票的圖片或 PDF，擷取發票類型、發票號碼、期別、開立日期、賣方統一編號。")

# ---- 取得引擎清單；API 連不上就停在這裡 ----
try:
    info = fetch_engines()
except Exception as e:
    st.error(f"連不上 REST API（{API_URL}）。請先啟動 API 服務。\n\n{e}")
    st.stop()

engines = info["engines"]
usable = [e for e in engines if e["available"]]
formats = info["accepted_formats"]
max_mb = info["max_upload_mb"]

# ---- 側邊欄：選引擎、看引擎狀態 ----
with st.sidebar:
    st.header("OCR 引擎")
    if not usable:
        st.error("這台機器上沒有任何可用的 OCR 引擎。")
        st.stop()

    by_name = {e["name"]: e for e in usable}

    def engine_label(name: str) -> str:
        e = by_name[name]
        return e["label"] + ("" if e["compliant"] else "（不合規，僅對照）")

    # 選項用引擎代號（字串）：引擎狀態更新後選項內容不變，選好的引擎才不會跳回預設值
    names = list(by_name)
    default_index = names.index(info["default_engine"]) if info["default_engine"] in names else 0
    chosen = by_name[st.radio("選擇辨識用的引擎", names, index=default_index, format_func=engine_label)]
    st.caption(chosen["note"])
    if not chosen["compliant"]:
        st.warning("這個引擎是中國大陸的產品，政府專案不得使用，只能當對照組。")

    st.divider()
    st.subheader("引擎狀態")
    for e in engines:
        if not e["available"]:
            st.markdown(f"**{e['label']}**　不可用  \n{e['unavailable_reason']}")
        elif e["loaded"]:
            st.markdown(f"**{e['label']}**　模型已載入（載入花了 {e['model_load_s']:.2f} 秒）")
        else:
            st.markdown(f"**{e['label']}**　模型尚未載入（第一次使用時載入）")
    st.caption("模型載入在 API 服務裡，只載入一次，之後每次辨識共用。")
    st.caption(f"API：{API_URL}")

# ---- 上傳 ----
format_text = "、".join(formats)
st.info(f"**只接受這些檔案格式：{format_text}**（單檔上限 {max_mb} MB，一次一個檔案）。"
        "PDF 和 GIF 動畫只辨識第一頁。不接受 HEIC；iPhone 的 HEIC 照片請先轉成 JPG。")
uploaded = st.file_uploader("上傳發票圖片或 PDF", type=formats, accept_multiple_files=False,
                            help=f"接受的格式：{format_text}。上限 {max_mb} MB。")

if uploaded is None:
    st.stop()

data = uploaded.getvalue()
left, right = st.columns(2)

# ---- 左欄：顯示上傳的圖片 ----
with left:
    st.subheader("上傳的檔案")
    try:
        preview, pages = load_preview(data)
        size = f"{len(data) / 1024:.0f} KB"
        caption = (f"{uploaded.name}（第 1 頁，共 {pages} 頁，{size}）" if pages > 1
                   else f"{uploaded.name}（{preview.width}×{preview.height}，{size}）")
        st.image(preview, caption=caption, width="stretch")
    except Exception:
        st.warning("這個檔案無法當成圖片顯示。")

# ---- 右欄：辨識結果 ----
with right:
    st.subheader("擷取結果")

    # 同一張圖 + 同一個引擎只呼叫一次 API：Streamlit 每次互動都會重跑整支程式，
    # 把結果存在 session_state，就不會因為畫面重繪而重複辨識。
    key = (uploaded.name, len(data), chosen["name"])
    if st.session_state.get("result_key") != key:
        with st.spinner(f"用 {chosen['label']} 辨識中…（模型第一次使用時要先載入，會比較久）"):
            try:
                resp = requests.post(
                    f"{API_URL}/api/v1/invoice-ocr",
                    files={"file": (uploaded.name, data, uploaded.type or "application/octet-stream")},
                    data={"engine": chosen["name"]},
                    timeout=600,
                )
            except Exception as e:
                st.error(f"呼叫 API 失敗：{e}")
                st.stop()
        st.session_state["result_key"] = key
        st.session_state["result"] = (resp.status_code, resp.json() if resp.ok else error_message(resp))
        fetch_engines.clear()  # 模型可能剛載入，讓側邊欄的狀態更新

    status, body = st.session_state["result"]
    if status != 200:
        st.error(body)
        st.stop()

    result, timing = body["result"], body["timing"]
    if body["pages"] > 1:
        st.warning(f"這個檔案有 {body['pages']} 頁，只辨識了第 1 頁。其他頁請分開上傳。")

    # 輸出的 JSON（跟 invoice_extract.py extract 的格式相同）
    st.json(result)
    st.download_button("下載 JSON", json.dumps(result, ensure_ascii=False, indent=2),
                       file_name=f"{os.path.splitext(uploaded.name)[0]}.json", mime="application/json")

    source_text = {
        "barcode": "由電子發票的條碼解出（沒有用到 OCR 引擎）",
        "barcode+ocr": "號碼、期別由一維條碼解出；日期、賣方統編由 OCR 文字補",
        "ocr": "由 OCR 文字擷取",
    }.get(result["source"], result["source"])
    st.caption(f"資料來源：{source_text}")
    empty = [k for k, v in result.items() if v == ""]
    if empty:
        st.warning("讀不出來或無法確定的欄位會留空，程式不會硬猜：" + "、".join(empty))

    # ---- 時間 ----
    st.subheader("花費時間")
    work = timing["total_s"] - timing["model_load_s"]
    c1, c2 = st.columns(2)
    if timing["model_load_s"] > 0:
        c1.metric("模型載入（這次請求）", f"{timing['model_load_s']:.2f} 秒")
    elif body["engine_model_load_s"] is not None:
        c1.metric("模型載入", "0 秒（已載入）", help=f"模型先前已載入，當時花了 {body['engine_model_load_s']:.2f} 秒")
    else:
        c1.metric("模型載入", "未載入", help="這張由條碼解出，沒有用到 OCR 引擎，所以不需要載入模型")
    c2.metric("辨識擷取", f"{work:.2f} 秒")
    st.table({
        "階段": ["條碼掃描", "OCR 辨識", "規則擷取", "辨識擷取合計", "整個請求（含上傳與解碼）"],
        "秒": [f"{timing['barcode_s']:.2f}", f"{timing['ocr_s']:.2f}", f"{timing['rules_s']:.2f}",
              f"{work:.2f}", f"{body['processing_time_s']:.2f}"],
    })

    with st.expander("API 的完整回應"):
        st.json(body)
