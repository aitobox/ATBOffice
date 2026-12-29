# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Core Document Object Model (DOM Tree) for Quire word processing module."""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.writer.models.properties import (
    CellProperties,
    ParagraphProperties,
    RevisionStamp,
    RowProperties,
    RunProperties,
    SectionProperties,
    TableProperties,
)
from atboffice.modules.writer.models.sources import Bibliography

_NID_COUNTER = 1


def _next_nid() -> int:
    global _NID_COUNTER
    nid = _NID_COUNTER
    _NID_COUNTER += 1
    return nid


@dataclass
class RunItem:
    """Base class for inline run items."""

    t: str
    r_pr: RunProperties = field(default_factory=RunProperties)


@dataclass
class TextItem(RunItem):
    """Inline text run."""

    text: str = ""

    def __init__(self, text: str = "", r_pr: RunProperties | None = None) -> None:
        super().__init__(t="text", r_pr=r_pr or RunProperties())
        self.text = text


@dataclass
class TabItem(RunItem):
    """Inline tab character (or positional tab ``w:ptab``)."""

    ptab: dict[str, str] | None = None

    def __init__(
        self,
        r_pr: RunProperties | None = None,
        ptab: dict[str, str] | None = None,
    ) -> None:
        super().__init__(t="tab", r_pr=r_pr or RunProperties())
        self.ptab = ptab


@dataclass
class BreakItem(RunItem):
    """Inline line, page, or column break."""

    break_type: str = "line"  # "line", "page", "column"

    def __init__(self, break_type: str = "line", r_pr: RunProperties | None = None) -> None:
        super().__init__(t="br", r_pr=r_pr or RunProperties())
        self.break_type = break_type


@dataclass
class SymbolItem(RunItem):
    """Inline special symbol glyph."""

    font: str = "Symbol"
    char: str = ""

    def __init__(
        self,
        font: str = "Symbol",
        char: str = "",
        r_pr: RunProperties | None = None,
    ) -> None:
        super().__init__(t="sym", r_pr=r_pr or RunProperties())
        self.font = font
        self.char = char


@dataclass
class BookmarkStartItem(RunItem):
    """Bookmark start marker.

    ``lift`` is set when the file has the marker outside the paragraph; see
    ``writer/io/comment_marks.py``. ``attrs`` are its other attributes by local name
    (displacedByCustomXml, colFirst, colLast).
    """

    name: str = ""
    bookmark_id: int = 0
    lift: int = 0
    attrs: dict[str, str] | None = None

    def __init__(
        self,
        name: str = "",
        bookmark_id: int = 0,
        r_pr: RunProperties | None = None,
        *,
        lift: int = 0,
        attrs: dict[str, str] | None = None,
    ) -> None:
        super().__init__(t="bs", r_pr=r_pr or RunProperties())
        self.name = name
        self.bookmark_id = bookmark_id
        self.lift = lift
        self.attrs = attrs


@dataclass
class BookmarkEndItem(RunItem):
    """Bookmark end marker, with ``lift`` and ``attrs`` as in ``BookmarkStartItem``."""

    bookmark_id: int = 0
    lift: int = 0
    attrs: dict[str, str] | None = None

    def __init__(
        self,
        bookmark_id: int = 0,
        r_pr: RunProperties | None = None,
        *,
        lift: int = 0,
        attrs: dict[str, str] | None = None,
    ) -> None:
        super().__init__(t="be", r_pr=r_pr or RunProperties())
        self.bookmark_id = bookmark_id
        self.lift = lift
        self.attrs = attrs


