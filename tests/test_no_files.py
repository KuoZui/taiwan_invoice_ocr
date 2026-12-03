"""
確認「REST API 的辨識流程不寫檔」：
  - 不產生 .ocr_cache/
  - 不使用 tempfile 建立暫存檔或暫存資料夾
  - 不啟動子行程

做法：把 tempfile、subprocess 的入口換成「一呼叫就失敗」的函式，再跑一次完整的辨識。
注意：這只能抓到經由 Python 的 tempfile / subprocess 模組建立的檔案與行程，
抓不到 OCR 套件用 C/C++ 程式碼直接寫的檔案。
"""

import io
import subprocess
import tempfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import invoice_extract
from app.main import app


def boom(*args, **kwargs):
    raise AssertionError("辨識流程不應該建立暫存檔或子行程")


def make_invoice_like_image() -> bytes:
    """畫一張「只讀得到字軌」的圖，逼程式走到「裁切號碼後重新辨識」那一步。"""
    img = Image.new("RGB", (1200, 600), "white")
    draw = ImageDraw.Draw(img)
    draw.text((60, 40), "AB", fill="black", font_size=64)
    draw.text((60, 300), "TEL 02-12345678", fill="black", font_size=40)
    buf = io.BytesIO()
    img.save(buf, format="BMP")  # BMP 不壓縮，這張約 2MB：超過框架預設「1MB 就寫到磁碟」的門檻
    data = buf.getvalue()
    assert len(data) > 1024 * 1024
    return data


def test_no_temp_files_no_cache_no_subprocess(monkeypatch, tmp_path):
    with TestClient(app) as client:
        engine = client.get("/api/v1/engines").json()["default_engine"]
        # 先跑一次讓模型載入完成（載入模型時套件自己要做什麼不在這個測試的範圍）
        client.post("/api/v1/invoice-ocr", files={"file": ("w.bmp", make_invoice_like_image())},
                    data={"engine": engine})

        cache_dir = tmp_path / "cache"
        monkeypatch.setattr(invoice_extract, "CACHE_DIR", cache_dir)
        for name in ("NamedTemporaryFile", "TemporaryFile", "TemporaryDirectory", "mkstemp", "mkdtemp"):
            monkeypatch.setattr(tempfile, name, boom)
        # 上傳的檔案由框架放在 SpooledTemporaryFile：小檔在記憶體，太大才 rollover 寫到磁碟。
        # 這裡讓 rollover 一發生就失敗，確認上傳檔沒有落地。
        monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", boom)
        monkeypatch.setattr(subprocess, "Popen", boom)

        resp = client.post("/api/v1/invoice-ocr", files={"file": ("a.bmp", make_invoice_like_image())},
                           data={"engine": engine})

    assert resp.status_code == 200, resp.text
    assert invoice_extract.USE_CACHE is False
    assert not cache_dir.exists()
