# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel's column-width and row-height units.

Port of the original's ``ledger/js/model.js`` (``M.mdw``, ``M.widthToPx``, ``M.defaultColPx``,
``M.fontRowPt``). Column widths in SpreadsheetML count characters of the workbook default
font's maximum digit width (MDW); default row heights follow the default font.
"""

from __future__ import annotations

import math
from collections.abc import Iterable

# Maximum digit width per point of font size, for the faces Excel workbooks commonly use
_MDW_PER_PT: dict[str, float] = {
    # Calibri 11's maximum digit width is 7px at 96 dpi in Excel itself (its 8.43-character
    # default column is 64px). The 8px of a browser reference made every Calibri column
    # ~14% wider than in Excel 2010, pushing columns off screen (#744).
    "calibri": 7.0 / 11.0,
    "arial": 7.0 / 10.0,
    "aptos narrow": 7.0 / 11.0,
    "aptos": 7.5 / 11.0,
    "cambria": 7.0 / 11.0,
    "times new roman": 7.0 / 12.0,
    "verdana": 8.0 / 10.0,
    "tahoma": 7.0 / 10.0,
    "courier new": 8.0 / 10.0,
    "segoe ui": 7.0 / 10.0,
    "ms pgothic": 8.0 / 11.0,
    # Century Gothic is a wide face: its digits are ~0.55em, 8px at 11pt, as are those of the
    # faces the reference draws it with when it is missing (TeX Gyre Adventor, URW Gothic,
    # Futura, Arial). The 7px fallback left every column of a Century Gothic workbook ~12%
    # too narrow, so its tables ended well short of the reference's.
    "century gothic": 8.0 / 11.0,
    # East Asian faces. Excel itself gives 宋体 (SimSun) and 等线 (DengXian) 11pt an 8px
    # maximum digit width at 96 dpi: the default 8.38-character column is 72px, and every
    # twoCellAnchor in Excel-saved R1 workbooks (#780) lines its from/to cells up with
    # the shape's own a:xfrm width only at 8px. The 7px (SimSun) and 9px (DengXian) of a
    # browser reference made Ledger's columns ~12% too narrow or too wide, so shapes
    # anchored to cells shrank (their one-line CJK labels wrapped) or ran off screen.
    "等线": 8.0 / 11.0,
    "dengxian": 8.0 / 11.0,
    "微软雅黑": 8.0 / 11.0,
    "microsoft yahei": 8.0 / 11.0,
}

# Faces whose digits are exactly half an em wide: 8px at 11pt (a 15px em) and still 8px at
# 12pt (16px), where a width per point would give 9 (#877).
_HALF_EM_DIGITS = frozenset({"宋体", "simsun", "新宋体", "nsimsun", "黑体", "simhei"})

# Digit width per em of the faces whose columns were measured in Excel 2010 at 200%
# display scaling (#904): 7.5px at 96 dpi units for Arial 10, Calibri 11 and 宋体 11.
_DIGIT_EM: dict[str, float] = {
    "arial": 0.556,
    "calibri": 0.507,
    "aptos narrow": 0.507,  # Excel 2010 lacks the face: 7.5px columns (#921)
    "verdana": 0.636,
    **dict.fromkeys(_HALF_EM_DIGITS, 0.5),
    # 63.5px for a column of 8.5 characters: 7.5px a digit at 11pt (#967)
    **dict.fromkeys(("等线", "dengxian"), 0.517),
    # The face's own digit width, 1104 of 2048 units: 8px at 11pt, as at 100%
    **dict.fromkeys(("微软雅黑", "microsoft yahei"), 0.539),
}
_SIMSUN = ("宋体", "simsun", "新宋体", "nsimsun")
_PMINGLIU = ("新細明體", "pmingliu")
# Row header widths measured in the same captures, by the workbook's default font (#989)
_ROW_HEADER_PX_AT_200: dict[tuple[str, float], int] = {
    **{(name, 11.0): 28 for name in (*_SIMSUN, "calibri", "等线", "dengxian")},
    **{(name, 12.0): 30 for name in _PMINGLIU},
    **{(name, 12.0): 31 for name in _SIMSUN},  # poi__45540_form_Header.xlsx (#990)
    ("verdana", 10.0): 34,  # 58616.xlsx (#990)
}
# Row heights measured in the same captures, where they differ from those at 100%
_ROW_PT_AT_200: dict[tuple[str, float], float] = {
    ("calibri", 11.0): 14.25,
    ("aptos narrow", 11.0): 14.25,  # 18.5px measured, to a whole pixel (#921)
    # 42 device pixels: the 宋体 12 rows of stress020 and 5c39bbfe2e07e (#920)
    **{(name, 12.0): 15.75 for name in _SIMSUN},
    **{(name, 20.0): 26.25 for name in _SIMSUN},  # row 1 of stress020 (#989)
}
# Automatic heights Excel makes *smaller* at 200%: the heights a file caches at 100% (without
# and with a cell border) and the height measured in the captures (#967).
_ROW_PT_SHRUNK_AT_200: dict[tuple[str, float], tuple[tuple[float, float], float]] = {
    **{(name, 11.0): ((16.5, 17.25), 15.0) for name in ("微软雅黑", "microsoft yahei")},
    ("trebuchet ms", 11.0): ((16.5, 17.25), 14.25),  # row 1 of NoExtDataB1.xlsx (#969)
    ("times new roman", 11.0): ((15.0,), 13.5),  # row 3 of stress020.xlsx (#989)
}

# Row height (pt) Excel gives the default font at common sizes
_ROW_PT: dict[str, dict[int, float]] = {
    "arial": {
        8: 11.25,
        9: 12,
        10: 12.75,
        11: 14.25,
        12: 15,
        14: 18,
        16: 20.25,
        18: 23.25,
        20: 25.5,
        24: 30,
    },
    "calibri": {
        8: 11.25,
        9: 12,
        10: 12.75,
        11: 15,
        12: 15.75,
        14: 18.75,
        16: 21,
        18: 23.25,
        20: 26.25,
        24: 31.5,
    },
    # Other sizes follow the 11pt height below; 12pt is 14.25 in the files Excel saves.
    **{name: {12: 14.25, 20: 25.5} for name in _SIMSUN},
    # The defaultRowHeight Excel saves for the face at 12pt; 21.5px measured at 200% (#989)
    **{name: {12: 16.5} for name in _PMINGLIU},
}
# East Asian faces, from their row height at 11pt in localized Excel workbooks
_EA_ROW_PT_AT_11: dict[str, float] = {
    "ms pgothic": 13.5,
    "ms gothic": 13.5,
    "yu gothic": 18.75,
    "malgun gothic": 16.5,
    "simsun": 13.5,
    "宋体": 13.5,
    "nsimsun": 13.5,
    "新宋体": 13.5,
    "pmingliu": 14.25,
    "新細明體": 14.25,
    "等线": 14.0,
    "dengxian": 14.0,
    "微软雅黑": 15.0,
    "microsoft yahei": 15.0,
}

DEFAULT_MDW = 7

#: ``sheet.extra`` key of ``{column: (px, width text)}``: the widths a file states, as it
#: writes them. An entry counts only while its column is still ``px`` wide, so resizing a
#: column drops the text and undoing that brings it back (as ``row_heights`` does for rows).
COL_WIDTH_TEXT = "xlsx_col_width_text"

_screen_scale = 1.0
_scale_pinned = False


def set_screen_scale(scale: float, *, pin: bool = False) -> None:
    """Size columns as Excel does on a screen with this display scaling (1.0 = 96 dpi).

    Excel rounds a font's digit width to a whole *device* pixel, so the same column is
    64px wide at 100% but 68 at 200%. Sheets take the scale that is set when they are
    read. ``pin`` keeps it against later calls, for comparing with a given capture.
    """
    global _screen_scale, _scale_pinned
    if _scale_pinned and not pin:
        return
    _screen_scale = min(4.0, max(1.0, float(scale or 1.0)))
    _scale_pinned = pin


def screen_scale() -> float:
    """The display scaling columns are sized for."""
    return _screen_scale


def excel_mdw(font_family: str | None, font_size: float | None) -> float:
    """Maximum digit width in 96 dpi pixels for a font (a whole number at 100% scaling)."""
    name = (font_family or "Arial").strip().lower()
    sz = font_size or 11
    if _screen_scale > 1.0 and name in _DIGIT_EM:
        em = round(sz * 96 / 72 * _screen_scale)
        return max(5.0, math.floor(_DIGIT_EM[name] * em + 0.5) / _screen_scale)
    if name in _HALF_EM_DIGITS:
        return max(5, math.ceil(round(sz * 96 / 72) / 2))
    k = _MDW_PER_PT.get(name, 7.0 / 11.0)
    return max(5, int(round(k * sz)))


def width_to_px(width: float, mdw: float) -> int:
    """Column width in characters (``<col width>``, ``defaultColWidth``) to pixels."""
    if not float(mdw).is_integer():
        return math.floor(width * mdw + 0.5)
    return math.trunc(((256 * width + math.trunc(128 / mdw)) / 256) * mdw)


def px_to_width(px: float, mdw: float) -> float:
    """Pixels to the column width in characters that ``width_to_px`` maps back to ``px``."""
    return math.trunc((px / mdw) * 256) / 256


def px_to_chars(px: float, mdw: float) -> float:
    """Pixels to the width Excel's Column Width dialog shows (characters, no padding)."""
    return max(0.0, math.trunc((px - 5) / mdw * 100 + 0.5) / 100) if px > 0 else 0.0


