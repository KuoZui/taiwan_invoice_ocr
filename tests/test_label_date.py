"""
電子計算機發票的開立日期：
    - 核准函的日期不能當成開立日期（in_approval）
    - 沒有佐證的日期不採用（find_date）
    - 數字沒跟印刷的「中華民國　年　月　日」對齊時，用標籤的位置找（find_label_date）
    - 還是沒有，就裁切標籤右邊重讀（extract_image 的第 ⑧ 階段）

不需要任何 OCR 引擎：OCR 結果用手寫的假資料代替，發票上的號碼、文號都是自編的。
"""

import pytest
from PIL import Image

import invoice_extract as ie


def item(text, x0, y0, x1, y1):
    """一筆假的 OCR 結果。"""
    return {"text": text, "confidence": 1.0, "box": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]}


TITLE = item("電子計算機統一發票", 600, 100, 1050, 150)
# 「中華民國」寬 200、高 50：一個字 50，「國」的右緣在 x=1000，垂直中心 y=225
LABEL = item("中華民國", 800, 200, 1000, 250)
# 底部的核准函（機關、日期、文號都是自編的）
APPROVAL = item("本發票係依據台北市稅捐稽徵處83年3月4日北市稽工甲字第12345號函核准開立。", 100, 1400, 1700, 1440)


def digits(*texts, y=240, x=1020, step=110, h=40):
    """標籤右邊的一列數字，每組一個框。y 是上緣，預設比標籤低一點（垂直中心差 35）。"""
    return [item(t, x + i * step, y, x + i * step + 22 * len(t), y + h) for i, t in enumerate(texts)]


class TestApproval:
    """in_approval(flat, start, end)：日期前後文像不像核准函。"""

    def check(self, text, date_text):
        start = text.index(date_text)
        return ie.in_approval(text, start, start + len(date_text))

    @pytest.mark.parametrize("text, date_text", [
        ("本發票係依據台北市稅捐稽徵處83年3月4日北市稽工甲字第12345號函核准開立", "83年3月4日"),
        ("本發票依財政部台灣省北區國稅局三重稽徵所98年2月20日北區國稅三重三字第0912345678號函核准使用", "98年2月20日"),
        ("核准日期:104年11月26日", "104年11月26日"),
        # 以下是 OCR 讀錯字的版本：每一句都至少還剩一個線索
        ("台北市税捐稽微處83年3月4日北市稽工甲字茆12345號函核准開立", "83年3月4日"),   # 稅→税、徵→微、第→茆
        ("北區國稅局三重磁徵所98年2月20日北區國稅三重三字第0912345678號函核准使用", "98年2月20日"),  # 稽→磁
        ("依台北市稅捐稽征虎81年11月16日北市秸工(甲)字弟12345流函核准仗用", "81年11月16日"),
        ("處大安分處91年12月5日北市讀大安甲字第09112345000號函核冻使用", "91年12月5日"),  # 前面沒有線索，靠文號
        ("稅捐稽徵處91年8月16日", "91年8月16日"),                                        # 後面被切掉，靠機關
    ])
    def test_approval_sentences(self, text, date_text):
        assert self.check(text, date_text)

    @pytest.mark.parametrize("text, date_text", [
        ("中華民國104年04月15日", "104年04月15日"),
        ("買受人:中華民國100年06月09日16:29", "100年06月09日"),
        ("收貨單位:T012345日期:民國107年9月25日", "107年9月25日"),
    ])
    def test_invoice_dates(self, text, date_text):
        assert not self.check(text, date_text)

    def test_cues_on_other_lines_do_not_count(self):
        text = "台北市稅捐稽徵處\n中華民國104年04月15日\n北市稽工甲字第12345號函"
        assert not self.check(text, "104年04月15日")

    def test_label_on_previous_line_still_counts(self):
        # 「核准日期:」和日期被分成兩行
        assert self.check("核准日期:\n104年11月26日", "104年11月26日")


