"""
eval 指令的時間統計：除了總計，還要有各發票類型的小計（invoice_extract.py 的 TimeLog、cmd_eval）。

不需要任何 OCR 引擎：時間用手寫的假資料，extract_image() 換成假的。
"""

import json
from argparse import Namespace

from PIL import Image

import invoice_extract as ie


def timing(barcode, ocr, rules=0.0, load=0.0):
    """一張圖的假時間（秒），格式同 extract_image() 回傳的。"""
    return {"model_load_s": load, "barcode_s": barcode, "ocr_s": ocr, "rules_s": rules,
            "total_s": load + barcode + ocr + rules}


def time_lines(capsys):
    """stderr 裡以 [時間] 開頭的行。"""
    return [line for line in capsys.readouterr().err.splitlines() if line.startswith("[時間]")]


class TestTimeLog:
    def test_total_then_subtotal_per_group(self, capsys):
        log = ie.TimeLog("apple")
        log.add("a.jpg", timing(0.1, 1.0), verbose=False, group="二聯式發票")
        log.add("b.jpg", timing(0.2, 2.0, 0.1), verbose=False, group="電子發票")
        log.add("c.jpg", timing(0.3, 3.0), verbose=False, group="二聯式發票")
        log.summary()
        total, header, first, second = time_lines(capsys)
        assert "辨識擷取 3 張共 6.70 秒，平均每張 2.23 秒（條碼 0.60、OCR 6.00、規則 0.10）" in total
        assert header == "[時間] apple｜各類型小計："
        assert "二聯式發票" in first and " 2 張共" in first
        assert "4.40 秒，平均每張 2.20 秒（條碼 0.40、OCR 4.00、規則 0.00）" in first
        assert "電子發票" in second and " 1 張共" in second
        assert "2.30 秒，平均每張 2.30 秒（條碼 0.20、OCR 2.00、規則 0.10）" in second

    def test_groups_keep_order_of_first_appearance(self, capsys):
        log = ie.TimeLog("apple")
        for group in ["電子發票", "三聯式發票", "電子發票", "二聯式發票"]:
            log.add("x.jpg", timing(0.0, 1.0), verbose=False, group=group)
        log.summary()
        names = [line.split()[1] for line in time_lines(capsys)[2:]]
        assert names == ["電子發票", "三聯式發票", "二聯式發票"]

    def test_subtotals_add_up_to_the_total(self):
        log = ie.TimeLog("apple")
        for i, group in enumerate(["A", "B", "A", "C", "B"]):
            log.add("x.jpg", timing(0.1 * i, 1.5 * i, 0.01), verbose=False, group=group)
        for k, total in log.sums.items():
            assert sum(sub[k] for sub in log.groups.values()) == total
        assert sum(sub["count"] for sub in log.groups.values()) == log.count == 5

    def test_columns_line_up_for_names_of_different_width(self, capsys):
        log = ie.TimeLog("apple")
        log.add("a.jpg", timing(0.0, 1.0), verbose=False, group="電子發票")
        log.add("b.jpg", timing(0.0, 1.0), verbose=False, group="電子計算機統一發票")
        log.summary()
        short, long = time_lines(capsys)[2:]
        # 中文字佔兩格：「張共」前面的顯示寬度要一樣
        width = lambda s: sum(2 if ord(c) > 0x2E7F else 1 for c in s.split("張共")[0])
        assert width(short) == width(long)

    def test_no_group_no_subtotal(self, capsys):
        # extract 指令不分組：輸出跟以前一樣，只有總計
        log = ie.TimeLog("apple")
        log.add("a.jpg", timing(0.1, 1.0), verbose=False)
        log.summary()
        lines = time_lines(capsys)
        assert len(lines) == 1 and "小計" not in lines[0]

    def test_model_load_is_not_in_subtotals(self, capsys):
        log = ie.TimeLog("apple")
        log.add("a.jpg", timing(0.1, 1.0, load=5.0), verbose=False, group="電子發票")
        log.summary()
        assert "1 張共     1.10 秒" in time_lines(capsys)[-1]


class TestEval:
    """整個 eval 指令：樣本資料夾是臨時建立的，extract_image() 換成假的。"""

    LABEL = {"invoiceNumber": "QK-27001234", "invoicePeriod": "11510", "invoiceDate": "2026-10-20", "sellerBan": "04595257"}

    def make_samples(self, root, rows):
        """rows：[(標註的類型, 檔名)]。回傳樣本資料夾。"""
        samples = root / "Samples"
        for inv_type, stem in rows:
            (samples / inv_type).mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (8, 8), "white").save(samples / inv_type / f"{stem}.png")
            (samples / inv_type / f"{stem}.json").write_text(
                json.dumps({"invoiceType": inv_type, **self.LABEL}, ensure_ascii=False), encoding="utf-8")
        split = {"train": [], "test": [f"Samples/{t}/{s}.png" for t, s in rows]}
        (samples / "split.json").write_text(json.dumps(split, ensure_ascii=False), encoding="utf-8")
        return samples

    def test_subtotals_follow_the_labelled_type(self, tmp_path, monkeypatch, capsys):
        samples = self.make_samples(tmp_path, [("二聯式發票", "a"), ("電子發票", "b"), ("二聯式發票", "c")])
        seconds = iter([1.0, 2.0, 3.0])

        def fake_extract(img, engine):
            # 程式判斷的類型故意跟標註不同：小計要依標註的類型分，跟準確率的表一致
            fields = {**{f: "" for f in ie.FIELDS}, "invoiceType": "收銀機統一發票", "source": "ocr"}
            return fields, timing(0.5, next(seconds))

        monkeypatch.setattr(ie, "extract_image", fake_extract)
        monkeypatch.setattr(ie, "check_engine", lambda name: True)
        assert ie.cmd_eval(Namespace(samples=str(samples), split="test", engine="easyocr", quiet=True)) == 0

        out, err = capsys.readouterr()
        lines = [line for line in err.splitlines() if line.startswith("[時間]")]
        assert "辨識擷取 3 張共 7.50 秒" in lines[-4]
        assert lines[-3] == "[時間] easyocr｜各類型小計："
        assert "二聯式發票" in lines[-2] and " 2 張共" in lines[-2] and "5.00 秒" in lines[-2]
        assert "電子發票" in lines[-1] and " 1 張共" in lines[-1] and "2.50 秒" in lines[-1]
        assert "收銀機統一發票" not in err
        # 準確率的表還在，而且類型的順序跟小計相同
        assert out.index("二聯式發票") < out.index("電子發票") < out.index("合計")

    def test_unreadable_image_is_left_out_of_the_times(self, tmp_path, monkeypatch, capsys):
        samples = self.make_samples(tmp_path, [("電子發票", "a"), ("電子發票", "b")])
        (samples / "電子發票" / "b.png").write_bytes(b"not an image")
        monkeypatch.setattr(ie, "extract_image", lambda img, engine: (
            {**{f: "" for f in ie.FIELDS}, "source": "ocr"}, timing(0.0, 1.0)))
        monkeypatch.setattr(ie, "check_engine", lambda name: True)
        assert ie.cmd_eval(Namespace(samples=str(samples), split="test", engine="easyocr", quiet=True)) == 0
        err = capsys.readouterr().err
        assert "[錯誤]" in err
        assert "辨識擷取 1 張共 1.00 秒" in err
        assert " 1 張共     1.00 秒" in err.splitlines()[-1]
