# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel header/footer codes: &L &C &R sections and &P &N &D &T &F &A fields."""

from __future__ import annotations

import datetime as _dt
import re

# A colour is &K and RRGGBB, or a theme colour with its tint: &K05+000.
_FONT_CODE = re.compile(
    r'&"[^"]*"|&\d{1,3}|&[Kk](?:\d{2}[+-]\d{3}|[0-9A-Fa-f]{6})?|&[BIUSEXYbiuseyx]'
)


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
    out = _FONT_CODE.sub("", normalize_field_codes(section))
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
