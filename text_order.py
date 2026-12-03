"""OCR 結果的排序與合併工具（ocr.py、paddle_ocr.py、apple_ocr.py 共用）。

只使用 Python 標準功能，不依賴任何套件，任何虛擬環境都能匯入。

每筆結果的格式：
    {"text": str, "confidence": float | None, "box": [[x, y], [x, y], [x, y], [x, y]]}
"""

from __future__ import annotations


def _y_range(r: dict) -> tuple[float, float]:
    ys = [p[1] for p in r["box"]]
    return min(ys), max(ys)


def group_lines(results: list[dict]) -> list[list[dict]]:
    """依座標把文字框分組成「行」：由上到下排列各行，每行內由左到右排列。

    OCR 引擎回傳的順序通常是依它自己切出的區塊，不保證是閱讀順序。
    判斷方式：兩個框的垂直中心差距小於「較矮那個框」高度的一半，就視為同一行。
    """
    lines: list[dict] = []  # 每行記錄 center（平均中心 y）、height（平均高度）、items
    for r in sorted(results, key=lambda r: sum(_y_range(r)) / 2):
        top, bottom = _y_range(r)
        cy, h = (top + bottom) / 2, max(bottom - top, 1)
        best = None
        for line in lines:
            dist = abs(cy - line["center"])
            if dist <= 0.5 * min(h, line["height"]) and (best is None or dist < best[0]):
                best = (dist, line)
        if best:
            line = best[1]
            n = len(line["items"])
            line["center"] = (line["center"] * n + cy) / (n + 1)
            line["height"] = (line["height"] * n + h) / (n + 1)
            line["items"].append(r)
        else:
            lines.append({"center": cy, "height": h, "items": [r]})

    lines.sort(key=lambda l: l["center"])
    return [sorted(l["items"], key=lambda r: min(p[0] for p in r["box"])) for l in lines]


def merge_line(items: list[dict]) -> dict:
    """把同一行的多個文字框合併成一筆：文字以空格連接，框取外接矩形，信心值取最低。"""
    xs = [p[0] for r in items for p in r["box"]]
    ys = [p[1] for r in items for p in r["box"]]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    confs = [r["confidence"] for r in items]
    return {
        "text": " ".join(r["text"] for r in items),
        # 任一片段沒有信心值（例如 easyocr 段落模式）就整行都視為沒有
        "confidence": None if any(c is None for c in confs) else min(confs),
        "box": [[x0, y0], [x1, y0], [x1, y1], [x0, y1]],
    }


def arrange(results: list[dict], order: str = "reading", merge_lines: bool = False) -> list[dict]:
    """依選項整理結果。

    order：reading＝由上到下、由左到右；raw＝保留 OCR 引擎原始順序
    merge_lines：把同一行的片段合併成一筆（會自動依閱讀順序）
    """
    if merge_lines:
        return [merge_line(items) for items in group_lines(results)]
    if order == "reading":
        return [r for items in group_lines(results) for r in items]
    return results


def add_arguments(parser) -> None:
    """在 argparse 加上 --order 與 --merge-lines 選項。"""
    parser.add_argument("--order", choices=["reading", "raw"], default="reading",
                        help="結果排序：reading＝由上到下、由左到右（預設）；raw＝OCR 引擎原始順序")
    parser.add_argument("--merge-lines", action="store_true",
                        help="把同一行的文字片段合併成一行（例如字距很寬被切開的標題、表格的同一列）")
