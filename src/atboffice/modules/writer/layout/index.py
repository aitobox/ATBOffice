# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Indexes: an ``INDEX`` field that lists what the ``XE`` fields mark, with pages (#986)."""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QCollator, QLocale

from atboffice.modules.writer.layout.figures import fields_where, replace_entries
from atboffice.modules.writer.layout.toc import printable_width
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    Paragraph,
    RunItem,
    TabItem,
    TextItem,
    ilen,
)
from atboffice.modules.writer.models.field import (
    FieldInstruction,
    find_bookmarks,
    parse_field_instruction,
)
from atboffice.modules.writer.models.merge_rules import quoted
from atboffice.modules.writer.models.properties import ParagraphProperties, RunProperties, TabStop
from atboffice.modules.writer.models.styles import ensure_builtin_style

if TYPE_CHECKING:
    from atboffice.modules.writer.layout.pagination import PaginationResult

#: Switches of an index Quire cannot build: a part of the document, a range of letters,
#: run-in entries and numbers with a chapter. Such an index keeps the text it has.
_UNKNOWN_SWITCHES = (r"\b", r"\p", r"\r", r"\s", r"\d", r"\o", r"\y")
_LEVELS = 9
_COLON = re.compile(r"(?<!\\):")


@dataclass
class _Page:
    number: str
    order: tuple[int, int]
    bold: bool = False
    italic: bool = False


@dataclass
class _Entry:
    text: str
    pages: list[_Page] = field(default_factory=list)
    see: list[str] = field(default_factory=list)
    children: dict[str, _Entry] = field(default_factory=dict)


def entry_code(
    text: str, *, see: str = "", bold: bool = False, italic: bool = False, bookmark: str = ""
) -> str:
    """The code of the ``XE`` field that marks ``text`` ("main:sub" for a subentry)."""
    shown = text.replace('"', '\\"')  # its backslashes stand before colons already
    code = f'XE "{shown}"'
    if see:
        code += f" \\t {quoted(see)}"
    if bookmark:
        code += f" \\r {quoted(bookmark)}"
    return code + (" \\b" if bold else "") + (" \\i" if italic else "")


def escaped(text: str) -> str:
    """``text`` as one level of an entry: its colons do not start a subentry."""
    return text.replace("\\", "\\\\").replace(":", "\\:")


def index_instruction(*, right_align: bool = False, columns: int = 1) -> str:
    code = "INDEX"
    if columns > 1:
        code += f' \\c "{columns}"'
    return code + (' \\e "\t"' if right_align else "") + ' \\z "1033"'


def _marks(doc: Document) -> Iterator[tuple[Paragraph, int, FieldInstruction]]:
    """``(paragraph, offset, field)`` of every index entry of the body."""
    for p in doc.main.paras:
        offset = 0
        for item in p.runs:
            if (
                isinstance(item, FieldBeginItem)
                and item.instr.lstrip()[:3].upper() == "XE "
                and item.r_pr.del_rev is None
            ):
                yield p, offset, parse_field_instruction(item.instr)
            offset += ilen(item)


def has_marks(doc: Document) -> bool:
    return next(_marks(doc), None) is not None


def is_index_field(item: FieldBeginItem) -> bool:
    return parse_field_instruction(item.instr or item.field_type).type == "INDEX"


def can_build(item: FieldBeginItem) -> bool:
    f = parse_field_instruction(item.instr)
    return not any(switch in f.sw for switch in _UNKNOWN_SWITCHES)


def index_fields(doc: Document) -> list[tuple[list[Any], Paragraph, FieldBeginItem]]:
    return fields_where(doc, is_index_field)


def _page_at(pages: PaginationResult | None, p: Paragraph, offset: int) -> int:
    """Index of the page that shows ``offset`` of ``p``, a page further on for a long one."""
    on = pages.find_para_pages(p.id) if pages is not None else []
    if pages is None or len(on) < 2:
        return on[0] if on else 0
    for index in on:
        for region in pages.pages[index].regions:
            for column in region.columns:
                for frag in column.fragments:
                    if frag.paragraph is not p or not frag.lines:
                        continue
                    last = frag.lines[-1].portions[-1:]
                    if last and last[0].char_offset + last[0].length > offset:
                        return index
    return on[-1]


def _numbers(
    doc: Document, pages: PaginationResult | None, p: Paragraph, offset: int, f: FieldInstruction
) -> tuple[str, tuple[int, int]]:
    """The page, or the pages of the bookmark ``\\r`` names, and where they come."""
    from atboffice.modules.writer.layout.pagination import format_number

    def number(index: int) -> str:
        if pages is None or not pages.pages:
            return "1"
        page = pages.pages[index]
        return format_number(page.page_number, page.page_number_format)

    first = last = _page_at(pages, p, offset)
    name = f.sw.get(r"\r")
    if isinstance(name, str):
        found = find_bookmarks(doc).get(name)
        if found is not None and found.end_p is not None:
            first = _page_at(pages, found.p, found.offset)
            last = max(first, _page_at(pages, found.end_p, max(0, found.end_offset - 1)))
    text = number(first) if first == last else f"{number(first)}–{number(last)}"
    return text, (first, last)


