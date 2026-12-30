#!/usr/bin/env python3
"""統一發票欄位擷取：用 OCR 引擎（Apple Vision / EasyOCR / PaddleOCR）取得文字，
再用規則擷取發票欄位；電子發票則優先解析 QR Code / 一維條碼。

這個檔案有兩種用法：
    1. 當指令執行（下面的「用法」）
    2. 被匯入當函式庫：REST API（app/）呼叫 extract_image()，圖片與結果全程在記憶體

輸出欄位
--------
    invoiceType    發票類型（二聯式發票、三聯式發票、收銀機統一發票、電子計算機統一發票、電子發票）
    invoiceNumber  發票號碼，例如 "EF-74834078"
    invoicePeriod  期別：民國年(3 碼) + 該期結束月份(2 碼)，例如 "11510" = 民國 115 年 9-10 月
    invoiceDate    開立日期，西元 YYYY-MM-DD
    sellerBan      賣方統一編號（8 碼）
    source         "barcode"（由條碼解出）、"ocr"（由 OCR 文字擷取）、
                   "barcode+ocr"（電子發票只讀到一維條碼，日期或賣方統編由 OCR 文字補）
讀不出來或無法確定的欄位會輸出空字串，不會硬猜。

用法
----
    python invoice_extract.py extract 發票.jpg                      # 預設用 Apple Vision
    python invoice_extract.py extract 資料夾/ --engine easyocr --json out.json
    python invoice_extract.py eval 統一發票Samples --split test      # 用標註答案計算準確率
    python invoice_extract.py dump 發票.jpg --engine easyocr         # 只看 OCR 原始文字（研究規則用）
每個指令都會印出模型載入與辨識擷取花的時間（extract 印在 stderr，stdout 只有 JSON）。
eval 除了時間的總計，還會印出各發票類型的小計。

整體流程（對應 extract_image()）
-------------------------------
    圖片
     │
     ├─① 掃條碼（scan_barcode.py 的 scan()）
     │     讀到電子發票格式的 QR Code → 5 個欄位都由條碼內容解析，結束
     │     只讀到 Code39（QR Code 解不出來）→ 號碼、期別由條碼解析，
     │         日期、賣方統編改由 OCR 文字補（fill_from_ocr）
     │
     └─② 沒有電子發票條碼 → OCR（三個引擎擇一）
           → 把 OCR 結果整理成 Doc（正規化文字 + 座標 + 分行）
           → find_type / find_number / find_period / find_date / find_seller_ban 各自擷取一個欄位
           │   電子計算機發票的日期沒對齊印刷的「中華民國　年　月　日」時，改用位置找（find_label_date）
           │
           ├─③ 發票號碼只讀到字軌（兩個英文字母）、沒讀到 8 碼數字？
           │     手開發票的號碼印在斜線網底上，整張圖 OCR 時常讀不到。
           │     → 把字軌右邊的號碼框裁切、放大、去網底，再 OCR 一次（make_number_crops）
           │
           ├─④ 收銀機、電子計算機發票還是沒有號碼？（字軌讀錯或漏了一個字母）
           │     → 把號碼那一整行裁下來、放大 2 倍，用同一個引擎再 OCR 一次（make_line_crop）
           │
           ├─⑤ 還是沒有號碼？字軌可能剛好是 NO、EL、AX、TE、ID（前面都當成「編號」「電話」跳過）
           │     → 在第一次讀到的文字裡找這 5 組字母加 8 碼，不像標籤才採用（label_like_number）
           │
           ├─⑥ 還是沒有號碼，但有單獨的 NO、EL、AX、TE、ID？
           │     → 跟 ③ 一樣，裁切右邊的號碼框再 OCR 一次（find_label_like_track）
           │
           ├─⑦ 二聯式、三聯式發票沒讀到開立日期？（手寫的月、日常讀不出來）
           │     → 從「中華民國」的「國」字右邊裁到圖片最右邊，用同一個引擎再 OCR 一次（make_date_crop）
           │
           └─⑧ 電子計算機發票沒讀到開立日期？（年月日的數字印得小，整張圖只讀到一部分）
                 → 把「中華民國」右邊那一塊裁切放大，用同一個引擎再 OCR 一次（make_label_crop）

開立日期與期別「不確定就留空白」
--------------------------------
    - 民國寫法的日期要有佐證才採用：緊接在「（中華民）國」後面，或落在發票上印的期別內。
      只是長得像日期的不算（底部核准函的「…稽徵處83年3月4日…號函核准開立」就是這種）。
    - 核准函的日期另外用前後文擋掉（in_approval）。
    - 電子計算機發票沒有印期別，期別由開立日期推算；日期留空白時，期別也是空白。

程式結構
--------
    1. OCR 呼叫與快取   run_ocr()、run_barcode()：透過 engines.py 在同一個行程裡呼叫引擎
    2. 文字整理         norm()、Doc：把 OCR 結果整理成規則好處理的形式
    3. 欄位規則         find_*()：每個欄位一個函式，規則與理由寫在各函式的說明裡
                        find_label_date()：電子計算機發票的日期，用「中華民國」標籤的位置找
    4. 電子發票條碼     extract_from_barcodes()、fill_from_ocr()
    5. 號碼沒讀到的補救 make_number_crops()、number_from_crops()          裁字軌右邊
                        find_number_line()、make_line_crop()、number_from_line()  號碼那一行重讀
                        label_like_number()、find_label_like_track()  NO、EL 這類字軌
    6. 日期裁切重辨識   find_date_anchor()、make_date_crop()、date_from_crop()      手開發票
                        make_label_crop()、label_date_from_crop()                  電子計算機發票
    7. 主流程與指令     extract_image()、cmd_extract / cmd_eval / cmd_dump

資料怎麼傳遞
------------
    - 引擎是直接匯入呼叫的（engines.py），圖片是 PIL.Image 物件，結果是 list[dict]。
      沒有子行程，也沒有暫存檔：裁切的號碼、日期小圖同樣只存在記憶體裡。
    - 模型只載入一次，同一次執行裡的每張圖共用。
    - 預設不使用快取。指令加上 --cache 時，才會把 OCR 結果存到 .ocr_cache/
      （會永久保留每張圖的 OCR 文字，含買受人、統編等；只在研究規則時用，正式環境不要開）。
      REST API 不會打開快取。
    - 這裡沒有驗證過 OCR 套件本身（EasyOCR、PaddleOCR、Apple Vision）內部會不會寫暫存檔。

規則的來源
----------
規則是用 統一發票Samples/split.json 裡 train 那一半歸納出來的，test 那一半用來驗證。
標有「（驗證後補）」的規則是看過 test 的錯誤之後才加的，所以 test 的分數會偏樂觀。
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import io
import json
import re
import sys
import threading
import time
import unicodedata
from datetime import date
from pathlib import Path

import engines  # 三個 OCR 引擎與條碼掃描的統一介面（同一個行程、全程在記憶體）
from text_order import group_lines  # 把文字框依座標分成「行」（由上到下、由左到右）

HERE = Path(__file__).resolve().parent
CACHE_DIR = HERE / ".ocr_cache"
# 接受的檔案格式。副檔名用來在資料夾裡找圖；IMAGE_FORMATS 是 Pillow 回報的格式名稱，
# 用來檢查「檔案內容」真的是這些格式（REST API 收到的上傳檔不能只看副檔名）。
# PDF 不是 Pillow 讀的：看檔頭的 %PDF- 判斷，用 pypdfium2 把第一頁畫成圖。
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif", ".pdf"}
# MPO 是 JPEG 的變體（一個檔案裡有多張圖）：手機、相機拍的 .jpg 常常是這種，Pillow 會回報成 MPO。
IMAGE_FORMATS = {"PNG", "JPEG", "MPO", "BMP", "TIFF", "WEBP", "GIF"}
# 顯示給人看的格式名稱（MPO 併入 JPEG，一般人不認得這個名稱）
IMAGE_FORMAT_NAMES = "JPEG、PNG、BMP、TIFF、WEBP、GIF、PDF"
# PDF 畫成圖的解析度。300 DPI 的 A4 是 2480×3508 像素，跟手機照片差不多大。
PDF_DPI = 300
# PDF 畫成圖後長邊的上限（像素）：頁面尺寸很大的 PDF（海報、工程圖）不會畫出一張吃光記憶體的圖
PDF_MAX_SIDE = 4000
# PDFium（pypdfium2 底層的函式庫）不能多個執行緒同時使用，REST API 是多執行緒的，所以用鎖排隊
_PDF_LOCK = threading.Lock()
FIELDS = ["invoiceType", "invoiceNumber", "invoicePeriod", "invoiceDate", "sellerBan"]
OCR_ENGINES = list(engines.ENGINES)  # ["apple", "easyocr", "paddle"]

# 快取版本：引擎的呼叫方式或前處理改了，就把這個字串往上調，舊的快取就不會再被使用。
CACHE_VERSION = "m1"

# 是否使用快取。預設不用：每次都重新辨識，也不會在磁碟上留下 OCR 文字。
# 指令加上 --cache 才會打開（main() 會設定這個值），適合反覆調整規則時使用。
# REST API 不會動這個值，所以一定是 False。
USE_CACHE = False


# ================================================================ 1. OCR 呼叫與快取

def is_pdf(data: bytes) -> bool:
    """檔案內容是不是 PDF。規格允許 %PDF- 前面有少量其他內容，所以看前 1024 個位元組。"""
    return b"%PDF-" in data[:1024]


def _render_pdf(data: bytes):
    """把 PDF 的第一頁畫成 PIL.Image，回傳 (圖, 總頁數)。全程在記憶體，不寫檔。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise ValueError("要讀 PDF 需要安裝 pypdfium2（pip install pypdfium2）") from None

    with _PDF_LOCK:
        try:
            pdf = pdfium.PdfDocument(data)
        except pdfium.PdfiumError:
            raise ValueError("無法讀取的 PDF（檔案損壞，或有密碼保護）") from None
        try:
            pages = len(pdf)
            if pages == 0:
                raise ValueError("這個 PDF 沒有任何頁面")
            page = pdf[0]
            width, height = page.get_size()  # 單位是點（1/72 英吋）
            scale = min(PDF_DPI / 72, PDF_MAX_SIDE / max(width, height))
            # render 會依頁面的旋轉設定轉正
            img = page.render(scale=scale).to_pil()
            page.close()
            return img, pages
        except pdfium.PdfiumError:
            raise ValueError("無法讀取的 PDF（第一頁畫不出來）") from None
        finally:
            pdf.close()


def _to_rgb(img):
    """轉成 RGB。有透明度的圖先鋪上白底（直接轉的話透明的地方常會變成黑色，字就看不到了）。"""
    from PIL import Image

    if img.mode in ("RGBA", "LA") or "transparency" in img.info:
        rgba = img.convert("RGBA")
        white = Image.new("RGB", rgba.size, "white")
        white.paste(rgba, mask=rgba.getchannel("A"))
        return white
    return img.convert("RGB")


def load_image(source) -> "Image.Image":
    """把檔案讀成 PIL.Image（RGB）。source 可以是檔案路徑，或檔案內容的 bytes（例如上傳的檔案）。

    - 依 EXIF 資訊轉正：手機照片常常是「橫的像素 + 一個旋轉標記」，不轉正的話座標會對不上。
    - PDF、GIF 動畫、多頁 TIFF 只取第一頁；總頁數記在回傳圖片的 info["pages"]，
      呼叫端可以用它提醒使用者「後面的頁沒有辨識」。
    - 檔案內容不是接受的格式時丟出 ValueError。
    """
    from PIL import Image, ImageOps, UnidentifiedImageError

    data = bytes(source) if isinstance(source, (bytes, bytearray)) else Path(source).read_bytes()
    if is_pdf(data):
        img, pages = _render_pdf(data)
    else:
        try:
            src = Image.open(io.BytesIO(data))
            fmt = src.format
            if fmt not in IMAGE_FORMATS:
                raise ValueError(f"不支援的檔案格式：{fmt}（只接受 {IMAGE_FORMAT_NAMES}）")
            # MPO 的其他張是縮圖之類的附屬圖，不算頁數
            pages = getattr(src, "n_frames", 1) if fmt in ("GIF", "TIFF") else 1
            img = ImageOps.exif_transpose(src)
        except UnidentifiedImageError:
            raise ValueError(f"無法辨識的檔案（只接受 {IMAGE_FORMAT_NAMES}）") from None
        except OSError as e:  # 檔頭看起來對、內容卻壞掉或被截斷
            raise ValueError(f"檔案損壞，讀不出來（{e}）") from None
    img = _to_rgb(img)
    img.info = {"pages": pages}
    return img


def image_key(img) -> str:
    """圖片內容的雜湊，當快取的檔名用（只有開快取時才會算）。

    用「像素內容」而不是檔案路徑：同一張圖換了位置或檔名仍然用得到快取。
    """
    return hashlib.sha1(f"{img.size}".encode() + img.tobytes()).hexdigest()[:16]


