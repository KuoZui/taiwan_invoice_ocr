# 台灣統一發票 OCR 欄位擷取（taiwan_invoice_ocr）

從發票圖片或 PDF 擷取 5 個欄位：發票類型、發票號碼、期別、開立日期、賣方統一編號。

> **一個檔案只辨識一張發票，而且只看第 1 頁。** 多頁的 PDF、GIF 動畫、多頁 TIFF，第 2 頁以後不會被辨識。詳見[多頁的檔案](#多頁的檔案只辨識第-1-頁)。

提供三種使用方式，底層是同一套程式：

| 方式 | 入口 | 用途 |
|---|---|---|
| 指令列 | `invoice_extract.py` | 批次處理、計算準確率、研究規則 |
| REST API | `app/`（FastAPI） | 給其他系統呼叫 |
| Demo 網頁 | `ui/streamlit_app.py`（Streamlit） | 上傳圖片、看結果 |

## 目錄

- [功能概要](#功能概要)
- [OCR 引擎與合規](#ocr-引擎與合規)
- [快速開始](#快速開始)
- [本機安裝](#本機安裝)
- [指令列](#指令列)
- [REST API](#rest-api)
- [Demo 網頁](#demo-網頁)
- [Docker](#docker)
- [對外開放（Cloudflare Tunnel）](#對外開放cloudflare-tunnel)
- [時間的量測方式](#時間的量測方式)
- [資料處理與暫存檔](#資料處理與暫存檔)
- [準確率](#準確率)
- [新驗證集（InvoiceTestData，522 張）](#新驗證集invoicetestdata522-張)
- [樣本與標註](#樣本與標註)
- [測試](#測試)
- [專案結構](#專案結構)
- [環境變數](#環境變數)
- [已知限制](#已知限制)
- [授權](#授權)

## 功能概要

- **電子發票**：優先解析 QR Code／一維條碼；條碼解不出來的部分才用 OCR 文字補。
- **其他發票**（二聯式、三聯式、收銀機、電子計算機）：先 OCR，再用規則擷取。
- **二聯式、三聯式發票沒讀到開立日期時**：把日期那一行裁下來（從「中華民國」的「國」字右邊到圖片最右邊）放大，用同一個引擎再辨識一次。
  讀到的月份要在期別的兩個月內、日期要合理才採用；整張圖已經讀到的日期不會被改掉。
- **電子計算機發票的開立日期只採用「中華民國　年　月　日」欄的日期。** 數字沒跟印刷的標籤對齊時改用位置找，還是沒有就把標籤右邊裁下來放大重讀。
  底部核准函的日期、訂單時間這類不相干的日期不會被當成開立日期。
- **發票號碼固定用 4 步找**，前一步沒讀到才做下一步，見下方[發票號碼怎麼找](#發票號碼怎麼找)。
- **賣方統編要通過統編檢查碼才採用**，見下方[賣方統編的檢查碼](#賣方統編的檢查碼)。
- 讀不出來或無法確定的欄位輸出空字串 `""`，程式不會硬猜。開立日期與期別怎麼算「確定」，見下方[開立日期與期別：不確定就留空白](#開立日期與期別不確定就留空白)。

輸出格式：

```json
{
  "invoiceType": "收銀機統一發票",
  "invoiceNumber": "QD-18948547",
  "invoicePeriod": "10212",
  "invoiceDate": "2013-12-05",
  "sellerBan": "31937799",
  "source": "ocr"
}
```

| 欄位 | 說明 |
|---|---|
| `invoiceType` | 二聯式發票、三聯式發票、收銀機統一發票、電子計算機統一發票、電子發票 |
| `invoiceNumber` | 字軌 + 8 碼數字，例如 `EF-74834078` |
| `invoicePeriod` | 民國年 3 碼 + 該期結束月份 2 碼，例如 `11510` 是民國 115 年 9-10 月 |
| `invoiceDate` | 開立日期，西元 `YYYY-MM-DD` |
| `sellerBan` | 賣方統一編號，8 碼 |
| `source` | 資料來源，見下表 |

`source` 的三種值（電子發票的處理順序）：

| 條碼掃描的結果 | 欄位來源 | `source` |
|---|---|---|
| 左邊的 QR Code 解得出來 | 5 個欄位都來自 QR Code | `barcode` |
| 只讀到一維條碼 | 號碼、期別來自一維條碼；日期、賣方統編由 OCR 文字補 | `barcode+ocr` |
| 沒有電子發票的條碼 | 5 個欄位都由 OCR 文字擷取 | `ocr` |

條碼的內容有檢查碼保護，OCR 讀的文字沒有，所以 `barcode` 的可信度最高。下游可以用 `source` 決定哪些要人工覆核。

### 發票號碼怎麼找

由 OCR 文字擷取的發票，號碼固定照 4 步找，三個引擎都一樣。**任何一步讀到號碼就停；還是空白才做下一步；4 步都沒讀到就輸出空白。**
已經讀到的號碼不會重讀，所以不會把對的改錯。

| 步驟 | 做什麼 | 適用的發票 | 裁切 |
|---|---|---|---|
| 1 | 找「2 個大寫字母 + 8 碼數字」。只讀到字軌時，裁字軌右邊、放大去網底再讀 | 全部 | 字軌右邊 |
| 2 | 把號碼那一整行裁下來，放大 2 倍，用同一個引擎再讀一次 | 收銀機、電子計算機 | 一整行 |
| 3 | 在第一次讀到的文字裡，找 NO、EL、AX、TE、ID 加 8 碼數字 | 全部 | 不裁切 |
| 4 | 只讀到單獨的 NO、EL、AX、TE、ID 時，跟第 1 步一樣裁右邊讀數字 | 全部 | 字母右邊 |

- **第 1 步會跳過 NO、EL、AX、TE、ID**，因為它們多半是「編號」「電話」「傳真」的標籤（`NO:`、`TEL:`、`FAX:`）。字軌剛好是這 5 組的發票，由第 3、4 步處理。
- **第 2 步處理字軌讀錯或漏字**，例如 `QK27001234` 讀成 `aK27001234`。8 碼數字前面 3 個字元內有英文字母的，就當作號碼那一行；電話、統編、日期除外。
  重讀時先找一般字軌，沒有才看 NO 等 5 組，條件跟第 3 步相同。
- **第 3 步有 4 個條件，全部通過才採用**：
  1. 字母和數字直接相連，或中間是 `-`（中間是冒號、句點的不採用）
  2. 8 碼不等於賣方統編
  3. 字母前面不是電話、傳真、統編、編號、機號、賣方這類標籤，也不是緊接 `-`、`)`、`#`、`$`
  4. 8 碼不像日期
- **第 4 步的條件**：字母在文字範圍的上方 40%；同一行的右邊不是緊接冒號、句點或數字；前面不是標籤。裁切後讀到的 8 碼等於賣方統編或像日期也不採用。

例子（號碼都是自編的）：

| OCR 讀到的 | 結果 |
|---|---|
| `QK-27001234` | 第 1 步，QK-27001234 |
| 手開發票只讀到 `QK` | 第 1 步，裁 `QK` 右邊讀數字 |
| 收銀機發票的 `aK27001234` | 第 2 步，整行放大重讀 |
| `NO-27001234`，沒有其他字軌 | 第 3 步，NO-27001234 |
| `NO:27001234` | 中間是冒號，不採用 |
| 手開發票只讀到單獨的 `EL` | 第 4 步，裁 `EL` 右邊讀數字 |

這個做法的效果與限制見[發票號碼補找的效果](#發票號碼補找的效果)與[已知限制](#已知限制)。

### 賣方統編的檢查碼

由 OCR 文字找賣方統編時，**8 碼數字沒通過統編檢查碼就不當成統編**，前面有「統編」「NO」「#」這類標籤也一樣。
例如字軌被讀成一個 `#`，變成 `#12345678`：以前會把 12345678 當成賣方統編，現在輸出空白。

通過檢查碼的不一定就是統編（隨便一組 8 碼數字約有 1/5 會剛好通過），所以還會再看標籤、位置等線索。

### 開立日期與期別：不確定就留空白

發票上長得像日期的字不只一個。電子計算機發票的下方（總計的下面）通常印著稽徵機關的核准函，例如
「本發票係依據○○市稅捐稽徵處 83 年 3 月 4 日○○字第 12345 號函核准開立」，裡面的日期不是開立日期。
以前只要開立日期沒讀到，這個日期就會被當成開立日期，期別也跟著錯。現在有三道把關：

**1. 民國寫法的日期（N 年 N 月 N 日）要有佐證才採用**，下面兩個至少要有一個；都沒有就不採用。

| 佐證 | 例子 |
|---|---|
| 年份緊接在「（中華民）國」後面 | `中華民國104年04月15日` |
| 年、月落在發票上印的期別內 | 期別是 `一〇九年十一、十二月份`，日期是 `109年12月30日` |

**2. 前後文像核准函的日期一律跳過**（只看同一行）：

| 位置 | 線索，有一個就算 |
|---|---|
| 日期前面 12 個字內 | `核准`、`核定`、`稽`（稽徵處、稽徵所）、`稅捐`、`國稅` |
| 日期後面 30 個字內 | `字` 後面接 4 碼以上數字（`字第12345`）、`號函`、`函核` |

每一邊列好幾個線索，是因為 OCR 常把其中幾個字讀錯（`稽微處`、`字茆12345`、`核冻使用`），只靠一個詞會漏掉。

**3. 電子計算機發票只採用「中華民國」日期欄的日期**，用三步找，前一步沒找到才做下一步：

| 步驟 | 做什麼 | 要再 OCR 一次嗎 |
|---|---|---|
| 1 | 找寫在同一行的「中華民國 N 年 N 月 N 日」 | 不用 |
| 2 | 用位置找：收集「國」字右邊 12 個字寬、上下 1.5 個字高以內的文字框，重新分列，看哪一列剛好是一組日期 | 不用 |
| 3 | 把「國」字右邊那一塊裁下來放大 2 倍，用同一個引擎再讀一次，同樣逐列看 | 要 |

- **為什麼需要第 2 步**：這種發票的「中華民國　年　月　日」是預先印在紙上的，數字是之後用印表機打上去的，常常比標籤高或低半個字到一個字。
  OCR 分行時，標籤和數字會被分到不同的行（`中華民國日` 一行、`1020905` 在下一行），第 1 步比對不到。
- **為什麼需要第 3 步**：數字印得小、離標籤又有一段距離時，整張圖常只讀到其中一兩組（讀到 `107`、`10`，沒有 `5`）。
- **一列要「剛好只有一組日期」才算**：`104 04 15`、`102/09/06`、`104 年 04 月 15 日`，或 7 碼黏在一起的 `1020905`。
  同一列有別的字（例如下一個欄位的值 `A0123456`）、數字少一組或多一組、月日不合理，都不算。
- **找到兩個不同的日期就都不採用。** 一張圖印了兩聯、兩聯的日期相同時算一個。
- **不採用發票上其他的日期。** 樣本裡有一張另外印著訂單時間，比開立日期早一天；這種日期不是開立日期。
- **日期是空白時，期別也是空白。** 電子計算機發票沒有印期別，期別是由開立日期推算的。
- **只用在電子計算機發票。** 手開發票的日期是手寫的，用位置找會把讀錯的字湊成日期（三個引擎在 20 張手開發票上這樣找出 9 個日期，4 個是錯的），所以手開發票仍然用期別把關、裁切重讀。

另外，**沒有印標題的電子計算機發票靠「檢查號碼」欄判斷類型**（手開、收銀機發票沒有這個欄位）。以前這種發票會因為有「買受人註記欄」被當成三聯式發票。

**類型看「由上往下第一個出現的標題」。** 「電子發票」「收銀機」「電子計算機」「三聯式」「二聯式」這些標題都印在發票的最上方，
下面再出現的類型字樣不是標題。2015～2019 年的收銀機發票，紙捲下方預先印著「電子發票　替你對獎」的宣傳方框；
真正的標題「收銀機統一發票」在它上面，先出現，所以不會被當成電子發票。

- 只比較先後，不看標題在照片裡的位置，所以發票的上方或下方還拍到別的文字（例如黏貼憑證的表單）也不受影響。
- 同一行有兩個類型字樣時（「收銀機統一發票（三聯式 收執聯）」），照固定的順序取「收銀機」。
- 「檢查號碼」「註記欄」「扣抵聯」是欄位名稱，不是標題，位置不固定（「第二聯：扣抵聯」常印在最下面）。整張都沒有標題時才用這三個備用線索，不看位置。
- 標題完全沒被讀到、卻讀到宣傳方框時，會被當成電子發票，見[已知限制](#已知限制)。

效果與限制見[電子計算機發票日期修正的效果](#電子計算機發票日期修正的效果)與[已知限制](#已知限制)。

### 接受的檔案格式

`png`、`jpg`、`jpeg`、`bmp`、`tif`、`tiff`、`webp`、`gif`、`pdf`。不接受 HEIC。
檢查的是檔案內容而不是副檔名，把不接受的格式改名成 `.png` 一樣會被拒絕。

- **PDF**：用 pypdfium2 把頁面畫成 300 DPI 的圖再辨識（長邊最多 4000 像素），全程在記憶體。有密碼保護的 PDF 讀不了。
- **GIF** 最多只有 256 色，照片存成 GIF 會失真，辨識結果可能比原圖差。能拿到原始的 JPEG／PNG 就用原始檔。
- 透明背景的圖（PNG、GIF）會先鋪上白底。

### 多頁的檔案只辨識第 1 頁

PDF、GIF 動畫、TIFF 這三種格式一個檔案可以有很多頁。**程式只辨識第 1 頁，第 2 頁以後完全不處理**：不掃條碼、不做 OCR，也不會出現在結果裡。

- 回傳的永遠是一筆結果（一張發票的 5 個欄位），不會每頁各回一筆。
- 第 1 頁不是發票（例如封面、空白頁）時，欄位會是空的，即使後面的頁有發票。
- 一個檔案有多張發票時，請先拆成一頁一個檔案，分開送。

為了不讓後面的頁被默默略過，三種使用方式都會回報總頁數：

| 方式 | 多頁時的表現 |
|---|---|
| 指令列 | 在 stderr 印 `[警告] 檔名：共 N 頁，只辨識第 1 頁`，結果照常輸出 |
| REST API | 回應的 `pages` 是總頁數（一般圖片是 1）。**`pages` 大於 1 就表示有頁面沒被辨識**，HTTP 狀態仍是 200 |
| Demo 網頁 | 圖片下方標示「第 1 頁，共 N 頁」，結果上方顯示提醒 |

## OCR 引擎與合規

| 代號 | 引擎 | 合規 | 哪裡能用 | 說明 |
|---|---|---|---|---|
| `apple` | Apple Vision | 是 | 只有 macOS 本機 | 準確率在合規的引擎裡最高。模型在作業系統裡，不必下載；辨識結果會隨 macOS 版本改變。 |
| `easyocr` | EasyOCR | 是 | macOS、Linux、Docker | 開源。準確率明顯較低。 |
| `paddle` | PaddleOCR | **否** | macOS、Linux、Docker | 中國大陸百度的產品，**政府專案不得使用**，只當對照組。 |

- PaddleOCR 是選用安裝（`requirements-paddle.txt`）。不裝它，其他功能照常運作，引擎清單裡不會出現可用的 `paddle`。
- 引擎能不能用是執行時偵測的。API 的 `GET /api/v1/engines` 與 Demo 網頁的側邊欄會列出每個引擎的狀態與不能用的原因。

> **Docker 裡沒有 Apple Vision。** Docker 容器跑的是 Linux，即使主機是 Mac 也一樣。
> 所以 Docker image 裡合規的引擎只有 EasyOCR。要用 Apple Vision，必須在 Mac 上直接執行（見[本機安裝](#本機安裝)）。

## 快速開始

**在 Mac 上直接執行（可以用 Apple Vision）**

```bash
cd taiwan_invoice_ocr
sh scripts/setup_mac.sh            # 第一次才需要：建立 .venv、安裝套件、下載模型
sh scripts/run_local.sh            # 啟動 REST API + Demo 網頁
```

打開 http://localhost:8501 （Demo 網頁）或 http://localhost:8000/docs （API 文件）。按 `Ctrl+C` 結束。

要連 PaddleOCR 一起裝（三個引擎都能選，展示／對照用）：`sh scripts/setup_mac.sh --paddle`。

**用 Docker 執行（只有 EasyOCR）**

```bash
docker build -t taiwan-invoice-ocr-demo .
docker run --rm -p 8501:8501 -p 8000:8000 taiwan-invoice-ocr-demo
```

## 本機安裝

需要 Python 3.13，全部使用同一個虛擬環境 `.venv`。

```bash
# macOS 沒有 Python 3.13 的話：brew install python@3.13
python3.13 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt          # 核心：條碼、EasyOCR、Apple Vision（僅 macOS）
pip install -r requirements-api.txt      # REST API
pip install -r requirements-ui.txt       # Demo 網頁
pip install -r requirements-dev.txt      # 測試（選用）
pip install -r requirements-paddle.txt   # PaddleOCR（選用，不合規，僅對照）
```

| 檔案 | 內容 |
|---|---|
| `requirements.txt` | easyocr、zxing-cpp、pillow、pypdfium2、numpy、opencv；macOS 上另外安裝 pyobjc-framework-Vision |
| `requirements-api.txt` | fastapi、uvicorn、python-multipart、pydantic-settings |
| `requirements-ui.txt` | streamlit、requests、pillow、pypdfium2（預覽上傳的 PDF） |
| `requirements-paddle.txt` | paddlepaddle（固定 3.2.2）、paddleocr |
| `requirements-dev.txt` | pytest、httpx |

EasyOCR 和 PaddleOCR 第一次使用時會自動下載模型（EasyOCR 到 `~/.EasyOCR`，PaddleOCR 到 `~/.paddlex`）。
想先下載好可以執行 `python scripts/download_models.py`。

> **paddlepaddle 固定在 3.2.2。** 3.3.1 在 x86 的 CPU 上（Windows 11、Ryzen 9 8940HX、Python 3.13 實測）辨識時會出錯：
> `NotImplementedError: ConvertPirAttribute2RuntimeAttribute not support [pir::ArrayAttribute<pir::DoubleAttribute>]`，
> 這是它預設開啟的 oneDNN（MKL-DNN）加速造成的。設環境變數 `PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT=False` 關掉加速可以避開，
> 但 45 張的辨識時間會從約 120 秒變成約 962 秒。3.2.2 開著加速可以正常執行，準確率相同（212/225）。
> 2026-12-30 搭配 paddleocr 3.8.0 重試過，3.3.1 的錯誤還在。
> `requirements-paddle.txt`、`Dockerfile`、`scripts/setup_mac.sh` 三處都固定同一個版本。

離開虛擬環境用 `deactivate`。

### 在 Windows 上安裝

在 Windows 11（Python 3.13.17）實測過：指令列的 `extract` 與 `eval`、測試（`pytest tests`，248 個全過）、REST API（EasyOCR 與 PaddleOCR 同時載入）、Demo 網頁（確認能啟動並連上 API，沒有實際在瀏覽器上傳檔案）。

```powershell
python -m venv .venv              # Python 3.13
.venv\Scripts\activate
pip install -r requirements.txt   # 其餘 requirements 檔同上
python invoice_extract.py extract 發票.jpg --engine easyocr
```

- **沒有 Apple Vision**，指令列的預設引擎不能用，要加 `--engine easyocr` 或 `--engine paddle`。REST API 的預設引擎會自動變成 EasyOCR。
- **`eval` 和 `pytest` 要先設環境變數 `PYTHONUTF8=1`**（PowerShell：`$env:PYTHONUTF8 = '1'`）。`split.json` 和標註檔是 UTF-8，程式讀檔時沒有指定編碼，
  Windows 會用系統的編碼（繁體中文是 cp950）去讀，出現 `UnicodeDecodeError: 'cp950' codec can't decode byte …`。
  `pytest tests` 不設會有 2 個失敗（都在 `tests/test_eval_timing.py`），設了是 248 個全過。這份文件裡 Windows 的數字都是設了之後量的。
- **`scripts/*.sh` 不能直接用**（路徑是 `.venv/bin/python`）。REST API 與 Demo 網頁要開兩個 PowerShell 視窗分別啟動：

  ```powershell
  # 視窗 1：REST API（http://localhost:8000/docs）
  $env:PRELOAD_ENGINES = 'all'
  .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000

  # 視窗 2：Demo 網頁（http://localhost:8501）
  $env:API_URL = 'http://127.0.0.1:8000'
  .venv\Scripts\python.exe -m streamlit run ui/streamlit_app.py --server.port 8501 --server.address 127.0.0.1
  ```
- **智慧型應用程式控制（Smart App Control）會擋掉沒有簽章的執行檔與 DLL**，錯誤訊息是「應用程式控制原則已封鎖此檔案」。實測遇到兩個：
  - `uv` 下載的 Python（`python.exe` 沒有簽章）。改用 python.org 的官方安裝檔（`winget install Python.Python.3.13`）就可以。
  - PaddlePaddle 的 `libpaddle.pyd`：`import paddle` 會失敗，PaddleOCR 完全不能用。EasyOCR／PyTorch 不受影響。
  
  它沒有「只放行某個檔案」的設定，要用 PaddleOCR 只能整個關掉：Windows 安全性 → 應用程式與瀏覽器控制 → 智慧型應用程式控制設定 → 關閉。
  關掉是全系統的；較舊的 Windows 11 版本關掉後要重設 Windows 才能再打開，關之前先看設定頁面上的說明。
- **要用 NVIDIA GPU 跑 EasyOCR**：把 PyTorch 換成 CUDA 版，再設環境變數 `EASYOCR_GPU=1`。RTX 5070 實測可用的是 CUDA 13.0 版（安裝檔約 2 GB）：

  ```powershell
  pip install torch torchvision --index-url https://download.pytorch.org/whl/cu130 --force-reinstall --no-deps
  $env:EASYOCR_GPU = '1'
  ```
- **要用 NVIDIA GPU 跑 PaddleOCR**：GPU 版不在 PyPI 上，要從 Paddle 自己的套件來源安裝，而且不能跟 CPU 版裝在同一個虛擬環境。
  RTX 5070 實測可用的是 CUDA 12.9 版，裝好後 PaddleOCR 會自動使用 GPU：

  ```powershell
  pip install paddlepaddle-gpu==3.2.2 -i https://www.paddlepaddle.org.cn/packages/stable/cu129/
  ```
- **`paddlepaddle-gpu` 不能跟上面那個 CUDA 13.0 版的 PyTorch 裝在同一個虛擬環境。** 兩邊各帶一份不同版本的 cuDNN（檔名都是 `cudnn64_9.dll`），
  裝在一起時 PaddleOCR 會載入失敗（`Error loading … cudnn_cnn64_9.dll`），連單獨使用 PaddleOCR 也一樣，因為 paddleocr 會先載入 PyTorch。
  實測可以的組合是 EasyOCR 用 GPU＋PaddleOCR 用 CPU（同一個環境），或是各用一個環境。
  Docker 裡兩個都用 GPU 的做法是 PyTorch 改裝 CUDA 12.9 版（見 [用 NVIDIA GPU](#用-nvidia-gpu選用)），這個做法在 Windows 上直接執行時沒有試過。

## 指令列

以下指令都在專案資料夾裡、啟用 `.venv` 後執行。

### 擷取發票欄位：`extract`

```bash
# 單張發票，預設用 Apple Vision
python invoice_extract.py extract 發票.jpg

# 多張，或整個資料夾（包含子資料夾）
python invoice_extract.py extract 發票1.jpg 發票2.png
python invoice_extract.py extract 統一發票Samples/二聯式發票/

# 換引擎：apple（預設）、easyocr、paddle
python invoice_extract.py extract 發票.jpg --engine easyocr

# 結果另外存成 JSON 檔
python invoice_extract.py extract 資料夾/ --json result.json
```

結果以 JSON 印在標準輸出（stdout），時間印在標準錯誤（stderr），所以用 `> result.json` 轉存時只會存到 JSON：

```
[時間] 套件載入：0.06 秒
[時間] 模型載入（apple）：0.29 秒
[時間] 收銀機統一發票5.png：條碼 0.02｜OCR 0.38｜規則 0.00｜辨識擷取合計 0.40 秒
[時間] apple｜模型載入 0.29 秒｜辨識擷取 1 張共 0.40 秒，平均每張 0.40 秒（條碼 0.02、OCR 0.38、規則 0.00）
{
  "統一發票Samples/收銀機統一發票/收銀機統一發票5.png": {
    "invoiceType": "收銀機統一發票",
    "invoiceNumber": "QD-18948547",
    "invoicePeriod": "10212",
    "invoiceDate": "2013-12-05",
    "sellerBan": "31937799",
    "source": "ocr"
  }
}
```

### 計算準確率：`eval`

跟標註答案比對，列出各引擎的準確率和每一筆錯誤。

```bash
# 驗證集（預設），這台機器上可用的引擎都跑
python invoice_extract.py eval 統一發票Samples

# 指定範圍：train（研究集）、test（驗證集）、all（全部）
python invoice_extract.py eval 統一發票Samples --split all

# 只看一個引擎
python invoice_extract.py eval 統一發票Samples --engine apple

# 只看總分，不列錯誤明細
python invoice_extract.py eval 統一發票Samples -q

# 使用快取（反覆調整規則時用，第二次起不必重新辨識）
python invoice_extract.py eval 統一發票Samples --cache
```

比對方式是字串完全相同才算對。答案是空字串時，程式也輸出空字串才算對。

輸出範例（每個引擎一段）：

```
[時間] apple｜模型載入 0.63 秒｜辨識擷取 22 張共 11.20 秒，平均每張 0.51 秒（條碼 1.84、OCR 9.33、規則 0.03）
[時間] apple｜各類型小計：
[時間]   三聯式發票             2 張共     1.12 秒，平均每張 0.56 秒（條碼 0.05、OCR 1.06、規則 0.01）
[時間]   二聯式發票             7 張共     4.21 秒，平均每張 0.60 秒（條碼 0.29、OCR 3.90、規則 0.02）
[時間]   收銀機統一發票         5 張共     2.50 秒，平均每張 0.50 秒（條碼 0.48、OCR 2.02、規則 0.00）
[時間]   電子計算機統一發票     3 張共     1.80 秒，平均每張 0.60 秒（條碼 0.22、OCR 1.57、規則 0.01）
[時間]   電子發票               5 張共     1.57 秒，平均每張 0.31 秒（條碼 0.80、OCR 0.77、規則 0.00）

##### apple｜test｜22 張｜整張全對 12/22 = 54.5%｜全部欄位 95/110 = 86.4%
  類型                整張全對       invoiceType    invoiceNumber  invoicePeriod  invoiceDate    sellerBan
  三聯式發票          1/2  50%       2/2 100%       2/2 100%       2/2 100%       1/2  50%       1/2  50%
  二聯式發票          4/7  57%       7/7 100%       7/7 100%       6/7  86%       4/7  57%       7/7 100%
  …
  合計                12/22  55%     22/22 100%     20/22  91%     18/22  82%     14/22  64%     21/22  95%
  錯誤明細：
  三聯式發票5         invoiceDate    辨識=（空）            答案=2013-10-01
  …
```

- **整張全對**：以張為單位，5 個欄位都對才算對。
- **各欄位**：該欄位答對的張數。
- **全部欄位**：所有欄位合計，一張圖算 5 個欄位。
- **時間**：每個引擎先印一行總計，接著是各發票類型的小計。每一行都有張數、合計、平均每張，以及條碼、OCR、規則各花了多少秒。
  各類型加起來等於總計；模型載入只發生一次，不分類型。讀不了的圖沒有時間，不算在裡面。
- 準確率和時間的類型都是依標註答案分組，不是依程式判斷的類型。
- 時間印在 stderr，準確率印在 stdout。要一起存成檔案，用 `python invoice_extract.py eval 統一發票Samples > 結果.txt 2>&1`。

### 看 OCR 原始文字：`dump`

某個欄位抓錯時，用來確認是 OCR 讀錯，還是規則沒涵蓋。

```bash
python invoice_extract.py dump 發票.jpg                    # Apple Vision
python invoice_extract.py dump 發票.jpg --engine easyocr
python invoice_extract.py dump 發票.jpg --engine barcode   # 看條碼掃到什麼
```

每一行是一個文字框：`[信心值] (左上座標)-(右下座標) 文字`。

### 快取（`--cache`）

- **預設不使用**，每次都重新辨識，不會在磁碟上留下任何東西。
- 三個指令都可以加 `--cache`：辨識結果存到 `.ocr_cache/`，同一張圖、同一個引擎下次直接讀取。
- `.ocr_cache/` 會永久保留每張圖的 OCR 文字（含買受人、統編等），只適合研究規則時用。清掉就 `rm -rf .ocr_cache`。
- REST API 不會使用快取，也沒有開關可以打開。

### 單獨執行各支 OCR 程式

每支程式都可以單獨執行，並會印出模型載入與辨識的時間。用 `--help` 查看所有選項。

| 程式 | 用途 | 範例 |
|---|---|---|
| `apple_ocr.py` | Apple Vision 文字辨識（僅 macOS） | `python apple_ocr.py 圖片.jpg` |
| `ocr.py` | EasyOCR 文字辨識（可加 `--barcode`、`--max-side`） | `python ocr.py 圖片.jpg --max-side 1600` |
| `paddle_ocr.py` | PaddleOCR 文字辨識（不合規，僅對照） | `python paddle_ocr.py 圖片.jpg --max-side 2000` |
| `scan_barcode.py` | 一維條碼與 QR Code 掃描 | `python scan_barcode.py 圖片.jpg` |
| `paddle_vl.py` | PaddleOCR-VL 文件解析，輸出 Markdown（不合規） | `python paddle_vl.py 文件.png` |

三支 OCR 程式共用的選項：`--json 檔案`（存成 JSON）、`--annotate 資料夾`（輸出畫上辨識框的圖）、`--merge-lines`（同一行的文字合併）、`--order raw`（保留引擎原始順序）。

輸出範例：

```
[時間] 模型載入：0.00 秒（Apple Vision 由系統提供，不需載入模型檔）

=== samples/test.png ===
  1. [1.00] 歡迎使用文字辨識
  2. [0.50] Hello EasyOCR 2026
  3. [0.50] 台北市信義區 電話 02-1234-5678
[時間] 辨識：0.14 秒

[時間] 模型載入 0.00 秒｜辨識 1 張共 0.14 秒（平均每張 0.14 秒）
```

## REST API

### 啟動

```bash
uvicorn app.main:app --port 8000
```

- API 文件（Swagger UI）：http://localhost:8000/docs
- 啟動時會預先載入預設引擎的模型，載入時間寫在 log：`模型載入完成：apple，0.26 秒`
- Log 寫在終端機與 `logs/app.log`（見 [Log](#log)）。
- 模型放在服務的行程裡，只載入一次，所有請求共用。

共有 3 個端點：

| 端點 | 用途 |
|---|---|
| `POST /api/v1/invoice-ocr` | 上傳發票圖片，回傳欄位與時間 |
| `GET /api/v1/engines` | 列出 OCR 引擎的狀態 |
| `GET /health` | 健康檢查 |

### `GET /health`

```bash
curl http://localhost:8000/health
# {"status":"ok"}
```

沒有可用的引擎，或啟動時模型載入失敗，回傳 503。

### `GET /api/v1/engines`

```bash
curl http://localhost:8000/api/v1/engines
```

```json
{
  "default_engine": "apple",
  "engines": [
    {
      "name": "apple",
      "label": "Apple Vision",
      "available": true,
      "unavailable_reason": "",
      "compliant": true,
      "note": "macOS 內建，只能在 macOS 上直接執行；Docker 容器裡是 Linux，無法使用。",
      "loaded": true,
      "model_load_s": 0.259
    },
    {
      "name": "easyocr",
      "label": "EasyOCR",
      "available": true,
      "unavailable_reason": "",
      "compliant": true,
      "note": "開源（Jaided AI），可在 Docker 裡執行；準確率明顯低於其他兩個。",
      "loaded": false,
      "model_load_s": null
    }
  ],
  "accepted_formats": ["bmp", "gif", "jpeg", "jpg", "pdf", "png", "tif", "tiff", "webp"],
  "max_upload_mb": 20
}
```

### `POST /api/v1/invoice-ocr`

上傳一張發票圖片（`multipart/form-data`）。

| 欄位 | 必填 | 說明 |
|---|---|---|
| `file` | 是 | 發票圖片或 PDF。接受 png、jpg、jpeg、bmp、tif、tiff、webp、gif、pdf，上限 20 MB。多頁的檔案只辨識第 1 頁 |
| `engine` | 否 | `apple`、`easyocr`、`paddle`。不填就用預設引擎 |

```bash
curl -F "file=@發票.jpg" -F "engine=apple" http://localhost:8000/api/v1/invoice-ocr
```

```json
{
  "filename": "發票.jpg",
  "engine": "apple",
  "pages": 1,
  "result": {
    "invoiceType": "收銀機統一發票",
    "invoiceNumber": "QD-18948547",
    "invoicePeriod": "10212",
    "invoiceDate": "2013-12-05",
    "sellerBan": "31937799",
    "source": "ocr"
  },
  "timing": {
    "model_load_s": 0.0,
    "barcode_s": 0.015,
    "ocr_s": 0.383,
    "rules_s": 0.002,
    "total_s": 0.4
  },
  "engine_model_load_s": 0.259,
  "processing_time_s": 0.407
}
```

| 欄位 | 說明 |
|---|---|
| `pages` | 檔案的總頁數。一般圖片是 1。**大於 1 時（多頁 PDF、GIF 動畫、多頁 TIFF）只有第 1 頁被辨識**，`result` 是第 1 頁的結果，其他頁沒有處理。呼叫端應該檢查這個值，見[多頁的檔案](#多頁的檔案只辨識第-1-頁) |
| `result` | 發票欄位，格式與指令列的輸出相同 |
| `timing.model_load_s` | **這次請求**花在載入模型的時間。模型已載入就是 0 |
| `timing.barcode_s` | 條碼掃描 |
| `timing.ocr_s` | OCR 辨識（整張圖，加上裁切的號碼、日期小圖） |
| `timing.rules_s` | 規則擷取與裁切前處理 |
| `timing.total_s` | 以上合計 |
| `engine_model_load_s` | 這個引擎的模型當初載入花的時間；還沒載入過是 `null` |
| `processing_time_s` | 整個請求的處理時間（含讀取上傳內容與解碼圖片） |

Python 呼叫範例：

```python
import requests

with open("發票.jpg", "rb") as f:
    resp = requests.post("http://localhost:8000/api/v1/invoice-ocr",
                         files={"file": f}, data={"engine": "apple"})
print(resp.json()["result"])
```

### 錯誤處理

所有錯誤回傳統一格式：

```json
{"error": {"code": "UNSUPPORTED_FORMAT", "message": "描述錯誤的訊息"}}
```

| 情境 | HTTP Status | `code` |
|---|---|---|
| 沒有附檔案、檔案是空的、引擎代號不存在 | 422 | `INVALID_INPUT` |
| 檔案不是接受的格式，或 PDF 損壞／有密碼 | 415 | `UNSUPPORTED_FORMAT` |
| 檔案超過大小上限 | 413 | `FILE_TOO_LARGE` |
| 指定的引擎在這台機器上不能用（例如 Docker 裡指定 `apple`） | 400 | `ENGINE_UNAVAILABLE` |
| 沒有任何可用的引擎，或模型載入失敗 | 503 | `NO_ENGINE`／`MODEL_NOT_READY` |
| 未預期的錯誤 | 500 | `INTERNAL_ERROR` |

### Log

REST API 的 log 同時輸出到兩個地方，每筆是一行 JSON：

- **終端機（stdout）**：用 Docker 時就是 `docker logs 容器名稱` 看到的內容。
- **log 檔**：`logs/app.log`（Docker 裡是 `/app/logs/app.log`）。每日午夜換檔，單檔超過 20 MB 也換檔，保留最近 30 個歷史檔，檔名像 `app.log.2026-12-03`。

記錄的內容：

| 事件 | `message` | 附帶的欄位 |
|---|---|---|
| 服務啟動 | `Application starting up…`、`Application ready…` | 預設引擎 |
| 模型載入 | `模型載入完成：apple，0.28 秒` | `engine`、`model_load_s` |
| 每次辨識 | `invoice-ocr completed` | `engine`、`source`、`empty_fields`（幾個欄位是空的）、`image_bytes`、各階段時間 |
| 每個請求 | `request completed` | `method`、`path`、`status_code`、`processing_time_ms`、`content_length` |
| 未預期的錯誤 | `Unhandled exception` | `exception`（完整的錯誤堆疊） |

```json
{"timestamp": "2026-12-03T16:52:35.025+08:00", "level": "INFO", "logger": "app", "message": "invoice-ocr completed", "engine": "apple", "source": "ocr", "empty_fields": 0, "image_bytes": 657528, "model_load_s": 0.0, "barcode_s": 0.017, "ocr_s": 0.349, "rules_s": 0.003, "total_s": 0.369}
{"timestamp": "2026-12-03T16:52:35.026+08:00", "level": "INFO", "logger": "app", "message": "request completed", "method": "POST", "path": "/api/v1/invoice-ocr", "status_code": 200, "processing_time_ms": 380.46, "content_length": "657743"}
```

**不記錄**：圖片內容、上傳的檔名、辨識出來的文字、發票欄位的值（號碼、統編、日期等）。

- 只想輸出到終端機、不寫檔：`LOG_TO_FILE=false`
- 換資料夾：`LOG_DIR=/path/to/logs`
- Docker 要把 log 檔留在主機上，啟動時掛載資料夾：`docker run -v ./logs:/app/logs …`（docker compose 已經設好）。沒有掛載的話，log 檔會隨容器刪除而消失。
- 指令列（`invoice_extract.py` 等）不寫 log 檔，訊息只印在終端機。
- Demo 網頁（Streamlit）本身不寫 log 檔；辨識都是透過 API，所以紀錄在 API 的 log 裡。

## Demo 網頁

```bash
# 先啟動 API，再啟動網頁（兩個終端機）
uvicorn app.main:app --port 8000
streamlit run ui/streamlit_app.py

# 或用一個指令同時啟動兩者
sh scripts/run_local.sh
```

打開 http://localhost:8501 。

- **選擇引擎**：左側選單列出這台機器上可用的引擎。不合規的引擎會標示出來。
- **上傳檔案**：只能選接受的格式（png、jpg、jpeg、bmp、tif、tiff、webp、gif、pdf），頁面上有說明；一次一個檔案，上限 20 MB。多頁的 PDF 只辨識並顯示第 1 頁，頁面會提醒。
- **顯示內容**：左邊是上傳的圖片，右邊是擷取結果的 JSON（可下載）、資料來源，以及模型載入與辨識擷取花的時間。
- **引擎狀態**：側邊欄顯示每個引擎的模型載入了沒、載入花了多久。

**模型只載入一次。** 網頁本身不載入模型，它只是把圖片用 HTTP 送給 REST API。模型在 API 的行程裡，
網頁重新整理、換圖片、開多個分頁、多人同時使用，都共用同一份模型。
同一張圖配同一個引擎的結果會留在頁面上，畫面重繪時不會重新辨識。

API 不在 `http://localhost:8000` 時，用環境變數指定：`API_URL=http://主機:埠 streamlit run ui/streamlit_app.py`。

## Docker

一個 `Dockerfile`，兩個 image：

| image | 建置指令 | 內容 | 埠 | 大小 |
|---|---|---|---|---|
| Demo（API + 網頁） | `docker build -t taiwan-invoice-ocr-demo .` | REST API 與 Streamlit 網頁在同一個容器 | 8501、8000 | 約 3.2 GB |
| Demo + PaddleOCR | `docker build --build-arg WITH_PADDLE=1 -t taiwan-invoice-ocr-demo:paddle .` | 同上，多了 PaddleOCR（不合規，僅對照／展示） | 8501、8000 | 約 4.5 GB |
| 只有 REST API | `docker build --target api -t taiwan-invoice-ocr-api .` | 只有 REST API | 8000 | 約 2.8 GB |

- 基底是 `python:3.13-slim`。
- 模型在建置時下載並存進 image，執行時不需要連網。
- 第一次建置要下載 PyTorch 與模型，約需 10 分鐘（視網路而定）。
- **容器裡沒有 Apple Vision**，預設可用的引擎只有 EasyOCR。

### 建置與執行

```bash
# Demo
docker build -t taiwan-invoice-ocr-demo .
docker run --rm -p 8501:8501 -p 8000:8000 taiwan-invoice-ocr-demo
# 網頁 http://localhost:8501 　API 文件 http://localhost:8000/docs

# 只有 REST API
docker build --target api -t taiwan-invoice-ocr-api .
docker run --rm -p 8000:8000 taiwan-invoice-ocr-api
```

容器啟動時會先載入模型，看到下面的訊息就可以用了：

```
REST API 已就緒：http://localhost:8000/docs
Demo 網頁：http://localhost:8501
```

要保留 log 檔就加上 `-v ./logs:/app/logs`：

```bash
docker run --rm -p 8501:8501 -p 8000:8000 -v ./logs:/app/logs taiwan-invoice-ocr-demo
```

停止容器按 `Ctrl+C`。

或用 docker compose：

```bash
docker compose up --build                       # Demo
docker compose --profile api up --build api     # 只有 REST API
```

### 搬到另一台 Mac

另一台 Mac 要先安裝並啟動 Docker Desktop 或 OrbStack。

**做法一：在另一台 Mac 上建置。** 把專案資料夾複製過去，執行上面的 `docker build`。
不必複製 `.venv`、`.ocr_cache`、`統一發票Samples`，它們不會進 image。

**做法二：匯出 image 檔，另一台不必建置也不必連網。**

```bash
# 這台
docker save taiwan-invoice-ocr-demo | gzip > taiwan-invoice-ocr-demo.tar.gz

# 另一台
docker load < taiwan-invoice-ocr-demo.tar.gz
docker run --rm -p 8501:8501 -p 8000:8000 taiwan-invoice-ocr-demo
```

兩台 Mac 的處理器要同一種。Apple Silicon（M 系列）建出來的是 `linux/arm64` 的 image，在 Intel Mac 上不能直接用。
要給 Intel Mac 用，建置時加 `--platform linux/amd64`（這個組合沒有實際測試過）：

```bash
docker buildx build --platform linux/amd64 -t taiwan-invoice-ocr-demo:amd64 --load .
```

### 另一台 Mac 要用 Apple Vision：不經過 Docker，直接啟動

Docker 容器裡沒有 Apple Vision，沒有設定可以繞過。要在另一台 Mac 展示 Apple Vision（或三個引擎一起比較），做法是直接啟動：

1. 那台 Mac 先裝好 Python 3.13：`brew install python@3.13`
2. 把專案資料夾複製過去。不必複製 `.venv`（虛擬環境不能搬，要在那台重建）、`.ocr_cache`。
3. 在專案資料夾裡執行：

```bash
sh scripts/setup_mac.sh --paddle   # 不要 PaddleOCR 就拿掉 --paddle
sh scripts/run_local.sh
```

安裝時需要連網（下載套件與模型）。裝好之後啟動不需要連網。

### 直接啟動和用 Docker 啟動的差別

| | 直接啟動 | Docker |
|---|---|---|
| Apple Vision | 有 | 沒有 |
| EasyOCR | 有 | 有 |
| PaddleOCR | 加 `--paddle` 才有 | 用 `WITH_PADDLE=1` 建置才有 |
| 那台 Mac 要準備 | Python 3.13；安裝時連網 | Docker Desktop 或 OrbStack |

### 加入 PaddleOCR（不合規，僅對照）

預設的 image **不含** PaddleOCR。要當對照組時在建置時加參數：

```bash
docker build --build-arg WITH_PADDLE=1 -t taiwan-invoice-ocr-demo:paddle .
docker run --rm -p 8501:8501 -p 8000:8000 taiwan-invoice-ocr-demo:paddle
```

這個 image 含有中國大陸的產品，不能用在政府專案的正式環境。

### 用 NVIDIA GPU（選用）

預設的 image 只用 CPU。主機是 x86、有 NVIDIA 顯示卡時，可以建置 GPU 版（Mac 不能用）。用 `WITH_GPU` 決定哪個引擎用 GPU：

| `WITH_GPU` | EasyOCR | PaddleOCR（要加 `WITH_PADDLE=1`） | 說明 |
|---|---|---|---|
| `0`（預設） | CPU | CPU | |
| `easyocr` | GPU | CPU | 裝 CUDA 13.0 版的 PyTorch |
| `paddle` | CPU | GPU | 裝 CUDA 12.9 版的 `paddlepaddle-gpu`。一定要同時加 `WITH_PADDLE=1` |
| `all` | GPU | GPU | 兩個都裝，PyTorch 改用 CUDA 12.9 版（2.9.0）。一定要同時加 `WITH_PADDLE=1` |

```bash
# EasyOCR 用 GPU
docker build --build-arg WITH_GPU=easyocr -t taiwan-invoice-ocr-demo:gpu .
docker run --rm --gpus all -p 8501:8501 -p 8000:8000 taiwan-invoice-ocr-demo:gpu

# PaddleOCR 用 GPU／兩個都用 GPU
docker build --build-arg WITH_GPU=paddle --build-arg WITH_PADDLE=1 -t taiwan-invoice-ocr-demo:gpu .
docker build --build-arg WITH_GPU=all    --build-arg WITH_PADDLE=1 -t taiwan-invoice-ocr-demo:gpu .

# 或用 docker compose（疊上 GPU 的設定檔；WITH_GPU 不設就是 easyocr）
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up --build
```

- 要連 PaddleOCR 一起裝：`docker build` 多加 `--build-arg WITH_PADDLE=1`；`docker compose` 則是先設環境變數 `WITH_PADDLE=1`
  （macOS／Linux 寫在指令前面：`WITH_PADDLE=1 docker compose …`；PowerShell 先執行 `$env:WITH_PADDLE = '1'`）。`WITH_GPU` 也是同樣的寫法。
- 主機要有 NVIDIA 驅動程式；Linux 另外要安裝 NVIDIA Container Toolkit，Windows 用 Docker Desktop（WSL2）。
- image 裡 `EASYOCR_GPU` 設成 `auto`：裝的是 CUDA 版 PyTorch 而且執行時看得到顯示卡，EasyOCR 才用 GPU。執行時忘了加 `--gpus all` 會退回用 CPU。
  PaddleOCR 裝的是 GPU 版時，偵測到顯示卡會自動使用。
- 模型會佔用顯示卡的記憶體，行程結束才釋放。

**實測**（Windows 11＋Docker Desktop／WSL2、Ryzen 9 8940HX、RTX 5070 Laptop 8 GB，2026-12-30）。四種都用 `--target api --build-arg WITH_PADDLE=1` 建置，
把樣本資料夾掛進容器執行 `invoice_extract.py eval`，全部 45 張，一次只跑一個引擎，每種各跑兩次（`0` 跑了四次）；表中的範圍是各次的時間。
`all` 那一列是兩個引擎在同一個行程裡依序跑（`--engine all`）。容器沒有設記憶體上限；WSL 虛擬機的上限設成 8 GB（原因見下方，`0` 的四次裡有兩次是設上限之前量的）。

| `WITH_GPU` | EasyOCR 45 張 | PaddleOCR 45 張 | 顯示卡記憶體尖峰 | image 大小（各層合計／`docker images` 顯示） |
|---|---|---|---|---|
| `0` | CPU，336～388 秒 | CPU，96～121 秒 | — | 約 3.7 GB／5.01 GB |
| `easyocr` | GPU，92～97 秒 | CPU，93～94 秒 | 約 5.5 GB | 約 8.4 GB／12.5 GB |
| `paddle` | CPU，360～379 秒 | GPU，34～39 秒 | 約 3.4 GB | 約 11.0 GB／17.1 GB |
| `all`（兩個引擎在同一個行程） | GPU，119～120 秒 | GPU，36～38 秒 | 約 7.9 GB | 約 13.1 GB／20.5 GB |

- **準確率跟直接執行幾乎相同，同一個 image 每次的結果也都相同。** PaddleOCR 四種都是 212/225，錯誤明細跟直接在 Windows 上執行逐筆相同。
  EasyOCR 用 GPU 的 `easyocr` 是 140/225，也跟直接執行逐筆相同；用 CPU 的 `0`、`paddle` 是 140/225（直接在 Windows 上用 CPU 是 138/225，差 2 個欄位）；
  `all` 是 141/225，它裝的 PyTorch 版本不同。直接執行的數字見[速度對照](#速度對照macbook-pro-m5-與一台-windows-筆電僅供參考)。
- **`all` 幾乎用滿 8 GB 的顯示卡記憶體**（尖峰 7870 MiB，顯示卡是 8151 MiB），沒有餘裕。同一個 image 裡兩個引擎分開跑，尖峰是 EasyOCR 6.1 GB、PaddleOCR 3.1 GB。
  顯示卡記憶體不到 12 GB 時，建議用 `easyocr` 或 `paddle`。
- **`all` 的 EasyOCR 比 `easyocr` 慢約兩成半**（119～120 秒對 92～97 秒）。在 `all` 的 image 裡單獨跑也是 118 秒，所以不是兩個引擎共用顯示卡造成的；
  推測是 PyTorch 版本的差別（`all` 是 2.9.0＋CUDA 12.9，`easyocr` 是 2.14.1＋CUDA 13.0）。
  PaddleOCR 在同一個行程裡是 36～38 秒，跟單獨跑（38 秒）、`paddle`（34～39 秒）差不多；41 張時量到過「同一個行程裡慢將近一倍」，這次沒有出現。
- **CPU 的時間每次有一到三成的出入**（`0` 的四次：EasyOCR 是 336、355、356、388 秒，PaddleOCR 是 96、97、111、121 秒），GPU 的時間比較穩定。
  41 張時量到過差一倍以上的情況（EasyOCR 385 秒與 590 秒），這次沒有出現，原因沒有查清。
- **用 CPU 時，容器裡不比直接在 Windows 上執行慢**：EasyOCR 是 336～388 秒對 434～443 秒，PaddleOCR 是 93～121 秒對 119～123 秒。
  用 GPU 時 EasyOCR 差不多（92～97 秒對 101 秒），PaddleOCR 在容器裡慢一些（34～39 秒對 28～32 秒）。
- **建置 GPU 版時要留意 WSL 虛擬機占用的記憶體。** WSL 預設可以用到實體記憶體的一半（這台約 15 GB），建置 `easyocr` 時虛擬機占到 12.7 GB，
  加上同時開著的瀏覽器等程式，這台 31 GB 的機器可用記憶體掉到 4 GB 以下。在 `%UserProfile%\.wslconfig` 寫入下面兩行、重新啟動 Docker Desktop 之後沒有再發生；
  四種的建置和量測在 8 GB 的上限內都能完成。

  ```ini
  [wsl2]
  memory=8GB
  ```
- **建置時間**（沒有快取、包含下載，跟網路速度有關）：`0` 約 4 分鐘，`paddle` 約 15 分鐘，`all` 約 19 分鐘；`easyocr` 中途重來過，沒有量到完整的一次。
- **顯示卡記憶體尖峰**是在主機上用 `nvidia-smi` 每 0.5 秒記錄一次的最大值，包含桌面本來就占用的部分（量的時候是 0～0.2 GB）。
- **GPU 版的 image 很大**，大部分是 NVIDIA 的 CUDA 套件（約 4.5 GB）和 `paddlepaddle-gpu` 本身（約 3.1 GB）。`docker images` 顯示的數字比各層合計大，是 Docker Desktop 的儲存方式造成的。
- **`all` 的 `pip check` 會有警告**：`paddlepaddle-gpu` 指定的 CUDA 套件版本（例如 cuDNN 9.9.0.52）跟 PyTorch 2.9.0 要的（cuDNN 9.10.2.21）不同，image 裡裝的是 PyTorch 要的那一份。
  實測 PaddleOCR 用這一份可以正常執行，但這不是 Paddle 官方支援的組合。
- **建置時的兩個限制**（Dockerfile 已經處理，改 Dockerfile 時要留意）：
  - `paddlepaddle-gpu` 沒有顯示卡驅動程式就無法載入（`libcuda.so.1`），而 build 的時候沒有顯示卡。所以模型是在另一個階段用 CPU 版下載，再複製過來。
  - CUDA 13.0 版的 PyTorch 和 CUDA 12.9 版的 `paddlepaddle-gpu` 不能裝在一起：兩套 CUDA 套件會互相覆蓋檔案，PyTorch 會載入失敗（`undefined symbol: ncclCommResume`）。
- **沒有測過的**：`demo` 這個 target 的 GPU 版（上面測的都是 `api`）、`docker-compose.gpu.yml`、以及 `docker-compose.yml` 的 4 GB 記憶體上限對 GPU 版夠不夠用。

### 容器的設定

用 `-e` 設定環境變數，例如 `docker run -e PRELOAD_ENGINES=all …`。可用的變數見[環境變數](#環境變數)。

> **測試環境**：這一節的記憶體與速度數字，都是在同一台 Mac 上量的——Apple M5（10 核心）、32 GB 記憶體、Docker Desktop（分配 10 核心、約 7.75 GB），容器是 arm64 的 Linux，跑在 Docker Desktop 的虛擬機裡。

- **記憶體**：要看辨識時的尖峰，不能只看閒置。圖越大尖峰越高。下表是容器裡「一個行程、只載入一個引擎」的實測數字與建議值：

  | 只載入這個引擎 | 模型載入後（閒置） | 辨識小圖（691×447）的尖峰 | 辨識手機照片（3024×4032）的尖峰 | 建議給容器的記憶體 |
  |---|---|---|---|---|
  | EasyOCR（縮到 1600，預設） | 約 1.0 GB | 約 1.3 GB | 約 3.3 GB | **4 GB** |
  | PaddleOCR（縮到 2000，預設） | 約 0.8 GB | 約 1.0 GB | 約 3.0 GB | **4 GB** |
  | Apple Vision（Mac 直接執行，不經過 Docker） | 約 0.14 GB | 約 0.2 GB | 約 0.45 GB | 不適用；行程本身約 1 GB 就夠 |

  - **4 GB 是實測過的**：把容器的記憶體上限設成 4 GB（`docker run -m 4g`），兩個引擎各自辨識兩張手機原尺寸的照片都正常完成。
    上限設成 3 GB 時，EasyOCR 會在辨識途中被系統強制結束；PaddleOCR 勉強通過（尖峰 2.99 GB），沒有餘裕。
  - **EasyOCR 不縮圖（`EASYOCR_MAX_SIDE=0`）時尖峰約 5.9 GB**，要給 8 GB。
  - **「只載入一個引擎」是指行程裡只有那一個模型。** 含 PaddleOCR 的 image 裡兩個引擎都有，啟動時用 `PRELOAD_ENGINES` 決定載入哪些；
    沒有預先載入的引擎，第一次被呼叫時才會載入。
  - **兩個引擎都載入時**（Demo image 的預設），要再加上另一個引擎的閒置用量：建議 6 GB。兩個引擎同時各辨識一張大圖時尖峰會疊加，建議 8 GB。
    這兩個數字是用上表推估的，沒有實測。
  - 辨識完之後記憶體會還給系統，回到接近閒置的數字。
  - 記憶體不夠時，行程會在辨識大圖的途中被系統強制結束（結束碼 137），表現是請求沒有回應、容器停止。
  - 用 `WORKERS` 開多個行程時，每個行程各有一份模型和各自的尖峰，總量要乘上行程數。
  - 這些是 ARM 版 Linux 容器的數字；Intel／AMD 伺服器用的運算庫不同，要在實際的機器上量。
- **image 的內容**：`.dockerignore` 用白名單，只放行程式碼與 requirements。發票樣本、快取、虛擬環境都不會被打包。
- **速度**：容器裡比在 Mac 上直接執行慢很多。調整執行緒數（`OMP_NUM_THREADS`）沒有改善。

  | 引擎 | Mac 直接執行 | 容器裡 |
  |---|---|---|
  | EasyOCR，小圖（411×783） | 約 4 秒 | 約 11～12 秒 |
  | EasyOCR，手機照片 | 約 5～17 秒 | 約 20 秒 |
  | PaddleOCR，每張 | 約 7 秒 | 約 22～40 秒 |
  | Apple Vision，每張 | 約 0.5～1 秒 | 無法使用 |
- **容器裡的 `/tmp`**：PyTorch 執行時會在 `/tmp` 建立自己的工作檔（`perf-*.map`、`torchinductor_root/`），內容是它的執行期資訊，不是圖片或辨識結果。

## 對外開放（Cloudflare Tunnel）

三個引擎都要能選，就得在 Mac 上直接啟動（`sh scripts/run_local.sh`），不能用 Docker。
直接啟動的服務一樣可以用 `cloudflared` 把外面的請求導進來，因為 `cloudflared` 只是把流量轉給本機的埠，不在乎服務是不是跑在 Docker 裡。

```bash
brew install cloudflared

# 終端機 1：啟動服務
sh scripts/run_local.sh

# 終端機 2：開通道。只開 Demo 網頁（8501）就夠了
cloudflared tunnel --url http://localhost:8501
```

`cloudflared` 會印出一個 `https://隨機字串.trycloudflare.com` 的網址，把它給對方就能開 Demo 網頁。

- **只需要開 8501。** 網頁是在伺服器這一端呼叫 API（`localhost:8000`），瀏覽器不會直接連 API。
- 也要讓外面直接呼叫 REST API 的話，另開一條：`cloudflared tunnel --url http://localhost:8000`。
- 這個組合**沒有實際測試過**（這台機器沒有安裝 `cloudflared`）。Streamlit 的頁面更新走 WebSocket，Cloudflare Tunnel 支援，一般可以直接用。

開通道之前要知道的事：

- **服務沒有認證。** 知道網址的人都能上傳圖片、使用辨識。臨時通道的網址是隨機的，但不是密碼。展示完就把 `cloudflared` 關掉（`Ctrl+C`），網址立刻失效。
- **圖片會經過 Cloudflare 的網路**才到你的 Mac。展示時建議用不含敏感資料的發票。
- 要長期開放、限制誰能進來，要改用有帳號的具名通道（named tunnel）加上 Cloudflare Access，這裡沒有設定。
- Mac 休眠時服務會中斷，展示期間要讓它保持喚醒。

## 時間的量測方式

三種使用方式都會顯示兩種時間：

| 時間 | 意思 | 指令列 | REST API | Demo 網頁 |
|---|---|---|---|---|
| 模型載入 | 把 OCR 模型讀進記憶體，一個行程只發生一次 | `[時間] 模型載入…` | 啟動 log；回應的 `timing.model_load_s`、`engine_model_load_s` | 側邊欄「引擎狀態」；結果下方「模型載入」 |
| 辨識擷取 | 條碼掃描 + OCR + 規則，每張圖都會發生 | `[時間] 檔名：…合計 x 秒` | 回應的 `timing` | 結果下方「辨識擷取」與分項表 |

- **Apple Vision 沒有模型檔要載入**，模型在作業系統裡。`invoice_extract.py` 與 REST API 量的「載入」是讓系統初始化的一次暖機辨識，通常不到 1 秒。
- **電子發票的 QR Code 解得出來時不會用到 OCR**。如果模型還沒載入，那次請求也不會去載入，`model_load_s` 是 0。
- **指令列每次執行都是新的行程**，所以每次都要載入模型。REST API 是常駐的，只在啟動時（或引擎第一次被用到時）載入。
- 指令列另外有一行「套件載入」，是 Python 匯入影像處理套件的時間，跟 OCR 模型無關。
- `eval` 指令除了全部圖片的總計，還會印出各發票類型的小計（見[計算準確率](#計算準確率eval)）。逐張的時間只有 `extract` 指令會印。
- 新環境第一次執行會特別慢（Python 要先編譯套件），第二次起才是正常的時間。

## 資料處理與暫存檔

REST API 與指令列（沒加 `--cache` 時）的辨識流程：

```
上傳的檔案內容（bytes）
  → 解碼成圖片物件（記憶體）
  → 條碼掃描、OCR 引擎（同一個行程裡直接呼叫，傳的是記憶體裡的圖片物件）
  → 裁切的發票號碼、開立日期小圖（記憶體）→ 再 OCR
  → 規則擷取 → JSON
```

- **不寫快取檔**：REST API 不使用 `.ocr_cache/`。
- **不用暫存檔溝通**：三個 OCR 引擎都是在同一個行程裡以函式呼叫，沒有子行程，也沒有暫存檔。裁切的號碼、日期小圖只存在記憶體。
  Apple Vision 的介面要的是「圖檔內容」，所以交給它之前會把圖片編碼成 PNG，這一步也是在記憶體裡做的。
- **上傳的檔案不落地**：FastAPI 預設會把超過 1 MB 的上傳檔寫到磁碟的暫存檔，這裡把門檻調到跟上傳上限相同，上限以內的檔案都留在記憶體。
- 以上三點有自動化測試（`tests/test_no_files.py`）：把 Python 建立暫存檔、子行程的入口換成「一呼叫就失敗」，再跑一次完整辨識。

**沒有驗證的部分**：這個測試攔截的是 Python 的 `tempfile`、`subprocess` 模組。
OCR 套件（EasyOCR／PyTorch、PaddleOCR、Apple Vision）內部如果用 C/C++ 程式碼直接寫檔，這個測試抓不到。
正式上線前如果要確認，需要用作業系統層級的工具（例如 macOS 的 `fs_usage`、Linux 的 `strace`）觀察實際的檔案寫入。

已經觀察到的一個例子：在 Docker 容器裡，PyTorch 會在 `/tmp` 建立 `perf-*.map` 和 `torchinductor_root/`。
這些是它的執行期資訊（不是圖片或辨識結果），但說明了「套件自己會不會寫檔」不在本專案的控制範圍內。

另外，模型檔本身存在磁碟上（`~/.EasyOCR`、`~/.paddlex`），這是套件的模型，不是發票資料。

## 準確率

45 張樣本，每張 5 個欄位。研究集 23 張用來歸納規則，驗證集 22 張用來驗證。
另外蒐集的 522 張（全部是驗證集）的結果在[下一章](#新驗證集invoicetestdata522-張)。

> 三聯式發票2 是範本（發票號碼 9 碼、統編 `88888888` 不符合檢查碼），不是真的發票，已從 `split.json` 移除，不列入計算。圖片和標註檔仍留在資料夾裡。

> 樣本是分批加入的，最後加入的是 4 張電子計算機發票（3、5 放研究集，4、6 放驗證集）。
> 這一章的數字都是用 45 張重跑的，包含 Windows 那台的[速度對照](#速度對照macbook-pro-m5-與一台-windows-筆電僅供參考)；[Docker 的 GPU 測試](#用-nvidia-gpu選用)也是 45 張。
> 還停在 41 張的只有 [Windows 的安裝說明](#在-windows-上安裝)裡 REST API、Demo 網頁的實測。

> **Apple Vision 的數字是在 macOS 27.3.1 上量的。** 它是系統內建的，辨識結果會隨 macOS 版本改變，
> 見 [macOS 版本對 Apple Vision 的影響](#macos-版本對-apple-vision-的影響)。EasyOCR、PaddleOCR 不受系統版本影響。

有兩種算法：

- **整張全對**：以張為單位，5 個欄位都對才算對。一個欄位錯，整張就算錯。
- **欄位準確率**：以欄位為單位，一張圖算 5 個欄位。

### 總表

| 引擎 | 算法 | 研究集（23 張） | 驗證集（22 張） | 全部（45 張） |
|---|---|---|---|---|
| Apple Vision | 整張全對 | 9/23 = 39.1% | 12/22 = 54.5% | 21/45 = 46.7% |
| | 欄位準確率 | 92/115 = 80.0% | 95/110 = 86.4% | 187/225 = 83.1% |
| EasyOCR | 整張全對 | 4/23 = 17.4% | 5/22 = 22.7% | 9/45 = 20.0% |
| | 欄位準確率 | 71/115 = 61.7% | 68/110 = 61.8% | 139/225 = 61.8% |
| PaddleOCR（不合規，僅對照） | 整張全對 | 16/23 = 69.6% | 16/22 = 72.7% | 32/45 = 71.1% |
| | 欄位準確率 | 108/115 = 93.9% | 104/110 = 94.5% | 212/225 = 94.2% |

開立日期和期別「有輸出但不對」的張數（45 張）：Apple Vision 日期 4 張、期別 2 張；EasyOCR 日期 2 張、期別 1 張；PaddleOCR 日期 5 張（都是手寫的二聯式發票）。其餘沒答對的都是空白。

#### macOS 版本對 Apple Vision 的影響

Apple Vision 是 macOS 內建的，系統升級後辨識的模型跟著換，程式沒辦法指定要用哪一版（系統只提供最新的一版）。
同一份程式、同樣 45 張，這台 Mac 從 macOS 26.6.2 升級到 27.3.1 前後的結果：

| | macOS 26.6.2 | macOS 27.3.1 |
|---|---|---|
| 整張全對 | 29/45 = 64.4% | 21/45 = 46.7% |
| 欄位準確率 | 203/225 = 90.2% | 187/225 = 83.1% |
| 發票號碼 | 43/45 | 38/45 |
| 期別 | 40/45 | 36/45 |
| 開立日期 | 31/45 | 28/45 |
| 賣方統編 | 44/45 | 40/45 |
| 有輸出但不對的欄位 | 1 個 | 11 個 |

- **EasyOCR、PaddleOCR 不受影響**：升級後重跑，各類型、各欄位的數字都相同。
- **不是全面變差，是錯的地方換了。** 二聯式的手寫日期從 4/14 進步到 7/14，收銀機發票的整張全對從 8/10 掉到 3/10。
  拿升級前存下來的辨識文字（34 張）比對：「字軌加 8 碼」完整讀到的，新舊都是 10 張，各有 4 張是對方沒讀到的；賣方統編是 34 張對 32 張。
- **印刷字讀錯的方式不一樣了**，而且常落在規則依賴的位置：`中華民國105年` 讀成 `中華民盟185年`，`民國07年` 讀成 `民甲)7年`，`2023/08/11` 讀成 `2023/@8/11`。
- **規則是看著 macOS 26 的輸出調的**，還沒有為新的輸出調整。以發票號碼為例，升級後變錯的有 7 張：4 張是讀錯；
  3 張其實有讀到正確的內容，但規則沒接住（字軌和數字中間多一個雜字、字軌的第二個字母讀成小寫、4 張重讀小圖裡採用的那一張剛好讀錯）。
  另外有 2 張是升級前錯、升級後對。
- **正式環境升級 macOS 前後都要重新驗證。** 這一章 Apple Vision 的其他數字都是 macOS 27.3.1 的；升級前的完整數字在提交 `100f822` 的 README 裡。

#### 歷次修改累積的效果

現在的分數是分三次修改累積出來的。把每個版本的程式都用同樣的 45 張重跑一次（全部欄位，括號裡是整張全對）：

| 程式版本 | Apple Vision | EasyOCR | PaddleOCR（不合規，僅對照） |
|---|---|---|---|
| 1. 一開始 | 180/225（18/45） | 137/225（9/45） | 204/225（28/45） |
| 2. 加上手開發票的日期裁切 | 182/225（20/45） | 137/225（9/45） | 205/225（29/45） |
| 3. 加上發票號碼補找、統編檢查碼 | 182/225（20/45） | 137/225（9/45） | 205/225（29/45） |
| 4. 加上電子計算機發票的日期（現在） | 187/225（21/45） | 139/225（9/45） | 212/225（32/45） |

每一次的細節在下面三個小節。

#### 日期裁切的效果

手開發票 20 張（二聯式 14 張、三聯式 6 張）的開立日期，加上「沒讀到就裁切重讀」前後的差別（上表的第 1 列 → 第 2 列）：

| 引擎 | 加上前（對／錯／空白） | 加上後（對／錯／空白） | 全部欄位（45 張） |
|---|---|---|---|
| Apple Vision | 8／0／12 | 10／2／8 | 180/225 → 182/225 |
| EasyOCR | 1／1／18 | 1／1／18 | 137/225，沒有變 |
| PaddleOCR（不合規，僅對照） | 7／3／10 | 8／5／7 | 204/225 → 205/225 |

- 多對的都在研究集（Apple Vision：二聯式發票5、13；PaddleOCR：二聯式發票7），**驗證集的分數三個引擎都沒有變**。
- **多對的同時也多錯 2 張**，都是漏掉十位數：PaddleOCR 把二聯式發票3 的 17 日讀成 7 日、二聯式發票6 的 11 日讀成 1 日；
  Apple Vision 把二聯式發票8 的 31 日讀成 1 日、二聯式發票12 的 12 日讀成 2 日。這種錯誤的月份和日期都合理，規則擋不掉。
- 「對」包含二聯式發票11：它沒有寫日，標註答案就是空白，三個引擎都輸出空白，算答對。
- 現在的程式裡，這一步 Apple Vision 做了 10 張、EasyOCR 16 張、PaddleOCR 11 張。
- 要讓某個引擎不做這一步，從 `invoice_extract.py` 的 `DATE_CROP_ENGINES` 拿掉即可。

#### 發票號碼補找的效果

加上「發票號碼的第 2～4 步」和「統編沒過檢查碼就不採用」前後的差別（45 張，上表的第 2 列 → 第 3 列）：

| 引擎 | 收銀機發票的號碼 | 賣方統編（對／錯／空白） | 整張全對 | 全部欄位 |
|---|---|---|---|---|
| Apple Vision | 6/10，沒有變 | 40／1／4，沒有變 | 20/45，沒有變 | 182/225，沒有變 |
| EasyOCR | 3/10，沒有變 | 27／3／15 → 27／1／17 | 9/45，沒有變 | 137/225，沒有變 |
| PaddleOCR（不合規，僅對照） | 10/10，沒有變 | 44／0／1，沒有變 | 29/45，沒有變 | 205/225，沒有變 |

- **在 macOS 27 上，這一步三個引擎都沒有多對。** Apple Vision 重讀了 1 張（收銀機發票3），8 碼數字讀對了，但字軌讀成 `Qv`：第二個字母是小寫，不採用。
  升級前（macOS 26）它重讀了 3 張，救回收銀機發票3、6。
  EasyOCR 重讀了 6 張（收銀機發票 4 張、電子計算機發票 2 張），都沒有救回來；PaddleOCR 原本就全部讀到，沒有重讀。
- **第 3、4 步沒有用到**，因為樣本裡沒有字軌是 NO、EL、AX、TE、ID 的發票。這兩步只用自編的例子驗證過：
  真的是號碼的 35 個全部讀到（以前是 0 個）；其實是統編、電話、編號的 23 個擋下 17 個（以前全部擋下）。
- **統編檢查碼**讓 EasyOCR 填錯的統編從 3 張減為 1 張（收銀機發票4、6 從填錯變成空白），讀對的張數不變。剩下的收銀機發票3 是把發票號碼的 8 碼當成統編，那 8 碼剛好通過檢查碼。

#### 電子計算機發票日期修正的效果

最後加入的 4 張電子計算機發票（3～6），修正前三個引擎都把底部核准函的日期當成開立日期，期別也跟著錯。
修正前後的差別（上表的第 3 列 → 第 4 列；開立日期與期別是這 4 張的「對／錯／空白」，錯＝有輸出但不對）：

| 引擎 | 開立日期 | 期別 | 這 4 張的欄位 | 全部欄位（45 張） | 整張全對（45 張） |
|---|---|---|---|---|---|
| Apple Vision | 0／4／0 → 1／1／2 | 0／4／0 → 2／0／2 | 10/20 → 15/20 | 182/225 → 187/225 | 20/45 → 21/45 |
| EasyOCR | 0／3／1 → 0／1／3 | 0／3／1 → 1／0／3 | 5/20 → 7/20 | 137/225 → 139/225 | 9/45，沒有變 |
| PaddleOCR（不合規，僅對照） | 1／3／0 → 4／0／0 | 1／3／0 → 4／0／0 | 13/20 → 20/20 | 205/225 → 212/225 | 29/45 → 32/45 |

- **錯的日期從 10 個減為 2 個，錯的期別從 10 個減為 0 個。** 剩下的 2 個是 Apple Vision 和 EasyOCR 都把電子計算機發票5 的 6 日讀成 5 日，格式和位置都對，規則擋不掉。
- **其他 41 張的結果三個引擎都沒有變**，每個欄位的輸出都相同。
- 這 4 張的日期是在[哪一步](#開立日期與期別不確定就留空白)找到的：

  | 引擎 | 第 1 步（同一行） | 第 2 步（用位置找） | 第 3 步（裁切重讀） | 空白 |
  |---|---|---|---|---|
  | Apple Vision | — | 發票4、發票5（日讀錯） | 重讀了發票6，沒有救回來 | 發票3：「中華民國」標籤沒被讀到；發票6：日的數字 `05` 被讀成 `os` |
  | EasyOCR | — | 發票5（日讀錯） | 重讀了發票6，沒有救回來 | 發票3、4、6 |
  | PaddleOCR（不合規，僅對照） | 發票3 | 發票4、5、6 | 沒有用到 | — |

- **第 3 步在這批樣本上沒有救回任何一張。** Apple Vision 重讀了 1 張（發票6），EasyOCR 重讀了 2 張（發票2、6），都沒有讀出日期；
  每次多花約 0.05 秒（Apple Vision）、0.5 秒（EasyOCR）。升級前的 macOS 26 上，Apple Vision 靠這一步救回了發票4。
  不想讓某個引擎做這一步，從 `invoice_extract.py` 的 `LABEL_CROP_ENGINES` 拿掉即可。
- **電子計算機發票5 沒有印「電子計算機統一發票」的標題**，修正前三個引擎都判斷成三聯式發票；現在靠「檢查號碼」欄判斷，三個引擎都對。
  類型判斷對了，「號碼那一行放大重讀」才會啟動，Apple Vision 因此也讀到了這張的發票號碼。
- **原本就有的電子計算機發票2，Apple Vision 在 macOS 27 上日期是空白**：年份前面的「國」被讀成別的字（`民甲)7年9月25日`），不算有佐證。
- **這 4 張都是調整規則時看過的**（包含分到驗證集的 4、6），所以這一節和總表對這 4 張偏樂觀。

#### 縮圖的設定

PaddleOCR 的數字是「大圖先縮到長邊 2000 像素再辨識」的結果（`PADDLE_MAX_SIDE=2000`，目前的預設）。不縮小並沒有比較好：

| 長邊上限 | 整張全對 | 欄位 | 驗證集欄位 | 45 張的辨識時間 | 手機原尺寸照片（7 張）平均每張 |
|---|---|---|---|---|---|
| 不縮小 | 31/45 | 210/225 | 102/110 | 約 521 秒 | 28.6 秒 |
| **2000（預設）** | 32/45 | 212/225 | 104/110 | 約 367 秒 | 7.7 秒 |

- 兩者只差在收銀機發票9：不縮小時開立日期和賣方統編都沒讀到。
- 手機原尺寸的照片（3024×4032）不縮小時，整張圖的辨識時間約為 3.7 倍；長邊不到 2000 的圖不受影響。
  「7 張」是 13 張手機照片裡需要 OCR 的，其餘 6 張是 QR Code 直接解出來的電子發票。
- PaddleOCR 本身也有上限：長邊超過 4000 的圖，它會自己先縮到 4000。

EasyOCR 的數字是「大圖先縮到長邊 1600 像素再辨識」的結果（`EASYOCR_MAX_SIDE=1600`，目前的預設）。縮圖是為了記憶體：
辨識一張手機原尺寸的照片（3024×4032），容器裡的尖峰記憶體不縮小時約 5.9 GB，縮到 1600 約 3.2 GB。準確率沒有因此下降：

| 長邊上限 | 整張全對 | 欄位 | 驗證集欄位 | 尖峰記憶體（容器） | 45 張的辨識時間 |
|---|---|---|---|---|---|
| 不縮小 | 9/45 | 137/225 | 68/110 | 約 5.9 GB | 約 354 秒 |
| 2560 | 9/45 | 137/225 | 68/110 | 約 5.9 GB | — |
| 2000 | 8/45 | 136/225 | 67/110 | 約 4.2 GB | 約 309 秒 |
| **1600（預設）** | 9/45 | 139/225 | 68/110 | 約 3.2 GB | 約 255 秒 |
| 1280 | 9/45 | 138/225 | 71/110 | 沒有量 | 約 222 秒 |

各尺寸之間 1 張、1～3 個欄位的差距沒有規律，屬於雜訊；能說的只有「縮到 1280～1600 沒有看到準確率下降」。
2560 沒有效果（擷取出來的欄位每一個都跟不縮小時相同），因為 EasyOCR 內部本來就會把找文字位置用的圖縮到 2560。
尖峰記憶體是用一張手機原尺寸的照片量的，跟樣本張數無關，沿用先前的數字。時間是同一天依序各跑一次的結果；預設值另外跑過一次是約 276 秒，每次執行有一成左右的出入。

另外，EasyOCR 是「分兩步呼叫」的（見下方[引擎拿到的圖](#引擎拿到的圖技術細節可以跳過)）。同樣在不縮小的條件下比較：

| 呼叫方式 | 整張全對 | 欄位 | 研究集欄位 | 驗證集欄位 |
|---|---|---|---|---|
| 改之前：`readtext()` 一次做完 | 9/45 | 136/225 | 65/115 | 71/110 |
| 現在：分兩步 | 9/45 | 137/225 | 69/115 | 68/110 |

有進有退，差距在雜訊範圍內；改成分兩步的理由是讓找位置的模型拿到正確的圖，不是分數。

### 各類型、各欄位（全部 45 張）

每格是「答對的張數／該類型的張數」。這是研究集和驗證集合計的數字，包含用來歸納規則的樣本，所以偏樂觀。

| 類型 | 引擎 | 整張全對 | 發票類型 | 發票號碼 | 期別 | 開立日期 | 賣方統編 |
|---|---|---|---|---|---|---|---|
| 三聯式發票 | Apple Vision | 2/6 = 33% | 6/6 = 100% | 5/6 = 83% | 6/6 = 100% | 3/6 = 50% | 3/6 = 50% |
|  | EasyOCR | 0/6 = 0% | 6/6 = 100% | 5/6 = 83% | 4/6 = 67% | 0/6 = 0% | 4/6 = 67% |
|  | PaddleOCR | 3/6 = 50% | 6/6 = 100% | 6/6 = 100% | 6/6 = 100% | 4/6 = 67% | 5/6 = 83% |
| 二聯式發票 | Apple Vision | 6/14 = 43% | 14/14 = 100% | 13/14 = 93% | 11/14 = 79% | 7/14 = 50% | 13/14 = 93% |
|  | EasyOCR | 0/14 = 0% | 14/14 = 100% | 6/14 = 43% | 13/14 = 93% | 1/14 = 7% | 11/14 = 79% |
|  | PaddleOCR | 4/14 = 29% | 14/14 = 100% | 14/14 = 100% | 14/14 = 100% | 4/14 = 29% | 14/14 = 100% |
| 收銀機統一發票 | Apple Vision | 3/10 = 30% | 10/10 = 100% | 6/10 = 60% | 7/10 = 70% | 7/10 = 70% | 9/10 = 90% |
|  | EasyOCR | 0/10 = 0% | 10/10 = 100% | 3/10 = 30% | 7/10 = 70% | 0/10 = 0% | 0/10 = 0% |
|  | PaddleOCR | 10/10 = 100% | 10/10 = 100% | 10/10 = 100% | 10/10 = 100% | 10/10 = 100% | 10/10 = 100% |
| 電子計算機統一發票 | Apple Vision | 2/6 = 33% | 6/6 = 100% | 6/6 = 100% | 3/6 = 50% | 2/6 = 33% | 6/6 = 100% |
|  | EasyOCR | 0/6 = 0% | 5/6 = 83% | 1/6 = 17% | 1/6 = 17% | 0/6 = 0% | 3/6 = 50% |
|  | PaddleOCR | 6/6 = 100% | 6/6 = 100% | 6/6 = 100% | 6/6 = 100% | 6/6 = 100% | 6/6 = 100% |
| 電子發票 | Apple Vision | 8/9 = 89% | 9/9 = 100% | 8/9 = 89% | 9/9 = 100% | 9/9 = 100% | 9/9 = 100% |
|  | EasyOCR | 9/9 = 100% | 9/9 = 100% | 9/9 = 100% | 9/9 = 100% | 9/9 = 100% | 9/9 = 100% |
|  | PaddleOCR | 9/9 = 100% | 9/9 = 100% | 9/9 = 100% | 9/9 = 100% | 9/9 = 100% | 9/9 = 100% |
| **合計** | Apple Vision | **21/45 = 47%** | 45/45 = 100% | 38/45 = 84% | 36/45 = 80% | 28/45 = 62% | 40/45 = 89% |
|  | EasyOCR | **9/45 = 20%** | 44/45 = 98% | 24/45 = 53% | 34/45 = 76% | 10/45 = 22% | 27/45 = 60% |
|  | PaddleOCR | **32/45 = 71%** | 45/45 = 100% | 45/45 = 100% | 45/45 = 100% | 33/45 = 73% | 44/45 = 98% |

Apple Vision 是 macOS 27.3.1 的數字。PaddleOCR 不合規，僅供對照。

### 引擎拿到的圖（技術細節，可以跳過）

三個引擎都是在記憶體裡收到同一張圖（Pillow 解碼、轉正後的像素），不是各自去讀檔案。
實測過「在記憶體裡給圖」和「把檔案路徑直接交給引擎」的差別（45 張，其中 38 張有用到 OCR）。
只有整張圖換成給檔案路徑，裁切的小圖兩邊都在記憶體裡；給路徑時引擎沒辦法先縮圖，所以 EasyOCR、PaddleOCR 兩邊都用不縮圖的設定：

| 引擎 | 擷取欄位完全相同 | OCR 文字完全相同 | 準確率（記憶體 / 檔案路徑） |
|---|---|---|---|
| Apple Vision | 35/45 張 | 1/38 張 | 187/225 / 186/225 |
| EasyOCR（不縮圖） | 43/45 張 | 12/38 張 | 137/225 / 135/225 |
| PaddleOCR（不縮圖） | 45/45 張 | 38/38 張 | 210/225 / 210/225 |

- **給檔案路徑沒有比較好。** PaddleOCR 完全相同；EasyOCR 在記憶體裡給圖多對 2 個欄位（差在 2 張圖）；
  Apple Vision 總分只差 1 個欄位，但有 10 張圖擷取到的欄位不同，互有勝負。以這個樣本數來說都屬於雜訊。
  Apple Vision 和 EasyOCR 讀出的文字不會完全相同，因為引擎實際拿到的像素有細微差異。
- **Apple Vision**：系統自己讀檔時會套用圖檔內嵌的色彩描述檔，Pillow 不會；這解釋了一部分差異，其餘的原因沒有查清。
- **EasyOCR**：它有兩個模型，「找文字位置」吃彩色圖、「認字」吃灰階圖。
  套件的 `readtext()` 收到像素陣列時，會把 BGR 順序的陣列原封不動交給找位置的模型，而這個模型是用 RGB 訓練的，等於紅藍互換；
  只有給檔案路徑時它才會讀成 RGB。所以 `ocr.py` 不呼叫 `readtext()`，改成分兩步呼叫 `detect()`、`recognize()`，各給正確的圖。
  改完後找位置的模型拿到的圖和給檔案路徑時完全相同（38/38 張）。
  剩下的差異在灰階圖：套件給路徑時是讓 OpenCV 直接把檔案解成灰階，這裡是由彩色換算，每個點的數值最多差 1（PNG）到 28（JPEG）。

### 怎麼讀這些數字

- **手開發票（二聯式、三聯式）整張全對仍然偏低**（Apple Vision 8/20、PaddleOCR 7/20、EasyOCR 0/20），主要卡在開立日期。日期是手寫的，裁切放大後重讀也只多對 1～2 張：二聯式的日期，Apple Vision 對 7/14，PaddleOCR 對 4/14。
- **Apple Vision 在收銀機發票只有 3/10 全對**（macOS 26 時是 8/10）。掉的 7 張裡：號碼 4 張（1 張字軌讀錯、3 張空白）、期別 3 張、日期 3 張、賣方統編 1 張；
  其中 3 個欄位是有輸出但不對（收銀機發票2 的號碼和期別、收銀機發票9 的日期），其餘是空白。
- **EasyOCR 除了電子發票以外沒有一張全對**，而電子發票主要靠條碼。Docker 裡合規的引擎只有它。
- **電子發票主要靠條碼**，EasyOCR、PaddleOCR 是 9/9。Apple Vision 是 8/9：電子發票9 的條碼解不出來，號碼改由 OCR 讀，字軌 `FV` 被讀成 `EV`。
- **Apple Vision 在電子計算機發票掉了 4 張**：發票3 是「中華民國」標籤沒被讀到、發票2 和發票6 是標籤附近的字被讀錯，這 3 張的開立日期與期別都留空白；
  發票5 是 6 日讀成 5 日，有輸出但不對。
- **電子計算機統一發票只有 6 張**，而且找日期的做法是看著這 6 張調的，分數偏樂觀，沒有統計意義。
- 樣本數很少，各類型的百分比變動一張就差很多，只能看趨勢。

### 驗證集的分數有多公正

驗證集是分三批加入的，公正程度不同：

| 驗證集的樣本 | 程式沒看過時的分數（欄位準確率） | 說明 |
|---|---|---|
| 第一批 15 張（當時含三聯式發票2，現在剩 14 張） | Apple 59/75 = 78.7%、EasyOCR 46/75 = 61.3%、PaddleOCR 66/75 = 88.0% | 規則凍結後第一次跑的分數，是含三聯式發票2 的 15 張算出來的。之後看著這批的錯誤補了規則（程式中標為「驗證後補」），所以總表的分數對這批偏樂觀。 |
| 第二批 6 張（收銀機 9、10，電子發票 5、6、7、9） | Apple 30/30、EasyOCR 25/30、PaddleOCR 28/30 | 加入時規則沒有為它們調整過。之後 QR Code 的修補前處理、PaddleOCR 的縮圖設定是看著其中幾張調的。 |
| 第三批 2 張（電子計算機發票 4、6） | Apple 6/10、EasyOCR 3/10、PaddleOCR 6/10 | 加入時規則沒有為它們調整過，三個引擎都把核准函的日期當成開立日期。之後電子計算機發票找日期的做法，是看著這 2 張和同時加入研究集的 2 張（發票 3、5）調的，所以總表的分數對這批偏樂觀。 |

- **開立日期的裁切重讀**是看著全部 20 張手開發票（含驗證集的）調出來的，所以手開發票的日期分數偏樂觀。
- **號碼那一行放大重讀**的倍數（2 倍）是看著全部 10 張收銀機發票（含驗證集的）挑的，所以 Apple Vision 的收銀機號碼分數也偏樂觀。
- **Apple Vision 的規則是看著 macOS 26 的輸出調的。** 升級到 macOS 27 之後還沒有為新的輸出調整過，所以現在 Apple Vision 的分數反而沒有偏樂觀的問題，
  但也代表規則還有配合新輸出調整的空間。
- 要得到新的公正分數，需要再用一批沒用過的發票來測。
- 新加入的收銀機發票和電子發票來自少數幾家店、同一種拍攝方式，分數不代表各種店家和拍攝條件。

### 速度（MacBook Pro M5，僅供參考）

MacBook Pro（M5、32 GB 記憶體），全部 45 張、不使用快取，一次只跑一個引擎：

| 引擎 | 模型載入 | 辨識擷取 45 張 | 平均每張 |
|---|---|---|---|
| Apple Vision | 約 0.3 秒 | 約 21 秒 | 約 0.5 秒 |
| EasyOCR | 約 3 秒 | 約 255～276 秒 | 約 5.7～6.1 秒 |
| PaddleOCR（不合規，僅對照） | 約 3 秒 | 約 367 秒 | 約 8.1 秒 |

Apple Vision 是 macOS 27.3.1 上跑三次的結果：21.1、21.1、22.0 秒（macOS 26 時是 22.0～22.9 秒，速度沒有變）。
EasyOCR 跑了三次是 255、266、276 秒，PaddleOCR 是 365、366、367 秒，其中各有一次是升級後跑的，沒有差別。

時間花在哪裡（45 張合計；7 張電子發票由 QR Code 直接解出，不需要 OCR，所以整張圖的 OCR 是 38 次）：

| 引擎 | 條碼掃描 | 整張圖的 OCR（38 次） | 裁切小圖重讀 |
|---|---|---|---|
| Apple Vision | 約 3.3 秒 | 約 13.5 秒 | 77 次，約 4.3 秒 |
| EasyOCR | 約 3.5 秒 | 約 206 秒 | 64 次，約 46 秒 |
| PaddleOCR（不合規，僅對照） | 約 3.4 秒 | 約 296 秒 | 63 次，約 68 秒 |

裁切重讀的明細（有做的張數／OCR 次數／花的時間）：

| 引擎 | 字軌右邊的號碼框（每張 4 次） | 手開發票的日期 | 號碼那一行 | 電子計算機發票的日期 |
|---|---|---|---|---|
| Apple Vision | 16 張／64 次／3.5 秒 | 10 張／10 次／0.6 秒 | 2 張／2 次／0.2 秒 | 1 張／1 次／0.05 秒 |
| EasyOCR | 10 張／40 次／23.7 秒 | 16 張／16 次／12.7 秒 | 6 張／6 次／8.1 秒 | 2 張／2 次／1.1 秒 |
| PaddleOCR（不合規，僅對照） | 13 張／52 次／55.8 秒 | 11 張／11 次／12.4 秒 | 沒有做 | 沒有做 |

- 手機原尺寸的照片（3024×4032）有 13 張，其中 7 張需要 OCR。EasyOCR、PaddleOCR 會先把它們縮小（見[縮圖的設定](#縮圖的設定)），所以不是最慢的。
- **最慢的是字很多的大圖**：5 張長邊 2000～2400 像素的電子計算機發票，整張圖的 OCR 平均每張 PaddleOCR 約 16 秒、EasyOCR 約 11 秒，比縮小後的手機照片（約 8 秒、4 秒）還久。Apple Vision 每張都在 1 秒以內。
- **裁切重讀約占兩成**（EasyOCR 18%、PaddleOCR 19%、Apple Vision 20%）。次數最多的是手開發票「字軌右邊的號碼框」，一張要讀 4 種前處理的小圖。
- 套件更新後第一次載入 PaddleOCR 要下載新版模型，會多花幾十秒。

### 速度對照：MacBook Pro M5 與一台 Windows 筆電（僅供參考）

- **Mac**：MacBook Pro（M5、32 GB 記憶體）、macOS 27.3.1，直接執行。數字就是[上一節](#速度macbook-pro-m5僅供參考)的。
- **Windows**：Windows 11、AMD Ryzen 9 8940HX（16 核）、31 GB 記憶體、NVIDIA RTX 5070 Laptop（8 GB）、Python 3.13.17，直接執行（不經過 Docker）。
  虛擬環境與套件版本見 [522 張那一章的對照](#與-windows-的速度對照)，是同一天、同一組環境量的。

全部 45 張、不使用快取，一次只跑一個引擎。Windows 是 2026-12-30 用現在的程式重跑的：每種設定各跑兩次（「關掉 oneDNN」那一列只跑一次），
同一種設定兩次的辨識結果逐筆相同，表中的範圍是兩次的時間。

| 引擎 | 機器 | 設定 | 模型載入 | 辨識擷取 45 張 | 平均每張 | 準確率（欄位） |
|---|---|---|---|---|---|---|
| Apple Vision | Mac | — | 約 0.3 秒 | 約 21 秒 | 約 0.5 秒 | 187/225 |
| Apple Vision | Windows | 不能使用 | — | — | — | — |
| EasyOCR | Mac | CPU | 約 3 秒 | 約 255～276 秒 | 約 5.7～6.1 秒 | 139/225 |
| EasyOCR | Windows | CPU（PyTorch 2.16.0） | 3.9～4.0 秒 | 434～443 秒 | 9.6～9.9 秒 | 138/225 |
| EasyOCR | Windows | GPU（PyTorch 2.14.1，CUDA 13.0） | 4.2～6.0 秒 | 101 秒 | 2.2～2.3 秒 | 140/225 |
| PaddleOCR（不合規，僅對照） | Mac | CPU | 約 3 秒 | 約 367 秒 | 約 8.1 秒 | 212/225 |
| PaddleOCR（不合規，僅對照） | Windows | CPU，paddlepaddle 3.2.2 | 4.0～4.4 秒 | 119～123 秒 | 2.7 秒 | 212/225 |
| PaddleOCR（不合規，僅對照） | Windows | CPU，paddlepaddle 3.3.1，關掉 oneDNN | 3.9 秒 | 962 秒 | 21.4 秒 | 212/225 |
| PaddleOCR（不合規，僅對照） | Windows | GPU，paddlepaddle-gpu 3.2.2（CUDA 12.9） | 8.1～16.6 秒 | 28～32 秒 | 0.6～0.7 秒 | 212/225 |

Windows 的時間花在哪裡（45 張合計）：

| 引擎 | 設定 | 條碼掃描 | OCR | 顯示卡記憶體尖峰 |
|---|---|---|---|---|
| EasyOCR | CPU | 約 8 秒 | 425～435 秒 | — |
| EasyOCR | GPU | 約 7.5 秒 | 約 93 秒 | 約 5.5 GB |
| PaddleOCR（不合規，僅對照） | CPU，paddlepaddle 3.2.2 | 約 8 秒 | 111～114 秒 | — |
| PaddleOCR（不合規，僅對照） | GPU | 約 7 秒 | 21～25 秒 | 約 3.5 GB |

- **最快的仍是 Mac 上的 Apple Vision**（約 21 秒）；Windows 上最快的 PaddleOCR GPU 版（28～32 秒）約為它的 1.3～1.5 倍時間。
- **EasyOCR 用 CPU 時，Windows 的時間約為 Mac 的 1.6～1.7 倍**（434～443 秒對 255～276 秒），原因沒有查清。
  先前（41 張的時候）試過電源計畫、執行緒數（8／16／32），預設的 16 條已經是最快的；PyTorch 的 oneDNN、MKL 也都是啟用的。
- **EasyOCR 用 GPU 比 CPU 快約 4.3 倍**（434 秒 → 101 秒），比 Mac 快約 2.5～2.7 倍。
  顯示卡記憶體尖峰約 5.5 GB（8 GB 的顯示卡，開始前桌面已經占用 0.34 GB）；522 張那一批的尖峰是 7.9 GB，幾乎用滿。
- **PaddleOCR 在 Windows 的 CPU 上比 Mac 快約 3 倍，GPU 快約 11～13 倍。** 上一節沒有記下 Mac 用的是哪一版 paddlepaddle（522 張那次是 3.2.2）。
- **PaddleOCR 在 x86 的 CPU 上靠 oneDNN 加速**，開著比關掉快約 8 倍（119～123 秒對 962 秒），辨識結果逐筆相同。
  3.3.1 開著會出錯（這次搭配 paddleocr 3.8.0 重試，錯誤相同），所以版本固定在 3.2.2（見[本機安裝](#本機安裝)）。
- **PaddleOCR GPU 的 28～32 秒裡有約 7 秒是條碼掃描**（在 CPU 上執行），OCR 本身 21～25 秒。這個數字是在「paddlepaddle-gpu＋CPU 版 PyTorch」的環境量的。
- **PaddleOCR GPU 第一次執行比較慢**：環境剛裝好的第一次是模型載入 16.6 秒、辨識 32.0 秒，第二次是 8.1 秒、28.3 秒。
  辨識差的 3.7 秒幾乎都在排最前面的三聯式發票（6 張，7.9 秒對 4.4 秒）。522 張那一批也有同樣的情況。原因沒有查。
- **條碼掃描在 Windows 上要 7～8 秒，Mac 約 3.3～3.5 秒。** 這一步只用 CPU，跟引擎、有沒有 GPU 都無關。
- **這個環境裡兩個引擎不能同時用 GPU**（cuDNN 版本衝突，見[在 Windows 上安裝](#在-windows-上安裝)）；Docker 裡可以，見 [用 NVIDIA GPU](#用-nvidia-gpu選用)。
- **PaddleOCR 的準確率跟 Mac 相同**（212/225、整張全對 32/45），各類型、各欄位的數字都跟[上面的表](#各類型各欄位全部-45-張)一樣。
  CPU、GPU、3.3.1 關掉 oneDNN 三種設定的錯誤明細（13 筆）逐筆相同。
- **EasyOCR 的準確率跟 Mac（139/225、整張全對 9/45）差 1 個欄位**，而且 CPU 和 GPU 不一樣（45 張裡有 6 張的結果不同）：
  - GPU 是 140/225、整張全對 9/45。各類型、各欄位的數字只有收銀機發票的號碼不同（4/10，Mac 是 3/10）。
  - CPU 是 138/225、整張全對 10/45。不同的都在三聯式發票：發票類型 5/6（Mac 是 6/6）、期別 5/6（4/6）、開立日期 1/6（0/6）、賣方統編 2/6（4/6）、整張全對 1/6（0/6）。

## 新驗證集（InvoiceTestData，522 張）

`InvoiceTestData/` 是另外蒐集的一批發票，共 522 張，**全部當成驗證集**（`split.json` 的 `train` 是空的）。

```bash
python invoice_extract.py eval InvoiceTestData                   # 這台機器上可用的引擎都跑
python invoice_extract.py eval InvoiceTestData --engine apple    # 只跑一個引擎
```

- **量測環境**：MacBook Pro（M5、32 GB 記憶體）、macOS 27.3.1，直接執行、不使用快取，一次只跑一個引擎，每個引擎各跑一次（2026-12-30）。
- 資料夾的結構和標註檔的格式跟 `統一發票Samples` 相同，見[樣本與標註](#樣本與標註)。

### 資料分佈

| 類型 | 張數 | 占比 | 賣方家數 | 開立年份 | 2010 以前 | 2011～2015 | 2016～2020 | 2021 以後 |
|---|---|---|---|---|---|---|---|---|
| 三聯式發票 | 8 | 1.5% | 8 | 2013～2024 | 0 | 1 | 2 | 5 |
| 二聯式發票 | 26 | 5.0% | 26 | 2002～2026 | 2 | 4 | 9 | 11 |
| 收銀機統一發票 | 104 | 19.9% | 76 | 2005～2026 | 1 | 27 | 48 | 28 |
| 電子計算機統一發票 | 16 | 3.1% | 16 | 2007～2020 | 2 | 9 | 5 | 0 |
| 電子發票 | 368 | 70.5% | 279 | 2011～2026 | 0 | 41 | 182 | 145 |
| **合計** | 522 | 100% | 386 | 2002～2026 | 5 | 82 | 246 | 189 |

圖片的長邊（像素）：

| 類型 | 小於 1280 | 1280～1999 | 2000～3999 | 4000 以上 |
|---|---|---|---|---|
| 三聯式發票 | 5 | 1 | 2 | 0 |
| 二聯式發票 | 9 | 11 | 5 | 1 |
| 收銀機統一發票 | 7 | 68 | 28 | 1 |
| 電子計算機統一發票 | 3 | 2 | 11 | 0 |
| 電子發票 | 187 | 111 | 65 | 5 |
| **合計** | 211 | 193 | 111 | 7 |

- **電子發票占七成**（原本的 45 張樣本裡是兩成），手開發票（二聯式、三聯式）只有 34 張。總分主要由電子發票決定，各類型要分開看。
- **賣方很分散**：共 386 家，313 家只出現 1 張，最多的一家 14 張。
- **圖片比原本的樣本小**：長邊 4000 像素以上的手機原尺寸照片只有 7 張（原本的 45 張裡有 13 張），40% 的圖長邊不到 1280。
- 檔案都是 JPEG（519 張）和 PNG（3 張），合計約 192 MB。
- **電子發票的條碼**（跟 OCR 引擎無關，三個引擎相同）：

  | 條碼掃描的結果 | 張數 | 欄位怎麼來 |
  |---|---|---|
  | 左邊的 QR Code 解得出來 | 320（87%） | 5 個欄位都由條碼解出，不用 OCR |
  | 只讀到一維條碼 | 6 | 號碼、期別由條碼解出；日期、賣方統編由 OCR 補 |
  | 都解不出來 | 42 | 5 個欄位都靠 OCR |

  條碼解出來的欄位，跟標註比對全部正確。所以電子發票的分數裡，只有後面 48 張會因引擎而不同。

### 準確度

| 引擎 | 整張全對 | 欄位準確率 | 整張全對（不含電子發票） | 欄位準確率（不含電子發票） |
|---|---|---|---|---|
| Apple Vision | 405/522 = 77.6% | 2421/2610 = 92.8% | 50/154 = 32.5% | 600/770 = 77.9% |
| EasyOCR | 330/522 = 63.2% | 2080/2610 = 79.7% | 1/154 = 0.6% | 326/770 = 42.3% |
| PaddleOCR（不合規，僅對照） | 451/522 = 86.4% | 2530/2610 = 96.9% | 93/154 = 60.4% | 700/770 = 90.9% |

「不含電子發票」是三聯式、二聯式、收銀機、電子計算機發票共 154 張。368 張電子發票裡有 320 張的 5 個欄位是由 QR Code 直接解出來的，不經過 OCR，會把整體的數字拉高；要看 OCR 加規則的表現，看不含電子發票的數字。

各類型的整張全對（5 個欄位都對的張數）：

| 類型 | 張數 | Apple Vision | EasyOCR | PaddleOCR（不合規，僅對照） |
|---|---|---|---|---|
| 三聯式發票 | 8 | 2/8 = 25% | 1/8 = 12% | 5/8 = 62% |
| 二聯式發票 | 26 | 5/26 = 19% | 0/26 = 0% | 6/26 = 23% |
| 收銀機統一發票 | 104 | 39/104 = 38% | 0/104 = 0% | 69/104 = 66% |
| 電子計算機統一發票 | 16 | 4/16 = 25% | 0/16 = 0% | 13/16 = 81% |
| 電子發票 | 368 | 355/368 = 96% | 329/368 = 89% | 358/368 = 97% |
| **合計** | 522 | 405/522 = 78% | 330/522 = 63% | 451/522 = 86% |
| **合計（不含電子發票）** | 154 | 50/154 = 32% | 1/154 = 1% | 93/154 = 60% |

各類型的欄位準確率（答對的欄位數／全部的欄位數，每張 5 個欄位）：

| 類型 | 欄位數 | Apple Vision | EasyOCR | PaddleOCR（不合規，僅對照） |
|---|---|---|---|---|
| 三聯式發票 | 40 | 31/40 = 78% | 27/40 = 68% | 36/40 = 90% |
| 二聯式發票 | 130 | 91/130 = 70% | 66/130 = 51% | 109/130 = 84% |
| 收銀機統一發票 | 520 | 426/520 = 82% | 197/520 = 38% | 480/520 = 92% |
| 電子計算機統一發票 | 80 | 52/80 = 65% | 36/80 = 45% | 75/80 = 94% |
| 電子發票 | 1840 | 1821/1840 = 99% | 1754/1840 = 95% | 1830/1840 = 99% |
| **合計** | 2610 | 2421/2610 = 93% | 2080/2610 = 80% | 2530/2610 = 97% |
| **合計（不含電子發票）** | 770 | 600/770 = 78% | 326/770 = 42% | 700/770 = 91% |

- **三個引擎的高低順序跟原本的 45 張相同**：PaddleOCR 最高，Apple Vision 次之，EasyOCR 明顯較低。
- **QR Code 解得出來的 320 張電子發票，三個引擎都是 320 張全對。** 條碼都解不出來的 42 張要靠 OCR，整張全對是 Apple Vision 31 張、EasyOCR 5 張、PaddleOCR 34 張。

各欄位的準確率（每格是「答對的張數／張數」；「全部」是 522 張，「不含電子發票」是 154 張）：

| 欄位 | Apple Vision（全部） | Apple Vision（不含電子發票） | EasyOCR（全部） | EasyOCR（不含電子發票） | PaddleOCR（全部） | PaddleOCR（不含電子發票） |
|---|---|---|---|---|---|---|
| 發票類型 | 488/522 = 93% | 128/154 = 83% | 467/522 = 89% | 113/154 = 73% | 518/522 = 99% | 150/154 = 97% |
| 發票號碼 | 490/522 = 94% | 127/154 = 82% | 392/522 = 75% | 57/154 = 37% | 512/522 = 98% | 150/154 = 97% |
| 期別 | 504/522 = 97% | 137/154 = 89% | 465/522 = 89% | 108/154 = 70% | 519/522 = 99% | 151/154 = 98% |
| 開立日期 | 452/522 = 87% | 89/154 = 58% | 365/522 = 70% | 11/154 = 7% | 465/522 = 89% | 101/154 = 66% |
| 賣方統編 | 487/522 = 93% | 119/154 = 77% | 391/522 = 75% | 37/154 = 24% | 516/522 = 99% | 148/154 = 96% |
| **合計** | 2421/2610 = 93% | 600/770 = 78% | 2080/2610 = 80% | 326/770 = 42% | 2530/2610 = 97% | 700/770 = 91% |

PaddleOCR 不合規，僅供對照。

各類型、各欄位的準確率（每格是「答對的張數／該類型的張數」）：

| 類型 | 引擎 | 整張全對 | 發票類型 | 發票號碼 | 期別 | 開立日期 | 賣方統編 |
|---|---|---|---|---|---|---|---|
| 三聯式發票 | Apple Vision | 2/8 = 25% | 8/8 = 100% | 7/8 = 88% | 6/8 = 75% | 3/8 = 38% | 7/8 = 88% |
|  | EasyOCR | 1/8 = 12% | 7/8 = 88% | 6/8 = 75% | 6/8 = 75% | 1/8 = 12% | 7/8 = 88% |
|  | PaddleOCR | 5/8 = 62% | 8/8 = 100% | 8/8 = 100% | 8/8 = 100% | 5/8 = 62% | 7/8 = 88% |
| 二聯式發票 | Apple Vision | 5/26 = 19% | 26/26 = 100% | 21/26 = 81% | 20/26 = 77% | 7/26 = 27% | 17/26 = 65% |
|  | EasyOCR | 0/26 = 0% | 24/26 = 92% | 11/26 = 42% | 13/26 = 50% | 1/26 = 4% | 17/26 = 65% |
|  | PaddleOCR | 6/26 = 23% | 26/26 = 100% | 26/26 = 100% | 26/26 = 100% | 6/26 = 23% | 25/26 = 96% |
| 收銀機統一發票 | Apple Vision | 39/104 = 38% | 81/104 = 78% | 89/104 = 86% | 102/104 = 98% | 71/104 = 68% | 83/104 = 80% |
|  | EasyOCR | 0/104 = 0% | 68/104 = 65% | 38/104 = 37% | 83/104 = 80% | 4/104 = 4% | 4/104 = 4% |
|  | PaddleOCR | 69/104 = 66% | 100/104 = 96% | 100/104 = 96% | 103/104 = 99% | 77/104 = 74% | 100/104 = 96% |
| 電子計算機統一發票 | Apple Vision | 4/16 = 25% | 13/16 = 81% | 10/16 = 62% | 9/16 = 56% | 8/16 = 50% | 12/16 = 75% |
|  | EasyOCR | 0/16 = 0% | 14/16 = 88% | 2/16 = 12% | 6/16 = 38% | 5/16 = 31% | 9/16 = 56% |
|  | PaddleOCR | 13/16 = 81% | 16/16 = 100% | 16/16 = 100% | 14/16 = 88% | 13/16 = 81% | 16/16 = 100% |
| 電子發票 | Apple Vision | 355/368 = 96% | 360/368 = 98% | 363/368 = 99% | 367/368 = 99.7% | 363/368 = 99% | 368/368 = 100% |
|  | EasyOCR | 329/368 = 89% | 354/368 = 96% | 335/368 = 91% | 357/368 = 97% | 354/368 = 96% | 354/368 = 96% |
|  | PaddleOCR | 358/368 = 97% | 368/368 = 100% | 362/368 = 98% | 368/368 = 100% | 364/368 = 99% | 368/368 = 100% |
| **合計** | Apple Vision | **405/522 = 78%** | 488/522 = 93% | 490/522 = 94% | 504/522 = 97% | 452/522 = 87% | 487/522 = 93% |
|  | EasyOCR | **330/522 = 63%** | 467/522 = 89% | 392/522 = 75% | 465/522 = 89% | 365/522 = 70% | 391/522 = 75% |
|  | PaddleOCR | **451/522 = 86%** | 518/522 = 99% | 512/522 = 98% | 519/522 = 99% | 465/522 = 89% | 516/522 = 99% |
| **合計（不含電子發票）** | Apple Vision | **50/154 = 32%** | 128/154 = 83% | 127/154 = 82% | 137/154 = 89% | 89/154 = 58% | 119/154 = 77% |
|  | EasyOCR | **1/154 = 1%** | 113/154 = 73% | 57/154 = 37% | 108/154 = 70% | 11/154 = 7% | 37/154 = 24% |
|  | PaddleOCR | **93/154 = 60%** | 150/154 = 97% | 150/154 = 97% | 151/154 = 98% | 101/154 = 66% | 148/154 = 96% |

Apple Vision 是 macOS 27.3.1 的數字。PaddleOCR 不合規，僅供對照。

沒答對的欄位裡，「有輸出但不對」和「空白」各有多少（全部 522 張，每格是「錯／空白」）：

| 引擎 | 發票類型 | 發票號碼 | 期別 | 開立日期 | 賣方統編 | 合計 |
|---|---|---|---|---|---|---|
| Apple Vision | 1／33 | 7／25 | 3／15 | 8／62 | 3／32 | 22／167 |
| EasyOCR | 1／54 | 14／116 | 6／51 | 7／150 | 15／116 | 43／487 |
| PaddleOCR（不合規，僅對照） | 0／4 | 0／10 | 1／2 | 8／49 | 1／5 | 10／70 |

- **沒答對的大多是空白，不是填錯**：三個引擎的空白是填錯的 7.0～11.3 倍。
- **收銀機發票的類型**，104 張裡 Apple Vision 對 81 張、EasyOCR 68 張、PaddleOCR 100 張。
  沒對的幾乎都是判斷不出來（空白）：Apple Vision 22 張、EasyOCR 35 張、PaddleOCR 4 張；判成別的類型的是 Apple Vision 1 張、EasyOCR 1 張。
  這批裡有 16 張 2015～2019 年的收銀機發票，紙捲下方預先印著「電子發票　替你對獎」的宣傳方框；真正的標題在它上面、先出現，所以不會被當成電子發票。
  EasyOCR 判成別的類型的那 1 張是例外：它把標題的「收銀機」讀錯了，第一個讀到的類型字樣是宣傳方框，被當成電子發票。
- **手寫的開立日期仍然最弱**：二聯式是 Apple Vision 7/26、EasyOCR 1/26、PaddleOCR 6/26。
- **EasyOCR 在收銀機發票的賣方統編只對 4/104、開立日期 4/104**，跟原本樣本看到的情況一致。

### 速度

| 引擎 | 模型載入 | 辨識擷取 522 張 | 平均每張 | 其中條碼掃描 | 其中 OCR |
|---|---|---|---|---|---|
| Apple Vision | 0.3 秒 | 77 秒（1 分 17 秒） | 0.15 秒 | 19 秒 | 57 秒 |
| EasyOCR | 2.3 秒 | 1016 秒（16 分 56 秒） | 1.95 秒 | 20 秒 | 996 秒 |
| PaddleOCR（不合規，僅對照） | 3.1 秒 | 1476 秒（24 分 36 秒） | 2.83 秒 | 20 秒 | 1456 秒 |

各類型的小計（每格是「合計／平均每張」，就是 `eval` 印出的各類型小計）：

| 類型 | 張數 | Apple Vision | EasyOCR | PaddleOCR（不合規，僅對照） |
|---|---|---|---|---|
| 三聯式發票 | 8 | 2.9 秒／0.36 秒 | 53.0 秒／6.63 秒 | 68.6 秒／8.58 秒 |
| 二聯式發票 | 26 | 13.2 秒／0.51 秒 | 173.9 秒／6.69 秒 | 280.9 秒／10.80 秒 |
| 收銀機統一發票 | 104 | 27.6 秒／0.27 秒 | 464.6 秒／4.47 秒 | 637.7 秒／6.13 秒 |
| 電子計算機統一發票 | 16 | 8.0 秒／0.50 秒 | 137.6 秒／8.60 秒 | 203.4 秒／12.71 秒 |
| 電子發票 | 368 | 24.9 秒／0.07 秒 | 186.7 秒／0.51 秒 | 285.6 秒／0.78 秒 |
| **合計** | 522 | 76.5 秒／0.15 秒 | 1015.9 秒／1.95 秒 | 1476.1 秒／2.83 秒 |
| **合計（不含電子發票）** | 154 | 51.6 秒／0.34 秒 | 829.2 秒／5.38 秒 | 1190.5 秒／7.73 秒 |

- **Apple Vision 最快**，EasyOCR 的時間約為它的 13 倍，PaddleOCR 約 19 倍。
- **電子發票平均每張不到 1 秒**：320 張由 QR Code 直接解出，不用 OCR；OCR 的時間都花在其餘 48 張上。
- **時間最多的是收銀機發票**（張數多，而且每張都要 OCR），占三個引擎總時間的 36%～46%。
- **每張最慢的是電子計算機發票**：圖大、字多，EasyOCR 平均 8.60 秒，PaddleOCR 12.71 秒。
- **平均每張比原本的 45 張樣本快很多**（EasyOCR 1.95 秒對 5.7～6.1 秒），是因為這批有七成是電子發票，圖也比較小，不是程式變快。不含電子發票的 154 張，EasyOCR 平均每張是 5.38 秒。

### 與 Windows 的速度對照

Mac 的數字就是上面兩節的。Windows 是 2026-12-30 量的：直接執行（不經過 Docker）、不使用快取，一次只跑一個引擎，每種設定各跑一次（PaddleOCR 的 GPU 版跑了兩次）。

- **Mac**：MacBook Pro（M5、32 GB 記憶體）、macOS 27.3.1，直接執行。
- **Windows**：Windows 11、AMD Ryzen 9 8940HX（16 核）、31 GB 記憶體、NVIDIA RTX 5070 Laptop（8 GB）、Python 3.13.17、easyocr 1.7.2、paddleocr 3.8.0。
  四種設定分別裝在三個虛擬環境裡（兩個引擎的 GPU 版不能裝在一起，見[在 Windows 上安裝](#在-windows-上安裝)）：

  | 虛擬環境 | PyTorch | paddlepaddle | 用來量 |
  |---|---|---|---|
  | CPU | 2.16.0（CPU 版） | 3.2.2 | EasyOCR CPU、PaddleOCR CPU |
  | EasyOCR 用 GPU | 2.14.1（CUDA 13.0） | 沒有裝 | EasyOCR GPU |
  | PaddleOCR 用 GPU | 2.16.0（CPU 版） | paddlepaddle-gpu 3.2.2（CUDA 12.9） | PaddleOCR GPU |

| 引擎 | 機器 | 設定 | 模型載入 | 辨識擷取 522 張 | 平均每張 | 整張全對 | 欄位準確率 |
|---|---|---|---|---|---|---|---|
| Apple Vision | Mac | — | 0.3 秒 | 77 秒 | 0.15 秒<br>不含電子發票 0.34 秒 | 405/522 | 2421/2610 |
| Apple Vision | Windows | 不能使用 | — | — | — | — | — |
| EasyOCR | Mac | CPU | 2.3 秒 | 1016 秒 | 1.95 秒<br>不含電子發票 5.38 秒 | 330/522 | 2080/2610 |
| EasyOCR | Windows | CPU | 4.0 秒 | 1784 秒（29 分 44 秒） | 3.42 秒<br>不含電子發票 9.47 秒 | 331/522 | 2085/2610 |
| EasyOCR | Windows | GPU | 4.1 秒 | 412 秒（6 分 52 秒） | 0.79 秒<br>不含電子發票 2.17 秒 | 332/522 | 2086/2610 |
| PaddleOCR（不合規，僅對照） | Mac | CPU，paddlepaddle 3.2.2 | 3.1 秒 | 1476 秒 | 2.83 秒<br>不含電子發票 7.73 秒 | 451/522 | 2530/2610 |
| PaddleOCR（不合規，僅對照） | Windows | CPU，paddlepaddle 3.2.2 | 4.0 秒 | 513 秒（8 分 33 秒） | 0.98 秒<br>不含電子發票 2.63 秒 | 451/522 | 2530/2610 |
| PaddleOCR（不合規，僅對照） | Windows | GPU，paddlepaddle-gpu 3.2.2 | 4.5～5.0 秒 | 120～131 秒（約 2 分鐘） | 0.23～0.25 秒<br>不含電子發票 0.52～0.59 秒 | 451/522 | 2530/2610 |

Windows 的時間花在哪裡（522 張合計）：

| 引擎 | 設定 | 條碼掃描 | OCR | 顯示卡記憶體尖峰 |
|---|---|---|---|---|
| EasyOCR | CPU | 43 秒 | 1740 秒 | — |
| EasyOCR | GPU | 41 秒 | 371 秒 | 約 7.9 GB |
| PaddleOCR（不合規，僅對照） | CPU | 46 秒 | 467 秒 | — |
| PaddleOCR（不合規，僅對照） | GPU | 39～40 秒 | 81～92 秒 | 約 5.0 GB |

各類型平均每張的時間（秒）：

| 類型 | 張數 | EasyOCR：Mac | EasyOCR：Windows CPU | EasyOCR：Windows GPU | PaddleOCR：Mac | PaddleOCR：Windows CPU | PaddleOCR：Windows GPU |
|---|---|---|---|---|---|---|---|
| 三聯式發票 | 8 | 6.63 | 10.90 | 2.52 | 8.58 | 3.02 | 0.81 |
| 二聯式發票 | 26 | 6.69 | 11.63 | 2.48 | 10.80 | 3.50 | 0.66 |
| 收銀機統一發票 | 104 | 4.47 | 7.90 | 1.87 | 6.13 | 2.08 | 0.42 |
| 電子計算機統一發票 | 16 | 8.60 | 15.50 | 3.42 | 12.71 | 4.58 | 0.83 |
| 電子發票 | 368 | 0.51 | 0.88 | 0.21 | 0.78 | 0.29 | 0.11 |
| **合計** | 522 | 1.95 | 3.42 | 0.79 | 2.83 | 0.98 | 0.23 |
| **合計（不含電子發票）** | 154 | 5.38 | 9.47 | 2.17 | 7.73 | 2.63 | 0.52 |

- **Windows 上最快的是 PaddleOCR 的 GPU 版**（120～131 秒），時間約為 Mac 上 Apple Vision（77 秒）的 1.6～1.7 倍。Windows 上合規的引擎只有 EasyOCR，GPU 版是 412 秒。
- **EasyOCR 用 CPU 時，Windows 的時間約為 Mac 的 1.8 倍**（1784 秒對 1016 秒），各類型都是 1.6～1.8 倍。原因沒有查清，跟原本的 45 張看到的情況一樣。
  改用 GPU 之後比 Windows 的 CPU 快約 4.3 倍，比 Mac 快約 2.5 倍。
- **PaddleOCR 用 CPU 時，Windows 比 Mac 快約 2.9 倍**（513 秒對 1476 秒），GPU 再快約 4 倍，是 Mac 的 11～12 倍。
- **條碼掃描在 Windows 上要 39～46 秒，Mac 是 20 秒。** 這一步只用 CPU，跟引擎、有沒有 GPU 都無關。
  PaddleOCR 的 GPU 版有三成的時間（39～40 秒）是條碼掃描；電子發票那 368 張的 40 秒裡，條碼就占了 25～26 秒。
- **EasyOCR 用 GPU 時顯示卡記憶體幾乎用滿**（尖峰 7853 MiB，顯示卡是 8151 MiB，開始前桌面已經占用 340 MiB）。
  開始後不到 2 分鐘就升到這個數字，之後一直維持到結束。原本的 45 張尖峰是 5.5 GB，這批比較高。PaddleOCR 的尖峰是 4978 MiB。
- **PaddleOCR 的準確率跟 Mac 完全相同**：各類型、各欄位的數字都一樣；CPU 一次、GPU 兩次的錯誤明細（80 筆）也逐筆相同。
- **EasyOCR 的準確率跟 Mac 有幾格出入**，CPU 和 GPU 之間也不完全相同（522 張裡有 13 張的結果不一樣）：

  | 欄位 | Mac | Windows CPU | Windows GPU |
  |---|---|---|---|
  | 整張全對 | 330/522 | 331/522 | 332/522 |
  | 發票類型 | 467/522 | 467/522 | 467/522 |
  | 發票號碼 | 392/522 | 393/522 | 392/522 |
  | 期別 | 465/522 | 467/522 | 466/522 |
  | 開立日期 | 365/522 | 363/522 | 366/522 |
  | 賣方統編 | 391/522 | 395/522 | 395/522 |
  | **合計** | 2080/2610 | 2085/2610 | 2086/2610 |

  欄位準確率是 79.7%（Mac）對 79.9%（Windows），不影響前面[準確度](#準確度)的結論。
  推測是同樣的模型在不同的 CPU、GPU 上算出來的數值有細微差異，沒有逐張查證。
- **PaddleOCR 的 GPU 版兩次是 131 秒、120 秒。** 差的 11 秒都在排最前面的三聯式發票（8 張，第一次 17.5 秒、第二次 6.5 秒），其他類型兩次相差不到 1 秒。
  第一次是環境剛裝好後第一次用 GPU 辨識這批圖，為什麼比較慢沒有查。上面「各類型」的表列的是第二次。

在 Windows 上量的方法（PowerShell；環境的安裝與 GPU 的設定見[在 Windows 上安裝](#在-windows-上安裝)）：

```powershell
# 一定要先設，不然讀 split.json 時會出現 UnicodeDecodeError（見「在 Windows 上安裝」）
$env:PYTHONUTF8 = '1'

# 一次只跑一個引擎。加 -q 不列錯誤明細，輸出只有二十行左右，直接看畫面就可以
.venv\Scripts\python.exe invoice_extract.py eval InvoiceTestData --engine easyocr -q
.venv\Scripts\python.exe invoice_extract.py eval InvoiceTestData --engine paddle -q

# EasyOCR 改用 GPU（要先裝 CUDA 版的 PyTorch）
$env:EASYOCR_GPU = '1'
.venv\Scripts\python.exe invoice_extract.py eval InvoiceTestData --engine easyocr -q
```

- 要填的數字都在輸出裡：`[時間] 引擎｜模型載入…辨識擷取 522 張共…` 那一行是總計，下面的「各類型小計」是第二張表，`#####` 那一行是準確率。
- 那台機器要有同一份 `InvoiceTestData/` 資料夾（含 `split.json`）。
- PaddleOCR 的 GPU 版裝在另一個虛擬環境，指令相同，換成那個環境的 `python.exe`；偵測到顯示卡會自動使用，不用設環境變數。
- 顯示卡記憶體的尖峰是另外開一個視窗執行 `nvidia-smi --query-gpu=memory.used --format=csv -lms 500` 記錄的，包含桌面本來就占用的部分。

## 樣本與標註

```
統一發票Samples/
├── split.json                 # 研究集（train）與驗證集（test）的圖片清單
├── 二聯式發票/
│   ├── 二聯式發票1.jpg
│   ├── 二聯式發票1.json       # 同名的標註答案
│   └── …
├── 三聯式發票/
├── 收銀機統一發票/
├── 電子計算機統一發票/
└── 電子發票/
```

標註檔的格式：

```json
{
  "invoiceType": "收銀機統一發票",
  "invoiceNumber": "EF-74834078",
  "invoicePeriod": "11510",
  "invoiceDate": "2026-10-20",
  "sellerBan": "14312721"
}
```

新增樣本：

1. 把圖片和同名的 `.json` 放進對應類型的資料夾。
2. 把圖片路徑加到 `split.json` 的 `train` 或 `test` 清單（格式同清單裡既有的項目）。
3. 同一張發票的不同照片要放在同一邊，避免驗證集的分數失真。

樣本資料夾裡是真實的發票。它有納入版本控制，但不會被打包進 Docker image。

另外有一個 `InvoiceTestData/` 資料夾（522 張），結構和標註格式相同，全部列在 `split.json` 的 `test`，見[新驗證集](#新驗證集invoicetestdata522-張)。

## 測試

```bash
pip install -r requirements-dev.txt
pytest tests/ -v
```

| 檔案 | 內容 |
|---|---|
| `tests/test_api.py` | 3 個端點、各種接受的檔案格式（含 PDF、GIF）、多頁檔案只取第 1 頁、各種錯誤情境、模型只載入一次 |
| `tests/test_date_crop.py` | 手開發票的日期裁切重讀：找位置、裁切範圍、解析月日、採用條件、哪些情況不做（不需要 OCR 引擎） |
| `tests/test_label_date.py` | 電子計算機發票的日期：核准函的日期不採用、沒有佐證的日期不採用、用「中華民國」標籤的位置找、裁切重讀；類型判斷：靠「檢查號碼」認電子計算機發票、由上往下第一個出現的標題決定類型（收銀機發票下方印著「電子發票」宣傳方框、發票上下還有別的文字的情況）、備用線索不看位置（不需要 OCR 引擎） |
| `tests/test_eval_timing.py` | `eval` 的時間統計：總計與各發票類型的小計、依標註的類型分組、讀不了的圖不算在內（不需要 OCR 引擎） |
| `tests/test_number_steps.py` | 發票號碼的補找步驟（每一步採用與不採用的例子、先後順序）、賣方統編的檢查碼（不需要 OCR 引擎） |
| `tests/test_no_files.py` | 辨識流程不寫快取、不建立暫存檔、不啟動子行程、上傳檔不落地 |

測試用的圖片是程式當場畫出來的，不需要樣本資料夾。測試會使用這台機器的預設引擎。

## 專案結構

```
taiwan_invoice_ocr/
├── invoice_extract.py          # 發票欄位擷取：規則 + 指令列（extract / eval / dump）
├── engines.py                  # 三個 OCR 引擎與條碼掃描的統一介面（模型只載入一次）
├── apple_ocr.py                # Apple Vision 文字辨識（可單獨執行）
├── ocr.py                      # EasyOCR 文字辨識（可單獨執行）
├── paddle_ocr.py               # PaddleOCR 文字辨識（可單獨執行；不合規，僅對照）
├── scan_barcode.py             # 一維條碼與 QR Code 掃描（可單獨執行）
├── text_order.py               # OCR 結果的排序與分行（供其他程式匯入）
├── paddle_vl.py                # PaddleOCR-VL 文件解析（與發票擷取無關）
├── app/                        # REST API
│   ├── main.py                 # FastAPI 入口 + lifespan（預先載入模型）+ 錯誤處理
│   ├── routers/invoice.py      # endpoints
│   ├── services/ocr_service.py # 選引擎、檢查上傳檔、呼叫 invoice_extract
│   ├── schemas/invoice.py      # 回應的資料結構
│   └── core/
│       ├── config.py           # 設定（環境變數）
│       ├── logging_config.py   # Logging 設定（JSON、寫檔、換檔）
│       └── middleware.py       # Request logging
├── ui/streamlit_app.py         # Demo 網頁（REST API 的用戶端）
├── scripts/
│   ├── download_models.py      # 預先下載模型（Docker build 時執行）
│   ├── start_demo.sh           # Demo image 的啟動指令（API + 網頁）
│   ├── setup_mac.sh            # 在 Mac 上建立環境（.venv、套件、模型）
│   └── run_local.sh            # 本機同時啟動 API + 網頁
├── tests/
├── Dockerfile                  # 兩個 target：api、demo
├── docker-compose.yml
├── requirements*.txt
├── 統一發票Samples/             # 樣本與標註（不進 Docker image）
└── InvoiceTestData/            # 新驗證集 522 張（全部是驗證集；不進 Docker image）
```

程式之間的關係：

```
指令列 invoice_extract.py ─┐
REST API app/ ─────────────┴→ invoice_extract.extract_image() → engines.py → apple_ocr / ocr / paddle_ocr / scan_barcode
Demo 網頁 ui/ ─HTTP→ REST API
```

## 環境變數

REST API：

| 變數 | 說明 | 預設值 |
|---|---|---|
| `DEFAULT_ENGINE` | 請求沒指定引擎時用哪一個。`auto` 是依序挑第一個可用的：apple → easyocr → paddle | `auto` |
| `PRELOAD_ENGINES` | 啟動時預先載入模型的引擎。`default`（預設引擎）、`all`（全部可用的）、逗號分隔的清單，或留空（都不預先載入） | `default`；用 `run_local.sh`、Demo image、docker compose 啟動時是 `all` |
| `MAX_UPLOAD_MB` | 上傳檔案的大小上限（MB） | `20` |
| `LOG_LEVEL` | Log 等級 | `info` |
| `LOG_DIR` | Log 檔的資料夾 | `./logs`（Docker 裡是 `/app/logs`） |
| `LOG_TO_FILE` | 是否寫 log 檔。`false` 只輸出到終端機 | `true` |
| `PADDLE_MAX_SIDE` | 交給 PaddleOCR 前，圖片長邊超過這個像素數就先縮小。`0` 是不縮小 | `2000` |
| `EASYOCR_MAX_SIDE` | 交給 EasyOCR 前，圖片長邊超過這個像素數就先縮小（主要是為了省記憶體）。`0` 是不縮小 | `1600` |
| `EASYOCR_GPU` | EasyOCR 是否使用 NVIDIA GPU（需安裝 CUDA 版 PyTorch）。`1` 是使用；`auto` 是有 CUDA 版 PyTorch 而且看得到顯示卡才使用 | 不使用；Docker image 是 `auto` |
| `EASYOCR_THREADS` | EasyOCR（PyTorch）在 CPU 上用幾條執行緒。`0` 是自動（PyTorch 的預設值）。在 Windows 上，PaddleOCR 在同一個行程裡辨識過之後會把這個數字改成 1（Linux 容器裡沒有這個現象），所以每次辨識前都會設回來 | `0` |
| `PORT` | API 的埠（Docker 與啟動腳本使用） | `8000` |
| `WORKERS` | uvicorn 的 worker 數（只有 API image 使用）。每個 worker 各自載入一份模型 | `1` |

Demo 網頁：

| 變數 | 說明 | 預設值 |
|---|---|---|
| `API_URL` | REST API 的位址 | `http://localhost:8000` |
| `UI_PORT` | 網頁的埠（Docker 與啟動腳本使用） | `8501` |

## 已知限制

- **多頁的檔案只辨識第 1 頁。** 多頁 PDF、GIF 動畫、多頁 TIFF 的第 2 頁以後不會被處理；API 用 `pages` 回報總頁數，但不會回傳其他頁的結果。
- **手寫的開立日期讀不好。** 手開發票（二聯式、三聯式）的失分大多在這個欄位，三個引擎都一樣。沒讀到時會裁切放大再讀一次，但 20 張裡仍有 7～18 張是空白；PaddleOCR 和 Apple Vision 還可能漏掉十位數，把 17 日讀成 7 日。
- **Apple Vision 的辨識結果會隨 macOS 版本改變。** 這台 Mac 從 macOS 26.6.2 升級到 27.3.1 後，同一份程式的欄位準確率從 203/225 變成 187/225，
  填錯的欄位從 1 個變成 11 個；程式沒辦法指定要用哪一版。升級系統前後都要重新驗證，見 [macOS 版本對 Apple Vision 的影響](#macos-版本對-apple-vision-的影響)。
- **電子計算機發票的開立日期，「中華民國」標籤或旁邊的數字沒讀好就是空白，期別也跟著空白。** 樣本裡有三種情況：
  標籤被別的字蓋住（電子計算機發票3 的「中華民國」上面疊印了另一行字，Apple Vision、EasyOCR 都讀不到）；
  年份前面的「國」被讀成別的字（電子計算機發票2，Apple Vision 讀成 `民甲)7年`）；
  數字被讀成字母（電子計算機發票6，Apple Vision 把 `05` 讀成 `os`）。
  只印「日期：107/10/05」而沒有「民國」字樣的版面也會是空白；樣本裡沒有這種發票，沒有驗證過。
- **類型的標題完全沒被讀到、卻讀到下面別的類型字樣時，類型會填錯。** 類型是看由上往下第一個出現的類型字樣；
  收銀機發票的標題沒讀到、只讀到紙捲下方「電子發票　替你對獎」的宣傳方框時，會被當成電子發票（新驗證集裡 EasyOCR 有 1 張）。
  發票上方拍到的其他文字如果剛好有「電子發票」「三聯式」這類字樣，也會被當成標題；兩批樣本裡沒有這種照片，沒有驗證過。
- **照片裡的發票是倒的或橫的，大部分欄位都讀不好。** 手機拍照時會把「手機是直拿、橫拿還是倒拿」記在照片檔裡，程式會照這個記錄把圖轉正。
  但手機不知道發票怎麼擺：發票相對於手機是倒著放的，或是掃描時紙放反了，檔案裡不會有記錄；程式也不會看圖的內容去判斷字是不是倒的，所以圖會維持倒的。
  把原本樣本裡 36 張非電子發票的圖轉向後給 Apple Vision 辨識：類型大致還認得（轉 90、180、270 度各對 34、35、36 張），
  但另外 4 個欄位從答對 107/144 掉到 61～70/144。倒著的收銀機發票如果印有上面說的宣傳方框，方框會變成最先出現的類型字樣，類型也會錯。
- **日期的數字讀錯一碼不會被發現。** Apple Vision 和 EasyOCR 都把電子計算機發票5 的 6 日讀成 5 日，格式和位置都正確，會照樣輸出。
- **電子計算機發票找日期的範圍和放大倍數是看著 6 張樣本定的**（往右 12 個字寬、上下 1.5 個字高、放大 2 倍），版面差很多的發票可能找不到。
- **發票號碼的放大重讀幫助有限。** 在 macOS 27 上，Apple Vision 重讀了 2 張，只救回電子計算機發票5（macOS 26 時救回 2 張收銀機發票）；
  EasyOCR 重讀了 6 張，都沒有救回來，收銀機號碼仍然只對 3/10。8 碼數字本身要先讀完整，字軌和數字都沒讀好的救不回來。
- **讀錯但格式正確的發票號碼不會被發現。** 只有沒讀到號碼才會補找，第一次就讀錯一碼的會照樣輸出。
- **字軌是 NO、EL、AX、TE、ID 的發票**，補找的做法只用自編的例子驗證過，沒有真實樣本：
  - 可能填錯：真正的號碼沒讀到，而發票上另外印了 `NO27001234` 這種沒有冒號的編號，或漏了 T 的電話 `EL27001234`，會被當成發票號碼。以前這種情況是空白。
  - 可能填錯：號碼是 `EL27001234` 而且第一次就讀對時，收銀機、電子計算機發票仍會先放大重讀；重讀如果誤讀成 `HL27001234`，就會輸出 HL。
  - 可能空白：`NO` 和數字直接相連，8 碼又剛好通過統編檢查碼時（隨機號碼約 1/5），會被當成賣方統編，號碼維持空白。中間有 `-` 就沒有這個問題。
- **樣本數很少**，而且新加的收銀機發票和電子發票來自少數幾家店、同一種拍攝方式，分數不代表各種店家和拍攝條件。
- **Docker 裡合規的引擎只有 EasyOCR**，它的準確率明顯低於 Apple Vision。正式環境如果要用 Docker 又要有接近 Apple Vision 的準確率，需要另外找合規的引擎。
- **收銀機發票的墨水會褪色**，放了兩三個月的發票，點陣字可能整行漏讀。
- **電子發票的 QR Code 常因紙張彎曲或列印瑕疵解不出來。** 程式會修補後重試，仍然失敗就改用 OCR。拍照時把發票壓平、正對鏡頭，成功率最高。
- **同一個引擎一次只跑一個請求**，同時進來的請求會排隊（不同引擎的請求可以同時跑）。實測過拿掉這個限制、讓多個執行緒同時用同一個模型的結果：

  | 引擎 | 多執行緒同時辨識，結果與一次一張逐字相同的次數 | 同時跑的處理量 |
  |---|---|---|
  | PaddleOCR | 2 個執行緒 11/12；4 個執行緒 18/24，另有 1 次程式錯誤 | 1.0 倍 |
  | EasyOCR | 2、4、8 個執行緒共 84/84 | 約 1.2～1.3 倍 |
  | Apple Vision | 4、8 個執行緒共 312/312 | 約 1.2 倍 |

  - **PaddleOCR 不能同時跑**：它不會當掉也不會報錯，而是回傳別張圖的內容。這個限制對它是必要的。
  - **EasyOCR、Apple Vision 實測沒有問題，但套件沒有保證可以這樣用**，改版後也可能改變。
  - **同時跑也快不了多少**（辨識一張圖時運算資源已經用得差不多），記憶體的尖峰卻會隨同時辨識的張數增加，所以三個引擎都維持一次一個。
  - 要提高處理量，請開多個行程（`WORKERS`）或多個容器，每個各有一份模型；記憶體要乘上行程數。
  - 以上是在這台 Mac 上直接執行的測試，沒有對 REST API 做過整體的壓力測試。
- **API 沒有認證機制。** 對外開放前需要自行加上（例如放在 API Gateway 後面）。

## 授權

程式碼以 [MIT License](LICENSE) 授權。

- **授權只涵蓋程式碼與文件。** `統一發票Samples/`、`InvoiceTestData/` 裡的發票圖片與標註是測試資料，上面的版面、店家資料、交易內容不屬於本專案，**不在 MIT 授權的範圍內**，僅供測試與重現準確率使用。
- **`InvoiceTestData/` 的來源**：522 張圖片大多蒐集自 Wikimedia 上公開的圖片，授權依各圖在 Wikimedia 上原本的標示；另有十幾張是實際的發票，敏感資料與品項、金額已經遮蓋。
- **第三方套件各有自己的授權**，本專案沒有包含它們的原始碼，安裝時由 pip 取得：
  - Apache 2.0：EasyOCR、zxing-cpp、OpenCV、Streamlit、requests、python-multipart、PaddleOCR／PaddlePaddle（選用）
  - MIT：FastAPI、pydantic、pyobjc
  - BSD：PyTorch、NumPy、uvicorn、pypdfium2（BSD-3／Apache 2.0；底層的 PDFium 是 Google 的專案）
  - MIT-CMU：Pillow
- 散布 Docker image 時，image 裡含有上述套件，須保留它們各自的授權聲明（pip 安裝時已隨套件放在 image 裡）。
- 上面的套件授權是整理時的認知，正式發布前請以各套件目前版本的授權檔為準（可用 `pip-licenses` 檢查）。
