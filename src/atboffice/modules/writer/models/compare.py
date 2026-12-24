# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Review > Compare: mark what a document changed against an older one (#929).

The newer document gets tracked insertions and deletions, so accepting all of them gives
it back and rejecting all of them gives the text of the older one. The body is compared,
tables cell by cell. Formatting, headers, footers and notes are not.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    RubyItem,
    SymbolItem,
    TabItem,
    Table,
    TextItem,
    ilen,
    normalize,
    plain_text,
    reindex,
    split_at,
)
from atboffice.modules.writer.models.properties import RevisionStamp, RunProperties
from atboffice.modules.writer.models.revision import accept_all_revisions

#: Items a deletion can show; pictures and fields of the older file are left out.
_TEXTUAL = (TextItem, TabItem, SymbolItem, RubyItem)
_TOKEN = re.compile(r"[^\W\u2E80-\u9FFF\uAC00-\uD7AF\uF900-\uFAFF]+|\s+|.", re.S)
#: Paragraphs this alike are one paragraph that was edited.
_ALIKE = 0.45
#: Above this many pairs, changed paragraphs are matched in order instead of by likeness.
_MAX_PAIRS = 4000


@dataclass
class Comparison:
    """How many places differ. ``unmarked`` counts objects and table rows without a mark."""

    inserted: int = 0
    deleted: int = 0
    unmarked: int = 0


def _signature(item: Any) -> tuple[Any, ...]:
    """What makes two objects in the text the same."""
    if item.t == "ruby":
        return ("ruby", item.base, item.rt)
    if item.t == "eq":
        return ("eq", item.shown())
    if item.t == "sym":
        return ("sym", item.char)
    size = (round(float(getattr(item, a, 0.0) or 0.0)) for a in ("width", "height"))
    return (item.t, getattr(item, "break_type", ""), *size)


def _tokens(p: Paragraph) -> tuple[list[Any], list[int]]:
    """The words and objects of ``p``, and the offset of each and of the end."""
    keys: list[Any] = []
    starts: list[int] = []
    offset, text = 0, ""

    def flush() -> None:
        nonlocal text
        at = offset - len(text)
        for match in _TOKEN.finditer(text):
            keys.append(match[0])
            starts.append(at + match.start())
        text = ""

    for item in p.runs:
        length = ilen(item)
        if item.t == "text":
            text += item.text  # type: ignore[attr-defined]
            offset += length
        elif length:
            flush()
            keys.append(_signature(item))
            starts.append(offset)
            offset += length
    flush()
    return keys, [*starts, offset]


def _table_text(table: Table) -> list[str]:
    return ["\t".join(_blocks_text(c.blocks) for c in row.cells) for row in table.rows]


def _blocks_text(blocks: Sequence[Any]) -> str:
    return "\n".join(
        plain_text(b) if isinstance(b, Paragraph) else "\n".join(_table_text(b)) for b in blocks
    )


def _key(block: Any) -> tuple[Any, ...]:
    if isinstance(block, Paragraph):
        return ("p", *_tokens(block)[0])
    return ("table", *_table_text(block))


def _likeness(a: Any, b: Any) -> float:
    if isinstance(a, Paragraph) is not isinstance(b, Paragraph):
        return 0.0
    left, right = _key(a)[1:], _key(b)[1:]
    if not left or not right:
        return 0.0
    matcher = SequenceMatcher(None, left, right, autojunk=False)
    return matcher.ratio() if matcher.quick_ratio() >= _ALIKE else 0.0


def _pairs(old: Sequence[Any], new: Sequence[Any]) -> list[tuple[int, int]]:
    """Blocks of a changed passage that are versions of each other, in order."""
    if len(old) * len(new) > _MAX_PAIRS:
        both = range(min(len(old), len(new)))
        return [(i, i) for i in both if _likeness(old[i], new[i]) >= _ALIKE]
    score = [[0.0] * (len(new) + 1) for _ in range(len(old) + 1)]
    alike = [[_likeness(a, b) for b in new] for a in old]
    for i in range(len(old) - 1, -1, -1):
        for j in range(len(new) - 1, -1, -1):
            taken = alike[i][j] + score[i + 1][j + 1] if alike[i][j] >= _ALIKE else 0.0
            score[i][j] = max(taken, score[i + 1][j], score[i][j + 1])
    out, i, j = [], 0, 0
    while i < len(old) and j < len(new):
        if alike[i][j] >= _ALIKE and score[i][j] == alike[i][j] + score[i + 1][j + 1]:
            out.append((i, j))
            i, j = i + 1, j + 1
        elif score[i][j] == score[i + 1][j]:
            i += 1
        else:
            j += 1
    return out