def _collect(doc: Document, index: FieldInstruction, pages: PaginationResult | None) -> _Entry:
    root = _Entry("")
    kind = index.sw.get(r"\f")
    for p, offset, f in _marks(doc):
        levels = [part.replace("\\:", ":").strip() for part in _COLON.split((f.args or [""])[0])]
        levels = [part for part in levels if part][:_LEVELS]
        if not levels or (f.sw.get(r"\f") or None) != (kind or None):
            continue
        entry = root
        for part in levels:
            entry = entry.children.setdefault(part, _Entry(part))
        see = f.sw.get(r"\t")
        if isinstance(see, str):
            if see not in entry.see:
                entry.see.append(see)
            continue
        number, order = _numbers(doc, pages, p, offset, f)
        same = next((page for page in entry.pages if page.number == number), None)
        if same is None:
            same = _Page(number, order)
            entry.pages.append(same)
        same.bold = same.bold or bool(f.sw.get(r"\b"))
        same.italic = same.italic or bool(f.sw.get(r"\i"))
    return root


def _sorted(entries: dict[str, _Entry]) -> list[_Entry]:
    """In the order of a dictionary; Chinese by its pinyin, as Word sorts it."""
    order = QCollator(QLocale("zh_CN"))
    order.setNumericMode(True)
    by_text = functools.cmp_to_key(order.compare)
    return sorted(entries.values(), key=lambda e: (by_text(e.text), e.text))


def _text_runs(text: str, **props: Any) -> list[RunItem]:
    out: list[RunItem] = []
    for i, part in enumerate(text.split("\t")):
        if i:
            out.append(TabItem(RunProperties()))
        if part:
            out.append(TextItem(part, RunProperties(**props)))
    return out


def _separator(f: FieldInstruction, switch: str, default: str) -> str:
    found = f.sw.get(switch)
    return found if isinstance(found, str) else default


def _entry_paragraphs(
    doc: Document, entries: list[_Entry], level: int, f: FieldInstruction, width: float
) -> Iterator[Paragraph]:
    before_page = _separator(f, r"\e", ", ")
    for entry in entries:
        runs: list[RunItem] = _text_runs(entry.text)
        for i, page in enumerate(sorted(entry.pages, key=lambda page: page.order)):
            runs += _text_runs(_separator(f, r"\l", ", ") if i else before_page)
            runs += _text_runs(page.number, b=page.bold, i=page.italic)
        for i, see in enumerate(entry.see):
            runs += _text_runs(_separator(f, r"\k", ". ") if i or not entry.pages else "; ")
            runs += _text_runs(see, i=True)
        tabs = (
            [TabStop(pos=round(width, 1), align="right", leader="dot")]
            if "\t" in before_page and entry.pages
            else []
        )
        style = ensure_builtin_style(doc, f"Index{level}")
        yield Paragraph(runs=runs, p_pr=ParagraphProperties(style=style, tabs=tabs))
        yield from _entry_paragraphs(doc, _sorted(entry.children), level + 1, f, width)


def _heading(text: str) -> str:
    """The letter an entry is listed under; Word puts Chinese under the first character."""
    return text[:1].upper()


def build_index(
    doc: Document,
    begin: FieldBeginItem,
    pages: PaginationResult | None,
    empty_text: str,
    width: float | None = None,
) -> list[Paragraph]:
    """The paragraphs of an index, with the field around their text.

    ``width`` is that of the column it is in, by default the width of the page.
    """
    f = parse_field_instruction(begin.instr)
    width = printable_width(doc) if width is None else width
    entries = _sorted(_collect(doc, f, pages).children)
    heading = f.sw.get(r"\h")
    out: list[Paragraph] = []
    letter = ""
    for entry in entries:
        if isinstance(heading, str) and _heading(entry.text) != letter:
            letter = _heading(entry.text)
            shown = re.sub("[Aa]+", lambda _m: letter, heading, count=1)
            style = ensure_builtin_style(doc, "IndexHeading")
            out.append(Paragraph(runs=_text_runs(shown), p_pr=ParagraphProperties(style=style)))
        out += _entry_paragraphs(doc, [entry], 1, f, width)
    if not out:
        out = [Paragraph(runs=[TextItem(empty_text, RunProperties(b=True))])]
        out[0].p_pr.style = ensure_builtin_style(doc, "Index1")
    out[0].runs[0:0] = [begin, FieldSeparateItem()]
    out[-1].runs.append(FieldEndItem())
    return out


def _column_width(doc: Document, blocks: list[Any], first: Paragraph) -> float:
    """The width of the column the entries are in; Word gives an index its own section."""
    at = next(i for i, b in enumerate(blocks) if b is first)
    start = at + (first.sect is not None)
    after = (b.sect for b in blocks[start:] if isinstance(b, Paragraph) and b.sect is not None)
    sect = next(after, doc.sect)
    width = sect.pg_w - sect.ml - sect.mr - (sect.gutter or 0.0)
    cols = sect.cols
    if cols.num > 1:
        if not cols.equal_width and cols.widths:
            return cols.widths[0]
        width = (width - cols.space * (cols.num - 1)) / cols.num
    return width if width > 0 else printable_width(doc)


def rebuild_index(
    doc: Document, begin: FieldBeginItem, pages: PaginationResult | None, empty_text: str
) -> None:
    """Collect the entries of one index again; what is around the field stays."""
    found = next(((bs, p) for bs, p, item in index_fields(doc) if item is begin), None)
    if found is not None:
        width = _column_width(doc, *found)
        replace_entries(*found, begin, build_index(doc, begin, pages, empty_text, width))
