"""
發票辨識的 endpoints。

  GET  /api/v1/engines      列出 OCR 引擎與狀態
  POST /api/v1/invoice-ocr  上傳一張發票（圖片或 PDF），回傳擷取的欄位與各階段時間
"""

import logging
import time
from typing import Optional

from fastapi import APIRouter, File, Form, UploadFile

import engines
from app.core.config import settings
from app.schemas.invoice import EnginesResponse, InvoiceOcrResponse
from app.services import ocr_service

router = APIRouter(prefix="/api/v1", tags=["invoice"])
logger = logging.getLogger("app")


@router.get("/engines", response_model=EnginesResponse, summary="列出 OCR 引擎")
def list_engines():
    """列出所有 OCR 引擎：能不能用、模型載入了沒、載入花了多久。"""
    return {
        "default_engine": ocr_service.default_engine(),
        "engines": [e.info() for e in engines.ENGINES.values()],
        "accepted_formats": ocr_service.ACCEPTED_EXTS,
        "max_upload_mb": settings.max_upload_mb,
    }


# 這個函式用 def 而不是 async def：辨識是耗時的同步運算，
# FastAPI 會把 def 的 endpoint 放到執行緒池裡跑，不會卡住其他請求（例如 /health）。
@router.post("/invoice-ocr", response_model=InvoiceOcrResponse, summary="辨識發票並擷取欄位")
def invoice_ocr(
    file: UploadFile = File(..., description="發票圖片或 PDF。接受 png、jpg、jpeg、bmp、tif、tiff、webp、gif、pdf"),
    engine: Optional[str] = Form(None, description="OCR 引擎：apple、easyocr、paddle。不填就用預設引擎"),
):
    """
    上傳一張發票圖片，回傳 5 個欄位、資料來源與各階段花的時間。

    - PDF、GIF 動畫、多頁 TIFF 只辨識第一頁；回應的 `pages` 是檔案的總頁數。
    - 圖片只在記憶體裡處理，服務不會把它存到磁碟。
    - 電子發票的 QR Code 解得出來時不會用到 OCR 引擎。
    """
    start = time.perf_counter()
    data = file.file.read()
    name, fields, timing, pages = ocr_service.recognize(data, engine)
    # 記錄用了哪個引擎、資料來源、各階段時間、幾個欄位是空的。
    # 不記錄檔名與欄位的值（發票號碼、統編等）。
    logger.info("invoice-ocr completed", extra={
        "engine": name,
        "source": fields["source"],
        "empty_fields": sum(1 for v in fields.values() if v == ""),
        "image_bytes": len(data),
        "pages": pages,
        **timing,
    })
    return {
        "filename": file.filename or "",
        "engine": name,
        "pages": pages,
        "result": fields,
        "timing": timing,
        "engine_model_load_s": engines.get(name).info()["model_load_s"],
        "processing_time_s": round(time.perf_counter() - start, 3),
    }
