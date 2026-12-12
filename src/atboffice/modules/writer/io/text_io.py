# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Decode plain-text files in the encoding they were written in (#575).

Text files carry no declared encoding. A byte-order mark wins; otherwise the bytes
are tried as BOM-less UTF-16, strict UTF-8, the Chinese legacy encodings GB18030
(a superset of GBK and GB2312) and Big5, and Windows-1252. Only when none of these
decodes every byte is the text decoded with replacement characters, and the caller
is told so it can warn the person instead of silently corrupting the file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_BOMS = (
    (b"\xef\xbb\xbf", "utf-8"),
    (b"\xff\xfe\x00\x00", "utf-32-le"),
    (b"\x00\x00\xfe\xff", "utf-32-be"),
    (b"\xff\xfe", "utf-16-le"),
    (b"\xfe\xff", "utf-16-be"),
)
# Han ideographs, CJK punctuation, kana and full-width forms.
_CJK = re.compile(r"[　-ヿ㐀-䶿一-鿿豈-﫿＀-￯]")


@dataclass(frozen=True)
class DecodedText:
    text: str
    encoding: str
    lossy: bool = False  # some bytes could not be decoded and became U+FFFD


def _bomless_utf16(data: bytes) -> str | None:
    """``utf-16-le`` / ``utf-16-be`` when every other byte of mostly-ASCII text is 0."""
    sample = data[:4000]
    if len(sample) < 4 or len(sample) % 2:
        return None
    pairs = len(sample) // 2
    zero_even = sum(1 for i in range(0, len(sample), 2) if sample[i] == 0)
    zero_odd = sum(1 for i in range(1, len(sample), 2) if sample[i] == 0)
    if zero_odd > pairs * 0.4 and zero_even < pairs * 0.05:
        return "utf-16-le"
    if zero_even > pairs * 0.4 and zero_odd < pairs * 0.05:
        return "utf-16-be"
    return None


def _mostly_cjk(text: str) -> bool:
    """True when the non-ASCII characters of ``text`` are CJK (a plausible legacy decode)."""
    non_ascii = [ch for ch in text if ord(ch) > 0x7F]
    if not non_ascii:
        return False
    return sum(1 for ch in non_ascii if _CJK.match(ch)) >= 0.9 * len(non_ascii)


def decode_text(data: bytes) -> DecodedText:
    """Decode the bytes of a text file; see the module docstring for the order tried."""
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            body = data[len(bom) :]
            try:
                return DecodedText(body.decode(encoding), encoding)
            except UnicodeDecodeError:
                return DecodedText(body.decode(encoding, errors="replace"), encoding, True)
    utf16 = _bomless_utf16(data)  # before UTF-8: its NUL bytes are valid UTF-8 too
    if utf16 is not None:
        try:
            return DecodedText(data.decode(utf16), utf16)
        except UnicodeDecodeError:
            pass  # not UTF-16 after all
    try:
        return DecodedText(data.decode("utf-8"), "utf-8")
    except UnicodeDecodeError:
        pass  # not UTF-8: try the legacy encodings
    for encoding in ("gb18030", "big5"):
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if _mostly_cjk(text):
            return DecodedText(text, encoding)
    try:
        return DecodedText(data.decode("cp1252"), "windows-1252")
    except UnicodeDecodeError:
        return DecodedText(data.decode("utf-8", errors="replace"), "utf-8", True)