class TestFindDate:
    def find(self, *texts, hint=(None, None)):
        return ie.find_date(ie.Doc([item(t, 100, 100 + 80 * i, 1700, 150 + 80 * i) for i, t in enumerate(texts)]), hint)

    def test_approval_date_is_not_the_invoice_date(self):
        assert self.find(APPROVAL["text"]) is None

    def test_invoice_date_wins_over_approval_date(self):
        assert self.find("中華民國104年04月15日", APPROVAL["text"]) == (2015, 4, 15)

    def test_date_without_evidence_is_rejected(self):
        # 沒有「國」、也沒有期別可以對照：只是長得像日期
        assert self.find("交貨:104年04月20日") is None

    def test_label_is_evidence(self):
        assert self.find("中華民國104年04月15日") == (2015, 4, 15)
        assert self.find("國104年04月15日") == (2015, 4, 15)      # 「中華民」沒讀到

    def test_period_is_evidence(self):
        assert self.find("104年04月15日", hint=(104, 4)) == (2015, 4, 15)
        assert self.find("104年04月15日", hint=(104, 6)) is None  # 不在期別內

    def test_year_hint_skips_approval(self):
        doc = ie.Doc([item(APPROVAL["text"], 100, 100, 1700, 150)])
        assert ie.roc_year_hint(doc) is None