class _Marker:
    def __init__(self, styles: dict[str, Any], stamp: RevisionStamp) -> None:
        self.styles = styles
        self.stamp = stamp
        self.found = Comparison()

    # -- marking ---------------------------------------------------------------------

    def _insert(self, p: Paragraph, start: int, end: int) -> None:
        first, last = split_at(p, start), split_at(p, end)
        for item in p.runs[first:last]:
            if ilen(item):
                item.r_pr = copy.copy(item.r_pr or RunProperties())
                item.r_pr.ins = copy.copy(self.stamp)

    def _deleted(self, p: Paragraph, start: int, end: int) -> list[Any]:
        """Copies of the text of ``p`` from ``start`` to ``end``, marked deleted."""
        out: list[Any] = []
        first, last = split_at(p, start), split_at(p, end)
        for item in p.runs[first:last]:
            if not ilen(item):
                continue
            line_break = isinstance(item, BreakItem) and item.break_type == "line"
            if not (isinstance(item, _TEXTUAL) or line_break or item.t == "eq"):
                self.found.unmarked += 1
                continue
            item = copy.deepcopy(item)
            item.r_pr.ins, item.r_pr.del_rev = None, copy.copy(self.stamp)
            if item.r_pr.style not in self.styles:
                item.r_pr.style = None
            out.append(item)
        return out

    def _new_block(self, block: Any) -> list[Any]:
        """A block only the newer document has."""
        self.found.inserted += 1
        if isinstance(block, Paragraph):
            self._insert(block, 0, sum(ilen(i) for i in block.runs))
            block.mark_ins = copy.copy(self.stamp)
        else:
            self.found.unmarked += 1  # its text is marked, its rows cannot be
            self._insert_cells(block)
        return [block]

    def _insert_cells(self, table: Table) -> None:
        for row in table.rows:
            self._insert_row(row)

    def _insert_row(self, row: Any) -> None:
        for cell in row.cells:
            for block in cell.blocks:
                if isinstance(block, Paragraph):
                    self._insert(block, 0, sum(ilen(i) for i in block.runs))
                else:
                    self._insert_cells(block)

    def _old_block(self, block: Any) -> list[Any]:
        """A block only the older document has, as deleted text."""
        self.found.deleted += 1
        if isinstance(block, Paragraph):
            return [self._old_paragraph(block)]
        self.found.unmarked += 1  # shown as text, a line for each row
        return [self._old_row(row) for row in block.rows]

    def _old_paragraph(self, p: Paragraph) -> Paragraph:
        out = Paragraph(p_pr=copy.deepcopy(p.p_pr), r_pr=copy.deepcopy(p.r_pr))
        out.p_pr.num = out.p_pr.chg = None  # its list is in the older file
        out.p_pr.sdts, out.p_pr.sdte = [], []
        if out.p_pr.style not in self.styles:
            out.p_pr.style = "Normal"
        out.runs = self._deleted(p, 0, sum(ilen(i) for i in p.runs))
        out.mark_del = copy.copy(self.stamp)
        return out

    def _old_row(self, row: Any) -> Paragraph:
        props = RunProperties(del_rev=copy.copy(self.stamp))
        out = Paragraph(mark_del=copy.copy(self.stamp))
        for number, cell in enumerate(row.cells):
            if number:
                out.runs.append(TabItem(r_pr=copy.copy(props)))
            text = _blocks_text(cell.blocks).replace("\n", " ")
            if text:
                out.runs.append(TextItem(text, copy.copy(props)))
        return out

    # -- comparing ---------------------------------------------------------------------

    def paragraph(self, old: Paragraph, new: Paragraph) -> None:
        old_keys, old_at = _tokens(old)
        new_keys, new_at = _tokens(new)
        changes = SequenceMatcher(None, old_keys, new_keys, autojunk=False).get_opcodes()
        for tag, a0, a1, b0, b1 in reversed(changes):  # later offsets stay valid
            if tag == "equal":
                continue
            if b1 > b0:
                self.found.inserted += 1
                self._insert(new, new_at[b0], new_at[b1])
            if a1 > a0:
                self.found.deleted += 1
                gone = self._deleted(old, old_at[a0], old_at[a1])
                at = split_at(new, new_at[b0])
                new.runs[at:at] = gone
        if len(changes) > 1 or (changes and changes[0][0] != "equal"):
            normalize(new)

    def table(self, old: Table, new: Table) -> None:
        old_rows, new_rows = _table_text(old), _table_text(new)
        matcher = SequenceMatcher(None, old_rows, new_rows, autojunk=False)
        for tag, a0, a1, b0, b1 in matcher.get_opcodes():
            if tag == "equal":
                continue
            both = min(a1 - a0, b1 - b0)
            for k in range(both):
                before, after = old.rows[a0 + k].cells, new.rows[b0 + k].cells
                if len(before) != len(after):
                    self.found.unmarked += 1
                for one, other in zip(before, after):
                    other.blocks = self.blocks(one.blocks, other.blocks)
            for row in new.rows[b0 + both : b1]:
                self.found.unmarked += 1
                self._insert_row(row)
            self.found.unmarked += a1 - a0 - both

    def _changed(self, old: Sequence[Any], new: Sequence[Any]) -> list[Any]:
        out: list[Any] = []
        i = j = 0
        for a, b in [*_pairs(old, new), (len(old), len(new))]:
            for block in old[i:a]:
                out += self._old_block(block)
            for block in new[j:b]:
                out += self._new_block(block)
            if a < len(old):
                compare: Callable[[Any, Any], None] = (
                    self.paragraph if isinstance(new[b], Paragraph) else self.table
                )
                compare(old[a], new[b])
                out.append(new[b])
            i, j = a + 1, b + 1
        return out

    def blocks(self, old: Sequence[Any], new: Sequence[Any]) -> list[Any]:
        """``new`` with its differences from ``old`` marked, and what was deleted put back."""
        keys = ([_key(b) for b in old], [_key(b) for b in new])
        out: list[Any] = []
        for tag, a0, a1, b0, b1 in SequenceMatcher(None, *keys, autojunk=False).get_opcodes():
            out += new[b0:b1] if tag == "equal" else self._changed(old[a0:a1], new[b0:b1])
        _shift_marks(out, "mark_ins")
        _shift_marks(out, "mark_del")
        return out


