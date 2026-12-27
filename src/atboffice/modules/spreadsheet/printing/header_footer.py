# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel header/footer codes: &L &C &R sections and &P &N &D &T &F &A fields."""

from __future__ import annotations

import datetime as _dt
import re
from collections.abc import Sequence
from typing import NamedTuple

from atboffice.modules.spreadsheet.models.color_utils import resolve_color_spec


class RunFont(NamedTuple):
    """What the codes of a section say about the font of a piece of text."""

    family: str = ""  #: "" is the font of the header itself
    size: int | None = None  #: in points; None is the size of the header itself
    bold: bool = False
    italic: bool = False
    underline: str = ""  #: "", "single" or "double"
    strike: bool = False
    script: str = ""  #: "", "super" or "sub"


class TextRun(NamedTuple):
    """Text of a section and its look; the colour is None where the file states none."""

    text: str
    color: str | None = None  #: ``#RRGGBB``
    font: RunFont = RunFont()


# A colour is &K and RRGGBB, or a theme colour with its tint: &K05+000.
_FONT_CODE = re.compile(
    r'&&|&"[^"]*"|&\d{1,3}|&[Kk](?:\d{2}[+-]\d{3}|[0-9A-Fa-f]{6})?|&[BIUSEXYbiuseyx]'
)

# The codes that change the look of the text after them ("&&" is a character, not a code).
_LOOK_CODE = re.compile(
    r'&&|&"(?P<face>[^"]*)"|&(?P<size>\d{1,3})|&(?P<toggle>[BIUSEXYbiuseyx])'
    r"|&[Kk](?:(?P<theme>\d{2})(?P<tint>[+-]\d{3})|(?P<rgb>[0-9A-Fa-f]{6}))"
)
_MAX_FONT_SIZE = 409
# Style names Excel writes: in English, or in the language of the Excel that saved the file.
_BOLD_NAMES = ("bold", "加粗", "粗体", "粗體", "太字", "굵게", "fett", "gras", "negrita", "жирный")
_ITALIC_NAMES = (
    *("italic", "oblique", "倾斜", "斜体", "斜體", "기울임", "kursiv", "italique"),
    *("cursiva", "курсив"),
)


def _face(code: str, font: RunFont) -> RunFont:
    """``font`` after ``&"Family,Style"``; the family ``-`` is the header's own font."""
    family, comma, style = code.partition(",")
    family = family.strip()
    font = font._replace(family="" if family in ("-", "") else family)
    if not comma:
        return font
    style = style.strip().lower()
    return font._replace(
        bold=any(name in style for name in _BOLD_NAMES),
        italic=any(name in style for name in _ITALIC_NAMES),
    )


def _toggled(code: str, font: RunFont) -> RunFont:
    """``font`` after ``&B``, ``&I``, ``&U``, ``&E``, ``&S``, ``&X`` or ``&Y``."""
    if code == "B":
        return font._replace(bold=not font.bold)
    if code == "I":
        return font._replace(italic=not font.italic)
    if code == "S":
        return font._replace(strike=not font.strike)
    if code in "UE":
        kind = "single" if code == "U" else "double"
        return font._replace(underline="" if font.underline == kind else kind)
    kind = "super" if code == "X" else "sub"
    return font._replace(script="" if font.script == kind else kind)


def split_sections(text: str) -> tuple[str, str, str]:
    """Split ``&L…&C…&R…`` into (left, center, right); text without a code is centred."""
    sections = {"L": "", "C": "", "R": ""}
    current = "C"
    i = 0
    buf = []
    while i < len(text):
        ch = text[i]
        if ch == "&" and i + 1 < len(text):
            nxt = text[i + 1]
            if nxt == "&":
                buf.append("&&")
                i += 2
                continue
            if nxt.upper() in ("L", "C", "R"):
                sections[current] += "".join(buf)
                buf = []
                current = nxt.upper()
                i += 2
                continue
        buf.append(ch)
        i += 1
    sections[current] += "".join(buf)
    return sections["L"], sections["C"], sections["R"]