class TestType:
    def test_check_number_field_means_computer_invoice(self):
        # 沒有印標題，但有「檢查號碼」欄；同時也有「買受人註記欄」「扣抵聯」
        doc = ie.Doc([item("發票號碼:QK27001234", 100, 100, 600, 150), item("檢查號碼:228", 700, 100, 1000, 150),
                      item("買受人註記欄", 1200, 100, 1500, 150), item("第二聯:扣抵聯", 100, 900, 400, 950)])
        assert ie.find_type(doc) == "電子計算機統一發票"

    def test_misread_first_character(self):
        assert ie.find_type(ie.Doc([item("检查號碼:66", 0, 0, 300, 50)])) == "電子計算機統一發票"

    def test_title_still_wins(self):
        doc = ie.Doc([item("三聯式統一發票", 0, 0, 400, 50), item("買受人註記欄", 0, 100, 300, 150)])
        assert ie.find_type(doc) == "三聯式發票"

    # 以下：由上往下，第一個出現類型標題的那一行決定類型
    # 發票最上面的一行（期別）
    HEAD = item("中華民國107年7-8月份", 100, 100, 600, 150)
    # 收銀機發票的紙捲下方印著「電子發票　替你對獎」的宣傳方框
    PROMO = [item("電子發票", 100, 1200, 500, 1260), item("替你對獎", 100, 1280, 500, 1340)]

    @staticmethod
    def other_text(y0, y1):
        """發票以外的文字（例如黏貼憑證的表單），每 100 高一行，不含類型的字樣。"""
        return [item("支出憑證黏存單用途說明", 100, y, 900, y + 50) for y in range(y0, y1, 100)]

    def test_receipt_with_einvoice_promo_is_still_a_receipt(self):
        doc = ie.Doc([self.HEAD, item("收銀機統一發票", 100, 160, 500, 210), *self.PROMO])
        assert ie.find_type(doc) == "收銀機統一發票"

    @pytest.mark.parametrize("title", ["收銀機統会發票", "收銀機統發票", "收銀機統更", "收銀機統", "收銀機"])
    def test_partly_read_receipt_title(self, title):
        # 標題讀錯或只讀到前半，只要有「收銀機」就認得
        assert ie.find_type(ie.Doc([self.HEAD, item(title, 100, 160, 500, 210), *self.PROMO])) == "收銀機統一發票"

    def test_other_text_above_the_invoice(self):
        # 發票上方還拍到很多別的文字：標題落在整張圖的下半部，照樣認得
        doc = ie.Doc([*self.other_text(-3000, 0), self.HEAD, item("收銀機統一發票", 100, 160, 500, 210), *self.PROMO])
        assert ie.find_type(doc) == "收銀機統一發票"

    def test_other_text_below_the_invoice(self):
        # 發票下方還有很多別的文字：宣傳方框落在整張圖的上半部，也不會被當成標題
        doc = ie.Doc([self.HEAD, item("收銀機統一發票", 100, 160, 500, 210), *self.PROMO, *self.other_text(1500, 4500)])
        assert ie.find_type(doc) == "收銀機統一發票"

    @pytest.mark.parametrize("title", [None, "收銀棧統"])
    def test_receipt_title_not_read_is_taken_as_einvoice(self, title):
        # 已知限制：標題沒讀到、或連「收銀機」都讀錯，第一個出現的類型字樣就是宣傳方框
        items = [self.HEAD, *self.PROMO] + ([item(title, 100, 160, 500, 210)] if title else [])
        assert ie.find_type(ie.Doc(items)) == "電子發票"

    def test_einvoice_is_still_an_einvoice(self):
        # 電子發票證明聯下面印著「收銀機」三個字（機號）
        doc = ie.Doc([item("電子發票證明聯", 100, 100, 500, 150), item("收銀機:01", 100, 200, 400, 240)])
        assert ie.find_type(doc) == "電子發票"

    def test_first_title_wins_over_list_order(self):
        # 「收銀機」在清單裡排在「電子計算機」前面，但標題是先出現的那一個
        doc = ie.Doc([item("電子計算機統一發票", 100, 100, 600, 150), item("收銀機號:01", 100, 400, 400, 440)])
        assert ie.find_type(doc) == "電子計算機統一發票"

    def test_two_titles_on_one_line_follow_list_order(self):
        # 同一行有兩個類型字樣時照清單的順序，跟左右位置無關
        doc = ie.Doc([item("(三聯式)", 100, 100, 300, 150), item("收銀機統一發票", 320, 100, 800, 150)])
        assert ie.find_type(doc) == "收銀機統一發票"

    def test_title_split_into_two_boxes(self):
        doc = ie.Doc([item("電子計算", 100, 100, 300, 150), item("機統一發票", 310, 100, 600, 150)])
        assert ie.find_type(doc) == "電子計算機統一發票"

    def test_title_split_into_two_lines(self):
        # 標題被分成兩行：算在開頭的那一行，仍然比下面的「三聯式」早
        doc = ie.Doc([item("電子計算", 100, 100, 300, 150), item("機統一發票", 100, 200, 400, 250),
                      item("(三聯式)", 100, 300, 300, 350)])
        assert ie.find_type(doc) == "電子計算機統一發票"

    def test_clue_at_the_bottom_still_counts(self):
        # 標題沒讀到；「第二聯：扣抵聯」印在最下面，備用線索不看位置
        doc = ie.Doc([self.HEAD, item("第二聯:扣抵聯", 100, 1300, 400, 1340)])
        assert ie.find_type(doc) == "三聯式發票"

    def test_title_beats_clue_wherever_it_is(self):
        # 備用線索在標題上面，還是以標題為準
        doc = ie.Doc([item("買受人註記欄", 100, 100, 400, 150), item("電子計算機統一發票", 100, 300, 600, 350)])
        assert ie.find_type(doc) == "電子計算機統一發票"


@pytest.mark.parametrize("text, expected", [
    ("104 04 15", (2015, 4, 15)),
    ("107 10 5", (2018, 10, 5)),
    ("102/09/06", (2013, 9, 6)),
    ("102/09/ 06", (2013, 9, 6)),
    ("102.9.6", (2013, 9, 6)),
    ("104 年 04 月 15 日", (2015, 4, 15)),
    ("年 104 月 04 日 15", (2015, 4, 15)),   # 印刷的年月日和數字交錯，只看數字的順序
    ("1020905", (2013, 9, 5)),               # 7 碼黏在一起
    ("07 9 25", (2018, 9, 25)),              # 民國年漏了開頭的 1
    ("年 月 日", None),
    ("104 04", None),                        # 少一組
    ("104 04 15 16 29", None),               # 多了別的數字
    ("107105", None),                        # 6 碼黏在一起，分不出年月日
    ("A0123456", None),                      # 別的欄位
    ("0123456", None),                       # 7 碼但不是合理的日期
    ("i02 09 05", None),                     # 有讀錯的字母，不硬猜
    ("104 13 15", None),                     # 13 月
    ("104 02 30", None),                     # 2 月 30 日
    ("999 01 01", None),                     # 未來
])
def test_parse_date_row(text, expected):
    assert ie.parse_date_row(text) == expected


