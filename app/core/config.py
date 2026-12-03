"""
設定管理 — 所有設定都可以用環境變數覆蓋（變數名稱不分大小寫）。

例：DEFAULT_ENGINE=easyocr PRELOAD_ENGINES=easyocr uvicorn app.main:app
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # 請求沒有指定 engine 時使用的引擎。"auto" = 依序挑第一個可用的：apple → easyocr → paddle
    default_engine: str = "auto"

    # 服務啟動時就先載入模型的引擎（逗號分隔）。"default" = 只載入預設引擎；"all" = 所有可用的；
    # 留空 = 都不預先載入（第一個請求才載入，那個請求會比較慢）。
    preload_engines: str = "default"

    # 上傳檔案的大小上限（MB）
    max_upload_mb: int = 20

    # Log 等級：debug / info / warning / error
    log_level: str = "info"

    # Log 檔的資料夾（檔名固定是 app.log，每日換檔）
    log_dir: str = "./logs"

    # 是否把 log 寫成檔案。false = 只輸出到 stdout（交給 docker logs 或外部的 log 收集）
    log_to_file: bool = True


settings = Settings()