def chars_to_px(chars: float, mdw: float) -> int:
    """Column Width dialog characters to pixels (8.43 -> 64 at Arial 10)."""
    return int(math.trunc(chars * mdw + 5 + 0.5)) if chars > 0 else 0


def default_col_px(
    mdw: float, default_col_width: float | None, base_col_width: float | None
) -> int:
    """Default column width in pixels from ``<sheetFormatPr>``."""
    if default_col_width is not None:
        return width_to_px(default_col_width, mdw)
    base = 8.0 if base_col_width is None else base_col_width
    if float(mdw).is_integer():
        return math.ceil((base * mdw + 5) / 8) * 8
    # The padding and the rounding to 8 are in device pixels.
    digit = round(mdw * _screen_scale)
    device = math.ceil((base * digit + 2 * math.ceil(digit / 4) + 1) / 8) * 8
    return math.floor(device / _screen_scale + 0.5)


def row_header_px(font_family: str | None, font_size: float | None) -> int:
    """Least width of the row headers on this screen; 0 where Excel's was not measured."""
    if _screen_scale != 2.0:
        return 0
    key = ((font_family or "Arial").strip().lower(), float(font_size or 11))
    return _ROW_HEADER_PX_AT_200.get(key, 0)


def pivot_indent_px(row_face: str) -> int:
    """Width of one row level of a compact PivotTable on this screen, 0 if not measured.

    28px in Pivot4.xlsx, whose sheet Excel shows in 宋体 (#992).
    """
    return 28 if _screen_scale == 2.0 and row_face.strip().lower() in _SIMSUN else 0