class TestLabels:
    def test_position_and_size(self):
        (label,) = ie.find_date_labels(ie.Doc([LABEL]))
        assert (label["x"], label["yc"], label["h"], label["tail"]) == (1000, 225, 50, "")

    def test_tail_in_the_same_box(self):
        # 4 個中文字 + 9 個符號數字 × 0.55 = 8.95 個字寬
        (label,) = ie.find_date_labels(ie.Doc([item("中華民國 102/09/06", 800, 200, 1247.5, 250)]))
        assert label["x"] == pytest.approx(1000)
        assert label["tail"] == "102/09/06"

    def test_widely_spaced_label_uses_box_height(self):
        (label,) = ie.find_date_labels(ie.Doc([item("中 華 民 國", 400, 200, 1000, 250)]))
        assert label["h"] == 50  # 字寬估成 150，取框高

    def test_skips_approval_sentence(self):
        text = "本發票奉台北市稅捐稽徵處民國83年3月4日北市稽工甲字第12345號函核准使用"
        assert ie.find_date_labels(ie.Doc([item(text, 100, 1400, 1700, 1440)])) == []

    def test_no_label(self):
        assert ie.find_date_labels(ie.Doc([TITLE])) == []


class TestLabelDate:
    def find(self, *items):
        return ie.find_label_date(ie.Doc(list(items)))

    def test_digits_below_the_label(self):
        # 印刷的「日」跟標籤同一列，數字整組偏低
        assert self.find(LABEL, item("日", 1350, 205, 1390, 245), *digits("102", "09", "05")) == (2013, 9, 5)

    def test_digits_above_the_label(self):
        # 數字偏高；標籤那一列是印刷的月、日和下一個欄位的值
        got = self.find(LABEL, item("107 10", 1020, 160, 1200, 200), item("5", 1290, 160, 1312, 200),
                        item("月", 1230, 205, 1270, 245), item("日", 1340, 205, 1380, 245),
                        item("A0123456", 1020, 215, 1250, 265))
        assert got == (2018, 10, 5)

    def test_date_in_the_same_box_as_the_label(self):
        assert self.find(item("中華民國102/09/06", 800, 200, 1247.5, 250)) == (2013, 9, 6)

    def test_glued_digits_on_the_next_line(self):
        assert self.find(LABEL, item("1020905", 1020, 240, 1180, 280)) == (2013, 9, 5)

    def test_two_copies_with_the_same_date(self):
        second = [item("中華民國", 800, 1200, 1000, 1250), *digits("102", "09", "05", y=1240)]
        assert self.find(LABEL, *digits("102", "09", "05"), *second) == (2013, 9, 5)

    def test_two_different_dates_are_not_trusted(self):
        second = [item("中華民國", 800, 1200, 1000, 1250), *digits("102", "09", "06", y=1240)]
        assert self.find(LABEL, *digits("102", "09", "05"), *second) is None

    def test_row_with_other_text_is_not_a_date(self):
        assert self.find(LABEL, *digits("102", "09", "05"), item("TEMP", 1400, 240, 1500, 280)) is None

    def test_too_far_below(self):
        assert self.find(LABEL, *digits("102", "09", "05", y=290)) is None   # 中心差 85 > 1.5 個字高

    def test_too_far_right(self):
        assert self.find(LABEL, *digits("102", "09", "05", x=1700)) is None  # 超過 12 個字寬

    def test_left_of_the_label_does_not_count(self):
        assert self.find(LABEL, *digits("102", "09", "05", x=300)) is None

    def test_only_two_groups_read(self):
        assert self.find(LABEL, *digits("107", "10")) is None

    def test_no_label_no_date(self):
        assert self.find(TITLE, *digits("102", "09", "05")) is None