def expand(
    section: str,
    page: int,
    pages: int,
    sheet_name: str = "",
    file_name: str = "",
    file_path: str = "",
    now: _dt.datetime | None = None,
) -> str:
    """Replace field codes and drop font/style codes (&"Arial,Bold", &12, &B …)."""
    now = now or _dt.datetime.now()
    out = _FONT_CODE.sub(lambda m: "&&" if m[0] == "&&" else "", normalize_field_codes(section))
    fields = {
        "&P": str(page),
        "&N": str(pages),
        "&D": now.strftime("%Y/%m/%d"),
        "&T": now.strftime("%H:%M"),
        "&F": file_name,
        "&A": sheet_name,
        "&Z": file_path,
    }
    result = []
    i = 0
    while i < len(out):
        two = out[i : i + 2]
        if two == "&&":
            result.append("&")
            i += 2
        elif two.upper() in fields:
            result.append(fields[two.upper()])
            i += 2
        else:
            result.append(out[i])
            i += 1
    return "".join(result)


def expand_runs(
    section: str,
    page: int,
    pages: int,
    sheet_name: str = "",
    file_name: str = "",
    file_path: str = "",
    now: _dt.datetime | None = None,
    theme_colors: Sequence[str] | None = None,
) -> list[TextRun]:
    """:func:`expand` with the colour and font the codes before each piece of text give it."""
    now = now or _dt.datetime.now()
    section = normalize_field_codes(section)
    runs: list[TextRun] = []
    color: str | None = None
    font = RunFont()
    start = 0

    def add(piece: str) -> None:
        text = expand(piece, page, pages, sheet_name, file_name, file_path, now)
        if text:
            runs.append(TextRun(text, color, font))

    for m in _LOOK_CODE.finditer(section):
        if m[0] == "&&":
            continue
        add(section[start : m.start()])
        start = m.end()
        if m["face"] is not None:
            font = _face(m["face"], font)
        elif m["size"] is not None:
            size = int(m["size"])
            font = font._replace(size=size if 1 <= size <= _MAX_FONT_SIZE else None)
        elif m["toggle"] is not None:
            font = _toggled(m["toggle"].upper(), font)
        elif m["rgb"] is not None:
            color = f"#{m['rgb'].upper()}"
        else:
            tint = max(-1.0, min(1.0, int(m["tint"]) / 100.0))  # in hundredths
            color = resolve_color_spec({"theme": int(m["theme"]), "tint": tint}, theme_colors)
    add(section[start:])
    return runs


def line_count(text: str) -> int:
    """How many lines a section takes; a header grows down and a footer up with them."""
    return text.count("\n") + 1


# Bracketed field names (the Excel UI's "&[Page]" spelling, and the Chinese labels the
# Ledger dialog suggests) mapped to the one-letter codes that a file stores.
_BRACKET_FIELDS = {
    "页码": "&P",
    "page": "&P",
    "总页数": "&N",
    "pages": "&N",
    "日期": "&D",
    "date": "&D",
    "时间": "&T",
    "time": "&T",
    "文件": "&F",
    "文件名": "&F",
    "file": "&F",
    "工作表": "&A",
    "工作表名": "&A",
    "标签": "&A",
    "tab": "&A",
    "sheet": "&A",
    "路径": "&Z&F",
    "path": "&Z&F",
}
_BRACKET_CODE = re.compile(r"&\[([^\]]*)\]")


def normalize_field_codes(text: str) -> str:
    """Turn bracketed field names (``&[页码]``, ``&[Page]``) into file codes (``&P``).

    Excel stores only the one-letter codes; a bracketed name it does not know makes the
    workbook fail to open. Unknown names are kept as literal text (``&&[...]``).
    """

    def _sub(m: re.Match[str]) -> str:
        code = _BRACKET_FIELDS.get(m.group(1).strip().lower())
        return code if code is not None else "&&[" + m.group(1) + "]"

    return _BRACKET_CODE.sub(_sub, text) if "&[" in text else text


def join_sections(left: str, center: str, right: str) -> str:
    parts = []
    if left:
        parts.append("&L" + left)
    if center:
        parts.append("&C" + center)
    if right:
        parts.append("&R" + right)
    return "".join(parts)
