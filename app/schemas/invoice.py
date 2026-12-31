"""
Pydantic schemas — 定義 API 回應的資料結構（也會出現在 /docs 的說明文件裡）。
"""

from typing import List, Optional

from pydantic import BaseModel, Field


class InvoiceFields(BaseModel):
    """擷取出來的發票欄位。讀不出來或無法確定的欄位是空字串。"""

    invoiceType: str = Field(..., description="發票類型：二聯式發票、三聯式發票、收銀機統一發票、電子計算機統一發票、電子發票")
    invoiceNumber: str = Field(..., description="發票號碼：字軌 + 8 碼數字，例如 EF-74834078")
    invoicePeriod: str = Field(..., description="期別：民國年 3 碼 + 該期結束月份 2 碼，例如 11510")
    invoiceDate: str = Field(..., description="開立日期，西元 YYYY-MM-DD")
    sellerBan: str = Field(..., description="賣方統一編號，8 碼")
    source: str = Field(..., description="資料來源：barcode（條碼）、ocr（OCR 文字）、barcode+ocr（一維條碼 + OCR 補欄位）")


class Timing(BaseModel):
    """各階段花的時間（秒）。"""

    model_load_s: float = Field(..., description="這次請求花在載入模型的時間。模型只載入一次，已載入過就是 0")
    barcode_s: float = Field(..., description="條碼掃描")
    ocr_s: float = Field(..., description="OCR 辨識（整張圖 + 裁切的號碼、日期小圖）")
    rules_s: float = Field(..., description="規則擷取與裁切前處理")
    total_s: float = Field(..., description="以上合計")


class InvoiceOcrResponse(BaseModel):
    """POST /api/v1/invoice-ocr 的回應。"""

    filename: str = Field(..., description="上傳的檔名")
    engine: str = Field(..., description="實際使用的 OCR 引擎")
    pages: int = Field(..., description="檔案的總頁數。一般圖片是 1；PDF、GIF 動畫、多頁 TIFF 大於 1 時，只有第 1 頁被辨識")
    result: InvoiceFields
    timing: Timing
    engine_model_load_s: Optional[float] = Field(
        None, description="這個引擎的模型當初載入花的時間（服務啟動後只載入一次）；還沒載入過是 null")
    processing_time_s: float = Field(..., description="整個請求的處理時間（含讀檔與解碼圖片）")


class EngineInfo(BaseModel):
    """一個 OCR 引擎的狀態。"""

    name: str = Field(..., description="代號，呼叫 API 時用這個值")
    label: str = Field(..., description="顯示名稱")
    available: bool = Field(..., description="這台機器上能不能用")
    unavailable_reason: str = Field(..., description="不能用的原因；能用時是空字串")
    compliant: bool = Field(..., description="是否符合「不得使用中國大陸產品」的規定")
    note: str = Field(..., description="補充說明")
    loaded: bool = Field(..., description="模型是否已經載入")
    model_load_s: Optional[float] = Field(None, description="模型載入花的時間；還沒載入是 null")


class EnginesResponse(BaseModel):
    """GET /api/v1/engines 的回應。"""

    default_engine: str = Field(..., description="請求沒指定 engine 時使用的引擎")
    engines: List[EngineInfo]
    accepted_formats: List[str] = Field(..., description="接受的檔案格式（副檔名）")
    max_upload_mb: int = Field(..., description="上傳檔案的大小上限（MB）")