def _cached(tag: str, img, compute):
    """有開快取就讀／寫 .ocr_cache/<tag>_<版本>/<雜湊>.json；沒開就直接計算。"""
    if not USE_CACHE:
        return compute()
    path = CACHE_DIR / f"{tag}_{CACHE_VERSION}" / f"{image_key(img)}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    result = compute()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def run_ocr(engine: str, img, crop: bool = False) -> list[dict]:
    """用指定引擎辨識一張圖（PIL.Image），回傳文字框清單。

    每一筆：{"text": 文字, "confidence": 信心值, "box": 四個角的座標 [[x, y] × 4]}
    crop=True 表示這是裁切下來的小圖（Apple Vision 關掉語言校正，EasyOCR、PaddleOCR 不縮圖）。
    """
    return _cached(f"{engine}_crop" if crop else engine, img,
                   lambda: engines.get(engine).recognize(img, crop=crop))


def run_barcode(img) -> list[dict]:
    """掃描一張圖（PIL.Image）裡的條碼，回傳 [{"format": 種類, "text": 內容, "box": …}, …]。"""
    return _cached("barcode", img, lambda: engines.scan_barcodes(img))


def collect_images(inputs: list[str]) -> list[Path]:
    """把命令列給的檔案／資料夾展開成圖片清單（資料夾會往下找所有子資料夾）。"""
    images: list[Path] = []
    for item in inputs:
        p = Path(item).expanduser()
        if p.is_dir():
            images.extend(sorted(f for f in p.rglob("*") if f.suffix.lower() in IMAGE_EXTS))
        elif p.is_file():
            images.append(p)
        else:
            print(f"[警告] 找不到檔案：{p}", file=sys.stderr)
    return images


def load_split(samples_dir: Path, split: str) -> list[Path]:
    """讀取樣本資料夾裡的 split.json，回傳指定部分的圖片清單。

    split："train"（歸納規則用的一半）、"test"（驗證用的一半）或 "all"。
    """
    data = json.loads((samples_dir / "split.json").read_text())
    names = data["train"] + data["test"] if split == "all" else data[split]
    # split.json 裡的路徑寫成「統一發票Samples/二聯式發票/xxx.jpg」，是相對於樣本資料夾的上一層
    return [samples_dir.parent / n for n in names]


# ================================================================ 2. 文字整理

def norm(s: str) -> str:
    """把 OCR 文字正規化，讓後面的規則不用處理各種寫法。

    - NFKC：全形轉半形（「：」→「:」、「（」→「(」、「＄」→「$」、「１」→「1」）
    - 移除所有空白：OCR 常在字與字之間多出空白（「統 一 編 號」），移掉後才比對得到關鍵字
      副作用：「2016-04-03 16:07」會變成「2016-04-0316:07」，find_date() 有針對這點處理
    """
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s))


class Doc:
    """一張圖片的 OCR 結果，整理成規則好處理的形式。

    屬性：
        items      文字框清單。每個文字框是一個 dict：
                     t      正規化後的文字（空白都移掉了）
                     s      同樣的文字，但保留字與字之間的空白（連續空白併成一個）。
                            只有要靠空白分辨數字的規則才用，例如「107 10 5」是三組數字
                     box    原始的四角座標
                     x0,x1  左、右邊界       y0,y1  上、下邊界（y 越大越下面）
                     line   這個文字框屬於第幾行（lines 的索引）
        lines      分行後的文字框：[[第 0 行的文字框, …], [第 1 行…], …]，
                   行由上到下，行內由左到右
        line_text  每一行的文字（同一行的文字框直接相連，不加分隔）
                   OCR 常把一行切成好幾個框，例如「中華民國100」「年06」「月09」「日」，
                   相連後變成「中華民國100年06月09日」，規則才比對得到
        flat       全部的行用換行符號接起來的一個字串，給「不在意在哪一行」的規則用
        top,bottom 所有文字框的最上緣、最下緣（用來算相對位置）
    """

    def __init__(self, items: list[dict]):
        self.items = []
        for r in items:
            t = norm(r["text"])
            if not t:  # 正規化後是空的（只有空白），丟掉
                continue
            xs = [p[0] for p in r["box"]]
            ys = [p[1] for p in r["box"]]
            spaced = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", r["text"])).strip()
            self.items.append({"t": t, "s": spaced, "box": r["box"], "x0": min(xs), "x1": max(xs),
                               "y0": min(ys), "y1": max(ys)})
        self.lines = group_lines(self.items)
        for i, line in enumerate(self.lines):
            for it in line:
                it["line"] = i
        self.line_text = ["".join(it["t"] for it in line) for line in self.lines]
        self.flat = "\n".join(self.line_text)
        self.top = min((it["y0"] for it in self.items), default=0)
        self.bottom = max((it["y1"] for it in self.items), default=1)

    def rel_y(self, it: dict) -> float:
        """文字框在整份文字範圍中的相對高度（0＝最上方，1＝最下方）。

        用「文字範圍」而不是「圖片高度」：照片常拍到發票以外的背景，圖片高度不可靠。
        """
        return (it["y0"] - self.top) / max(self.bottom - self.top, 1)


# ================================================================ 3. 欄位規則
#
# 每個 find_* 函式負責一個欄位，輸入是 Doc，找不到就回傳空值。

# ---------------------------------------------------------------- 3-1 發票類型

# 類型的標題。同一行出現兩個時照這裡的順序：收銀機發票的標題常寫「收銀機統一發票（三聯式 收執聯）」，
# 同時含有「收銀機」和「三聯式」，所以「收銀機」要排在「三聯式」前面。
TYPE_TITLES = [
    ("電子發票", "電子發票"),          # 「電子發票證明聯」。條碼解不出來才會走到 OCR 這條路
    ("收銀機", "收銀機統一發票"),
    ("電子計算機", "電子計算機統一發票"),
    ("三聯式", "三聯式發票"),
    ("二聯式", "二聯式發票"),
]

# 沒有標題、或標題被 OCR 讀錯時的備用線索。這些是欄位名稱，不是標題，位置不固定
# （例如印在最下面的「第二聯：扣抵聯」），所以不看位置，照這裡的順序比對：
# - 「檢查號碼」是電子計算機發票才有的欄位（手開、收銀機發票沒有）。電子計算機發票上也有
#   「買受人註記欄」，所以它要排在「註記欄」「扣抵聯」前面。
#   用「查號碼」比對：「檢」常被讀成簡體的「检」。
# - 手開發票中只有三聯式有「買受人註記欄」與「扣抵聯」。
TYPE_CLUES = [
    ("查號碼", "電子計算機統一發票"),
    ("註記欄", "三聯式發票"),
    ("扣抵聯", "三聯式發票"),
]


def find_type(doc: Doc) -> str:
    """發票類型：由上往下，第一個出現類型標題（TYPE_TITLES）的那一行決定類型；整張都沒有標題才找備用線索（TYPE_CLUES）。

    為什麼看「第一個出現的」而不是固定的優先順序：類型的標題印在發票的最上方，下面出現的類型字樣不是標題。
    最常見的是 2015～2019 年的收銀機發票，紙捲下方預先印著「電子發票　替你對獎」的宣傳方框。
    只比較先後、不看絕對位置，所以發票的上方或下方還拍到別的文字（例如黏貼憑證的表單）也不受影響。
    """
    # 把各行接成一個字串來找，關鍵字被切在兩個文字框、甚至兩行（「電子計算」「機」）也比對得到
    full = doc.flat.replace("\n", "")
    starts, pos = [], 0  # 每一行在 full 裡的起點，用來把「出現的位置」換成「第幾行」
    for text in doc.line_text:
        starts.append(pos)
        pos += len(text)
    best = None  # (第幾行, 在 TYPE_TITLES 裡的順序, 類型)
    for rank, (keyword, name) in enumerate(TYPE_TITLES):
        i = full.find(keyword)
        if i < 0:
            continue
        line = bisect.bisect_right(starts, i) - 1
        if best is None or (line, rank) < best[:2]:
            best = (line, rank, name)
    if best:
        return best[2]
    for keyword, name in TYPE_CLUES:
        if keyword in full:
            return name
    return ""


# ---------------------------------------------------------------- 3-2 發票號碼

# 發票號碼 = 字軌（2 個大寫英文字母）+ 8 碼數字，例如「EF74834078」「UF-60950303」
#   (?<![A-Za-z])  字軌前面不能是英文字母：避免把「TEL:83691155」的「EL」當成字軌
#   ([A-Z]{2})     字軌
#   [-:.]?         中間可以有一個分隔符號
#   (\d{8})(?!\d)  剛好 8 碼數字，後面不能再接數字（9 碼以上的不是發票號碼）
NUMBER_RE = re.compile(r"(?<![A-Za-z])([A-Z]{2})[-:.]?(\d{8})(?!\d)")

# 長得像字軌、但其實不是的兩個字母：
#   NO → 「NO:42099567」是統編        EL / TE → TEL        AX → FAX        ID → 各種編號
# 但也查不到規定說字軌不會配到這 5 組，所以只是「先跳過」：其他方法都找不到號碼時，
# 才由 label_like_number()、find_label_like_track() 用比較嚴格的條件回頭找。
NOT_TRACK = {"NO", "EL", "AX", "TE", "ID"}


def find_number(doc: Doc) -> tuple[str, dict | None]:
    """發票號碼。回傳 (號碼, 字軌文字框)，有三種結果：

    ("EF-74834078", None)  找到完整號碼
    ("", 字軌文字框)        只找到字軌，數字沒讀到 → 呼叫端會把字軌右邊裁切下來再辨識一次
    ("", None)             連字軌都找不到
    """
    # 情況一：完整號碼。由上往下逐行找，取最上方的一組（號碼都印在發票上方）
    for text in doc.line_text:
        for m in NUMBER_RE.finditer(text):
            if m.group(1) not in NOT_TRACK:
                return f"{m.group(1)}-{m.group(2)}", None

    # 情況二：字軌自己一個文字框。
    # 手開發票的號碼印在斜線網底上，OCR 常只讀到白底上的字軌「GG」，網底裡的數字讀不到。
    # 條件：內容剛好是兩個大寫字母、位在文字範圍的上方 40%；有多個時取最上、最左的。
    cands = [it for it in doc.items
             if re.fullmatch(r"[A-Z]{2}", it["t"]) and it["t"] not in NOT_TRACK and doc.rel_y(it) < 0.4]
    if cands:
        return "", min(cands, key=lambda it: (it["y0"], it["x0"]))

    # 情況三：字軌黏在其他文字框的尾端，例如收銀機發票的「中華民國105年3-4月份BN」。
    # 這時沒有字軌專屬的文字框，要自己估計它的位置：
    # 兩個英文字母的寬度大約是字高的 1.3 倍，所以取這個文字框最右邊 1.3 倍字高的範圍。
    for it in sorted(doc.items, key=lambda it: (it["y0"], it["x0"])):
        m = re.search(r"(?<![A-Za-z])([A-Z]{2})$", it["t"])
        if m and len(it["t"]) > 2 and m.group(1) not in NOT_TRACK and doc.rel_y(it) < 0.4:
            h = it["y1"] - it["y0"]
            # 複製原文字框，把文字換成字軌、左邊界改成估計的位置
            return "", {**it, "t": m.group(1), "x0": int(it["x1"] - 1.3 * h)}
    return "", None


# ---------------------------------------------------------------- 3-3 期別

# 國字（以及 OCR 常誤認成的符號）→ 數字，用來解析「一〇九年」這種國字民國年
#   0：〇 ○ 零，以及被誤認成的 O o Q 0
#   1：一，以及被誤認成的各種橫線 - — – ー，還有阿拉伯數字 1
#   2～9：國字與阿拉伯數字都收（OCR 有時會把國字讀成阿拉伯數字，例如「1三年」）
CN_DIGIT = {**{c: 0 for c in "〇○零OoQ0"}, **{c: 1 for c in "一-—–ー1"},
            "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
            **{str(d): d for d in range(2, 10)}}
CN_NUM = "一二三四五六七八九十"  # 會出現在國字月份裡的字


def parse_cn_year(s: str) -> int | None:
    """解析國字民國年，回傳整數；讀不完整或不合理就回傳 None。

    兩種寫法：
        逐字寫：「一〇九」→ 109、「九九」→ 99
        含「十」：「九十九」→ 99、「九十」→ 90
    結果必須在 80～150 之間才採用。這個檢查同時擋掉「讀不完整」的情況：
    「一〇九年」如果只讀到「九年」，解析出來是 9，不在範圍內 → None，
    呼叫端會改用日期那一行的民國年。
    """
    if "十" in s:
        m = re.fullmatch(r"([二三四五六七八九])十([一二三四五六七八九])?", s)
        if not m:
            return None
        year = CN_DIGIT[m.group(1)] * 10 + (CN_DIGIT[m.group(2)] if m.group(2) else 0)
    else:
        # 只要有一個字不在對照表裡（例如讀成「◎」），就當作讀不出來
        if not s or any(c not in CN_DIGIT for c in s):
            return None
        year = int("".join(str(CN_DIGIT[c]) for c in s))
    return year if 80 <= year <= 150 else None


