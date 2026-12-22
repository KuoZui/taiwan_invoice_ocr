"""OCR 引擎的統一介面：在「同一個行程」裡呼叫三種 OCR 引擎與條碼掃描。

給 invoice_extract.py、REST API（app/）使用。特點：
    - 圖片以 PIL.Image 物件傳入、結果以 list[dict] 傳回，全程在記憶體，不寫任何檔案。
    - 模型只載入一次，之後重複使用；載入花的時間記在 engine.load_seconds。
    - 引擎是否可用是「執行時偵測」的：沒安裝的套件、不支援的作業系統，該引擎就標為不可用，
      其他引擎照常運作。

三個引擎各自的程式（apple_ocr.py、ocr.py、paddle_ocr.py）仍然可以單獨當指令執行；
這裡只是匯入它們的函式來用。

用法：
    import engines
    eng = engines.get("apple")
    seconds = eng.load()                 # 第一次呼叫才真的載入，之後回傳 0.0
    items = eng.recognize(pil_image)     # [{"text":…, "confidence":…, "box":[[x,y]×4]}, …]
    barcodes = engines.scan_barcodes(pil_image)
"""

from __future__ import annotations

import importlib.util
import os
import sys
import threading
import time

# 大圖先縮小再交給 PaddleOCR 的長邊上限（像素）。0 = 不縮小。
# 實測：手機原尺寸照片（4032 像素）縮到 2000，辨識時間約為原本的 1/3.7，準確率沒有下降（45 張：212/225，不縮小 210/225）。
PADDLE_MAX_SIDE = int(os.environ.get("PADDLE_MAX_SIDE", "2000"))
# EasyOCR 也一樣，主要是為了記憶體。0 = 不縮小。
# 實測（容器裡辨識一張 3024×4032 的照片）：不縮小尖峰約 5.9 GB，縮到 2000 約 4.2 GB，1600 約 3.2 GB；
# 45 張樣本的準確率在 1280～不縮小之間沒有差別（136～139/225）。
# 設 2560 以上沒有效果：EasyOCR 內部本來就會把找文字位置用的圖縮到 2560。
EASYOCR_MAX_SIDE = int(os.environ.get("EASYOCR_MAX_SIDE", "1600"))
# EasyOCR 是否使用 GPU（需安裝 CUDA 版 PyTorch）。預設不用。
#   1    ：使用
#   auto ：裝的是 CUDA 版 PyTorch 而且看得到顯示卡才使用（Docker image 的設定）
EASYOCR_GPU = os.environ.get("EASYOCR_GPU", "").strip().lower()
# EasyOCR（PyTorch）在 CPU 上用幾條執行緒。0 = 自動（PyTorch 的預設值，通常是實體核心數）。
# 需要這個設定的原因見 EasyOCREngine._recognize。
EASYOCR_THREADS = int(os.environ.get("EASYOCR_THREADS", "0"))


class Engine:
    """一個 OCR 引擎。子類別實作 _check()、_load()、_recognize()。"""

    name = ""          # 程式裡用的代號：apple / easyocr / paddle
    label = ""         # 顯示給人看的名稱
    compliant = True   # 是否符合「不得使用中國大陸產品」的規定
    note = ""          # 補充說明（顯示在 API 與 Demo 網頁）

    def __init__(self) -> None:
        self._model = None
        self.load_seconds: float | None = None  # 模型載入花的秒數；還沒載入是 None
        # 同一個引擎一次只做一件事。實測多個執行緒同時用同一個模型：PaddleOCR 會回傳別張圖的結果；
        # EasyOCR、Apple Vision 結果正確，但套件沒有保證，處理量也只多兩三成，所以一律排隊。
        self._lock = threading.Lock()

    # ---- 子類別要實作的三個方法 ----
    def _check(self) -> str:
        """可用就回傳空字串；不可用就回傳原因。"""
        raise NotImplementedError

    def _load(self):
        """載入模型並回傳模型物件。"""
        raise NotImplementedError

    def _recognize(self, model, img, crop: bool) -> list[dict]:
        raise NotImplementedError

    # ---- 對外的方法 ----
    def unavailable_reason(self) -> str:
        """這個引擎不能用的原因；可以用就回傳空字串。"""
        return self._check()

    @property
    def available(self) -> bool:
        return not self._check()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> float:
        """載入模型（只會真的載入一次）。回傳「這次呼叫」花在載入的秒數，已經載入過就是 0.0。"""
        if self._model is not None:
            return 0.0
        with self._lock:
            if self._model is not None:  # 等鎖的時候別的執行緒已經載入好了
                return 0.0
            reason = self._check()
            if reason:
                raise RuntimeError(f"引擎 {self.name} 無法使用：{reason}")
            start = time.perf_counter()
            self._model = self._load()
            self.load_seconds = time.perf_counter() - start
            return self.load_seconds

    def recognize(self, img, crop: bool = False) -> list[dict]:
        """辨識一張圖（PIL.Image，RGB）。

        crop=True 表示這是裁切下來的小圖（發票號碼、開立日期），引擎可以改用適合小圖的設定。
        回傳的每一筆：{"text": 文字, "confidence": 信心值, "box": 四個角的座標 [[x, y] × 4]}
        """
        self.load()
        with self._lock:
            return self._recognize(self._model, img, crop)

    def info(self) -> dict:
        """給 API／網頁顯示用的狀態。"""
        reason = self._check()
        return {
            "name": self.name,
            "label": self.label,
            "available": not reason,
            "unavailable_reason": reason,
            "compliant": self.compliant,
            "note": self.note,
            "loaded": self.loaded,
            "model_load_s": round(self.load_seconds, 3) if self.load_seconds is not None else None,
        }