def body_row_face(font_family: str, hans_face: str) -> str:
    """The face that sizes the rows of a theme body font in Chinese Excel.

    It shows the theme's body font in the theme's own Chinese face, so Calibri rows of
    a theme with 宋体 are those of 宋体: 18px at 200%, not 19 (#989). Only that was measured.
    """
    if _screen_scale == 2.0 and hans_face.strip().lower() in _SIMSUN:
        return hans_face
    return font_family


def taller_row_pt(font_family: str | None, font_size: float | None, stored_pt: float) -> float:
    """The height Excel gives an automatic row stored as ``stored_pt`` on this screen.

    A file caches automatic heights as measured at 100%. At 200% Excel measures again and
    gives some fonts taller rows. A height that is not this font's own is left alone.
    """
    if _screen_scale != 2.0:
        return stored_pt
    name, sz = (font_family or "Arial").strip().lower(), float(font_size or 11)
    if _ROW_PT.get(name, {}).get(int(sz)) != stored_pt or not sz.is_integer():
        return stored_pt
    return max(stored_pt, _ROW_PT_AT_200.get((name, sz), stored_pt))


def shorter_row_pt(
    fonts: Iterable[tuple[str | None, float | None]], stored_pt: float
) -> float | None:
    """The smaller height Excel gives an automatic row of these fonts on this screen.

    None when it keeps ``stored_pt``: only a row whose cached height is that of a font
    measured to shrink, with no other font that needs more, is measured again.
    """
    if _screen_scale != 2.0:
        return None
    height = None
    others = 0.0
    for family, size in fonts:
        name, sz = (family or "Arial").strip().lower(), float(size or 11)
        shrunk = _ROW_PT_SHRUNK_AT_200.get((name, sz))
        if shrunk is None:
            others = max(others, font_row_pt(family, sz))
        elif stored_pt in shrunk[0]:
            height = shrunk[1]
        else:
            return None
    return height if height is not None and others <= height else None


def font_row_pt(font_family: str | None, font_size: float | None) -> float:
    """Default row height in points for a workbook default font."""
    name = (font_family or "Arial").strip().lower()
    sz = font_size or 11
    if _screen_scale == 2.0 and (name, float(sz)) in _ROW_PT_AT_200:
        return _ROW_PT_AT_200[name, float(sz)]
    table = _ROW_PT.get(name)
    if table is None and any(k in name for k in ("calibri", "aptos", "segoe")):
        table = _ROW_PT["calibri"]
    if table is not None and float(sz).is_integer() and int(sz) in table:
        return float(table[int(sz)])
    ea = _EA_ROW_PT_AT_11.get(name)
    return round(sz * (ea / 11 if ea else 1.275) * 4) / 4
