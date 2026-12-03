"""
Request logging middleware — 記錄每個 request 的基本資訊。

安全性注意：
  - **不記錄上傳的圖片內容，也不記錄辨識出來的文字**（發票上有統編、買受人等資料）
  - 只記錄 method、path、status_code、處理時間、Content-Length（上傳的檔名也不記）
"""

import logging
import time

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger("app")


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        start = time.perf_counter()
        response = await call_next(request)
        logger.info(
            "request completed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "processing_time_ms": round((time.perf_counter() - start) * 1000, 2),
                "content_length": request.headers.get("content-length", "0"),  # 只看 header，不讀 body
            },
        )
        return response
