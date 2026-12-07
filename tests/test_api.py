"""
API 整合測試 — 用 FastAPI TestClient 測試所有 endpoints。

測試圖片是程式當場畫出來的（不是真的發票），所以不需要樣本資料夾。
執行：pytest tests/ -v
"""

import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.main import app


@pytest.fixture(scope="module")
def client():
    """TestClient fixture — lifespan 會在此觸發模型載入。"""
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def engine(client):
    """這台機器上的預設引擎（Mac 是 apple，Docker 裡是 easyocr）。"""
    return client.get("/api/v1/engines").json()["default_engine"]


def make_image(fmt: str = "PNG") -> bytes:
    """畫一張有幾行字的白底圖，回傳指定格式的檔案內容。"""
    img = Image.new("RGB", (800, 400), "white")
    draw = ImageDraw.Draw(img)
    draw.text((40, 40), "TEST 12345678", fill="black", font_size=48)
    draw.text((40, 140), "2024-05-06", fill="black", font_size=48)
    buf = io.BytesIO()
    if fmt == "MPO":  # 手機、相機拍的 .jpg 常是這種格式（一個檔案裡有多張 JPEG）
        img.save(buf, format="MPO", save_all=True, append_images=[img])
    else:
        img.save(buf, format=fmt)
    return buf.getvalue()


def make_multipage(fmt: str, pages: int = 3) -> bytes:
    """多頁的 PDF／GIF 動畫／多頁 TIFF：第 1 頁有字，其他頁沒有字。"""
    first = Image.open(io.BytesIO(make_image("PNG")))
    # 每頁顏色略有不同：Pillow 存 GIF 時會把內容完全相同的連續畫面併成一格
    others = [Image.new("RGB", first.size, (255 - i, 255, 255)) for i in range(1, pages)]
    buf = io.BytesIO()
    first.save(buf, format=fmt, save_all=True, append_images=others)
    return buf.getvalue()


FIELDS = {"invoiceType", "invoiceNumber", "invoicePeriod", "invoiceDate", "sellerBan", "source"}


class TestHealth:
    def test_health_ok(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}


class TestEngines:
    def test_list(self, client):
        data = client.get("/api/v1/engines").json()
        assert [e["name"] for e in data["engines"]] == ["apple", "easyocr", "paddle"]
        assert data["default_engine"] in {e["name"] for e in data["engines"] if e["available"]}
        assert {"jpg", "png", "gif", "pdf"} <= set(data["accepted_formats"])

    def test_paddle_marked_non_compliant(self, client):
        engines = {e["name"]: e for e in client.get("/api/v1/engines").json()["engines"]}
        assert engines["paddle"]["compliant"] is False
        assert engines["apple"]["compliant"] is True and engines["easyocr"]["compliant"] is True


class TestInvoiceOcr:
    def test_png(self, client, engine):
        resp = client.post("/api/v1/invoice-ocr", files={"file": ("a.png", make_image("PNG"), "image/png")},
                           data={"engine": engine})
        assert resp.status_code == 200
        data = resp.json()
        assert data["filename"] == "a.png"
        assert data["engine"] == engine
        assert set(data["result"]) == FIELDS
        assert data["result"]["source"] == "ocr"          # 這張圖沒有條碼
        assert set(data["timing"]) == {"model_load_s", "barcode_s", "ocr_s", "rules_s", "total_s"}
        assert data["timing"]["ocr_s"] > 0
        assert data["processing_time_s"] >= data["timing"]["total_s"]

    def test_default_engine_when_omitted(self, client, engine):
        resp = client.post("/api/v1/invoice-ocr", files={"file": ("a.jpg", make_image("JPEG"), "image/jpeg")})
        assert resp.status_code == 200
        assert resp.json()["engine"] == engine

    def test_model_loaded_only_once(self, client, engine):
        """第二次以後的請求不會再載入模型。"""
        files = {"file": ("a.png", make_image("PNG"), "image/png")}
        client.post("/api/v1/invoice-ocr", files=files, data={"engine": engine})
        data = client.post("/api/v1/invoice-ocr", files=files, data={"engine": engine}).json()
        assert data["timing"]["model_load_s"] == 0
        assert data["engine_model_load_s"] is not None    # 仍然查得到當初載入花了多久

    @pytest.mark.parametrize("fmt", ["PNG", "JPEG", "MPO", "BMP", "TIFF", "WEBP", "GIF", "PDF"])
    def test_accepted_formats(self, client, engine, fmt):
        resp = client.post("/api/v1/invoice-ocr", files={"file": (f"a.{fmt.lower()}", make_image(fmt))},
                           data={"engine": engine})
        assert resp.status_code == 200
        assert resp.json()["pages"] == 1
        assert resp.json()["result"]["source"] == "ocr"

    @pytest.mark.parametrize("fmt", ["PDF", "GIF", "TIFF"])
    def test_multipage_uses_first_page(self, client, engine, fmt):
        """多頁的檔案只辨識第 1 頁，回應的 pages 是總頁數。"""
        resp = client.post("/api/v1/invoice-ocr", files={"file": (f"a.{fmt.lower()}", make_multipage(fmt, 3))},
                           data={"engine": engine})
        assert resp.status_code == 200
        assert resp.json()["pages"] == 3

    def test_transparent_png_gets_white_background(self):
        """透明背景的圖要鋪白底：直接轉 RGB 的話背景會變黑，黑字就看不到了。"""
        import invoice_extract

        buf = io.BytesIO()
        Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(buf, format="PNG")
        assert invoice_extract.load_image(buf.getvalue()).getpixel((0, 0)) == (255, 255, 255)


class TestErrors:
    def assert_error(self, resp, status, code):
        assert resp.status_code == status
        assert resp.json()["error"]["code"] == code
        assert resp.json()["error"]["message"]

    def test_unsupported_format_rejected(self, client):
        """TGA 不在接受的格式裡。"""
        self.assert_error(client.post("/api/v1/invoice-ocr", files={"file": ("a.tga", make_image("TGA"))}),
                          415, "UNSUPPORTED_FORMAT")

    def test_broken_pdf(self, client):
        """檔頭是 PDF、內容是壞的。"""
        self.assert_error(client.post("/api/v1/invoice-ocr", files={"file": ("a.pdf", b"%PDF-1.7 broken")}),
                          415, "UNSUPPORTED_FORMAT")

    def test_not_an_image(self, client):
        self.assert_error(client.post("/api/v1/invoice-ocr", files={"file": ("a.png", b"this is not an image")}),
                          415, "UNSUPPORTED_FORMAT")

    def test_extension_does_not_matter(self, client):
        """檢查的是檔案內容：TGA 改名成 .png 一樣會被擋下。"""
        self.assert_error(client.post("/api/v1/invoice-ocr", files={"file": ("a.png", make_image("TGA"))}),
                          415, "UNSUPPORTED_FORMAT")

    def test_empty_file(self, client):
        self.assert_error(client.post("/api/v1/invoice-ocr", files={"file": ("a.png", b"")}),
                          422, "INVALID_INPUT")

    def test_missing_file(self, client):
        self.assert_error(client.post("/api/v1/invoice-ocr"), 422, "INVALID_INPUT")

    def test_unknown_engine(self, client):
        self.assert_error(client.post("/api/v1/invoice-ocr", files={"file": ("a.png", make_image())},
                                      data={"engine": "tesseract"}), 422, "INVALID_INPUT")