@dataclass
class FieldBeginItem(RunItem):
    """Dynamic field begin marker."""

    field_type: str = ""
    instr: str = ""
    locked: bool = False
    fid: str = ""
    dirty: bool = False
    ff_data: dict[str, Any] | None = None
    # The code as read, run by run with its formatting. Written back while it still
    # spells ``instr`` (#958).
    instr_parts: list[tuple[str, RunProperties]] | None = field(
        default=None, repr=False, compare=False
    )
    # The result was read from a file. Word shows a stored page reference until the person
    # updates the fields, so layout does not replace it (#999).
    stored: bool = field(default=False, repr=False, compare=False)

    def __init__(
        self,
        field_type: str = "",
        instr: str = "",
        locked: bool = False,
        r_pr: RunProperties | None = None,
        *,
        fid: str = "",
        dirty: bool = False,
        ff_data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(t="fb", r_pr=r_pr or RunProperties())
        self.field_type = field_type
        self.instr = instr
        self.locked = locked
        self.fid = fid
        self.dirty = dirty
        self.ff_data = ff_data
        self.instr_parts = None
        self.stored = False


@dataclass
class FieldSeparateItem(RunItem):
    """Dynamic field separator marker (dividing instruction from cached result)."""

    def __init__(self, r_pr: RunProperties | None = None) -> None:
        super().__init__(t="fs", r_pr=r_pr or RunProperties())


@dataclass
class FieldEndItem(RunItem):
    """Dynamic field end marker."""

    def __init__(self, r_pr: RunProperties | None = None) -> None:
        super().__init__(t="fe", r_pr=r_pr or RunProperties())


@dataclass
class CommentRangeStart(RunItem):
    """Comment annotation range start marker.

    ``lift`` is set when the file has the marker outside the paragraph; see
    ``writer/io/comment_marks.py``.
    """

    comment_id: str | int = 0
    lift: int = 0

    def __init__(
        self, comment_id: str | int = 0, r_pr: RunProperties | None = None, *, lift: int = 0
    ) -> None:
        super().__init__(t="cs", r_pr=r_pr or RunProperties())
        self.comment_id = comment_id
        self.lift = lift


@dataclass
class CommentRangeEnd(RunItem):
    """Comment annotation range end marker.

    ``lift`` is set when the file has the marker outside the paragraph; see
    ``writer/io/comment_marks.py``.
    """

    comment_id: str | int = 0
    lift: int = 0

    def __init__(
        self, comment_id: str | int = 0, r_pr: RunProperties | None = None, *, lift: int = 0
    ) -> None:
        super().__init__(t="ce", r_pr=r_pr or RunProperties())
        self.comment_id = comment_id
        self.lift = lift


@dataclass
class MoveRangeItem(RunItem):
    """Start or end of the range of a tracked move, ``w:moveFromRangeStart`` and the like.

    ``side`` is "moveFrom" or "moveTo"; ``attrs`` holds what the file states, such as the
    name both sides share. ``lift`` is as for comment ranges.
    """

    side: str = "moveFrom"
    is_start: bool = True
    attrs: dict[str, str] = field(default_factory=dict)
    lift: int = 0

    def __init__(
        self,
        side: str = "moveFrom",
        is_start: bool = True,
        attrs: dict[str, str] | None = None,
        *,
        lift: int = 0,
    ) -> None:
        super().__init__(t="mr", r_pr=RunProperties())
        self.side = side
        self.is_start = is_start
        self.attrs = dict(attrs or {})
        self.lift = lift


@dataclass
class PermissionMarkItem(RunItem):
    """``w:permStart`` or ``w:permEnd``: a range some people may edit in a protected document.

    Kept for the round trip (#1001). ``attrs`` and ``lift`` are as for move ranges.
    """

    is_start: bool = True
    attrs: dict[str, str] = field(default_factory=dict)
    lift: int = 0

    def __init__(self, is_start: bool = True, attrs: dict[str, str] | None = None, lift: int = 0):
        super().__init__(t="perm", r_pr=RunProperties())
        self.is_start = is_start
        self.attrs = dict(attrs or {})
        self.lift = lift


@dataclass
class CommentRefItem(RunItem):
    """Comment reference marker."""

    comment_id: str | int = 0

    def __init__(self, comment_id: str | int = 0, r_pr: RunProperties | None = None) -> None:
        super().__init__(t="cr", r_pr=r_pr or RunProperties())
        self.comment_id = comment_id


@dataclass
class NoteRefItem(RunItem):
    """Footnote or endnote reference item."""

    kind: str = "fn"  # "fn" or "en"
    note_id: str = "0"
    custom_mark: str = ""

    def __init__(
        self,
        kind: str = "fn",
        note_id: str = "0",
        custom_mark: str = "",
        r_pr: RunProperties | None = None,
    ) -> None:
        super().__init__(t=kind, r_pr=r_pr or RunProperties())
        self.kind = kind
        self.note_id = str(note_id)
        self.custom_mark = custom_mark


@dataclass
class SdtStartItem(RunItem):
    """Inline content control start marker."""

    control: dict[str, Any] = field(default_factory=dict)

    def __init__(
        self, control: dict[str, Any] | None = None, r_pr: RunProperties | None = None
    ) -> None:
        super().__init__(t="sdts", r_pr=r_pr or RunProperties())
        self.control = control or {}


@dataclass
class SdtEndItem(RunItem):
    """Inline content control end marker."""

    key: str = ""

    def __init__(self, key: str = "", r_pr: RunProperties | None = None) -> None:
        super().__init__(t="sdte", r_pr=r_pr or RunProperties())
        self.key = key


@dataclass
class RubyItem(RunItem):
    """East Asian phonetic guide (``w:ruby``): base text with annotation above."""

    base: str = ""
    rt: str = ""
    base_r_pr: RunProperties = field(default_factory=RunProperties)
    rt_r_pr: RunProperties = field(default_factory=RunProperties)
    pr: dict[str, str] = field(default_factory=dict)

    def __init__(
        self,
        base: str = "",
        rt: str = "",
        base_r_pr: RunProperties | None = None,
        rt_r_pr: RunProperties | None = None,
        pr: dict[str, str] | None = None,
        r_pr: RunProperties | None = None,
    ) -> None:
        super().__init__(t="ruby", r_pr=r_pr or RunProperties())
        self.base = base
        self.rt = rt
        self.base_r_pr = base_r_pr or RunProperties()
        self.rt_r_pr = rt_r_pr or RunProperties()
        self.pr = dict(pr) if pr else {}


def ilen(item: RunItem) -> int:
    """Character position length of an inline run item."""
    if item.t == "text":
        return len(getattr(item, "text", ""))
    if item.t in {"cs", "ce", "mr", "bs", "be", "fb", "fs", "fe", "perm", "sdts", "sdte"}:
        return 0
    return 1


@dataclass
class Paragraph:
    """Paragraph block containing formatted inline runs."""

    id: int = field(default_factory=_next_nid)
    runs: list[RunItem] = field(default_factory=list)
    p_pr: ParagraphProperties = field(default_factory=ParagraphProperties)
    r_pr: RunProperties = field(default_factory=RunProperties)
    sect: SectionProperties | None = None
    mark_ins: RevisionStamp | None = None
    mark_del: RevisionStamp | None = None
    label: str = ""
    _o: int = 0  # Reading order index in story

    @property
    def indent_left(self) -> float:
        """Left indent in points."""
        return self.p_pr.ind.left

    @indent_left.setter
    def indent_left(self, val: float) -> None:
        self.p_pr.ind.left = float(val)

    @property
    def indent_right(self) -> float:
        """Right indent in points."""
        return self.p_pr.ind.right

    @indent_right.setter
    def indent_right(self, val: float) -> None:
        self.p_pr.ind.right = float(val)

    @property
    def indent_first(self) -> float:
        """First line indent (or negative hanging indent) in points."""
        return self.p_pr.ind.first_line

    @indent_first.setter
    def indent_first(self, val: float) -> None:
        self.p_pr.ind.first_line = float(val)


def plen(p: Paragraph) -> int:
    """Total character length of a paragraph."""
    return sum(ilen(it) for it in p.runs)


def ptext(p: Paragraph, from_idx: int | None = None, to_idx: int | None = None) -> str:
    """Paragraph text with placeholders ('￼') for non-text objects and breaks."""
    buf: list[str] = []
    for it in p.runs:
        if it.t == "text":
            buf.append(it.text)
        elif it.t == "tab":
            buf.append("\t")
        elif it.t == "br":
            br_type = getattr(it, "break_type", "")
            buf.append("\f" if br_type == "page" else "\v" if br_type == "column" else "\n")
        elif it.t == "sym":
            buf.append(getattr(it, "char", "") or "￼")
        elif hasattr(it, "plain_text"):
            buf.append(it.plain_text())
        elif ilen(it) > 0:
            buf.append("￼")
    full_str = "".join(buf)
    return full_str[from_idx:to_idx]


def plain_text(p: Paragraph, skip_deleted: bool = True) -> str:
    """Visible text without non-text object placeholders (used for search, word counts)."""
    buf: list[str] = []
    for it in p.runs:
        if it.t == "text":
            buf.append(it.text)
        elif it.t == "tab":
            buf.append("\t")
        elif it.t == "br":
            if getattr(it, "break_type", "line") == "line":
                buf.append("\n")
        elif it.t == "sym":
            buf.append(getattr(it, "char", ""))
        elif it.t == "ruby":
            buf.append(getattr(it, "base", ""))
        elif it.t == "eq":
            buf.append(it.shown())  # type: ignore[attr-defined]
    return "".join(buf)


@dataclass
class Cell:
    """Table cell containing block elements (paragraphs and nested tables)."""

    id: int = field(default_factory=_next_nid)
    tc_pr: CellProperties = field(default_factory=CellProperties)
    blocks: list[Paragraph | Table] = field(default_factory=lambda: [Paragraph()])
    sdts: list[dict[str, Any]] = field(default_factory=list)
    sdte: list[str] = field(default_factory=list)


@dataclass
class Row:
    """Table row containing cells."""

    id: int = field(default_factory=_next_nid)
    tr_pr: RowProperties = field(default_factory=RowProperties)
    cells: list[Cell] = field(default_factory=list)
    sdts: list[dict[str, Any]] = field(default_factory=list)
    sdte: list[str] = field(default_factory=list)


@dataclass
class Table:
    """Table block containing rows and column grid definitions."""

    id: int = field(default_factory=_next_nid)
    tbl_pr: TableProperties = field(default_factory=TableProperties)
    grid: list[float] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    sdts: list[dict[str, Any]] = field(default_factory=list)
    sdte: list[str] = field(default_factory=list)


@dataclass
class Story:
    """A story container (main body, header, footer, footnote, endnote, textbox, comment)."""

    kind: str = "main"
    blocks: list[Paragraph | Table] = field(default_factory=list)
    paras: list[Paragraph] = field(default_factory=list)
    id: str = ""
    author: str = ""
    initials: str = ""
    date: str = ""
    parent_id: str = ""
    # The formatting of the number in the text of a note, False when the file has none
    # there, None for a note made here (#962).
    number_mark: RunProperties | bool | None = field(default=None, repr=False, compare=False)
    # The part of the source package a header or footer was read from. The ids in its
    # stored drawings are relationships of that part, in a copy of the story too.
    source_part: str = field(default="", repr=False, compare=False)


@dataclass
class NoteSeparator:
    """What stands between the text of a page and its footnotes, where that is more than a rule.

    ``rule_at`` is the block the rule is on; None for a separator without one (#1275).
    """

    blocks: list[Paragraph | Table] = field(default_factory=list)
    rule_at: int | None = None


@dataclass
class Document:
    """Root Quire document container."""

    main: Story = field(default_factory=lambda: Story(kind="main", blocks=[Paragraph()]))
    sect: SectionProperties = field(default_factory=SectionProperties)
    styles: dict[str, Any] = field(default_factory=dict)
    defaults: dict[str, Any] = field(
        default_factory=lambda: {"r_pr": RunProperties(), "p_pr": ParagraphProperties()}
    )
    numbering: dict[str, Any] = field(default_factory=lambda: {"abs": {}, "nums": {}})
    hf: dict[str, Story] = field(default_factory=dict)
    fn: dict[str, Story] = field(default_factory=dict)
    en: dict[str, Story] = field(default_factory=dict)
    comments: dict[str, Story] = field(default_factory=dict)
    settings: dict[str, Any] = field(default_factory=dict)
    props: dict[str, Any] = field(default_factory=dict)
    losses: list[dict[str, Any]] = field(default_factory=list)
    keep: dict[str, Any] = field(default_factory=dict)
    # The footnote separators with text of their own, by ``w:type``. The file's own XML of
    # all of them is in ``keep``; Quire does not continue a footnote on the next page, so the
    # "continuationSeparator" is not shown.
    note_separators: dict[str, NoteSeparator] = field(default_factory=dict)
    _idx: dict[int, dict[str, Any]] = field(default_factory=dict)
    _tbls: dict[int, dict[str, Any]] = field(default_factory=dict)
    _idx_dirty: bool = True
    hide_spelling_errors: bool = False
    # Theme slot -> "#RRGGBB" of the document's theme (empty: Office defaults); new
    # shapes take their default colours from it (#569).
    theme_colors: dict[str, str] = field(default_factory=dict)
    background: Any = None
    # v:background o:targetscreensize (w, h): Word renders a gradient page background
    # for a screen of this size, which sets the spacing of its diagonal bands (#763).
    background_screen_size: tuple[float, float] | None = None
    # The sources the document cites (#986)
    bibliography: Bibliography = field(default_factory=Bibliography)

    def __post_init__(self) -> None:
        if not self.styles:
            from atboffice.modules.writer.models.styles import builtin_styles

            self.styles = builtin_styles()

    @property
    def blocks(self) -> list[Any]:
        """Flattened list of blocks and nested table cell paragraphs in reading order."""
        out: list[Any] = []

        def _walk(blocks_list: list[Any]) -> None:
            for b in blocks_list:
                out.append(b)
                if hasattr(b, "rows"):
                    for r in getattr(b, "rows", []):
                        for c in getattr(r, "cells", []):
                            _walk(getattr(c, "blocks", []))

        _walk(self.main.blocks)
        return out

    def all_paras(self, opts: Any = None) -> list[Paragraph]:
        """Return all paragraphs in document order across main story."""
        out: list[Paragraph] = []
        for b in self.blocks:
            if isinstance(b, Paragraph):
                out.append(b)
        return out


# ----------------------------------------------------------------------
# Run Editing & Slicing Operations
# ----------------------------------------------------------------------


def locate(p: Paragraph, o: int, side: str = "after") -> tuple[int, int, int]:
    """Locate item covering character offset `o`: returns (item_idx, offset_in_item, start_pos)."""
    pos = 0
    runs = p.runs
    for i, it in enumerate(runs):
        n = ilen(it)
        if side == "before":
            if pos < o <= pos + n:
                return (i, o - pos, pos)
        else:
            if o < pos + n:
                return (i, o - pos, pos)
        if n == 0 and o == pos and side == "marker":
            return (i, 0, pos)
        pos += n
    return (len(runs), 0, pos)


def split_at(p: Paragraph, o: int) -> int:
    """Split runs so run boundary exists at offset `o`. Returns item index at/after `o`."""
    pos = 0
    for i, it in enumerate(p.runs):
        n = ilen(it)
        if o == pos:
            return i
        if o < pos + n:
            if it.t != "text":
                return i
            k = o - pos
            txt = getattr(it, "text", "")
            a = TextItem(text=txt[:k], r_pr=copy.deepcopy(it.r_pr))
            b = TextItem(text=txt[k:], r_pr=copy.deepcopy(it.r_pr))
            p.runs[i : i + 1] = [a, b]
            return i + 1
        pos += n
    return len(p.runs)


def insert_index(p: Paragraph, o: int) -> int:
    """Return index for inserting content at offset `o`, advancing past trailing end markers."""
    i = split_at(p, o)
    while i < len(p.runs) and p.runs[i].t in {"fe", "ce", "be", "sdts"}:
        i += 1
    return i


def next_note_id(doc: Document, kind: str) -> str:
    """A free number for a new footnote (``fn``) or endnote (``en``).

    The separators of a file have numbers too, and a note must not take one of them (#984).
    """
    used = [*(doc.en if kind == "en" else doc.fn), *(doc.keep.get(f"{kind}_special") or {})]
    return str(max([0, *(int(n) for n in used if str(n).lstrip("-").isdigit())]) + 1)


def normalize(p: Paragraph) -> Paragraph:
    """Merge adjacent TextItems with equal formatting, and remove empty TextItems."""
    out: list[RunItem] = []
    for it in p.runs:
        if it.t == "text" and not getattr(it, "text", ""):
            continue
        if out and it.t == "text" and out[-1].t == "text":
            last = out[-1]
            if last.r_pr == it.r_pr:
                last.text += getattr(it, "text", "")
                continue
        out.append(it)
    p.runs = out
    return p


def slice_runs(p: Paragraph, a: int, b: int) -> list[RunItem]:
    """Deep copy of items covering character range [a, b)."""
    out: list[RunItem] = []
    pos = 0
    for it in p.runs:
        n = ilen(it)
        s, e = pos, pos + n
        pos = e
        if n == 0:
            is_end = it.t in {"ce", "be", "fe", "sdte"}
            if s >= a and s <= b:
                if not (s == b and b != a and not is_end) and not (s == a and a != b and is_end):
                    out.append(copy.deepcopy(it))
            continue
        if e <= a or s >= b:
            continue
        if it.t == "text":
            item_copy = copy.deepcopy(it)
            item_copy.text = it.text[max(0, a - s) : min(n, b - s)]
            out.append(item_copy)
        else:
            out.append(copy.deepcopy(it))
    return out


# ----------------------------------------------------------------------
# Tree Indexing, Traversal, and Query
# ----------------------------------------------------------------------


def walk(
    container: Any,
    callback: Callable[[Any, Any, int, Any, list[Any]], bool | None],
    story: Any = None,
    parents: list[Any] | None = None,
) -> bool:
    """Visit every block depth-first: callback(block, container, index, story, parents)."""
    story = story or container
    parents = parents or []
    blocks = getattr(container, "blocks", [])
    for i, b in enumerate(blocks):
        res = callback(b, container, i, story, parents)
        if res is False:
            return False
        if isinstance(b, Table):
            for r in b.rows:
                for c in r.cells:
                    sub_parents = parents + [{"tbl": b, "row": r, "cell": c}]
                    if walk(c, callback, story, sub_parents) is False:
                        return False
    return True


def all_stories(doc: Document) -> list[Story]:
    """Return all story containers in the document."""
    return [
        doc.main,
        *doc.hf.values(),
        *doc.fn.values(),
        *doc.en.values(),
        *doc.comments.values(),
    ]


def _collect_drawing_stories(blocks: list[Any], out: list[tuple[Any, Story]]) -> None:
    def visit_item(item: Any) -> None:
        story = getattr(item, "story", None)
        if isinstance(story, Story):
            out.append((item, story))
            _collect_drawing_stories(story.blocks, out)
        for child in getattr(item, "children", None) or ():
            child_item = getattr(child, "item", None)
            if child_item is not None:
                visit_item(child_item)

    for block in blocks:
        if isinstance(block, Paragraph):
            for run in block.runs:
                if getattr(run, "t", "") in ("shape", "textbox"):
                    visit_item(run)
        elif isinstance(block, Table):
            for row in block.rows:
                for cell in row.cells:
                    _collect_drawing_stories(cell.blocks, out)


def drawing_stories(doc: Document) -> list[tuple[Any, Story]]:
    """``(owner, story)`` for every shape / text box text story, in document order.

    The order is deterministic for a given document structure, so an index into this
    list is a stable reference that survives deep copies (undo snapshots).
    """
    out: list[tuple[Any, Story]] = []
    for st in all_stories(doc):
        _collect_drawing_stories(st.blocks, out)
    return out


def reindex(doc: Document) -> dict[int, dict[str, Any]]:
    """Build global fast-lookup index and reading order for all paragraphs in all stories.

    Shape and text box stories are indexed too; their entries carry ``owner`` (the
    drawing object) so the caret can edit text inside them (#513).
    """
    para_map: dict[int, dict[str, Any]] = {}
    tbl_map: dict[int, dict[str, Any]] = {}

    def index_story(st: Story, owner: Any = None) -> None:
        paras: list[Paragraph] = []

        def visitor(b: Any, cont: Any, i: int, cur_story: Any, parents: list[Any]) -> bool | None:
            if isinstance(b, Paragraph):
                if cur_story != st:
                    return None
                b._o = len(paras)
                paras.append(b)
                para_map[b.id] = {"p": b, "cont": cont, "i": i, "story": st, "parents": parents}
                if owner is not None:
                    para_map[b.id]["owner"] = owner
            elif isinstance(b, Table):
                tbl_map[b.id] = {"tbl": b, "cont": cont, "i": i, "story": st, "parents": parents}
            return None

        walk(st, visitor)
        st.paras = paras

    for s in all_stories(doc):
        index_story(s)
    for owner, st in drawing_stories(doc):
        index_story(st, owner)

    doc._idx = para_map
    doc._tbls = tbl_map
    doc._idx_dirty = False
    return para_map


def info(doc: Document, p: Paragraph | int) -> dict[str, Any] | None:
    """Get location and container info for a paragraph."""
    if doc._idx_dirty or not doc._idx:
        reindex(doc)
    pid = p.id if isinstance(p, Paragraph) else p
    r = doc._idx.get(pid)
    if not r:
        reindex(doc)
        r = doc._idx.get(pid)
    return r


def all_paragraphs(doc: Document, all_stories: bool = False) -> list[Paragraph]:
    """Return all paragraphs in reading order."""
    if doc._idx_dirty or not doc._idx:
        reindex(doc)
    if not all_stories:
        return doc.main.paras
    out: list[Paragraph] = []
    stories = [
        doc.main,
        *doc.hf.values(),
        *doc.fn.values(),
        *doc.en.values(),
        *doc.comments.values(),
    ]
    for s in stories:
        out.extend(s.paras)
    return out


def paras_between(doc: Document, a: Paragraph, b: Paragraph) -> list[Paragraph]:
    """Return all paragraphs from a to b inclusive in story reading order."""
    ia = info(doc, a)
    ib = info(doc, b)
    if not ia or not ib or ia["story"] != ib["story"]:
        return [a]
    s_paras = ia["story"].paras
    i0 = min(a._o, b._o)
    i1 = max(a._o, b._o)
    return s_paras[i0 : i1 + 1]


def sections(doc: Document) -> list[dict[str, Any]]:
    """Extract section ranges in the main story: [{sect, from, to, end_para}]."""
    out: list[dict[str, Any]] = []
    start_idx = 0
    blocks = doc.main.blocks
    for i, b in enumerate(blocks):
        if isinstance(b, Paragraph) and b.sect:
            out.append({"sect": b.sect, "from": start_idx, "to": i + 1, "end_para": b})
            start_idx = i + 1
    out.append({"sect": doc.sect, "from": start_idx, "to": len(blocks), "end_para": None})
    return out


def sect_for(doc: Document, p: Paragraph) -> SectionProperties:
    """Return the SectionProperties governing a paragraph."""
    inf = info(doc, p)
    if not inf or inf["story"] != doc.main:
        return doc.sect
    for s in sections(doc):
        if inf["i"] < s["to"] or s["end_para"] is None:
            return s["sect"]
    return doc.sect


DocumentModel = Document