def cn_end_month(s: str) -> int | None:
    """從國字月份（「五、六」「十一、十二」）取得該期的結束月份（2、4、6、8、10、12）。

    一期固定是兩個月（1-2、3-4、5-6、7-8、9-10、11-12），所以只要認得出其中「一個」月份，
    就知道是哪一期。OCR 常漏字（「五 月份」「十 十二月份」），
    這樣判斷比要求兩個月份都讀對穩定得多。

    判斷順序：
        1. 有「十一」或「十二」→ 12 月期（要先判斷，否則「十二」裡的「十」「二」會被誤判）
        2. 再依序看有沒有「九／十」→ 10、「七／八」→ 8、「五／六」→ 6、「三／四」→ 4、「一／二」→ 2
    """
    if not any(c in s for c in CN_NUM):
        return None
    if "十二" in s or "十一" in s:
        return 12
    for chars, month in [("九十", 10), ("七八", 8), ("五六", 6), ("三四", 4), ("一二", 2)]:
        if any(c in s for c in chars):
            return month
    return None


# 稽徵機關核准使用這種發票的函文日期，不是開立日期。電子計算機發票的下方（總計的下面）常印著：
#     本發票係依據台北市稅捐稽徵處83年3月4日北市稽工甲字第12345號函核准開立
#     核准日期:104年11月26日
# 這種日期的「前面」是機關名稱或「核准」，「後面」接著文號。兩邊各列了幾個線索，有一個就算：
# OCR 常把其中幾個字讀錯（稽微處、磁徵所、字茆12345、核冻使用），只靠一個詞會漏掉。
#   前面 12 個字內：核准、核定、稽（稽徵處／稽徵所）、稅捐、國稅（「稅」有兩種寫法）
#   後面 30 個字內：「字」後面接 4 碼以上數字（字第12345）、號函、函核（號函核准）
APPROVAL_BEFORE = re.compile(r"核准|核定|稽|[稅税]捐|國[稅税]")
APPROVAL_AFTER = re.compile(r"字\D{0,2}\d{4,}|號函|函核")


def in_approval(flat: str, start: int, end: int) -> bool:
    """flat[start:end] 這個日期是不是「核准函的日期」。flat 是 Doc.flat（每行用換行符號隔開）。

    前後文都只看同一行，免得被上一行、下一行不相干的字影響。
    例外：「核准」可以在上一行的結尾（「核准日期:」和日期被分成兩行），所以往前 6 個字不管換行。
    """
    before = flat[max(start - 12, 0):start]
    line_end = flat.find("\n", end)
    after = flat[end:min(end + 30, line_end if line_end >= 0 else len(flat))]
    return bool(APPROVAL_BEFORE.search(before.rsplit("\n", 1)[-1]) or "核准" in before[-6:]
                or APPROVAL_AFTER.search(after))


def roc_year_hint(doc: Doc) -> int | None:
    """從整份文字找出民國年（只要年，不管月、日）。

    用途：手寫日期的月、日常讀不出來，但「中華民國109年」的年份是印刷的或寫得清楚，通常讀得到，
    可以拿來補期別的年份。

    先找前面有「民國」的（最可靠），找不到再找任何「數字 + 年」。
        民國(\\d{2,3})\\D?年   「民國109年」；\\D? 容許中間夾一個雜訊字元（OCR 讀成「113-年」）
    跳過核准函的日期（in_approval）：那是稽徵機關核准的日期，不是這張發票的年份。
    """
    for pattern in (r"民國(\d{2,3})\D?年", r"(?<!\d)(\d{2,3})年"):
        for m in re.finditer(pattern, doc.flat):
            # 只有前面有「民國」時才做「07 → 107」的修正（見 _fix_roc_year）
            year = _fix_roc_year(m.group(1)) if "民國" in pattern else int(m.group(1))
            if 80 <= year <= 150 and not in_approval(doc.flat, m.start(), m.end()):
                return year
    return None


def find_period(doc: Doc, date_ymd: tuple[int, int, int] | None) -> str:
    """期別：民國年(3 碼) + 結束月份(2 碼)，例如 "10912"。找不到回傳空字串。

    date_ymd 是已經找到的開立日期（西元年, 月, 日），沒有就傳 None。
    年份和月份分開找，各自有備援：

    月份的來源（依序嘗試）
        A. 數字寫法：「115年9-10月份」（收銀機發票）→ 同時得到年和月
        B. 國字寫法：「一〇九年十一、十二月份」（手開發票）→ 用 cn_end_month 判斷月份
        C. 國字寫法但「年」字沒讀到：「五九十月份」→ 只看「月份」前面的國字（驗證後補）
        D. 由開立日期推算：單數月加 1（電子計算機發票上沒有印期別）

    年份的來源（依序嘗試）
        A. 數字寫法的年
        B. 國字年（parse_cn_year），讀不完整就放棄
        C. 開立日期的年；沒有日期就用 roc_year_hint（日期那一行的「民國109年」）
    """
    year = month = None

    # A. 數字寫法：(年)年(月1)[分隔符號](月2)月
    #    分隔符號是必要的，否則「109年12月」會被拆成 1 月和 2 月。
    #    再檢查月2 = 月1 + 1 且月2 是雙數，確定真的是「一期」而不是別的數字組合。
    m = re.search(r"(\d{2,3})年(\d{1,2})[-~—–、,.](\d{1,2})月", doc.flat)
    if m and int(m.group(3)) == int(m.group(2)) + 1 and int(m.group(3)) % 2 == 0:
        year, month = int(m.group(1)), int(m.group(3))

    # B. 國字寫法：逐行找「(年份的字)年(月份的字)月」
    #    - 跳過有「民國」的行：那是開立日期（「中華民國109年12月30日」），不是期別
    #    - 結尾用 [月份]：「月份」的「月」被讀錯時（「六尽份」），靠「份」也認得出來
    #    - 月份的字裡要認得出國字月份才算數
    if month is None:
        for text in doc.line_text:
            if "民國" in text:
                continue
            m = re.search(r"([^年]{0,6})年([^月份]{0,8})[月份]", text)
            if m and cn_end_month(m.group(2)):
                month = cn_end_month(m.group(2))
                year = parse_cn_year(m.group(1))  # 可能是 None，後面會用日期的年補
                break

    # C.（驗證後補）「年」字沒被讀到：「一〇五年九、十月份」讀成「◎五九十月份」。
    #    退而求其次，只取「月份」前面緊鄰的國字來判斷月份。
    if month is None:
        for text in doc.line_text:
            m = re.search(r"([一二三四五六七八九十、,]{1,7})月份", text)
            if m and "民國" not in text:
                month = cn_end_month(m.group(1))
                break

    # 年份、月份的最後備援：用開立日期
    if year is None:
        year = date_ymd[0] - 1911 if date_ymd else roc_year_hint(doc)
    if month is None and date_ymd:
        month = date_ymd[1] + date_ymd[1] % 2  # 單數月加 1：11 月 → 12 月期
    if year is None or month is None:
        return ""
    return f"{year:03d}{month:02d}"


# ---------------------------------------------------------------- 3-4 開立日期

def _valid_date(y: int, m: int, d: int) -> bool:
    """(西元年, 月, 日) 是不是合理的開立日期。

    - 必須是真實存在的日期（擋掉 17 月、2 月 30 日）
    - 不能在未來：開立日期不可能晚於今天，晚於今天一定是讀錯
    - 不能早於 1990 年：太早的多半是 OCR 把年份讀錯
    """
    try:
        return date(1990, 1, 1) <= date(y, m, d) <= date.today()
    except ValueError:
        return False


def _fix_roc_year(s: str) -> int:
    """（驗證後補）修正被漏掉開頭「1」的民國年：「07」→ 107。

    「民國107年」有時被讀成「民國07年」。兩位數且小於 50 的民國年就補上 100；
    統一發票不會有民國 50 年以前的，所以不會跟真實年份衝突。
    這是一個假設，目前只有一張樣本支持；補出來的年份若在未來，會被 _valid_date 擋掉。
    """
    return int(s) + 100 if len(s) == 2 and int(s) < 50 else int(s)


def find_date(doc: Doc, period_hint: tuple[int | None, int | None],
              label_only: bool = False) -> tuple[int, int, int] | None:
    """開立日期，回傳西元 (年, 月, 日)；找不到回傳 None。

    period_hint 是 (期別的民國年, 期別的結束月份)，來自「不靠日期」先求出的期別，
    用來判斷日期合不合理；不知道的部分是 None。
    label_only=True 用在電子計算機發票（見下方）。

    依序嘗試三種寫法，前面的找到就不看後面的：
        1. 民國寫法：「中華民國109年2月14日」「100年06月09日」（手開、電子計算機發票）
        2. 西元寫法：「2026-10-20」（收銀機發票）
        3. 民國短寫：「099-11-22」（部分收銀機發票）
    月、日不合理就視為沒讀到，不硬猜。

    民國寫法要有佐證才採用，兩者至少有一個：
        - 年份緊接在「國」後面（「中華民國」的日期欄）
        - 年、月落在發票上印的期別內
    都沒有的（例如核准函的「83年3月4日」、備註裡的日期）不採用，回傳 None。

    label_only=True（電子計算機發票）：第 1 種寫法找不到時，改由「中華民國」標籤旁邊的數字組出日期
    （find_label_date），而且不再試第 2、3 種寫法。這種發票的開立日期印在「中華民國　年　月　日」欄，
    發票上其他的日期（訂單時間、列印時間，例如「104/04/14 07:14:36」）不是開立日期，不能拿來湊數。
    """
    p_year, p_month = period_hint

    def in_period(y: int, m: int) -> bool:
        """這個年月是否落在期別的兩個月內（期別的年不知道時只比月份）。"""
        return p_month is not None and m in (p_month - 1, p_month) and (p_year is None or y - 1911 == p_year)

    # ---- 1. 民國寫法 ----
    # ([國国])?      緊接在年份前面的「國」＝「中華民國」的最後一個字（「民」被讀錯也認得）
    # (\d{2,3})\D?年  民國年；\D? 容許夾一個雜訊字元
    # (\d{1,2})月(\d{1,2})[日曰]?  月、日；「日」常被讀成「曰」，也可能沒讀到
    # 一張發票可能有好幾個這種日期（備註、核准日期），所以每個候選都評分，取最高分。
    best = None  # (分數, (年, 月, 日))
    for m in re.finditer(r"([國国])?(?<!\d)(\d{2,3})\D?年(\d{1,2})月(\d{1,2})[日曰]?", doc.flat):
        # 核准函的日期（「…稽徵處83年3月4日…字第12345號函核准開立」），不是開立日期
        if in_approval(doc.flat, m.start(), m.end()):
            continue
        y, mo, d = _fix_roc_year(m.group(2)) + 1911, int(m.group(3)), int(m.group(4))

        # 跟期別對照（只在期別的月份已知、而且年份相同時才比）
        if p_month is not None and y - 1911 == p_year:
            # 期別是 11-12 月卻讀到 1 月或 2 月 → 手寫「11」「12」的第一個「1」被漏掉，補回來。
            # 同一年的 1、2 月不可能屬於 11-12 月期，所以這樣補不會改到正確的日期。
            if p_month == 12 and mo in (1, 2):
                mo += 10
            # 月份不在期別的兩個月內 → 期別和日期一定有一邊讀錯。
            # 期別是印刷的、日期多半是手寫的，所以相信期別，捨棄這個日期。
            if mo not in (p_month - 1, p_month):
                continue
        if not _valid_date(y, mo, d):
            continue
        # 評分：前面有「國」+2；落在期別內 +2。同分時保留先出現的（比較上面的）
        score = (2 if m.group(1) else 0) + (2 if in_period(y, mo) else 0)
        # 兩個佐證都沒有（0 分）的不採用：發票上不相干的日期很多（核准函、交貨日、備註），
        # 只是「長得像日期」不足以當成開立日期。寧可留空白。
        if score == 0:
            continue
        if best is None or score > best[0]:
            best = (score, (y, mo, d))
    if best:
        return best[1]
    if label_only:
        return find_label_date(doc)

    # ---- 2. 西元寫法：2026-10-20、2016/04/03 ----
    # 「日」的部分有兩種情況：
    #   \d{2}(?=\d{1,2}:\d{2})  後面直接接時間。原文是「2016-04-03 16:07」，
    #                           空白在 norm() 被移除後變成「2016-04-0316:07」，
    #                           所以固定取 2 碼，並確認後面是「時:分」
    #   \d{1,2}(?!\d)           一般情況：1～2 碼，後面不是數字
    for m in re.finditer(r"(?<!\d)((?:19|20)\d{2})[-/.](\d{1,2})[-/.](\d{2}(?=\d{1,2}:\d{2})|\d{1,2}(?!\d))", doc.flat):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if _valid_date(y, mo, d):
            return y, mo, d

    # ---- 3. 民國短寫：099-11-22 ----
    # 這種格式很容易跟電話、序號混淆，所以條件比較嚴：
    #   - 一定要已經知道期別（年和月）
    #   - 月份要落在期別的兩個月內
    #   - 前後不能緊鄰數字或「-」（避免從「02-2465-8006」這種電話中間切出來）
    # 年份直接用期別的年，不用讀到的：OCR 常把「099」讀成「053」之類的。
    if p_year and p_month:
        for m in re.finditer(r"(?<![\d-])(\d{2,3})[-/.](\d{2})[-/.](\d{2})(?![\d-])", doc.flat):
            mo, d = int(m.group(2)), int(m.group(3))
            if mo in (p_month - 1, p_month) and _valid_date(p_year + 1911, mo, d):
                return p_year + 1911, mo, d
    return None


