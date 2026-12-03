"""
Logging 設定 — JSON 格式，同時輸出到 console（stdout）和 log 檔案。

特點：
- 每筆 log 是一行 JSON（方便用工具分析、搜尋）
- 雙輸出：console + 檔案（LOG_TO_FILE=false 可關掉檔案）
- 檔案策略：每日午夜自動換檔 + 單檔超過 20MB 也換檔，保留最近 30 個歷史檔
- 檔名：app.log（當前）、app.log.2026-12-03（歷史）

安全性：log 裡不會有圖片內容、上傳的檔名，也不會有辨識出來的文字與發票欄位。
"""

import json
import logging
import os
import sys
from datetime import datetime
from logging.handlers import TimedRotatingFileHandler

from app.core.config import settings

# logging 模組自己放在每筆紀錄上的屬性；其餘的就是程式用 extra={...} 傳進來的欄位
_BUILTIN = {
    "name", "msg", "args", "created", "relativeCreated", "exc_info", "exc_text", "stack_info",
    "lineno", "funcName", "pathname", "filename", "module", "thread", "threadName",
    "process", "processName", "levelname", "levelno", "message", "msecs", "taskName",
}


class JsonFormatter(logging.Formatter):
    """
    把一筆 log 轉成一行 JSON。

    輸出範例：
    {"timestamp": "2026-12-03T16:28:43+08:00", "level": "INFO", "logger": "app",
     "message": "invoice-ocr completed", "engine": "apple", "source": "ocr", "ocr_s": 0.383}
    """

    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "timestamp": datetime.now().astimezone().isoformat(timespec="milliseconds"),  # 當地時間，含時區
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _BUILTIN and not key.startswith("_"):
                entry[key] = value
        if record.exc_info and record.exc_info[1]:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


class SizeAndTimeRotatingHandler(TimedRotatingFileHandler):
    """
    結合時間和大小的換檔：每日午夜換檔，或單檔超過 max_bytes 就換檔（任一成立）。
    """

    def __init__(self, filename, max_bytes=20 * 1024 * 1024, backup_count=30, **kwargs):
        super().__init__(filename, when="midnight", backupCount=backup_count, **kwargs)
        self.max_bytes = max_bytes

    def shouldRollover(self, record):
        if super().shouldRollover(record):  # 時間到了
            return True
        if self.stream is None:
            self.stream = self._open()
        try:
            self.stream.seek(0, 2)  # 移到檔案末尾，tell() 就是目前的檔案大小
            return self.stream.tell() + len(self.format(record)) >= self.max_bytes
        except Exception:
            return False


def setup_logging() -> None:
    """初始化 logging。在 FastAPI lifespan startup 時呼叫一次。"""
    level = getattr(logging, settings.log_level.upper(), logging.INFO)
    formatter = JsonFormatter()

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()  # 清除既有的 handler，避免重複輸出

    # Console — 輸出到 stdout，方便 docker logs 收集
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    root.addHandler(console)

    # 檔案
    if settings.log_to_file:
        os.makedirs(settings.log_dir, exist_ok=True)
        handler = SizeAndTimeRotatingHandler(os.path.join(settings.log_dir, "app.log"), encoding="utf-8")
        handler.setFormatter(formatter)
        handler.suffix = "%Y-%m-%d"  # 歷史檔名：app.log.2026-12-03
        root.addHandler(handler)

    # uvicorn 自己的存取紀錄跟我們的 request log 內容重複，關掉；它的錯誤訊息保留
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    # OCR 套件的雜訊降到只留警告以上
    for noisy in ("ppocr", "paddlex", "paddle", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
