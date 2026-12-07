"""
發票辨識的服務層 — 把「上傳的檔案內容」變成「發票欄位」。

實際的辨識與規則都在專案根目錄的 invoice_extract.py、engines.py，這裡只負責：
  1. 決定要用哪個引擎
  2. 檢查並解碼上傳的檔案（圖片，或 PDF 的第一頁）
  3. 呼叫 invoice_extract.extract_image()

資料全程在記憶體：上傳的 bytes → PIL.Image → 引擎 → 結果。
不寫暫存檔，也不使用 invoice_extract 的快取（USE_CACHE 維持預設的 False）。
"""

import sys
from pathlib import Path

# invoice_extract.py、engines.py 放在專案根目錄（app/ 的上兩層），讓它們可以被匯入
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import engines  # noqa: E402
import invoice_extract  # noqa: E402

from app.core.config import settings  # noqa: E402

# 接受的副檔名（給說明文件與 Demo 網頁顯示用）；實際檢查看的是檔案內容，不是副檔名
ACCEPTED_EXTS = sorted(e.lstrip(".") for e in invoice_extract.IMAGE_EXTS)


class ServiceError(Exception):
    """可以直接回給用戶端的錯誤。"""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def default_engine() -> str:
    """請求沒指定引擎時用哪一個。設定是 auto 就依序挑第一個可用的。"""
    if settings.default_engine != "auto":
        return settings.default_engine
    names = engines.available_names()
    return names[0] if names else ""


def preload() -> dict[str, float]:
    """服務啟動時預先載入模型，回傳 {引擎: 載入秒數}。載入失敗的引擎略過（丟給呼叫端記 log）。"""
    engines.warm_up()  # 先匯入影像處理套件，第一個請求才不會特別慢
    wanted = settings.preload_engines.strip()
    if not wanted:
        return {}
    if wanted == "all":
        names = engines.available_names()
    elif wanted == "default":
        names = [default_engine()] if default_engine() else []
    else:
        names = [n.strip() for n in wanted.split(",") if n.strip()]
    loaded = {}
    for name in names:
        loaded[name] = engines.get(name).load()
    return loaded


def recognize(data: bytes, engine: str | None) -> tuple[str, dict, dict, int]:
    """辨識一張上傳的發票（圖片或 PDF）。回傳 (實際使用的引擎, 欄位, 時間, 檔案的總頁數)。

    PDF、GIF 動畫、多頁 TIFF 只辨識第一頁。
    """
    name = engine or default_engine()
    if not name:
        raise ServiceError(503, "NO_ENGINE", "這台機器上沒有任何可用的 OCR 引擎")
    if name not in engines.ENGINES:
        raise ServiceError(422, "INVALID_INPUT", f"沒有這個引擎：{name}（可用的代號：{', '.join(engines.ENGINES)}）")
    reason = engines.get(name).unavailable_reason()
    if reason:
        raise ServiceError(400, "ENGINE_UNAVAILABLE", f"引擎 {name} 無法使用：{reason}")

    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise ServiceError(413, "FILE_TOO_LARGE", f"檔案超過 {settings.max_upload_mb} MB 的上限")
    if not data:
        raise ServiceError(422, "INVALID_INPUT", "上傳的檔案是空的")
    try:
        img = invoice_extract.load_image(data)  # 內容不是接受的格式會丟 ValueError
    except ValueError as e:
        raise ServiceError(415, "UNSUPPORTED_FORMAT",
                           f"{e}。接受的副檔名：{', '.join(ACCEPTED_EXTS)}") from None

    fields, timing = invoice_extract.extract_image(img, name)
    return name, fields, timing, img.info["pages"]
