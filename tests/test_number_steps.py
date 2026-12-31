"""
發票號碼沒讀到時的補救步驟，以及賣方統編的檢查碼（invoice_extract.py 的第 3、5 節）。

不需要任何 OCR 引擎：OCR 結果用手寫的假資料代替。號碼、統編、電話都是自編的。
12345675 符合統編檢查碼；12345678、27001234 不符合。
"""

import pytest
from PIL import Image

import engines
import invoice_extract as ie

IMG = Image.new("RGB", (400, 900), "white")
BAN = "12345675"
RECEIPT, TWO_PART = "收銀機統一發票", "二聯式統一發票"


def items(*rows):
    """假的 OCR 結果。一個參數是一行；一行可以是一個文字框，或用 list 表示左到右好幾個框。"""
    result = []
    for n, row in enumerate(rows):
        y = 40 * (n + 1)
        for i, text in enumerate([row] if isinstance(row, str) else row):
            x = 10 + 120 * i
            result.append({"text": text, "confidence": 1.0,
                           "box": [[x, y], [x + 100, y], [x + 100, y + 20], [x, y + 20]]})
    return result


def invoice(title, *rows, ban=f"賣方統編:{BAN}"):
    """標題、號碼附近的幾行，下面再補幾行，讓號碼落在文字範圍的上方 40%。"""
    return items(title, *rows, ban, "商品一", "商品二", "商品三", "合計100", "謝謝光臨")


@pytest.fixture
def run(monkeypatch):
    """走完整的 extract_image()。line 是「號碼那一行」重讀的結果，box 是「字軌右邊」裁切的結果。

    回傳 (欄位, 裁切的種類)，例如 ["box", "line"]。四張前處理小圖只算一次 "box"。
    """
    def _run(first, line=(), box="", engine="apple"):
        calls = []
        number_crops = ie.make_number_crops

        def fake_number_crops(img, track):
            calls.append("box")
            return number_crops(img, track)

        def fake_ocr(_engine, img, crop=False):
            if img.size == IMG.size:
                return first
            if img.width == IMG.width * ie.LINE_REREAD_SCALE:
                calls.append("line")
                assert crop == (engine != "apple")
                return items(*line)
            return items(box) if box else []

        monkeypatch.setattr(ie, "make_number_crops", fake_number_crops)
        monkeypatch.setattr(ie, "run_barcode", lambda img: [])
        monkeypatch.setattr(ie, "run_ocr", fake_ocr)
        monkeypatch.setattr(engines, "get", lambda name: type("E", (), {"load": staticmethod(lambda: 0.0)}))
        return ie.extract_image(IMG, engine)[0], calls

    return _run


class TestLineReread:
    """第 2 步：號碼那一整行放大重讀。"""

    @pytest.mark.parametrize("engine", ["apple", "easyocr", "paddle"])
    @pytest.mark.parametrize("title", [RECEIPT, "電子計算機統一發票"])
    def test_rereads_when_number_is_blank(self, run, engine, title):
        fields, calls = run(invoice(title, "aK27001234"), line=["QK27001234"], engine=engine)
        assert fields["invoiceNumber"] == "QK-27001234"
        assert fields["sellerBan"] == BAN
        assert calls == ["line"]

    def test_number_already_read_is_kept(self, run):
        fields, calls = run(invoice(RECEIPT, "QK27001234"), line=["QK27001235"])
        assert fields["invoiceNumber"] == "QK-27001234"
        assert calls == []

    def test_only_for_receipt_types(self, run):
        fields, calls = run(invoice(TWO_PART, "aK27001234"), line=["QK27001234"])
        assert fields["invoiceNumber"] == ""
        assert calls == []

    def test_stays_blank_when_reread_fails(self, run):
        fields, calls = run(invoice(RECEIPT, "K27001234"), line=["K27001234"])
        assert fields["invoiceNumber"] == ""
        assert calls == ["line"]

    def test_normal_track_comes_first(self, run):
        fields, _ = run(invoice(RECEIPT, "K27001234"), line=["EL27005678", "QK-27001234"])
        assert fields["invoiceNumber"] == "QK-27001234"

    @pytest.mark.parametrize("line, expected", [
        ("NO27001234", "NO-27001234"),
        ("NO:27001234", ""),    # 冒號是標籤的寫法
        (f"NO{BAN}", ""),       # 等於賣方統編
        ("機號NO27001234", ""),
    ])
    def test_label_like_track_uses_the_same_conditions(self, run, line, expected):
        assert run(invoice(RECEIPT, "N027001234"), line=[line])[0]["invoiceNumber"] == expected

    @pytest.mark.parametrize("text", [
        "27001234",      # 前面沒有字母
        "TEL27001234", "FAX:27001234", "NO:27001234",
        "S20261005",     # 像日期
        f"S{BAN}",       # 賣方統編
        "A027001234567",  # 一長串數字
    ])
    def test_lines_that_are_not_the_number(self, text):
        assert ie.find_number_line(ie.Doc(items("測試商店", text)), None, BAN) is None

    def test_track_line_is_used_first(self):
        line = ie.find_number_line(ie.Doc(items("M27001234", "QK2700")), {"t": "QK"}, "")
        assert line[0]["t"] == "QK2700"

    def test_crop_is_full_width_with_margin_and_doubled(self):
        line = ie.Doc(items("QK27001234")).lines[0]  # y 40～60，上下各留 20
        assert ie.make_line_crop(IMG, line).size == (800, 120)

    def test_takes_line_nearest_to_center(self):
        rows = items("AB11111111", "QK27001234", "CD22222222")
        assert ie.number_from_line(rows, 180, "") == "QK-27001234"