class TestExtractFromOcr:
    def fields(self, *items):
        return ie.extract_from_ocr(list(items))[0]

    def test_misaligned_date_instead_of_approval_date(self):
        f = self.fields(TITLE, LABEL, *digits("102", "09", "05"), APPROVAL)
        assert (f["invoiceDate"], f["invoicePeriod"]) == ("2013-09-05", "10210")

    def test_unreadable_date_leaves_date_and_period_empty(self):
        # 只讀到年和月：以前會輸出核准函的 1994-03-04 和期別 08304
        f = self.fields(TITLE, LABEL, *digits("102", "09"), APPROVAL)
        assert (f["invoiceDate"], f["invoicePeriod"]) == ("", "")

    def test_no_title_but_check_number(self):
        f = self.fields(item("檢查號碼:228", 100, 100, 400, 150), LABEL, *digits("102", "09", "05"), APPROVAL)
        assert (f["invoiceType"], f["invoiceDate"]) == ("電子計算機統一發票", "2013-09-05")

    # 訂單時間、列印時間這類日期（自編的）
    ORDER_TIME = item("1234567 2015/04/14 07:14:36", 100, 600, 900, 640)

    def test_other_dates_are_not_the_invoice_date(self):
        # 日期欄讀不到時，不能拿發票上別的日期來湊：日期和期別都留空白
        f = self.fields(TITLE, LABEL, self.ORDER_TIME, APPROVAL)
        assert (f["invoiceDate"], f["invoicePeriod"]) == ("", "")

    def test_label_date_wins_over_other_dates(self):
        f = self.fields(TITLE, LABEL, *digits("104", "04", "15"), self.ORDER_TIME, APPROVAL)
        assert (f["invoiceDate"], f["invoicePeriod"]) == ("2015-04-15", "10404")

    def test_receipts_still_use_western_dates(self):
        f = self.fields(item("收銀機統一發票", 600, 100, 1050, 150), item("104年3-4月份", 600, 200, 1000, 250),
                        item("2015-04-14 07:14:36", 100, 600, 700, 640))
        assert (f["invoiceDate"], f["invoicePeriod"]) == ("2015-04-14", "10404")

    @pytest.mark.parametrize("title", ["三聯式統一發票", "二聯式統一發票", "收銀機統一發票"])
    def test_other_types_do_not_use_label_position(self, title):
        # 手開發票的數字是手寫的，用位置找會把讀錯的字湊成日期，所以只用在電子計算機發票
        assert self.fields(item(title, 600, 100, 1050, 150), LABEL, *digits("102", "09", "05"))["invoiceDate"] == ""


class TestCrop:
    LABEL_POS = {"x": 1000, "yc": 225, "h": 50}

    def test_box_and_scale(self):
        crop = ie.make_label_crop(Image.new("RGB", (2000, 1500)), self.LABEL_POS)
        # 寬 12 個字、上下各 2.2 個字高（110 像素，取整數後上緣是 114、下緣是 335），放大 2 倍
        assert crop.size == (600 * 2, 221 * 2)

    def test_clipped_at_the_image_edge(self):
        crop = ie.make_label_crop(Image.new("RGB", (1200, 300)), self.LABEL_POS)
        assert crop.size == (200 * 2, (300 - 114) * 2)

    def test_empty_range(self):
        assert ie.make_label_crop(Image.new("RGB", (1000, 1500)), self.LABEL_POS) is None

    def test_one_date_row(self):
        items = [item("107 10 5", 20, 40, 400, 110), item("A0123456 月", 20, 150, 500, 230)]
        assert ie.label_date_from_crop(items) == (2018, 10, 5)

    def test_two_different_dates(self):
        items = [item("107 10 5", 20, 40, 400, 110), item("107 10 6", 20, 250, 400, 320)]
        assert ie.label_date_from_crop(items) is None

    def test_nothing_readable(self):
        assert ie.label_date_from_crop([item("年 月 日", 20, 150, 500, 230)]) is None