# ---------------------------------------------------------------- 3-4b 「中華民國」標籤旁的日期
#
# 電子計算機發票的「中華民國　年　月　日」是預先印在紙上的，年月日的數字是之後用印表機打上去的，
# 常常沒對齊：數字比標籤高或低半個字到一個字。OCR 結果分行時，標籤和數字就被分到不同的行，
# 變成「中華民國日」一行、「1020905」在下一行，find_date() 的「民國N年N月N日」比對不到。
# 這時底部核准函的日期（「…稽徵處81年11月16日…號函核准使用」）反而是唯一長得像日期的。
#
# 做法：不看分行，改看位置。以「國」字為基準，收集它右邊、上下一點五個字高以內的文字框，
# 把這些框重新分成幾列，看哪一列「剛好只有一組日期」。

# 只用在這種發票。手開發票的日期是手寫的，用位置找會把讀錯的字湊成日期
# （實測三個引擎在 20 張手開發票上這樣找出 9 個日期，其中 4 個是錯的），由第 6 節的裁切重讀處理；
# 收銀機發票沒有這種版面
LABEL_DATE_TYPES = {"電子計算機統一發票"}
LABEL_DATE_WIDTH = 12    # 往「國」字右邊找幾個字寬。樣本裡「日」字最遠在 10 個字寬的位置
LABEL_DATE_HEIGHT = 1.5  # 往上、往下各找幾個字高。樣本裡數字最多偏了 0.9 個字高


def _char_width(c: str) -> float:
    """一個字佔的相對寬度：中文字算 1，數字、英文、符號算 0.55。用來估計字在文字框裡的位置。"""
    return 1.0 if unicodedata.east_asian_width(c) in "WF" else 0.55


def _skip_chars(spaced: str, n: int) -> str:
    """spaced 是保留空白的文字（Doc 文字框的 s）；跳過前 n 個非空白字元，回傳剩下的部分。"""
    for i, c in enumerate(spaced):
        if n == 0:
            return spaced[i:].strip()
        if not c.isspace():
            n -= 1
    return ""


def find_date_labels(doc: Doc) -> list[dict]:
    """找出日期的「民國」標籤，由上到下回傳。核准函裡的「民國」不算。

    每一筆：{"item": 標籤所在的文字框, "x": 「國」字的右緣, "yc": 垂直中心, "h": 一個字的大小,
             "tail": 同一個文字框裡「國」後面的文字（保留空白，沒有就是空字串）}
    OCR 只給整個框的座標，「國」的位置是估計的：依每個字的相對寬度分配框的寬度（_char_width）。
    一個字的大小取「估計的字寬」和「框的高度」中較小的：字距很寬的標籤（「中　華　民　國」）
    字寬會估得太大，框裡混了別的字時框高又會太大，取小的那個兩種情況都不會把範圍放得太寬。
    """
    labels = []
    for it in doc.items:
        k = it["t"].find("民國")
        if k < 0:
            continue
        line = doc.lines[it["line"]]
        start = sum(len(x["t"]) for x in line[:line.index(it)]) + k  # 「民國」在這一行文字裡的位置
        if in_approval(doc.line_text[it["line"]], start, start + 2):
            continue
        unit = (it["x1"] - it["x0"]) / sum(map(_char_width, it["t"]))
        labels.append({"item": it, "x": it["x0"] + unit * sum(map(_char_width, it["t"][:k + 2])),
                       "yc": (it["y0"] + it["y1"]) / 2, "h": min(unit, it["y1"] - it["y0"]),
                       "tail": _skip_chars(it["s"], k + 2)})
    return sorted(labels, key=lambda a: a["yc"])


def parse_date_row(text: str) -> tuple[int, int, int] | None:
    """把標籤旁的一列文字解析成西元 (年, 月, 日)；這一列不是「剛好一組日期」就回傳 None。

    text 是這一列的文字框用空白接起來的結果，數字之間的空白要留著。接受的寫法：
        「104 04 15」「107 10 5」      三組數字（年 2～3 碼，月、日 1～2 碼）
        「102/09/06」「102.9.6」       用 / . - 隔開
        「104 年 04 月 15 日」         夾著印刷的年、月、日
        「1020905」                    7 碼黏在一起：年 3 碼、月 2 碼、日 2 碼
    除了數字、空白、分隔符號和「年月日」以外還有別的字，就不算：那是別的欄位
    （例如下一列的顧客代號「A0123456」），不是日期。
    """
    text = re.sub(r"[年月日曰]", " ", text)
    if re.search(r"[^\d\s/.\-]", text):
        return None
    nums = re.findall(r"\d+", text)
    if len(nums) == 1 and len(nums[0]) == 7:
        nums = [nums[0][:3], nums[0][3:5], nums[0][5:]]
    if len(nums) != 3 or len(nums[0]) not in (2, 3) or len(nums[1]) > 2 or len(nums[2]) > 2:
        return None
    ymd = _fix_roc_year(nums[0]) + 1911, int(nums[1]), int(nums[2])
    return ymd if _valid_date(*ymd) else None


def row_dates(cells: list[dict]) -> set[tuple[int, int, int]]:
    """把文字框（需要 s 和 box）依位置分成幾列，回傳其中「剛好是一組日期」的列解析出的日期。"""
    dates = set()
    for row in group_lines(cells):
        ymd = parse_date_row(" ".join(c["s"] for c in row))
        if ymd:
            dates.add(ymd)
    return dates


def find_label_date(doc: Doc) -> tuple[int, int, int] | None:
    """由「中華民國」標籤旁邊的數字組出開立日期，回傳西元 (年, 月, 日)；沒有或不確定就回傳 None。

    對每個標籤（find_date_labels）：
        1. 收集位置在「國」字右邊 LABEL_DATE_WIDTH 個字寬以內、
           垂直中心離標籤不超過 LABEL_DATE_HEIGHT 個字高的文字框
        2. 同一個框裡「國」後面的字（「中華民國102/09/06」的「102/09/06」）也算一個框
        3. 這些框依位置分成幾列，每一列交給 parse_date_row()（row_dates）
    所有標籤合起來「只找到一個日期」才採用（一張圖印了兩聯時，兩聯的日期相同，算一個）。
    找到兩個不同的日期，代表有一個是別的東西，分不出來就都不採用。
    """
    found = set()
    for label in find_date_labels(doc):
        it, x, yc, h = label["item"], label["x"], label["yc"], label["h"]
        # 左邊多收半個字寬：「國」的位置是估計的，數字的框可能比估計的位置早一點開始
        cells = [o for o in doc.items
                 if o is not it and x - 0.5 * h <= o["x0"] <= x + LABEL_DATE_WIDTH * h
                 and abs((o["y0"] + o["y1"]) / 2 - yc) <= LABEL_DATE_HEIGHT * h]
        if label["tail"]:
            cells.append({"s": label["tail"],
                          "box": [[x, it["y0"]], [it["x1"], it["y0"]], [it["x1"], it["y1"]], [x, it["y1"]]]})
        found |= row_dates(cells)
    return found.pop() if len(found) == 1 else None


# ---------------------------------------------------------------- 3-5 賣方統一編號

def ban_valid(s: str) -> bool:
    """統一編號（8 碼）的檢查碼是否正確。

    算法：8 個數字分別乘上 1,2,1,2,1,2,4,1；每個乘積的「十位數 + 個位數」相加，得到總和。
        - 總和能被 5 整除 → 正確
          （2023 年起的規則。舊規則是被 10 整除；能被 10 整除的也能被 5 整除，所以舊號碼一樣通過）
        - 第 7 碼是 7 時，總和加 1 後能被 5 整除也算正確（第 7 碼 7×4=28，2+8=10，可視為 1 或 0）

    用途：一張發票上有很多 8 碼數字（電話、序號、買受人統編…），檢查碼可以濾掉大部分不是統編的。
    但其他 8 碼數字（例如電話號碼）有大約 1/5 的機率剛好通過，所以還要搭配 find_seller_ban 裡的其他條件。
    """
    # divmod(乘積, 10) 得到 (十位數, 個位數)，sum 把兩者相加
    total = sum(sum(divmod(int(c) * w, 10)) for c, w in zip(s, [1, 2, 1, 2, 1, 2, 4, 1]))
    return total % 5 == 0 or (s[6] == "7" and (total + 1) % 5 == 0)


# 8 碼數字「前面」的文字如果符合這個樣式，代表它是電話或傳真：
#   (電話|TEL|FAX|傳真|T.L)[:.]?   標籤；T.L 是 TEL 被讀錯一個字（「T日L」）
#   (\(?\d{2,3}\)?-?)?$            後面可以接區碼：「TEL:(02)」「TEL:02-」
#   |[-)]$                         或者前面直接是「-」「)」：區碼的結尾，例如「02-」「(02)」
PHONE_BEFORE = re.compile(r"(電話|TEL|FAX|傳真|T.L)[:.]?(\(?\d{2,3}\)?-?)?$|[-)]$", re.I)

# 8 碼數字「前面」的文字如果符合這個樣式，代表它很可能是統編：
#   「統編:」「統一編號」「NO:」「賣方」，或印章裡統編前面常見的「#」「$」
BAN_LABEL_BEFORE = re.compile(r"(統編|編號|NO|賣方)[:.]?$|[#$]$", re.I)


