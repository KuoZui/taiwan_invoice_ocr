"""
手開發票的日期裁切重辨識（invoice_extract.py 的第 6 節）。

不需要任何 OCR 引擎：OCR 結果用手寫的假資料代替。
"""

from datetime import date

import pytest
from PIL import Image

import invoice_extract as ie


def item(text, x0, y0, x1, y1):
    """一筆假的 OCR 結果。"""
    return {"text": text, "confidence": 1.0, "box": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


# 「中華民國」寬 400，所以一個字寬 100，「國」的右緣在 x=500
ANCHOR_ITEMS = [item("中華民國", 100, 500, 500, 600), item("109年", 520, 500, 785, 600)]


class TestAnchor:
    def test_joins_split_boxes(self):
        a = ie.find_date_anchor(ie.Doc(ANCHOR_ITEMS))
        assert a == {"x": 500, "yc": 550, "h": 100}

    def test_single_box_estimates_position(self):
        # 4 個中文字 + 3 個數字 × 0.55 + 「年」= 6.65 個字寬
        a = ie.find_date_anchor(ie.Doc([item("中華民國109年", 100, 500, 765, 600)]))
        assert a["x"] == pytest.approx(500)
        assert a["h"] == pytest.approx(100)

    def test_works_without_year_character(self):
        assert ie.find_date_anchor(ie.Doc([item("中華民國109", 100, 500, 665, 600)]))["x"] == pytest.approx(500)

    def test_skips_approval_date(self):
        assert ie.find_date_anchor(ie.Doc([item("核准日期民國104年", 0, 0, 800, 100)])) is None

    def test_no_anchor(self):
        assert ie.find_date_anchor(ie.Doc([item("統一發票", 0, 0, 400, 100)])) is None


class TestCrop:
    def test_box_reaches_right_edge_and_keeps_height(self):
        img = Image.new("RGB", (2000, 1500))
        crop = ie.make_date_crop(img, {"x": 500, "yc": 550, "h": 100})
        assert crop.size == (1500, 340)  # 上下各 1.7 個字高，不必放大

    def test_small_crop_is_enlarged(self):
        crop = ie.make_date_crop(Image.new("RGB", (400, 300)), {"x": 100, "yc": 150, "h": 20})
        assert crop.height == 256
        assert crop.width == round(300 * 256 / 68)

    def test_empty_range(self):
        assert ie.make_date_crop(Image.new("RGB", (400, 300)), {"x": 400, "yc": 150, "h": 20}) is None


@pytest.mark.parametrize("text, expected", [
    ("109年12月30日", (12, 30)),
    ("109年12月30曰", (12, 30)),
    ("109 年 12 月 30", (12, 30)),
    ("109 12 30", (12, 30)),      # 沒讀到「年」「月」
    ("109年 1230", (12, 30)),
    ("109年12月", None),          # 沒讀到日
    ("109年 月 日", None),
    ("109", None),
])
def test_parse_month_day(text, expected):
    assert ie.parse_month_day(text, 109) == expected


class TestAcceptance:
    def read(self, text, period="10912"):
        return ie.date_from_crop([item(text, 0, 100, 900, 200)], 300, period)

    def test_accepts_month_in_period(self):
        assert self.read("109年12月30日") == "2020-12-30"
        assert self.read("109年11月3日") == "2020-11-03"

    def test_rejects_month_outside_period(self):
        assert self.read("109年10月30日") == ""

    def test_rejects_impossible_date(self):
        assert self.read("109年11月31日") == ""

    def test_rejects_future_date(self):
        assert self.read("12月30日", period=f"{date.today().year - 1911 + 1}12") == ""

    def test_prefers_line_nearest_to_center(self):
        items = [item("109年11月1日", 0, 0, 900, 40), item("109年12月30日", 0, 120, 900, 180)]
        assert ie.date_from_crop(items, 300, "10912") == "2020-12-30"


class TestFlow:
    """整個 extract_image()，OCR 引擎換成假的：整張圖回傳 whole，小圖回傳日期。"""

    @pytest.fixture
    def run(self, monkeypatch):
        class FakeEngine:
            def load(self):
                return 0.0

        def _run(title, whole_date="", engine="apple", period="一〇九年十一、十二月份", crop_text="年12月30日"):
            calls = []
            whole = [item(title, 100, 0, 900, 80), item(period, 100, 150, 1200, 230),
                     *ANCHOR_ITEMS, *([item(whole_date, 800, 500, 1300, 600)] if whole_date else [])]

            def fake_ocr(eng, img, crop=False):
                calls.append((eng, img.size, crop))
                return whole if len(calls) == 1 else [item(crop_text, 0, 120, 900, 220)]

            monkeypatch.setattr(ie.engines, "get", lambda name: FakeEngine())
            monkeypatch.setattr(ie, "run_barcode", lambda img: [])
            monkeypatch.setattr(ie, "run_ocr", fake_ocr)
            fields, _ = ie.extract_image(Image.new("RGB", (2000, 1500)), engine)
            return fields, calls

        return _run

    @pytest.mark.parametrize("title", ["二聯式統一發票", "三聯式統一發票"])
    @pytest.mark.parametrize("engine", ["apple", "easyocr", "paddle"])
    def test_fills_missing_date_with_same_engine(self, run, title, engine):
        fields, calls = run(title, engine=engine)
        assert fields["invoiceDate"] == "2020-12-30"
        assert fields["invoicePeriod"] == "10912"
        assert calls == [(engine, (2000, 1500), False), (engine, (1500, 340), engine != "apple")]

    # 電子計算機發票有自己的裁切重讀（標籤右邊），見 test_label_date.py
    @pytest.mark.parametrize("title", ["收銀機統一發票", "電子發票證明聯"])
    def test_other_types_are_not_cropped(self, run, title):
        fields, calls = run(title)
        assert fields["invoiceDate"] == ""
        assert len(calls) == 1

    def test_existing_date_is_kept(self, run):
        fields, calls = run("二聯式統一發票", whole_date="11月5日")
        assert fields["invoiceDate"] == "2020-11-05"
        assert len(calls) == 1

    def test_unknown_period_is_not_cropped(self, run):
        fields, calls = run("二聯式統一發票", period="")
        assert fields["invoiceDate"] == ""
        assert len(calls) == 1

    def test_untrusted_result_stays_empty(self, run):
        fields, calls = run("二聯式統一發票", crop_text="年7月30日")
        assert fields["invoiceDate"] == ""
        assert len(calls) == 2

    def test_engine_can_be_turned_off(self, run, monkeypatch):
        monkeypatch.setattr(ie, "DATE_CROP_ENGINES", {"apple"})
        assert len(run("二聯式統一發票", engine="paddle")[1]) == 1
