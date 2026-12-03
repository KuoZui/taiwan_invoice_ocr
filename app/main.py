"""
FastAPI 應用程式入口 — 台灣統一發票 OCR 欄位擷取服務。

主要職責：
1. lifespan — 在 startup 時設定 logging、預先載入 OCR 模型。模型存在 engines.py 的引擎物件裡，
   整個行程只有一份，所有 request 共用，不會重複載入。
2. 註冊 middleware — 記錄每個 request 的基本資訊（不含圖片與辨識結果）。
3. 註冊 router — 對應各 API endpoint。
4. 統一錯誤處理 — 所有錯誤都回傳 {"error": {"code": …, "message": …}}。

啟動：uvicorn app.main:app --port 8000        文件：http://localhost:8000/docs
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.logging_config import setup_logging
from app.core.middleware import RequestLoggingMiddleware
from app.routers import invoice
from app.services import ocr_service
from app.services.ocr_service import ServiceError

logger = logging.getLogger("app")

# 上傳的檔案留在記憶體，不落地到磁碟。
# FastAPI（Starlette）預設把超過 1MB 的上傳檔改存到磁碟上的暫存檔；手機拍的發票通常 2～3MB，
# 所以把這個門檻調到跟「上傳大小上限」一樣，上限以內的檔案就都留在記憶體。
# （不同版本的 Starlette 這個設定的名稱不同，兩個都設。）
from starlette.formparsers import MultiPartParser  # noqa: E402

for _attr in ("spool_max_size", "max_file_size"):
    if hasattr(MultiPartParser, _attr):
        setattr(MultiPartParser, _attr, settings.max_upload_mb * 1024 * 1024 + 1)


# ── Lifespan（應用程式生命週期管理）──────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    startup：設定 logging，依 PRELOAD_ENGINES 預先載入模型，並把載入時間寫進 log。
    沒有預先載入的引擎，會在第一次被用到時才載入（那個請求會比較慢）。
    """
    setup_logging()  # JSON 格式，輸出到 stdout 與 log 檔
    logger.info("Application starting up…")
    try:
        for name, seconds in ocr_service.preload().items():
            logger.info("模型載入完成：%s，%.2f 秒", name, seconds,
                        extra={"engine": name, "model_load_s": round(seconds, 3)})
        app.state.startup_error = ""
    except Exception as e:  # 載入失敗不讓服務起不來；/health 會回報
        logger.exception("模型載入失敗")
        app.state.startup_error = str(e)
    logger.info("Application ready（預設引擎：%s）", ocr_service.default_engine() or "無",
                extra={"default_engine": ocr_service.default_engine()})
    yield
    logger.info("Application shutting down…")


# ── 建立 FastAPI 應用程式 ──────────────────────────────────────

app = FastAPI(
    title="Taiwan Invoice OCR API",
    description="台灣統一發票 OCR 欄位擷取 REST API 服務",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(RequestLoggingMiddleware)
app.include_router(invoice.router)


# ── Health Check ──────────────────────────────────────────────

@app.get("/health", summary="Health Check")
async def health_check(request: Request):
    """
    - 有可用的引擎，而且預先載入沒有失敗 → 200 {"status": "ok"}
    - 否則 → 503
    """
    error = getattr(request.app.state, "startup_error", "")
    if error or not ocr_service.default_engine():
        return JSONResponse(
            status_code=503,
            content={"error": {"code": "MODEL_NOT_READY", "message": error or "沒有任何可用的 OCR 引擎"}},
        )
    return {"status": "ok"}


# ── 統一錯誤處理 ──────────────────────────────────────────────

@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    """服務層丟出的錯誤（格式不支援、引擎不可用、檔案太大等）。"""
    return JSONResponse(status_code=exc.status_code,
                        content={"error": {"code": exc.code, "message": exc.message}})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """請求格式不對（例如沒有附檔案）時的統一回傳格式，回傳 422。"""
    messages = []
    for err in exc.errors():
        loc = " -> ".join(str(part) for part in err.get("loc", []))
        messages.append(f"{loc}: {err.get('msg', '')}")
    return JSONResponse(status_code=422,
                        content={"error": {"code": "INVALID_INPUT", "message": "; ".join(messages)}})


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    """未預期的例外：完整 traceback 記到 log，回給用戶端的訊息不洩漏內部細節。"""
    logger.exception("Unhandled exception")
    return JSONResponse(status_code=500,
                        content={"error": {"code": "INTERNAL_ERROR", "message": "伺服器內部錯誤"}})