def _bgr(img):
    """PIL 的 RGB 圖轉成 OpenCV 慣用的 BGR numpy 陣列（EasyOCR、PaddleOCR 吃這種格式）。"""
    import numpy as np

    return np.ascontiguousarray(np.array(img.convert("RGB"))[:, :, ::-1])


class AppleEngine(Engine):
    name = "apple"
    label = "Apple Vision"
    note = "macOS 內建，只能在 macOS 上直接執行；Docker 容器裡是 Linux，無法使用。"

    def _check(self) -> str:
        if sys.platform != "darwin":
            return "Apple Vision 只能在 macOS 上執行（Docker 容器是 Linux）"
        if importlib.util.find_spec("Vision") is None:
            return "沒有安裝 pyobjc-framework-Vision"
        return ""

    def _load(self):
        import apple_ocr
        from PIL import Image

        # Apple Vision 的模型在作業系統裡，沒有模型檔要讀。
        # 但第一次辨識時系統要初始化，會比較慢；這裡先用一張小白圖跑一次，
        # 把這段時間算在「載入」，之後每次辨識的時間才穩定。
        apple_ocr.recognize(Image.new("RGB", (64, 64), "white"), apple_ocr.make_request(["zh-Hant", "en-US"], False, True))
        return apple_ocr

    def _recognize(self, apple_ocr, img, crop: bool) -> list[dict]:
        # 請求物件會保存上一次的結果，所以每次辨識都建立新的（很快）。
        # 裁切的號碼小圖關掉語言校正：號碼是一串數字，校正反而可能改錯。
        req = apple_ocr.make_request(["zh-Hant", "en-US"], False, not crop)
        return apple_ocr.recognize(img.convert("RGB"), req)


class EasyOCREngine(Engine):
    name = "easyocr"
    label = "EasyOCR"
    note = "開源（Jaided AI），可在 Docker 裡執行；準確率明顯低於其他兩個。"

    def _check(self) -> str:
        return "" if importlib.util.find_spec("easyocr") else "沒有安裝 easyocr"

    def _load(self):
        import ocr as easyocr_cli

        self._cli = easyocr_cli
        import torch

        gpu = EASYOCR_GPU in ("1", "true", "yes") or (EASYOCR_GPU == "auto" and torch.cuda.is_available())
        reader = easyocr_cli.load_reader(["ch_tra", "en"], gpu=gpu)

        self._torch = torch
        threads = torch.get_num_threads()
        if "paddle" in sys.modules:
            # PaddleOCR 先載入的話，這時讀到的可能已經是被它改小的值；至少用邏輯核心數的一半
            threads = max(threads, (os.cpu_count() or 2) // 2)
        self._threads = EASYOCR_THREADS or threads
        return reader

    def _recognize(self, reader, img, crop: bool) -> list[dict]:
        # PaddleOCR 在同一個行程裡辨識過之後，PyTorch 的執行緒數會被改成 1，EasyOCR 會慢好幾倍
        # （x86 的 Windows 實測：同一張圖 8 秒變 44 秒）。所以每次辨識前都設回來。
        if self._torch.get_num_threads() != self._threads:
            self._torch.set_num_threads(self._threads)
        # 裁切的小圖不縮小（本來就不大，而且數字需要解析度）
        return self._cli.recognize(_bgr(img), reader, max_side=0 if crop else EASYOCR_MAX_SIDE)


class PaddleEngine(Engine):
    name = "paddle"
    label = "PaddleOCR"
    compliant = False
    note = "中國大陸百度的產品，政府專案不得使用，僅供對照。"

    def _check(self) -> str:
        if importlib.util.find_spec("paddleocr") is None or importlib.util.find_spec("paddle") is None:
            return "沒有安裝 paddleocr / paddlepaddle（選用，見 requirements-paddle.txt）"
        return ""

    def _load(self):
        import paddle_ocr

        self._cli = paddle_ocr
        return paddle_ocr.load_model()

    def _recognize(self, model, img, crop: bool) -> list[dict]:
        # 裁切的小圖不縮小（本來就不大，而且數字需要解析度）
        return self._cli.recognize(_bgr(img), model, max_side=0 if crop else PADDLE_MAX_SIDE)


# 引擎清單（順序就是顯示順序）。每個引擎在整個行程裡只有一個物件，模型因此只會載入一次。
ENGINES: dict[str, Engine] = {e.name: e for e in (AppleEngine(), EasyOCREngine(), PaddleEngine())}


def get(name: str) -> Engine:
    """依代號取得引擎；代號不存在會丟出 KeyError。"""
    if name not in ENGINES:
        raise KeyError(f"沒有這個引擎：{name}（可用的代號：{', '.join(ENGINES)}）")
    return ENGINES[name]


def available_names() -> list[str]:
    """這台機器上可以用的引擎代號。"""
    return [n for n, e in ENGINES.items() if e.available]


def warm_up() -> float:
    """先把條碼掃描與影像處理的套件匯入好，回傳花的秒數。

    Python 第一次用到某個套件時要花時間匯入（OpenCV、NumPy、zxing 合計可能要幾秒）。
    先在這裡做掉，第一張圖的處理時間才不會被這段時間灌水。重複呼叫幾乎不花時間。
    """
    start = time.perf_counter()
    import cv2  # noqa: F401
    import numpy  # noqa: F401
    import PIL.Image  # noqa: F401

    import scan_barcode  # noqa: F401
    return time.perf_counter() - start


def scan_barcodes(img) -> list[dict]:
    """掃描圖片中的條碼（PIL.Image）。回傳 [{"format": 種類, "text": 內容, "box": …}, …]。

    條碼掃描不需要載入模型。
    """
    import scan_barcode

    return scan_barcode.scan(img.convert("RGB"))