def find_seller_ban(doc: Doc, inv_type: str, number: str) -> str:
    """賣方統一編號：找出所有「獨立的 8 碼數字」當候選，逐一評分，取最高分。

    為什麼用評分：發票上的 8 碼數字很多（賣方統編、買受人統編、電話、序號），
    沒有單一條件能分辨，所以把幾個線索加起來。

    必要條件
        通過統編檢查碼（ban_valid）。沒通過就一定不是統編，前面有「統編」這類標籤也不收。
        （例如 EasyOCR 把字軌讀成「#」，「#12345678」的「#」看起來就像統編的標籤。）
    起始分數 3 分
    加分
        +2  前面有「統編／編號／NO／賣方／#／$」
        +3  位在「統一發票專用章」字樣的下方 = 在賣方的印章裡
            （只用在手開發票和電子計算機發票；收銀機發票沒有這種版面）
        +1  同一個號碼出現兩次以上（收銀機發票常在表頭和明細各印一次）
    扣分
        -6  前面是電話／傳真
        -4  跟「買受人」在同一行
        -3  位在專用章字樣的上方（手開發票的這個位置是買受人的統編）
    排除
        發票號碼本身的 8 碼數字

    最高分低於 2 分就視為沒找到（只是一串剛好 8 碼、沒有任何線索支持的數字）。

    參數：inv_type 是已判斷的發票類型；number 是已找到的發票號碼（可能是空字串）。
    """
    # 「統一發票專用章」字樣的位置。手開發票右下角印著「營業人蓋用統一發票專用章」，
    # 賣方的章就蓋在這行字的下方。用「用章」比對：「專」常被讀錯（「卑用章」「零用章」）。
    stamp_y = None
    if inv_type != "收銀機統一發票":
        stamps = [it["y0"] for it in doc.items if "用章" in it["t"]]
        stamp_y = min(stamps) if stamps else None  # 有多個時取最上面那個

    # 準備要搜尋的「片段」。片段有兩種：
    #   (1) 每個文字框自己一個片段
    #   (2)（驗證後補）相鄰的文字框接起來的片段：統編有時被切成兩個框（「北5394321」「1」），
    #       只看單一文字框會找不到。條件：同一行、緊鄰（間距小於半個字高）、交界兩側都是數字。
    # (1) 一定要保留：統編旁邊若剛好有雜訊數字（「3」「00519905」），
    #     接起來會變成 9 碼的「300519905」，反而找不到。
    segments: list[list[dict]] = [[it] for it in doc.items]  # (1)
    for line in doc.lines:                                   # (2) 逐行由左到右，能接就接
        for it in line:
            # prev = 目前最後一個片段的最後一個文字框（要在同一行才算相鄰）
            prev = segments[-1][-1] if segments and segments[-1][-1]["line"] == it["line"] else None
            if (prev and prev["t"][-1].isdigit() and it["t"][0].isdigit()
                    and it["x0"] - prev["x1"] < 0.5 * (it["y1"] - it["y0"])):
                segments[-1].append(it)   # 接在前一個片段後面
            else:
                segments.append([it])     # 開始新的片段
    # 第 (2) 步產生的片段中，只有一個文字框的跟 (1) 重複，丟掉；只留真的有接起來的
    segments = [seg for i, seg in enumerate(segments) if i < len(doc.items) or len(seg) > 1]

    inv_digits = number[-8:] if number else None  # 發票號碼的 8 碼數字，要排除
    scores: dict[str, int] = {}  # 候選號碼 → 最高分（同一號碼出現多次時取最高）
    counts: dict[str, int] = {}  # 候選號碼 → 出現次數
    for seg in segments:
        it = seg[0]  # 片段的位置以第一個文字框為準
        text = "".join(x["t"] for x in seg)
        # 獨立的 8 碼數字：前後都不是數字
        for m in re.finditer(r"(?<!\d)\d{8}(?!\d)", text):
            ban = m.group()
            if ban == inv_digits or not ban_valid(ban):
                continue

            # before = 這串數字前面的文字，用來判斷它是統編還是電話
            before = text[:m.start()]
            if not before:
                # 數字在片段的最開頭：標籤可能在同一行的前一個文字框
                # （「統編:」「14312721」被切成兩個框），改看前一個文字框
                line = doc.lines[it["line"]]
                idx = line.index(it)
                before = line[idx - 1]["t"] if idx > 0 else ""

            score = 3
            if BAN_LABEL_BEFORE.search(before):
                score += 2
            if PHONE_BEFORE.search(before):
                score -= 6
            if "買受人" in doc.line_text[it["line"]]:
                score -= 4
            if stamp_y is not None:
                # 用文字框的垂直中心跟專用章字樣的上緣比較
                score += 3 if (it["y0"] + it["y1"]) / 2 > stamp_y else -3

            # 出現次數只算「單一文字框」找到的；接起來的片段不重複計算，但至少記為 1 次
            if len(seg) == 1:
                counts[ban] = counts.get(ban, 0) + 1
            counts.setdefault(ban, 1)
            scores[ban] = max(scores.get(ban, -99), score)

    if not scores:
        return ""

    def final_score(ban: str) -> int:
        return scores[ban] + (1 if counts[ban] > 1 else 0)  # 出現兩次以上 +1

    best = max(scores, key=final_score)
    return best if final_score(best) >= 2 else ""


# ---------------------------------------------------------------- 3-6 組合所有欄位

def extract_from_ocr(items: list[dict]) -> tuple[dict, dict | None]:
    """由一張圖的 OCR 結果擷取所有欄位。

    回傳 (欄位, 字軌文字框)。字軌文字框不是 None 時，代表發票號碼只讀到字軌，
    呼叫端要做「裁切後重新辨識」。
    """
    doc = Doc(items)
    inv_type = find_type(doc)
    number, track_item = find_number(doc)

    # 期別和日期互相需要對方的資訊，所以分三步：
    #   1. 先「不靠日期」求一個初步的期別（只用發票上印的期別文字）
    #   2. 用初步的期別幫忙挑日期（捨棄月份不在期別內的手寫日期）
    #   3. 再用找到的日期補期別缺的部分（例如電子計算機發票沒有印期別）
    rough = find_period(doc, None)
    # 初步的期別求不出來時，至少把「民國年」當成提示交給 find_date
    hint = (int(rough[:3]), int(rough[3:])) if rough else (roc_year_hint(doc), None)
    # 電子計算機發票只採用「中華民國」日期欄的日期：數字沒跟印刷的標籤對齊時，改用位置找
    ymd = find_date(doc, hint, label_only=inv_type in LABEL_DATE_TYPES)
    period = find_period(doc, ymd)

    fields = {
        "invoiceType": inv_type,
        "invoiceNumber": number,
        "invoicePeriod": period,
        "invoiceDate": f"{ymd[0]:04d}-{ymd[1]:02d}-{ymd[2]:02d}" if ymd else "",
        "sellerBan": find_seller_ban(doc, inv_type, number),
    }
    return fields, track_item


# ================================================================ 4. 電子發票條碼
#
# 電子發票證明聯上有一個一維條碼和兩個 QR Code。資料在「左邊」的 QR Code 裡，格式固定：
#
#   HR95682711 1151104 7972 000000be 000000c8 00000000 75927740 …
#   └發票號碼┘ └民國日期┘ └隨機碼┘ └銷售額┘ └ 總計 ┘ └買方統編┘ └賣方統編┘
#      10 碼      7 碼     4 碼   8 碼16進位 8 碼16進位   8 碼       8 碼
#
# 右邊的 QR Code 是品項明細的延續（常常只有「**」），沒有我們要的欄位。

# 群組：1=字軌 2=號碼 3=民國年 4=月 5=日 6=買方統編 7=賣方統編
# 隨機碼（\d{4}）和兩個金額（共 16 碼 16 進位）只用來確認格式，不擷取
# 買方統編用 [\d ]{8}：沒有買方時，多數店家填 00000000，但也有填 8 個空白的（例如台灣中油）
EINV_QR = re.compile(r"^([A-Z]{2})(\d{8})(\d{3})(\d{2})(\d{2})\d{4}[0-9A-Fa-f]{16}([\d ]{8})(\d{8})")

# 一維條碼（Code39）共 19 碼：期別(5) + 字軌(2) + 號碼(8) + 隨機碼(4)，例如 11512HR956827117972
# 群組：1=期別 2=字軌 3=號碼
EINV_CODE39 = re.compile(r"^(\d{5})([A-Z]{2})(\d{8})\d{4}$")


def extract_from_barcodes(barcodes: list[dict]) -> dict | None:
    """由條碼解析電子發票；圖上沒有電子發票的條碼就回傳 None（呼叫端會改走 OCR）。

    - 有 QR Code：5 個欄位都解得出來，直接回傳。期別由日期推算（單數月加 1）。
    - 只有一維條碼：只有號碼與期別，日期與賣方統編留空，之後由 fill_from_ocr() 補。
      （先記下來繼續看其他條碼，如果後面有 QR Code 就以 QR Code 為準）

    條碼要同時符合三個條件才算數，避免把商品條碼、網址 QR Code 當成發票：
        1. 種類對（QR Code 或 Code39）
        2. 內容格式對（上面的兩個正規表示式）
        3. 數值合理（QR Code 的日期是合理日期；Code39 的期別月份是雙數月）
    """
    fields = None  # 由一維條碼得到的結果（備用）
    for b in barcodes:
        m = EINV_QR.match(b["text"]) if b.get("format") == "QRCode" else None
        if m:
            y, mo, d = int(m.group(3)), int(m.group(4)), int(m.group(5))  # 民國年、月、日
            if not _valid_date(y + 1911, mo, d):
                continue
            return {
                "invoiceType": "電子發票",
                "invoiceNumber": f"{m.group(1)}-{m.group(2)}",
                "invoicePeriod": f"{y:03d}{mo + mo % 2:02d}",  # mo + mo % 2：單數月加 1
                "invoiceDate": f"{y + 1911:04d}-{mo:02d}-{d:02d}",
                "sellerBan": m.group(7),
            }
        # zxing 回報的種類名稱可能是 "Code39"、"Code39Ext" 等，所以用開頭比對
        m = EINV_CODE39.match(b["text"].strip()) if b.get("format", "").startswith("Code39") else None
        if m and m.group(1)[3:] in ("02", "04", "06", "08", "10", "12"):
            fields = {"invoiceType": "電子發票", "invoiceNumber": f"{m.group(2)}-{m.group(3)}",
                      "invoicePeriod": m.group(1), "invoiceDate": "", "sellerBan": ""}
    return fields


def fill_from_ocr(fields: dict, items: list[dict]) -> bool:
    """電子發票只讀到一維條碼時，用 OCR 文字補上條碼沒有的「開立日期」與「賣方統編」。

    一維條碼只有期別、號碼、隨機碼；日期和賣方統編在左邊的 QR Code 裡。
    QR Code 解不出來（反光、皺摺、拍糊）時，改讀紙上印的文字：
        2026-09-15 19:42:09
        賣方 42480662

    只補空的欄位，條碼解出來的號碼與期別不動。有補到任何欄位就回傳 True。
    補的值都要通過檢查，通不過就維持空字串：
        日期      年月必須落在條碼期別的兩個月內
        賣方統編  優先取緊接在「賣方」後面的 8 碼數字；
                  沒有「賣方」字樣時才用一般的評分規則，而且圖上不能有「買方」
                  （有買方統編的發票會印兩個統編，沒有標籤就分不出哪個是賣方）
    """
    doc = Doc(items)
    p_year, p_month = int(fields["invoicePeriod"][:3]), int(fields["invoicePeriod"][3:])
    filled = False

    if not fields["invoiceDate"]:
        ymd = find_date(doc, (p_year, p_month))
        if ymd and ymd[0] - 1911 == p_year and ymd[1] in (p_month - 1, p_month):
            fields["invoiceDate"] = f"{ymd[0]:04d}-{ymd[1]:02d}-{ymd[2]:02d}"
            filled = True

    if not fields["sellerBan"]:
        m = re.search(r"賣方[:.]?(\d{8})(?!\d)", doc.flat)
        if m:
            ban = m.group(1)
        elif "買方" not in doc.flat:
            ban = find_seller_ban(doc, fields["invoiceType"], fields["invoiceNumber"])
        else:
            ban = ""
        if ban:
            fields["sellerBan"] = ban
            filled = True
    return filled


# ================================================================ 5. 發票號碼：裁切後重新辨識
#
# 手開發票的號碼印在斜線網底上（防偽），整張圖做 OCR 時，三個引擎都常只讀到字軌。
# 補救：字軌的位置已經知道了，號碼一定緊接在它右邊，所以把那一小塊裁切下來，
# 放大並去掉網底後再辨識一次。

# 前處理的版本，依這個順序採用第一個讀得出 8 碼數字的（close7 在研究集上最穩，排第一）
CROP_VARIANTS = ["close7", "close9blur", "blur4", "plain"]


def make_number_crops(img, track: dict) -> list:
    """裁切號碼框並產生 4 種前處理版本，回傳 4 張 PIL.Image（順序同 CROP_VARIANTS）。

    img 是整張發票（PIL.Image，已轉正）；track 是字軌的文字框（需要 x0, x1, y0, y1）。
    小圖只存在記憶體裡，不寫檔。

    前處理的原理——「形態學閉運算」：把每個像素換成附近區域的「最亮值」，再換回「最暗值」。
    效果是「細的深色線條」被周圍的淺色填掉，「粗的深色筆畫」保留下來。
    斜線網底很細、數字筆畫較粗，所以網底被抹淡，數字留著。

        close7    ：7×7 的閉運算
        close9blur：9×9 的閉運算（抹得更乾淨）+ 高斯模糊（讓邊緣平滑）
        blur4     ：只做較強的高斯模糊（把細斜線糊掉）
        plain     ：只放大，不處理（網底本來就很淡的發票用這個反而最好）
    """
    import cv2
    import numpy as np
    from PIL import Image

    h = track["y1"] - track["y0"]  # 字軌的字高
    # w = 字軌兩個字母的寬度。限制在字高的 1.2～2.5 倍之間，
    # 避免文字框的寬度不準（太窄或把旁邊的字也框進去）時裁切範圍跟著跑掉
    w = min(max(track["x1"] - track["x0"], 1.2 * h), 2.5 * h)

    # 裁切範圍（左, 上, 右, 下），並限制在圖片範圍內：
    #   左：字軌右緣再往右 0.3 個字軌寬（不含字軌本身）
    #   右：字軌左緣往右 7.5 個字軌寬（號碼框大約到 6 個字軌寬的位置，留一點餘裕）
    #   上下：各多留 0.6 個字高
    # 只取號碼框、不含字軌，是因為範圍太大時 PaddleOCR 會偵測不到網底裡的數字。
    box = (int(track["x1"] + 0.3 * w), max(int(track["y0"] - 0.6 * h), 0),
           min(int(track["x0"] + 7.5 * w), img.width), min(int(track["y1"] + 0.6 * h), img.height))

    # 轉灰階並放大 4 倍：原圖上這一塊通常只有幾十像素高，數字太小
    gray = cv2.resize(np.array(img.crop(box).convert("L")), None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)

    def close(n):
        """n×n 的形態學閉運算。"""
        return cv2.morphologyEx(gray, cv2.MORPH_CLOSE, np.ones((n, n), np.uint8))

    variants = {
        "close7": close(7),
        "close9blur": cv2.GaussianBlur(close(9), (0, 0), 2),  # (0, 0) 表示由 sigma=2 自動決定核大小
        "blur4": cv2.GaussianBlur(gray, (0, 0), 4),
        "plain": gray,
    }
    return [Image.fromarray(variants[name]).convert("RGB") for name in CROP_VARIANTS]