class TestLabelLikeNumber:
    """第 3 步：第一次讀到的文字裡，NO、EL、AX、TE、ID 加 8 碼。"""

    @pytest.mark.parametrize("title", [RECEIPT, TWO_PART])
    @pytest.mark.parametrize("track", sorted(ie.NOT_TRACK))
    @pytest.mark.parametrize("sep", ["", "-"])
    def test_accepts(self, run, title, track, sep):
        fields, calls = run(invoice(title, f"{track}{sep}27001234"), line=[f"{track}{sep}27001234"])
        assert fields["invoiceNumber"] == f"{track}-27001234"
        assert fields["sellerBan"] == BAN
        assert "box" not in calls

    def test_joins_boxes_on_the_same_line(self, run):
        assert run(invoice(TWO_PART, ["NO", "27001234"]))[0]["invoiceNumber"] == "NO-27001234"

    @pytest.mark.parametrize("text", [
        "NO:27001234", "NO.27001234",      # 標籤的寫法
        f"NO-{BAN}",                       # 等於賣方統編
        "機號NO27001234", "統編NO27001234", "#NO27001234", "02-EL27001234",
        "TEL27001234",                     # EL 前面還有字母
        "NO20261005",                      # 像日期
        "NO2700123", "NO270012345",        # 7 碼、9 碼
    ])
    def test_rejects(self, run, text):
        fields, calls = run(invoice(TWO_PART, text), box="27001234")
        assert fields["invoiceNumber"] == ""
        assert calls == []

    def test_normal_track_wins(self, run):
        fields, _ = run(invoice(TWO_PART, "NO27005678", "QK27001234"))
        assert fields["invoiceNumber"] == "QK-27001234"

    def test_known_limit_no_with_valid_checksum_stays_blank(self, run):
        """NO 直接接 8 碼，又剛好符合統編檢查碼：會被當成賣方統編，號碼維持空白。"""
        fields, _ = run(invoice(TWO_PART, f"NO{BAN}", ban="賣方統編:1234"))
        assert fields["invoiceNumber"] == ""
        assert fields["sellerBan"] == BAN


class TestLabelLikeTrack:
    """第 4 步：只讀到單獨的 NO、EL、AX、TE、ID，裁右邊讀數字。"""

    @pytest.mark.parametrize("row", ["EL", "9-10月份EL", ["EL", "元"]])
    def test_reads_digits_on_the_right(self, run, row):
        fields, calls = run(invoice(TWO_PART, row), box="27001234")
        assert fields["invoiceNumber"] == "EL-27001234"
        assert calls == ["box"]

    @pytest.mark.parametrize("row", [
        ["NO", ":"], ["NO", "."],
        ["NO", "1"], "NO1", ["NO", "2700123"],   # 右邊已經讀到數字
        "機號NO", "TEL",
    ])
    def test_not_cropped(self, run, row):
        fields, calls = run(invoice(TWO_PART, row), box="27001234")
        assert fields["invoiceNumber"] == ""
        assert calls == []

    def test_lower_part_is_not_cropped(self, run):
        first = items(TWO_PART, "商品一", "商品二", "商品三", "合計100", "NO", "謝謝光臨")
        assert run(first, box="27001234")[1] == []

    @pytest.mark.parametrize("box", [BAN, "20261005", "2700123", ""])
    def test_untrusted_digits_stay_blank(self, run, box):
        fields, calls = run(invoice(TWO_PART, "NO"), box=box)
        assert fields["invoiceNumber"] == ""
        assert calls == ["box"]

    def test_normal_track_is_cropped_first(self, run):
        fields, calls = run(invoice(TWO_PART, "NO", "QK"), box="27001234")
        assert fields["invoiceNumber"] == "QK-27001234"
        assert calls == ["box"]


class TestSellerBan:
    """8 碼沒過檢查碼就不當成統編。"""

    @pytest.mark.parametrize("text, expected", [
        (f"賣方統編:{BAN}", BAN),
        (BAN, BAN),                  # 沒有標籤，但過檢查碼
        ("賣方統編:12345678", ""),
        ("#12345678", ""),           # 字軌被讀成 #
        ("NO:12345678", ""),
        (f"TEL:{BAN}", ""),          # 電話，就算過檢查碼也不收
    ])
    def test_checksum_is_required(self, text, expected):
        assert ie.find_seller_ban(ie.Doc(items("測試商店", text)), RECEIPT, "") == expected


def test_date_crop_still_runs_after_number_steps(run, monkeypatch):
    """號碼的補救和日期裁切互不影響。"""
    monkeypatch.setattr(ie, "make_date_crop", lambda img, anchor: Image.new("RGB", (50, 50)))
    monkeypatch.setattr(ie, "date_from_crop", lambda crop_items, height, period: "2020-12-30")
    first = invoice(TWO_PART, "一〇九年十一、十二月份", "EL-27001234", "中華民國109年")
    fields, _ = run(first)
    assert fields["invoiceNumber"] == "EL-27001234"
    assert fields["invoiceDate"] == "2020-12-30"
