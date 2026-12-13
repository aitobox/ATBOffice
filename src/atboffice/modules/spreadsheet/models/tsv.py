# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel clipboard text: tab-separated rows with quoted fields (issue 600, L25)."""

from __future__ import annotations

import re
from typing import Any

from atboffice.modules.spreadsheet.models.typed_input import parse_entry

_LEADING_ZERO = re.compile(r"^[+-]?0\d")


def encode_tsv(rows: list[list[str]]) -> str:
    """Join rows like Excel: a field with a tab, line break or quote is quoted."""

    def field(s: str) -> str:
        if any(ch in s for ch in '\t\n\r"'):
            return '"' + s.replace('"', '""') + '"'
        return s

    return "\r\n".join("\t".join(field(s) for s in row) for row in rows)


def parse_tsv(text: str) -> list[list[str]]:
    """Split clipboard text into rows of fields, honouring quoted multi-line fields."""
    rows: list[list[str]] = []
    row: list[str] = []
    buf: list[str] = []
    i, n = 0, len(text)
    at_field_start = True
    while i < n:
        ch = text[i]
        if at_field_start and ch == '"':
            # Quoted field: runs to the closing quote; "" is a literal quote.
            j = i + 1
            out: list[str] = []
            closed = False
            while j < n:
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        out.append('"')
                        j += 2
                        continue
                    closed = True
                    j += 1
                    break
                out.append(text[j])
                j += 1
            if closed and (j >= n or text[j] in "\t\r\n"):
                buf.extend(out)
                i = j
                at_field_start = False
                continue
            # Not a well-formed quoted field: take the quote literally.
        at_field_start = False
        if ch == "\t":
            row.append("".join(buf))
            buf = []
            at_field_start = True
        elif ch in "\r\n":
            if ch == "\r" and i + 1 < n and text[i + 1] == "\n":
                i += 1
            row.append("".join(buf))
            rows.append(row)
            row, buf = [], []
            at_field_start = True
        else:
            buf.append(ch)
        i += 1
    if buf or row:
        row.append("".join(buf))
        rows.append(row)
    return rows


def tsv_value(field: str) -> tuple[Any, str | None]:
    """Value and implied number format of one pasted field (leading zeros stay text)."""
    if field == "":
        return None, None
    if _LEADING_ZERO.match(field.strip()) and not field.strip().lstrip("+-").startswith("0."):
        return field, None
    if field.startswith("'"):
        return field, None  # pasted text is taken literally
    if field.startswith("="):
        return field, None
    return parse_entry(field)