def number_from_crops(track_text: str, crop_results: list[list[dict]]) -> str:
    """從裁切小圖的 OCR 結果組出完整的發票號碼；都讀不到就回傳空字串。

    track_text 是字軌（例如 "GG"）；crop_results 是各個前處理版本的 OCR 結果，順序同 CROP_VARIANTS。
    依序看每個版本，取第一個出現「獨立 8 碼數字」的（前後不能再接數字，
    讀成 7 碼或 9 碼的版本會被跳過）。
    """
    for items in crop_results:
        # 把這張小圖上所有的文字依閱讀順序接成一個字串（小圖上可能還有旁邊的「統」字）
        text = "".join(it["t"] for line in Doc(items).lines for it in line)
        m = re.search(r"(?<!\d)(\d{8})(?!\d)", text)
        if m:
            return f"{track_text}-{m.group(1)}"
    return ""


# ---------------------------------------------------------------- 號碼那一行放大重讀
#
# 收銀機發票的號碼是點陣字，8 碼數字常讀得到，字軌卻讀錯或漏一個字母
# （「QK12345678」讀成「aK12345678」），格式不對就當成沒讀到。
# 補救：把那一整行裁下來放大，用同一個引擎再讀一次。已經讀到號碼的不重讀，所以不會把對的改錯。

# 只用在這兩種發票。手開發票的號碼印在網底上，要靠 make_number_crops 去網底
LINE_REREAD_TYPES = {"收銀機統一發票", "電子計算機統一發票"}

LINE_REREAD_SCALE = 2  # 放大倍數。收銀機發票 10 張（Apple Vision，macOS 26）：1、1.5、2、3 倍各對 6、7、8、7 張

# 字軌讀錯的號碼：獨立的 8 碼數字，前面緊接 1～3 個英數字（其中至少一個是英文字母，另外檢查）
LINE_CANDIDATE = re.compile(r"(?P<prefix>[A-Za-z0-9]{0,3})(?P<digits>\d{8})(?!\d)")

# 前面是這些標籤的 8 碼數字不是發票號碼。\w{0,2} 容許標籤和數字之間夾一兩個雜訊字元
LINE_LABEL_BEFORE = re.compile(r"(TEL|FAX|電話|傳真|統編|編號|NO)[:.]?\w{0,2}$", re.I)

# 像西元日期的 8 碼數字，例如「20261005」
DATE_LIKE = re.compile(r"(19|20)\d\d(0[1-9]|1[0-2])[0-3]\d$")


def find_number_line(doc: Doc, track: dict | None, seller_ban: str) -> list[dict] | None:
    """找發票號碼在哪一行，回傳那一行的文字框；找不到回傳 None。

    1. 已經讀到字軌：直接用含有字軌的那一行
    2. 沒有字軌：由上往下找「英文字母 + 8 碼數字」，例如「N12345678」「P212345678」。
       跳過賣方統編、像日期的數字，以及前面是電話、傳真、統編、編號的
    """
    if track:
        for line, text in zip(doc.lines, doc.line_text):
            if track["t"] in text:
                return line
    for line, text in zip(doc.lines, doc.line_text):
        for m in LINE_CANDIDATE.finditer(text):
            digits, before = m["digits"], text[:m.start("digits")]
            if not re.search(r"[A-Za-z]", m["prefix"]):
                continue
            if digits == seller_ban or DATE_LIKE.match(digits):
                continue
            if PHONE_BEFORE.search(before) or BAN_LABEL_BEFORE.search(before) or LINE_LABEL_BEFORE.search(before):
                continue
            return line
    return None


def make_line_crop(img, line: list[dict]):
    """裁下號碼那一行並放大，回傳 PIL.Image。小圖只存在記憶體裡，不寫檔。

    左右取整張圖的寬度；上下以含有 4 碼以上數字的文字框為準，各多留一個字高。
    （同一行可能有別的字，框的高度不一樣；沒有這種框就用整行）
    """
    from PIL import Image

    boxes = [it for it in line if re.search(r"\d{4}", it["t"])] or line
    top, bottom = min(it["y0"] for it in boxes), max(it["y1"] for it in boxes)
    h = bottom - top
    crop = img.crop((0, max(int(top - h), 0), img.width, min(int(bottom + h), img.height)))
    return crop.resize((crop.width * LINE_REREAD_SCALE, crop.height * LINE_REREAD_SCALE), Image.BICUBIC)


def number_from_line(items: list[dict], crop_height: int, seller_ban: str) -> str:
    """從號碼那一行的 OCR 結果取得發票號碼；沒有可信的就回傳空字串。

    上下可能會裁到相鄰的行，所以從最靠近小圖垂直中心的那一行開始看。
    先找一般的字軌；都沒有，才找 NO、EL、AX、TE、ID 開頭的（label_like_number）。
    """
    doc = Doc(items)

    def distance(line: list[dict]) -> float:
        return abs(sum(it["y0"] + it["y1"] for it in line) / (2 * len(line)) - crop_height / 2)

    texts = ["".join(it["t"] for it in line) for line in sorted(doc.lines, key=distance)]
    for text in texts:
        for m in NUMBER_RE.finditer(text):
            if m.group(1) not in NOT_TRACK:
                return f"{m.group(1)}-{m.group(2)}"
    return label_like_number(texts, seller_ban)


# ---------------------------------------------------------------- 字軌剛好是 NO、EL、AX、TE、ID
#
# 這 5 組字母多半是標籤（「NO:」「TEL:」「FAX:」），所以前面的規則一律跳過。
# 其他方法都找不到號碼時，才回頭找；條件比一般字軌嚴格，目的是不要把統編、電話、編號當成發票號碼。

_LABEL_LIKE = "|".join(sorted(NOT_TRACK))

# 字母和 8 碼數字直接相連，或中間是「-」。冒號、句點不收：那是標籤的寫法（「NO:42099567」）
LABEL_LIKE_NUMBER_RE = re.compile(rf"(?<![A-Za-z])({_LABEL_LIKE})-?(\d{{8}})(?!\d)")

# 字母前面是這些字樣，代表它是標籤的一部分（「機號NO12345678」）；
# 另外也用 PHONE_BEFORE、BAN_LABEL_BEFORE 檢查，見 _after_label()
LABEL_WORD_BEFORE = re.compile(r"(TEL|FAX|電話|傳真|統編|統一編號|編號|機號)[:.]?$", re.I)


def _after_label(before: str) -> bool:
    """before（字母前面的文字）的結尾是不是電話、統編、機號這類標籤。"""
    return bool(PHONE_BEFORE.search(before) or BAN_LABEL_BEFORE.search(before) or LABEL_WORD_BEFORE.search(before))


def _digits_ok(digits: str, seller_ban: str) -> bool:
    """這 5 組字母後面的 8 碼數字，不能是賣方統編，也不能像日期。"""
    return digits != seller_ban and not DATE_LIKE.match(digits)


def label_like_number(texts: list[str], seller_ban: str) -> str:
    """逐行找「NO、EL、AX、TE、ID + 8 碼數字」，4 個條件都通過才回傳號碼，否則回傳空字串：

    1. 字母和數字直接相連，或中間是「-」
    2. 8 碼不等於賣方統編
    3. 字母前面不是電話、傳真、統編、編號、機號、賣方這類標籤
    4. 8 碼不像日期
    """
    for text in texts:
        for m in LABEL_LIKE_NUMBER_RE.finditer(text):
            if not _after_label(text[:m.start()]) and _digits_ok(m.group(2), seller_ban):
                return f"{m.group(1)}-{m.group(2)}"
    return ""


def find_label_like_track(doc: Doc) -> dict | None:
    """找單獨的 NO、EL、AX、TE、ID（後面的數字沒讀到），回傳字軌文字框；找不到回傳 None。

    條件：文字框剛好是這兩個字母，或黏在別的字後面（「9-10月份NO」）；位在文字範圍的上方 40%；
    同一行的右邊不是緊接冒號、句點或數字（已經讀到數字的由 label_like_number 判斷）；前面不是標籤。
    """
    for line in doc.lines:
        for i, it in enumerate(line):
            m = re.search(rf"(?<![A-Za-z])({_LABEL_LIKE})$", it["t"])
            if not m or doc.rel_y(it) >= 0.4:
                continue
            after = "".join(x["t"] for x in line[i + 1:])
            before = "".join(x["t"] for x in line[:i]) + it["t"][:m.start()]
            if re.match(r"[:.\d]", after) or _after_label(before):
                continue
            if len(it["t"]) == 2:
                return it
            # 黏在別的字後面：跟 find_number 的情況三一樣，估計字軌的位置
            return {**it, "t": m.group(1), "x0": int(it["x1"] - 1.3 * (it["y1"] - it["y0"]))}
    return None


# ================================================================ 6. 日期裁切重辨識
#
# 手開發票的月、日是手寫的，整張圖做 OCR 時常讀不到；但同一行印刷的「中華民國109年」通常讀得到。
# 補救：從「國」字的右邊裁到圖片最右邊，把這一行放大後，用同一個引擎再辨識一次。

# 只用在這兩種發票。其他發票的日期是印刷的；而且收銀機發票的期別「115年9-10月份」
# 會被當成 9 月 10 日，實測 EasyOCR 因此多出 5 個錯的日期。
DATE_CROP_TYPES = {"二聯式發票", "三聯式發票"}

# 哪些引擎要做這一步。手開發票 20 張的開立日期，加上這一步前後的「對／錯／空白」：
#     Apple Vision  8/0/12 → 10/2/8（macOS 27；macOS 26 時是 6/0/14 → 8/0/12）
#     EasyOCR       1/1/18 → 1/1/18（沒有進步，每張多花約 0.7 秒）
#     PaddleOCR     7/3/10 → 8/5/7 （多對 1 張，也多錯 2 張）
# 不想讓某個引擎做這一步，從這裡拿掉即可。
DATE_CROP_ENGINES = {"apple", "easyocr", "paddle"}

DATE_CROP_HALF_HEIGHT = 1.7  # 上下各取幾個字高：半個字，加上 1.2 個字的餘裕（手寫字常超出格線）
DATE_CROP_MIN_HEIGHT = 256   # 小圖高度不到這個像素就放大


def find_date_anchor(doc: Doc) -> dict | None:
    """找日期那一行印刷的「中華民國N年」，回傳「國」字的位置；找不到回傳 None。

    回傳 {"x": 國字的右緣, "yc": 那一行的垂直中心, "h": 字高}。

    - 比對的是「一整行接起來的文字」，所以「中華民國」「109年」被切成兩個框也找得到。
    - 先找「民國N年」；找不到才放寬成「國」後面接 2～3 碼數字（「年」或「民」沒讀到的情況）。
    - 跳過前面有「核准」的：那是核准日期，不是開立日期。同時有好幾個時取最上面的。
    - OCR 只給整個框的座標，字的位置是估計的：中文字寬算 1、數字與英文算 0.55，依比例分配框的寬度。
      中文印刷字接近正方形，所以字寬就當作字高；不用框的高度，因為框常被手寫的數字撐高。
    """
    for pattern in (r"民國\d{2,3}年", r"國\D?\d{2,3}(?!\d)"):
        found = []
        for line, text in zip(doc.lines, doc.line_text):
            for m in re.finditer(pattern, text):
                if "核准" in text[max(m.start() - 6, 0):m.start()]:
                    continue
                k = text.index("國", m.start())  # 「國」是這一行的第幾個字
                for it in line:                  # 找出「國」在哪個文字框裡
                    if k < len(it["t"]):
                        break
                    k -= len(it["t"])
                unit = (it["x1"] - it["x0"]) / sum(map(_char_width, it["t"]))
                found.append({"x": it["x0"] + unit * sum(map(_char_width, it["t"][:k + 1])),
                              "yc": (it["y0"] + it["y1"]) / 2, "h": unit})
        if found:
            return min(found, key=lambda a: a["yc"])
    return None


