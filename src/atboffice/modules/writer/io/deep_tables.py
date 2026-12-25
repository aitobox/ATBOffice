# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Flatten tables nested deeper than Quire lays out (#756).

A table nested thousands of levels deep (POI's ``deep-table-cell.docx``) is deeper
than libxml2 parses (2048 elements even with ``XML_PARSE_HUGE``) and than the reader
can recurse into. Tables below :data:`MAX_TABLE_DEPTH` lose their table structure
here: their rows and cells are unwrapped and their paragraphs join the innermost
table that is kept, in document order, so the text still opens.

The rewrite works on the serialized part with a tag scanner, because the part
cannot be parsed into a tree first.
"""

from __future__ import annotations

import re

#: Deepest table nesting kept as tables (Word itself lays out far fewer levels).
MAX_TABLE_DEPTH = 32

_TOKEN_RE = re.compile(rb"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<[^>]+>", re.S)
#: The end of a table tag's name. It starts with a literal, which is what makes it fast.
_TBL_RE = re.compile(rb"tbl(?=[\s/>])")
#: What stands before that in a tag: the bracket, a slash when it closes, the prefix.
_TBL_OPEN_RE = re.compile(rb"<(/?)(?:[^\s<>/:]+:)?")
_NAME_RE = re.compile(rb"</?\s*([^\s/>]+)")
#: Table structure elements unwrapped below the kept depth (their content stays).
_UNWRAP = {b"tr", b"tc", b"tbl"}
#: Table property elements dropped with their content below the kept depth.
_DROP = {b"tblPr", b"tblGrid", b"trPr", b"tcPr", b"tblPrEx"}


def _local(tag: bytes) -> bytes:
    m = _NAME_RE.match(tag)
    name = m.group(1) if m else b""
    return name.rsplit(b":", 1)[-1]


def might_be_too_deep(xml: bytes, max_depth: int = MAX_TABLE_DEPTH) -> bool:
    """Whether some table of ``xml`` may be nested below ``max_depth``.

    Counting the tags settles most parts. In a part with many tables only their tags are
    followed, which is far cheaper than ``flatten_deep_tables`` (#960).
    """
    if xml.count(b"tbl>") + xml.count(b"tbl ") <= max_depth:
        return False
    if b"<!--" in xml or b"<![CDATA[" in xml or b"<?" in xml[1:]:
        return True  # something that looks like a tag may be text
    depth = 0
    for m in _TBL_RE.finditer(xml):
        tag = _TBL_OPEN_RE.fullmatch(xml, max(0, xml.rfind(b"<", 0, m.start())), m.start())
        if tag is None:
            continue  # text, or a longer name that ends in "tbl"
        if tag.group(1):
            depth -= 1
        elif depth + 1 > max_depth:
            return True
        elif xml[xml.find(b">", m.end()) - 1 : xml.find(b">", m.end())] != b"/":
            depth += 1
    return False


def flatten_deep_tables(xml: bytes, max_depth: int = MAX_TABLE_DEPTH) -> bytes:
    """``xml`` with every table nested below ``max_depth`` unwrapped into its parent cell."""
    out: list[bytes] = []
    pos = 0
    tbl_depth = 0
    # One entry per open element: whether its start tag was written.
    emitted: list[bool] = []
    drop_level = 0  # > 0 while inside a dropped property element
    for m in _TOKEN_RE.finditer(xml):
        start, end = m.span()
        text = xml[pos:start]
        if text and drop_level == 0:
            out.append(text)
        pos = end
        tok = m.group(0)
        if tok.startswith((b"<!--", b"<![CDATA[", b"<?")):
            if drop_level == 0:
                out.append(tok)
            continue
        closing = tok.startswith(b"</")
        self_closing = tok.endswith(b"/>")
        local = _local(tok)
        if closing:
            keep = emitted.pop() if emitted else True
            if local == b"tbl":
                tbl_depth -= 1
            if drop_level:
                drop_level -= 1
                continue
            if keep:
                out.append(tok)
            continue
        deep = tbl_depth > max_depth or (local == b"tbl" and tbl_depth + 1 > max_depth)
        if drop_level:
            if not self_closing:
                drop_level += 1
                emitted.append(False)
                if local == b"tbl":
                    tbl_depth += 1
            continue
        if deep and local in _DROP:
            if not self_closing:
                drop_level = 1
                emitted.append(False)
            continue
        keep = not (deep and local in _UNWRAP)
        if keep:
            out.append(tok)
        if not self_closing:
            emitted.append(keep)
            if local == b"tbl":
                tbl_depth += 1
    tail = xml[pos:]
    if tail and drop_level == 0:
        out.append(tail)
    return b"".join(out)