def _shift_marks(blocks: list[Any], attr: str) -> None:
    """Move the marks of a last passage to the paragraph before it.

    Resolving a paragraph mark joins the paragraph with the next one. Where none follows
    (the end, or a table) the break before the passage is the one that comes or goes. When
    the paragraph before is a deleted one, the two passages share their last break: that
    paragraph and the first new one become one.
    """

    def marked(block: Any) -> bool:
        return isinstance(block, Paragraph) and getattr(block, attr) is not None

    ends = [
        i
        for i, block in enumerate(blocks)
        if marked(block) and not (i + 1 < len(blocks) and isinstance(blocks[i + 1], Paragraph))
    ]
    for last in reversed(ends):  # a merge below moves only what follows
        first = last
        while first > 0 and marked(blocks[first - 1]):
            first -= 1
        before = blocks[first - 1] if first else None
        if not isinstance(before, Paragraph):
            continue
        if before.mark_ins is None and before.mark_del is None:
            setattr(before, attr, getattr(blocks[last], attr))
            setattr(blocks[last], attr, None)
        elif before.mark_ins is None and attr == "mark_ins":
            blocks[last].mark_ins = None
            blocks[first].runs[:0] = before.runs
            del blocks[first - 1]


def compare_documents(older: Document, newer: Document, stamp: RevisionStamp) -> Comparison:
    """Mark in ``newer`` what it changed against ``older``; both lose their own revisions.

    Like Word, tracked changes the documents already have count as accepted.
    """
    for doc in (older, newer):
        accept_all_revisions(doc)
    marker = _Marker(newer.styles, stamp)
    newer.main.blocks = marker.blocks(older.main.blocks, newer.main.blocks)
    newer._idx_dirty = True
    reindex(newer)
    return marker.found


__all__ = ["Comparison", "compare_documents"]