def make_date_crop(img, anchor: dict):
    """裁切日期那一行：從「國」字右緣到圖片最右邊。回傳 PIL.Image；範圍是空的就回傳 None。

    右邊裁到底，是因為手寫的月、日位置不固定，裁太窄會切掉「日」。小圖只存在記憶體裡，不寫檔。
    """
    from PIL import Image

    half = DATE_CROP_HALF_HEIGHT * anchor["h"]
    box = (max(int(anchor["x"]), 0), max(int(anchor["yc"] - half), 0),
           img.width, min(int(anchor["yc"] + half), img.height))
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    crop = img.crop(box)
    if crop.height < DATE_CROP_MIN_HEIGHT:
        scale = DATE_CROP_MIN_HEIGHT / crop.height
        crop = crop.resize((max(round(crop.width * scale), 1), DATE_CROP_MIN_HEIGHT), Image.BICUBIC)
    return crop


def parse_month_day(text: str, roc_year: int) -> tuple[int, int] | None:
    """從日期小圖的一行文字解析 (月, 日)；月、日沒有都讀到就回傳 None。

    先去掉印刷的年份：最後一個「年」以前的都不要；沒讀到「年」就去掉期別的民國年以前的部分。
    剩下的依序嘗試：
        「12月30日」「12月30」   「月」前後的數字
        「12 30」                「月」沒讀到：前兩組 1～2 碼數字（text 在框與框之間要留空白）
        「1230」                 黏在一起的 3～4 碼數字：後兩碼是日
    """
    text = text.replace("曰", "日")
    if "年" in text:
        text = text[text.rindex("年") + 1:]
    else:
        m = re.search(rf"(?<!\d){roc_year}(?!\d)", text)
        text = text[m.end():] if m else text
    m = re.search(r"(\d{1,2})\s*\D?\s*月\s*\D?\s*(\d{1,2})", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    nums = re.findall(r"\d+", text)
    if len(nums) >= 2 and len(nums[0]) <= 2 and len(nums[1]) <= 2:
        return int(nums[0]), int(nums[1])
    if nums and len(nums[0]) in (3, 4):
        return int(nums[0][:-2]), int(nums[0][-2:])
    return None


def date_from_crop(items: list[dict], crop_height: int, period: str) -> str:
    """從日期小圖的 OCR 結果取得開立日期（YYYY-MM-DD）；沒有可信的就回傳空字串。

    period 是期別（例如 "10912"）。年份直接用期別的年；月份必須是期別的兩個月之一，
    而且日期合理（_valid_date）才採用。期別是印刷的，比手寫的日期可信。
    上下可能會裁到相鄰的行，所以從最靠近小圖垂直中心的那一行開始看。
    """
    roc_year, end_month = int(period[:3]), int(period[3:])
    lines = Doc(items).lines
    lines.sort(key=lambda line: abs(sum(it["y0"] + it["y1"] for it in line) / (2 * len(line)) - crop_height / 2))
    for line in lines:
        month_day = parse_month_day(" ".join(it["t"] for it in line), roc_year)
        if month_day and month_day[0] in (end_month - 1, end_month) and _valid_date(roc_year + 1911, *month_day):
            return f"{roc_year + 1911}-{month_day[0]:02d}-{month_day[1]:02d}"
    return ""


def needs_date_crop(fields: dict, engine: str) -> bool:
    """要不要裁切日期重新辨識：手開發票、沒讀到日期，而且已經知道期別（沒有期別就沒辦法檢查月份）。"""
    return (engine in DATE_CROP_ENGINES and fields["invoiceType"] in DATE_CROP_TYPES
            and not fields["invoiceDate"] and bool(fields["invoicePeriod"]))


# ---------------------------------------------------------------- 電子計算機發票：標籤右邊裁切重讀
#
# 3-4b 的「看位置」要整張圖的 OCR 把年月日三組數字都讀到才行。數字印得小、又離標籤一段距離時，
# 整張圖常只讀到其中一兩組（Apple Vision 讀電子計算機發票4：只有「107」「10」，沒有「5」）。
# 補救：標籤的位置已經知道了，把「國」字右邊那一塊裁下來放大，用同一個引擎再辨識一次。

# 哪些引擎要做這一步。電子計算機發票 6 張，這一步做了幾次、救回幾張：
#     Apple Vision  做 1 次，救回 0 張（macOS 27；macOS 26 時做 1 次，救回電子計算機發票4）
#     EasyOCR       做 2 次，救回 0 張（每次多花約 0.5 秒）
#     PaddleOCR     做 0 次（看位置就都找到了）
# 不想讓某個引擎做這一步，從這裡拿掉即可。
LABEL_CROP_ENGINES = {"apple", "easyocr", "paddle"}
LABEL_CROP_SCALE = 2   # 放大倍數。Apple Vision（macOS 26）讀電子計算機發票4：1.5、2、3 倍裡只有 2 倍在兩種裁法下都讀對
LABEL_CROP_MAX = 2     # 一張圖最多試幾個標籤（印了好幾聯時不必每一聯都重讀）


def make_label_crop(img, label: dict):
    """裁切「國」字右邊的日期區域並放大，回傳 PIL.Image；範圍是空的就回傳 None。

    label 是 find_date_labels() 的一筆。範圍跟 find_label_date() 看的相同：往右 LABEL_DATE_WIDTH 個字寬；
    上下多留 0.7 個字高，中心剛好在邊界上的文字框才不會被切到一半。小圖只存在記憶體裡，不寫檔。
    """
    from PIL import Image

    h = label["h"]
    half = (LABEL_DATE_HEIGHT + 0.7) * h
    box = (max(int(label["x"]), 0), max(int(label["yc"] - half), 0),
           min(int(label["x"] + LABEL_DATE_WIDTH * h), img.width), min(int(label["yc"] + half), img.height))
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    crop = img.crop(box)
    return crop.resize((crop.width * LABEL_CROP_SCALE, crop.height * LABEL_CROP_SCALE), Image.BICUBIC)


def label_date_from_crop(items: list[dict]) -> tuple[int, int, int] | None:
    """從標籤右邊小圖的 OCR 結果取得日期，回傳西元 (年, 月, 日)。

    小圖上可能還有上一列、下一列的字，所以跟 find_label_date() 一樣逐列看：
    剛好只有一列是日期才採用；沒有，或有兩個不同的日期，都回傳 None。
    """
    dates = row_dates(Doc(items).items)
    return dates.pop() if len(dates) == 1 else None


def needs_label_crop(fields: dict, engine: str) -> bool:
    """要不要裁切標籤右邊重新辨識：電子計算機發票，而且還沒有開立日期。"""
    return (engine in LABEL_CROP_ENGINES and fields["invoiceType"] in LABEL_DATE_TYPES
            and not fields["invoiceDate"])


# ================================================================ 7. 主流程與指令

def extract_image(img, engine: str) -> tuple[dict, dict]:
    """對一張圖片（PIL.Image，已轉正）擷取欄位。全程在記憶體，不寫任何檔案。

    回傳 (欄位, 時間)：
        欄位：{5 個欄位…, "source": "barcode"、"barcode+ocr" 或 "ocr"}
        時間（秒）：
            model_load_s  這次呼叫花在載入模型的時間。模型只載入一次，已載入過就是 0
            barcode_s     條碼掃描
            ocr_s         OCR 辨識（整張圖 + 裁切的號碼、日期小圖）
            rules_s       規則擷取與裁切前處理
            total_s       以上合計

    八個階段（③～⑥ 都是找發票號碼：前一個階段沒讀到，才做下一個）：
        ① 掃條碼；是電子發票而且 QR Code 解得出來，就直接得到結果（不需要 OCR，也不必載入模型）
        ② 其餘的做 OCR、套規則（只讀到一維條碼的電子發票，用 OCR 文字補日期與賣方統編）
        ③ 號碼只讀到字軌的，裁切後再 OCR 一次
        ④ 收銀機、電子計算機發票：號碼那一行裁切放大，再 OCR 一次
        ⑤ 在第一次讀到的文字裡，找 NO、EL、AX、TE、ID 加 8 碼的號碼（不 OCR）
        ⑥ 只讀到單獨的 NO、EL、AX、TE、ID：跟 ③ 一樣，裁切後再 OCR 一次
        ⑦ 二聯式、三聯式發票沒讀到開立日期的，裁切日期那一行再 OCR 一次
        ⑧ 電子計算機發票沒讀到開立日期的，裁切「中華民國」右邊再 OCR 一次
    """
    timing = {"model_load_s": 0.0, "barcode_s": 0.0, "ocr_s": 0.0, "rules_s": 0.0, "total_s": 0.0}
    start = time.perf_counter()

    def timed(key: str, func):
        """執行 func 並把花的時間累加到 timing[key]。"""
        t0 = time.perf_counter()
        try:
            return func()
        finally:
            timing[key] += time.perf_counter() - t0

    def finish(fields: dict, source: str) -> tuple[dict, dict]:
        timing["total_s"] = time.perf_counter() - start
        # 規則的時間 = 總時間扣掉其他三項（規則本身很快，另外量反而不準）
        timing["rules_s"] = max(timing["total_s"] - timing["model_load_s"] - timing["barcode_s"] - timing["ocr_s"], 0.0)
        return {**fields, "source": source}, {k: round(v, 3) for k, v in timing.items()}

    # ---- ① 條碼 ----
    fields = extract_from_barcodes(timed("barcode_s", lambda: run_barcode(img)))
    if fields and fields["invoiceDate"] and fields["sellerBan"]:
        return finish(fields, "barcode")

    # ---- ② OCR ----
    # 模型還沒載入就在這裡載入（只會發生一次）。分開計時，才不會被算進辨識時間。
    timing["model_load_s"] = engines.get(engine).load()
    items = timed("ocr_s", lambda: run_ocr(engine, img))

    if fields:
        # 電子發票只讀到一維條碼：號碼、期別以條碼為準，日期與賣方統編由 OCR 文字補
        return finish(fields, "barcode+ocr" if fill_from_ocr(fields, items) else "barcode")

    fields, track = extract_from_ocr(items)
    doc = Doc(items)

    def set_number(number: str) -> None:
        """填入發票號碼，並重新挑一次賣方統編：第 ② 階段挑統編時還不知道號碼，
        沒辦法把「號碼的 8 碼數字」排除，有可能誤把它當成統編。"""
        fields["invoiceNumber"] = number
        fields["sellerBan"] = find_seller_ban(doc, fields["invoiceType"], number)

    def read_right_of(track_item: dict) -> str:
        """裁切字軌右邊的號碼框（4 種前處理的小圖，都在記憶體裡），再 OCR 一次。"""
        crop_results = [timed("ocr_s", lambda c=c: run_ocr(engine, c, crop=True))
                        for c in make_number_crops(img, track_item)]
        return number_from_crops(track_item["t"], crop_results)

    # ---- ③ 號碼只讀到字軌：裁切後重新辨識 ----
    if track:
        number = read_right_of(track)
        if number:
            set_number(number)

    # ---- ④ 收銀機、電子計算機發票還是沒有號碼：號碼那一行放大重讀 ----
    if not fields["invoiceNumber"] and fields["invoiceType"] in LINE_REREAD_TYPES:
        line = find_number_line(doc, track, fields["sellerBan"])
        if line:
            crop = make_line_crop(img, line)
            # EasyOCR、PaddleOCR 要用 crop=True，否則很寬的小圖會被縮小，剛放大的就白費了。
            # Apple Vision 不縮圖，用跟整張圖相同的設定（量成績時就是這樣設定的）
            line_items = timed("ocr_s", lambda: run_ocr(engine, crop, crop=engine != "apple"))
            number = number_from_line(line_items, crop.height, fields["sellerBan"])
            if number:
                set_number(number)

    # ---- ⑤ 還是沒有號碼：字軌可能是 NO、EL、AX、TE、ID，回頭找第一次讀到的文字 ----
    if not fields["invoiceNumber"]:
        number = label_like_number(doc.line_text, fields["sellerBan"])
        if number:
            set_number(number)

    # ---- ⑥ 還是沒有號碼，但有單獨的 NO、EL、AX、TE、ID：裁切後重新辨識 ----
    if not fields["invoiceNumber"]:
        label_track = find_label_like_track(doc)
        number = read_right_of(label_track) if label_track else ""
        if number and _digits_ok(number[3:], fields["sellerBan"]):
            set_number(number)

    # ---- ⑦ 手開發票沒讀到開立日期：裁切後重新辨識 ----
    if needs_date_crop(fields, engine):
        anchor = find_date_anchor(doc)
        crop = make_date_crop(img, anchor) if anchor else None
        if crop:
            # EasyOCR、PaddleOCR 要用 crop=True，否則很寬的小圖會被縮小，剛放大的就白費了。
            # Apple Vision 不縮圖，用跟整張圖相同的設定（量成績時就是這樣設定的）
            crop_items = timed("ocr_s", lambda: run_ocr(engine, crop, crop=engine != "apple"))
            fields["invoiceDate"] = date_from_crop(crop_items, crop.height, fields["invoicePeriod"])

    # ---- ⑧ 電子計算機發票沒讀到開立日期：裁切「中華民國」右邊重新辨識 ----
    if needs_label_crop(fields, engine):
        for label in find_date_labels(doc)[:LABEL_CROP_MAX]:
            crop = make_label_crop(img, label)
            if not crop:
                continue
            crop_items = timed("ocr_s", lambda: run_ocr(engine, crop, crop=engine != "apple"))
            ymd = label_date_from_crop(crop_items)
            if ymd:
                fields["invoiceDate"] = f"{ymd[0]:04d}-{ymd[1]:02d}-{ymd[2]:02d}"
                # 這種發票沒有印期別，期別是由開立日期推算的，所以日期補上了期別也要跟著補
                fields["invoicePeriod"] = find_period(doc, ymd)
                break
    return finish(fields, "ocr")


def pad(text: str, width: int) -> str:
    """靠左補空白到指定寬度；中文字佔兩格，所以不能直接用 str.ljust。"""
    w = sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)
    return text + " " * max(width - w, 0)


