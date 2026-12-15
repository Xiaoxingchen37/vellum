"""图和表的原页范围：题注定位之后，往外扩到整张图或整张表。

图优先用 PDF 图形边界（figure_geometry），表格和认不出图形的图按题注所在栏估算。
栏和重叠判断的小工具 pdfwork 截重叠、补公式框时也用。"""
from __future__ import annotations

import json
import unicodedata
from pathlib import Path


def _norm_alnum(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKC", s).lower() if ch.isalnum())


def _table_tokens(block: dict) -> list[str]:
    """抽取表头与单元格中较有区分度的归一化词元，用于判断表体在表题上方还是下方。"""
    seen: set[str] = set()
    tokens: list[str] = []
    for field in ("head", "rows"):
        matrix = block.get(field) or []
        if not isinstance(matrix, list):
            continue
        for row in matrix:
            cells = row if isinstance(row, list) else [row]
            for cell in cells:
                norm = _norm_alnum(str(cell or ""))
                if len(norm) >= 2 and norm not in seen:
                    seen.add(norm)
                    tokens.append(norm)
    tokens.sort(key=len, reverse=True)
    return tokens[:60]


def _detect_table_caption_pos(block: dict, up_c: list, dn_c: list) -> str:
    """判断表题在表上方 ("above") 还是表下方 ("below")。

    1. 优先用表头/单元格词元命中数比对上方与下方间隙（可准确区分同页连续多张表均为表题在下的场景）；
    2. 词元匹配无法区分时（如纯图/缺文字或表为空），退回字符量比例判定；
    3. 仍无法区分时默认学术论文最常见的 "above"。
    """
    tokens = _table_tokens(block)
    if tokens and (up_c or dn_c):
        up_text = _norm_alnum("".join(c[0] for c in up_c))
        dn_text = _norm_alnum("".join(c[0] for c in dn_c))
        up_hits = sum(1 for tok in tokens if tok in up_text)
        dn_hits = sum(1 for tok in tokens if tok in dn_text)
        if up_hits != dn_hits and max(up_hits, dn_hits) >= 2:
            return "below" if up_hits > dn_hits else "above"
    return "below" if len(up_c) >= 20 and len(up_c) > len(dn_c) * 2 else "above"


def overlap_x(a: list, x0: float, x1: float) -> bool:
    return max(a[0], x0) < min(a[2], x1) - 0.01


def column(locs: list[dict], box: list) -> tuple[float, float] | None:
    """双栏页上 box 所在那一栏的左右边界；单栏页或 box 本身横跨两栏时返回 None。"""
    left = [l["box"] for l in locs if l["box"][2] <= 0.55]
    right = [l["box"] for l in locs if l["box"][0] >= 0.45]
    if len(left) < 2 or len(right) < 2 or box[2] - box[0] > 0.5:
        return None
    col = right if (box[0] + box[2]) / 2 >= 0.5 else left
    return min(b[0] for b in col), max(b[2] for b in col)


def page_locs(layout: dict, page: int) -> list[dict]:
    locs = [{"page": page, "box": box, "src": loc["src"], "_parent": loc}
            for loc in layout.values() if loc["page"] == page
            for box in loc.get("boxes") or [loc["box"]]]
    for loc in layout.values():
        cont = loc.get("cont")
        if cont and cont.get("page") == page:
            for box in cont.get("boxes") or []:
                locs.append({"page": page, "box": box, "src": loc["src"], "_parent": loc, "_cont": True})
    return locs


def _gap_chars(chars: list, x0: float, x1: float, top: float, bottom: float) -> list:
    if bottom <= top:
        return []
    return [c for c in chars if c[0].strip() and c[1] >= x0 - 0.01 and c[3] <= x1 + 0.01
            and c[2] >= top and c[4] <= bottom]


def extend_captioned(blocks: list[dict], layout: dict, root: Path | None = None):
    """图优先用 PDF 图形边界（模型给的框只用来认图）；认不出时用模型的框，没有框再按题注所在栏估算。"""
    from .figure_geometry import locate_figures
    visual = locate_figures(root, blocks, layout) if root else {}
    chars_cache: dict[int, list] = {}

    def page_chars(pn: int) -> list:
        if pn not in chars_cache:
            path = root / "extract" / f"page-{pn:03d}.chars.json" if root else None
            chars_cache[pn] = json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else []
        return chars_cache[pn]

    for block in blocks:
        loc = layout.get(block.get("id"))
        if block.get("type") not in ("table", "figure") or not loc or loc.get("src") == "manual":
            continue
        if block["id"] in visual:
            loc.update(visual[block["id"]])
            loc.pop("boxes", None)
            loc["src"] = "graphic"
            continue
        if block.get("box"):
            layout[block["id"]] = {"page": block.get("page", loc["page"]), "box": block["box"], "src": "manual"}
            continue
        x0, y0, x1, y1 = loc["box"]
        orig_y0, orig_y1 = y0, y1
        others = [l for l in page_locs(layout, loc["page"]) if l["_parent"] is not loc]
        col = column(others, loc["box"])
        if col:
            x0, x1 = col
        elif x1 - x0 < 0.45 and (abs((x0 + x1) / 2 - 0.5) > 0.1 or x1 <= 0.52 or x0 >= 0.48):  # 窄题注偏在一侧：正文绕排的小表/小图
            x0, x1 = max(0.05, x0 - 0.02), min(0.95, x1 + 0.02)
        else:
            x0, x1 = min(x0, 0.15), max(x1, 0.85)
        same_col = [l["box"] for l in others if overlap_x(l["box"], x0, x1)]
        above = [b[3] for b in same_col if b[3] < orig_y0]
        below = [b[1] for b in same_col if b[1] > orig_y1]
        above_bound = min(orig_y0, max(above) + 0.005 if above else 0.06)
        below_bound = max(orig_y1, min(below) - 0.005 if below else 0.94)

        pos = block.get("caption_pos")
        chars = page_chars(loc["page"]) if block.get("type") == "table" else []
        up_c = _gap_chars(chars, x0, x1, above_bound, orig_y0 - 0.002) if chars else []
        dn_c = _gap_chars(chars, x0, x1, orig_y1 + 0.002, below_bound) if chars else []
        if pos not in ("above", "below"):
            if block.get("type") == "table":
                pos = _detect_table_caption_pos(block, up_c, dn_c)
            else:
                pos = "below"

        if pos == "below":
            y0 = above_bound
            if up_c:
                y0 = max(above_bound, min(c[2] for c in up_c) - 0.008)
            y0 = min(y0, orig_y0)
        else:
            y1 = below_bound
            if dn_c:
                y1 = min(below_bound, max(c[4] for c in dn_c) + 0.008)
            y1 = max(y1, orig_y1)
        loc["box"] = [x0, round(y0, 4), x1, round(y1, 4)]
        loc.pop("boxes", None)  # 图表框要包含图像本身，按题注扩展后用整个区域。
        loc["src"] = "caption"  # 撑过的框旁边常有绕排正文，后面截重叠时不能再截它
        if block.get("type") == "table":
            loc["caption_pos"] = pos