class TestFlow:
    """整個 extract_image()，OCR 引擎換成假的：整張圖回傳 whole，小圖依序回傳 crops 裡的文字。"""

    @pytest.fixture
    def run(self, monkeypatch):
        class FakeEngine:
            def load(self):
                return 0.0

        def _run(whole, crops=(), engine="apple"):
            calls = []
            texts = iter(crops)

            def fake_ocr(eng, img, crop=False):
                calls.append((eng, img.size, crop))
                return whole if len(calls) == 1 else [item(next(texts), 20, 180, 600, 260)]

            monkeypatch.setattr(ie.engines, "get", lambda name: FakeEngine())
            monkeypatch.setattr(ie, "run_barcode", lambda img: [])
            monkeypatch.setattr(ie, "run_ocr", fake_ocr)
            fields, _ = ie.extract_image(Image.new("RGB", (2000, 1500)), engine)
            return fields, calls

        return _run

    # 發票號碼先給好，免得號碼的補找步驟也去裁切，干擾這裡要數的 OCR 次數
    WHOLE = [TITLE, item("發票號碼:QK27001234", 100, 300, 600, 350), LABEL, APPROVAL]
    SECOND_LABEL = item("中華民國", 800, 1200, 1000, 1250)

    @pytest.mark.parametrize("engine", ["apple", "easyocr", "paddle"])
    def test_crop_fills_date_and_period_with_same_engine(self, run, engine):
        fields, calls = run([*self.WHOLE, *digits("107", "10")], crops=["107 10 5"], engine=engine)
        assert (fields["invoiceDate"], fields["invoicePeriod"]) == ("2018-10-05", "10710")
        assert calls == [(engine, (2000, 1500), False), (engine, (1200, 442), engine != "apple")]

    def test_no_crop_when_position_already_found_the_date(self, run):
        fields, calls = run([*self.WHOLE, *digits("107", "10", "5")])
        assert fields["invoiceDate"] == "2018-10-05"
        assert len(calls) == 1

    def test_no_label_no_crop(self, run):
        fields, calls = run([TITLE, self.WHOLE[1], APPROVAL])
        assert (fields["invoiceDate"], fields["invoicePeriod"]) == ("", "")
        assert len(calls) == 1

    def test_unreadable_crop_stays_empty(self, run):
        fields, calls = run(self.WHOLE, crops=["年 月 日"])
        assert (fields["invoiceDate"], fields["invoicePeriod"]) == ("", "")
        assert len(calls) == 2

    def test_second_label_is_tried(self, run):
        fields, calls = run([*self.WHOLE, self.SECOND_LABEL], crops=["年 月 日", "107 10 5"])
        assert fields["invoiceDate"] == "2018-10-05"
        assert len(calls) == 3

    def test_at_most_two_labels(self, run):
        third = item("中華民國", 800, 700, 1000, 750)
        fields, calls = run([*self.WHOLE, self.SECOND_LABEL, third], crops=["年 月 日", "年 月 日", "107 10 5"])
        assert fields["invoiceDate"] == ""
        assert len(calls) == 3  # 整張圖 1 次 + 2 個標籤

    def test_engine_can_be_turned_off(self, run, monkeypatch):
        monkeypatch.setattr(ie, "LABEL_CROP_ENGINES", {"apple"})
        assert len(run(self.WHOLE, crops=["107 10 5"], engine="paddle")[1]) == 1

    def test_handwritten_invoices_are_not_affected(self, run):
        whole = [item("三聯式統一發票", 600, 100, 1050, 150), self.WHOLE[1], LABEL]
        fields, calls = run(whole, crops=["107 10 5"])
        assert fields["invoiceDate"] == ""
        assert len(calls) == 1