class TimeLog:
    """指令列用的計時紀錄：累計每張圖的時間，最後印出總結（有分組的話，再印出各組的小計）。訊息印在 stderr。"""

    def __init__(self, engine: str):
        self.engine = engine
        self.count = 0
        self.sums = {"barcode_s": 0.0, "ocr_s": 0.0, "rules_s": 0.0}
        # 小計：分組名稱 → {"count": 張數, "barcode_s": …, "ocr_s": …, "rules_s": …}，依第一次出現的順序
        self.groups: dict[str, dict] = {}

    def add(self, name: str, timing: dict, verbose: bool = True, group: str | None = None) -> None:
        """記下一張圖的時間。group 是這張圖算在哪一組的小計（eval 用標註的發票類型）；None 表示不分組。"""
        if timing["model_load_s"] > 0:
            print(f"[時間] 模型載入（{self.engine}）：{timing['model_load_s']:.2f} 秒", file=sys.stderr)
        self.count += 1
        for k in self.sums:
            self.sums[k] += timing[k]
        if group is not None:
            sub = self.groups.setdefault(group, {"count": 0, **{k: 0.0 for k in self.sums}})
            sub["count"] += 1
            for k in self.sums:
                sub[k] += timing[k]
        if verbose:
            work = timing["total_s"] - timing["model_load_s"]
            print(f"[時間] {name}：條碼 {timing['barcode_s']:.2f}｜OCR {timing['ocr_s']:.2f}｜"
                  f"規則 {timing['rules_s']:.2f}｜辨識擷取合計 {work:.2f} 秒", file=sys.stderr)

    def summary(self) -> None:
        eng = engines.get(self.engine)
        # 模型沒載入的情況：每張圖都由條碼解出，或都讀到快取，沒有真的用到引擎
        load = f"{eng.load_seconds:.2f} 秒" if eng.load_seconds is not None else "未載入（沒有用到 OCR 引擎）"
        total = sum(self.sums.values())
        avg = f"，平均每張 {total / self.count:.2f} 秒" if self.count else ""
        print(f"[時間] {self.engine}｜模型載入 {load}｜辨識擷取 {self.count} 張共 {total:.2f} 秒{avg}"
              f"（條碼 {self.sums['barcode_s']:.2f}、OCR {self.sums['ocr_s']:.2f}、規則 {self.sums['rules_s']:.2f}）",
              file=sys.stderr)
        if self.groups:
            # 各組的小計：格式跟上面的總計相同，各組加起來就是總計（模型載入只有一次，不分組）
            print(f"[時間] {self.engine}｜各類型小計：", file=sys.stderr)
            for name, sub in self.groups.items():
                spent = sum(sub[k] for k in self.sums)
                print(f"[時間]   {pad(name, 20)}{sub['count']:>4} 張共 {spent:>8.2f} 秒，平均每張 {spent / sub['count']:.2f} 秒"
                      f"（條碼 {sub['barcode_s']:.2f}、OCR {sub['ocr_s']:.2f}、規則 {sub['rules_s']:.2f}）",
                      file=sys.stderr)


def extract_files(images: list[Path], engine: str, verbose: bool = True,
                  groups: dict[Path, str] | None = None) -> dict[Path, dict]:
    """指令列用：對多個圖檔擷取欄位，回傳 {圖片路徑: 欄位}，並把時間印在 stderr。

    groups 是 {圖片路徑: 分組名稱}：有給的話，時間除了總計，還會依分組印出小計
    （eval 用標註的發票類型分組）。讀不了的圖沒有時間，不算在總計和小計裡。
    """
    log = TimeLog(engine)
    out: dict[Path, dict] = {}
    # 時間印在 stderr、結果印在 stdout；兩者導到同一個地方時，先把 stdout 送出去，順序才不會亂
    sys.stdout.flush()
    # 先匯入影像處理套件，第一張圖的時間才不會包含匯入套件的時間
    print(f"[時間] 套件載入：{engines.warm_up():.2f} 秒", file=sys.stderr)
    for path in images:
        try:
            img = load_image(path)
            if img.info["pages"] > 1:
                print(f"[警告] {path}：共 {img.info['pages']} 頁，只辨識第 1 頁", file=sys.stderr)
            fields, timing = extract_image(img, engine)
        except ValueError as e:  # 圖片讀不了：這張輸出空白欄位，其他圖繼續
            print(f"[錯誤] {path}：{e}", file=sys.stderr)
            fields = {**{f: "" for f in FIELDS}, "source": "error"}
        else:
            log.add(path.name, timing, verbose, groups.get(path) if groups else None)
        out[path] = fields
    log.summary()
    return out


def check_engine(name: str) -> bool:
    """引擎不能用時印出原因並回傳 False。"""
    reason = engines.get(name).unavailable_reason()
    if reason:
        print(f"[錯誤] 引擎 {name} 無法使用：{reason}", file=sys.stderr)
    return not reason


def cmd_dump(args) -> int:
    """dump 指令：印出某個引擎的原始結果（文字 + 座標），研究規則時用。"""
    images = load_split(Path(args.inputs[0]), args.split) if args.split else collect_images(args.inputs)
    if args.engine != "barcode" and not check_engine(args.engine):
        return 2
    load_s = engines.get(args.engine).load() if args.engine != "barcode" else 0.0
    print(f"[時間] 模型載入：{load_s:.2f} 秒", file=sys.stderr)
    total_s = 0.0
    for path in images:
        img = load_image(path)
        t0 = time.perf_counter()
        res = run_barcode(img) if args.engine == "barcode" else run_ocr(args.engine, img)
        spent = time.perf_counter() - t0
        total_s += spent
        print(f"\n=== {path} [{args.engine}] ===")
        for r in res:
            xs = [p[0] for p in r["box"]]
            ys = [p[1] for p in r["box"]]
            # 每行開頭：條碼顯示種類，OCR 顯示信心值（沒有信心值時顯示 -）
            head = r.get("format") or (f"{r['confidence']:.2f}" if r.get("confidence") is not None else "-")
            print(f"[{head}] ({min(xs)},{min(ys)})-({max(xs)},{max(ys)}) {r['text']}")
        print(f"[時間] 辨識：{spent:.2f} 秒", file=sys.stderr)
    print(f"[時間] 模型載入 {load_s:.2f} 秒｜辨識 {len(images)} 張共 {total_s:.2f} 秒", file=sys.stderr)
    return 0


def cmd_extract(args) -> int:
    """extract 指令：擷取欄位，把結果以 JSON 印出（並可另存成檔案）。時間印在 stderr。"""
    images = collect_images(args.inputs)
    if not images:
        print("沒有可處理的圖片。", file=sys.stderr)
        return 1
    if not check_engine(args.engine):
        return 2
    res = extract_files(images, args.engine)
    out = {str(img): res[img] for img in images}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if args.json:
        Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def cmd_eval(args) -> int:
    """eval 指令：跟標註答案比對，計算各引擎、各欄位的準確率。

    標註答案是每張圖旁邊同名的 .json（例如 二聯式發票1.jpg ↔ 二聯式發票1.json）。
    比對方式是「字串完全相同才算對」；答案是空字串時，程式也輸出空字串才算對。
    """
    samples = Path(args.samples)
    images = load_split(samples, args.split)
    truth = {img: json.loads(img.with_suffix(".json").read_text()) for img in images}
    if args.engine == "all":
        # 沒指定引擎：跑這台機器上所有可用的引擎，不可用的說明原因後略過
        names = engines.available_names()
        for n in OCR_ENGINES:
            if n not in names:
                print(f"[略過] 引擎 {n}：{engines.get(n).unavailable_reason()}", file=sys.stderr)
    else:
        if not check_engine(args.engine):
            return 2
        names = [args.engine]

    for engine in names:
        # 時間的小計跟下面的準確率一樣，依「標註的」類型分組
        res = extract_files(images, engine, verbose=False,
                            groups={img: truth[img]["invoiceType"] for img in images})
        # 統計表：發票類型 → {"n": 張數, "whole": 整張全對的張數, 各欄位名稱: 該欄位答對的張數}
        # 依「標註的」類型分組（不是程式判斷的類型）
        stats: dict[str, dict[str, int]] = {}
        errors = []  # 錯誤明細（每個錯的欄位一行）
        for img in images:
            ok = {f: res[img][f] == truth[img][f] for f in FIELDS}
            st = stats.setdefault(truth[img]["invoiceType"], {"n": 0, "whole": 0, **{f: 0 for f in FIELDS}})
            st["n"] += 1
            st["whole"] += all(ok.values())  # 5 個欄位都對，這張才算「整張全對」
            for f in FIELDS:
                st[f] += ok[f]
                if not ok[f]:
                    errors.append(f"  {img.stem:<14} {f:<14} 辨識={res[img][f] or '（空）':<14} 答案={truth[img][f] or '（空）'}")

        # 最後加一列「合計」
        total = {k: sum(st[k] for st in stats.values()) for k in ["n", "whole", *FIELDS]}
        n = total["n"]
        n_fields = sum(total[f] for f in FIELDS)
        print(f"\n##### {engine}｜{args.split}｜{n} 張"
              f"｜整張全對 {total['whole']}/{n} = {total['whole'] / n:.1%}"
              f"｜全部欄位 {n_fields}/{n * len(FIELDS)} = {n_fields / (n * len(FIELDS)):.1%}")

        # 表格：每個類型一列；「整張全對」以張為單位，其餘各欄是該欄位答對的張數
        def cell(k: int, m: int) -> str:
            return f"{k}/{m} {k / m:4.0%}"

        cols = ["whole", *FIELDS]
        print("  " + pad("類型", 20) + "".join(pad({"whole": "整張全對"}.get(c, c), 15) for c in cols))
        for name, st in [*stats.items(), ("合計", total)]:
            print("  " + pad(name, 20) + "".join(pad(cell(st[c], st["n"]), 15) for c in cols))

        if errors and not args.quiet:
            print("  錯誤明細：")
            print("\n".join(errors))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="統一發票欄位擷取")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("extract", help="擷取發票欄位，輸出 JSON")
    p.add_argument("inputs", nargs="+", help="圖片檔或資料夾")
    p.add_argument("--engine", choices=OCR_ENGINES, default="apple")
    p.add_argument("--json", metavar="FILE", help="把結果另存成 JSON 檔")
    p.add_argument("--cache", action="store_true",
                   help="使用快取：辨識結果存到 .ocr_cache/，同一張圖下次直接讀取（預設不用）")
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("eval", help="用標註答案計算準確率")
    p.add_argument("samples", help="樣本資料夾（含 split.json，每張圖旁邊有同名的 .json 標註）")
    p.add_argument("--split", choices=["train", "test", "all"], default="test")
    p.add_argument("--engine", choices=[*OCR_ENGINES, "all"], default="all")
    p.add_argument("-q", "--quiet", action="store_true", help="不列出錯誤明細")
    p.add_argument("--cache", action="store_true",
                   help="使用快取：辨識結果存到 .ocr_cache/，同一張圖下次直接讀取（預設不用）")
    p.set_defaults(func=cmd_eval)

    p = sub.add_parser("dump", help="只輸出 OCR 原始文字與座標")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--engine", choices=[*OCR_ENGINES, "barcode"], default="apple")
    p.add_argument("--split", choices=["train", "test", "all"],
                   help="輸入是樣本資料夾時，只處理 split.json 裡指定的部分")
    p.add_argument("--cache", action="store_true",
                   help="使用快取：辨識結果存到 .ocr_cache/，同一張圖下次直接讀取（預設不用）")
    p.set_defaults(func=cmd_dump)

    args = parser.parse_args()
    global USE_CACHE
    USE_CACHE = args.cache
    return args.func(args)  # 每個子指令用 set_defaults(func=…) 綁定了自己的處理函式


if __name__ == "__main__":
    sys.exit(main())
