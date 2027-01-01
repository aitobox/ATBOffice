# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Caret and Selection controller for Quire document editing."""

from __future__ import annotations

import bisect
import copy
import functools
import inspect
import re
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any, NamedTuple, TypeVar

from PySide6.QtCore import QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent

from atboffice.modules.writer.autocorrect import AutoCorrectEngine
from atboffice.modules.writer.layout.cell_direction import TurnedFrame
from atboffice.modules.writer.layout.pagination import (
    ColumnFrame,
    PageFragment,
    PaginationResult,
    paginate_document,
)
from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs, turned_frames
from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    TabItem,
    Table,
    TextItem,
    all_paragraphs,
    ilen,
    info,
    plen,
    ptext,
    reindex,
)
from atboffice.modules.writer.models.editing import (  # noqa: F401  re-exported
    delete_range_in_paragraph,
    delete_span,
    insert_text_in_paragraph,
    split_paragraph,
    track_delete_in_paragraph,
    track_delete_span,
)
from atboffice.modules.writer.models.position import DocPos, Selection
from atboffice.modules.writer.models.properties import (
    NumberingRef,
    ParagraphProperties,
    RevisionStamp,
    RunProperties,
)
from atboffice.modules.writer.models.protection import edit_refusal
from atboffice.modules.writer.models.table import blocks_holding, split_table_in
from atboffice.modules.writer.views.line_geometry import (
    LineVisualGeometry,
    layout_metrics_geometry,
)
from atboffice.modules.writer.views.table_caret import (
    fragment_frames,
    in_floating_table,
    in_table,
    innermost_cell,
    line_edge,
    paragraph_after,
    paragraph_ids,
    split_floating,
    table_above_gap,
    vertical_step,
)

_PAGINATE_SIG_FN: Any = None
_PAGINATE_SUPPORTS_INCREMENTAL: bool = False
_WORD_TOKEN_RE = re.compile(
    r"[A-Za-z0-9_]+|[\u4e00-\u9fff\u3400-\u4dbf\u3040-\u30ff\uac00-\ud7af]|[^\w\s]+|\s+"
)
_NON_WS_WORD_RE = re.compile(
    r"[A-Za-z0-9_]+|[\u4e00-\u9fff\u3400-\u4dbf\u3040-\u30ff\uac00-\ud7af]|[^\w\s]+"
)


class _LineBox(NamedTuple):
    """A laid out line on the page: its top, height and left edge, and its paragraph."""

    top: float
    height: float
    left: float
    line: Any
    para: Paragraph


def _closest_line(boxes: list[_LineBox], x: float, y: float) -> _LineBox | None:
    """The line at height ``y``, or the nearest one. Of several side by side in that row,
    the one closest to ``x``."""

    def dy(box: _LineBox) -> float:
        return max(box.top - y, y - box.top - box.height, 0.0)

    def dx(box: _LineBox) -> float:
        return max(box.left - x, x - box.left - box.line.width, 0.0)

    if not boxes:
        return None
    best = min(boxes, key=dy)
    return min((b for b in boxes if abs(b.top - best.top) < 0.5), key=dx)


def _supports_incremental_pagination(fn: Any) -> bool:
    """Return True if ``fn`` accepts ``prev_result`` and ``dirty_para_ids`` kwargs."""
    global _PAGINATE_SIG_FN, _PAGINATE_SUPPORTS_INCREMENTAL
    if fn is _PAGINATE_SIG_FN:
        return _PAGINATE_SUPPORTS_INCREMENTAL
    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        supported = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()) or (
            "prev_result" in params and "dirty_para_ids" in params
        )
    except (TypeError, ValueError):
        supported = False
    _PAGINATE_SIG_FN = fn
    _PAGINATE_SUPPORTS_INCREMENTAL = supported
    return supported


# Keys that move the caret (F8 extend mode turns them into Shift+key).
_CARET_MOVE_KEYS = frozenset(
    {
        Qt.Key.Key_Left,
        Qt.Key.Key_Right,
        Qt.Key.Key_Up,
        Qt.Key.Key_Down,
        Qt.Key.Key_Home,
        Qt.Key.Key_End,
        Qt.Key.Key_PageUp,
        Qt.Key.Key_PageDown,
    }
)


# ---------------------------------------------------------------------------
# Paragraph Editing Helper Functions
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# CaretController Class
# ---------------------------------------------------------------------------


_F = TypeVar("_F", bound=Callable[..., Any])


def _text_edit(label: str, *, in_place: bool = False) -> Callable[[_F], _F]:
    """Record the decorated editing method as one undo step (see ``edit_scope``)."""

    def deco(fn: _F) -> _F:
        @functools.wraps(fn)
        def wrapper(self: CaretController, *args: Any, **kwargs: Any) -> Any:
            if self.refuses_edit():
                return None
            with self.edit_scope(label, in_place=in_place):
                return fn(self, *args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return deco


class CaretController(QObject):
    """In-place caret and selection controller for Quire document editing."""

    caret_changed = Signal()
    selection_changed = Signal()
    document_modified = Signal()
    edit_refused = Signal(str)

    def __init__(
        self,
        doc: Document | None = None,
        pagination: PaginationResult | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.doc: Document = doc or Document()
        self.pagination: PaginationResult = pagination or paginate_document(self.doc)
        # Visual geometry of a laid-out line; the canvas installs its Qt-metric version
        # so caret, hit-testing and painting share one coordinate model (#472).
        self.line_geometry: Callable[[Any], LineVisualGeometry] = layout_metrics_geometry

        # Initialize position to first paragraph
        first_p = self._first_paragraph()
        p_id = first_p.id if first_p else 0
        self.pos: DocPos = DocPos(p_id, 0)
        self.selection: Selection = Selection(self.pos, self.pos)

        # Visual state
        self.caret_visible: bool = True
        self.preferred_x: float | None = None
        # PageUp/PageDown distance (points); the canvas keeps it at one screen.
        self.page_step_pt: float = 600.0
        self.overtype = False  # Insert key: typed text replaces the next character
        # Where typed text goes; the canvas points it at ``quire.text.insert`` (#700).
        self.text_sink: Callable[[str], None] | None = None
        self.extend_mode = False  # F8: caret moves extend the selection until Esc
        self.pending_r_pr: RunProperties | None = None
        self.autocorrect: AutoCorrectEngine = AutoCorrectEngine()
        # Undo recorder (``TextEditRecorder``) installed by the canvas view.
        self.edit_recorder: Any | None = None
        # Tracks whether the most recent repagination was structural (used by listeners).
        self._last_edit_structural: bool = True

        # Fallback O(1) para_id -> page indices cache when PaginationResult has no index.
        self._idx_pagination: PaginationResult | None = None
        self._idx_pages: list[Any] = []
        self._idx_page_paras: list[set[int]] = []
        self._idx_para_pages: dict[int, list[int]] = {}

        # Page whose header / footer the caret is being shown in (#517).
        self.hf_page: int | None = None
        # Text width of Web Layout (points), None on paper. Kept per view: windows on one
        # document can differ (#789).
        self.web_width: float | None = None
        # Author recorded on Track Changes revisions and comments (#518).
        self.revision_author: str = "User"

        # Nothing may change the text and no caret is shown (set by the canvas, #1348).
        self.read_only: bool = False

        # Blinking timer (500 ms)
        # A caret put at the start of a wrapped line: the same offset also ends the line
        # above, where it is drawn otherwise.
        self.line_start_pos: DocPos | None = None

        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(500)
        self._blink_timer.timeout.connect(self._toggle_blink)
        self._blink_timer.start()

    def start_blink(self) -> None:
        """Start the caret's blinking, or its interval over; a read-only view has no caret."""
        if not self.read_only:
            self._blink_timer.start()

    def refuses_edit(self) -> bool:
        """Whether the document is protected; ``edit_refused`` tells the window (#961).

        A read-only view refuses without a word.
        """
        if self.read_only:
            return True
        reason = edit_refusal(self.doc)
        if reason is None:
            return False
        self.edit_refused.emit(reason)
        return True

    @contextmanager
    def edit_scope(
        self,
        label: str,
        parts: tuple[str, ...] = (),
        *,
        in_place: bool = False,
    ) -> Iterator[None]:
        """Record every text edit made inside the block as one undo step.

        Scopes nest: only the outermost one records, under its own label, so a
        paste that first deletes the selection is a single "Paste" step.
        ``parts`` names document attributes outside the story that the edit
        may change, such as ``styles``.
        """
        recorder = self.edit_recorder
        if recorder is None:
            yield
            return
        recorder.begin(label, parts, in_place=in_place)
        try:
            yield
        finally:
            recorder.end()

    def set_document_and_pagination(self, doc: Document, pagination: PaginationResult) -> None:
        """Update active document model and pagination result."""
        self.doc = doc
        self.pagination = pagination
        self.pending_r_pr = None
        self._last_edit_structural = True
        self._invalidate_local_para_index()
        self._ensure_valid_pos()
        self.caret_visible = True
        if self._blink_timer.isActive():  # stopped while the canvas has no focus
            self._blink_timer.start()
        self.caret_changed.emit()

    def _invalidate_local_para_index(self) -> None:
        """Clear cached fallback paragraph-to-page index."""
        self._idx_pagination = None
        self._idx_pages = []
        self._idx_page_paras = []
        self._idx_para_pages = {}

    @staticmethod
    def _collect_table_para_ids(table: Table, out: set[int]) -> None:
        for row in table.rows:
            for cell in row.cells:
                for blk in cell.blocks:
                    if isinstance(blk, Paragraph):
                        out.add(blk.id)
                    elif isinstance(blk, Table):
                        CaretController._collect_table_para_ids(blk, out)

    @staticmethod
    def _collect_page_para_ids(page: Any) -> set[int]:
        pids: set[int] = set()
        for reg in page.regions:
            for col in reg.columns:
                for frag in col.fragments:
                    if frag.paragraph is not None:
                        pids.add(frag.paragraph.id)
                    elif frag.table_layout is not None:
                        for rl in frag.table_layout.rows:
                            for cl in rl.cells:
                                for blk in cl.cell.blocks:
                                    if isinstance(blk, Paragraph):
                                        pids.add(blk.id)
                                    elif isinstance(blk, Table):
                                        CaretController._collect_table_para_ids(blk, pids)
        return pids

    def _ensure_local_para_index(self) -> dict[int, list[int]]:
        """Maintain a lazy, incrementally-updated para_id -> sorted page_idx map."""
        pag = self.pagination
        pages = pag.pages if pag else []
        n_pages = len(pages)
        if self._idx_pagination is pag and len(self._idx_pages) == n_pages:
            return self._idx_para_pages

        if self._idx_pages and len(self._idx_pages) == n_pages:
            changed = [i for i, pg in enumerate(pages) if pg is not self._idx_pages[i]]
            if not changed:
                self._idx_pagination = pag
                return self._idx_para_pages
            if len(changed) <= max(4, n_pages // 8):
                para_pages = self._idx_para_pages
                for i in changed:
                    old_pids = self._idx_page_paras[i]
                    new_pids = self._collect_page_para_ids(pages[i])
                    for pid in old_pids - new_pids:
                        plist = para_pages.get(pid)
                        if plist is not None:
                            pos = bisect.bisect_left(plist, i)
                            if pos < len(plist) and plist[pos] == i:
                                plist.pop(pos)
                            if not plist:
                                del para_pages[pid]
                    for pid in new_pids - old_pids:
                        plist = para_pages.get(pid)
                        if plist is None:
                            para_pages[pid] = [i]
                        else:
                            pos = bisect.bisect_left(plist, i)
                            if pos == len(plist) or plist[pos] != i:
                                plist.insert(pos, i)
                    self._idx_pages[i] = pages[i]
                    self._idx_page_paras[i] = new_pids
                self._idx_pagination = pag
                return para_pages

        # Full rebuild (first query, page count changed, or bulk repagination)
        page_paras: list[set[int]] = []
        para_pages = {}
        for i, pg in enumerate(pages):
            pids = self._collect_page_para_ids(pg)
            page_paras.append(pids)
            for pid in pids:
                plist = para_pages.get(pid)
                if plist is None:
                    para_pages[pid] = [i]
                else:
                    plist.append(i)
        self._idx_pagination = pag
        self._idx_pages = list(pages)
        self._idx_page_paras = page_paras
        self._idx_para_pages = para_pages
        return para_pages

    def _find_para_pages(self, para_id: int) -> list[int] | tuple[int, ...]:
        """Return sorted 0-based page indices containing ``para_id`` in O(1)."""
        pag = self.pagination
        if not pag or not pag.pages:
            return ()
        find_fn = getattr(pag, "find_para_pages", None)
        if callable(find_fn):
            return find_fn(para_id)
        para_map = getattr(pag, "para_page_map", None)
        if isinstance(para_map, dict):
            return para_map.get(para_id, ())
        return self._ensure_local_para_index().get(para_id, ())

    def _first_paragraph(self) -> Paragraph | None:
        paras = all_paragraphs(self.doc)
        return paras[0] if paras else None

    def _last_paragraph(self) -> Paragraph | None:
        paras = all_paragraphs(self.doc)
        return paras[-1] if paras else None

    def _paragraph_by_id(self, pid: int) -> Paragraph | None:
        inf = info(self.doc, pid)
        return inf["p"] if inf and "p" in inf else None

    def _story_paras(self, pid: int) -> list[Paragraph]:
        """Paragraphs of the story holding paragraph ``pid``, in reading order."""
        inf = info(self.doc, pid)
        story = inf.get("story") if inf else None
        return story.paras if story is not None else all_paragraphs(self.doc)

    # -----------------------------------------------------------------------
    # Shape / text box stories (#513)
    # -----------------------------------------------------------------------

    def drawing_owner(self, pos: DocPos | None = None) -> Any | None:
        """The shape or text box whose story holds ``pos`` (default: the caret), else None."""
        inf = info(self.doc, (pos or self.pos).para_id)
        return inf.get("owner") if inf else None

    def drawing_frame(self, owner: Any) -> tuple[int, Any] | None:
        """``(page_index, float_box)`` of the page box ``owner`` is laid out in."""
        pages = self.pagination.pages if self.pagination else []
        for idx, page in enumerate(pages):
            for fb in getattr(page, "float_boxes", ()):
                if fb.item is owner:
                    return idx, fb
        return None

    def _drawing_text_blocks(self, owner: Any) -> list[Any]:
        from atboffice.modules.writer.views.shape_painter import layout_shape_text, shape_view

        return layout_shape_text(shape_view(owner), self.doc)

    def drawing_lines(self, owner: Any, fb: Any) -> Iterator[tuple[Paragraph, Any, float, float]]:
        """``(paragraph, line, line_left_pt, line_top_pt)`` for the text laid out in ``owner``."""
        for tb in self._drawing_text_blocks(owner):
            if tb.kind == "line":
                if tb.para is not None:
                    yield tb.para, tb.layout, fb.x + tb.x, fb.y + tb.y
            elif tb.kind == "table":
                for para, playout, p_top, cell_x in iter_table_paragraphs(
                    tb.layout, fb.x + tb.x, fb.y + tb.y
                ):
                    for line in playout.lines:
                        yield para, line, cell_x + line.indent_left, p_top + line.top

    def _drawing_pos_to_canvas(self, owner: Any, pos: DocPos) -> tuple[int, QPointF, float] | None:
        frame = self.drawing_frame(owner)
        if frame is None:
            return None
        page_idx, fb = frame
        fallback: tuple[int, QPointF, float] | None = None
        for para, line, x0, y in self.drawing_lines(owner, fb):
            if para.id != pos.para_id:
                continue
            h = max(line.height, 14.0)
            if not line.portions:
                return page_idx, QPointF(x0, y), h
            l_start = line.portions[0].char_offset
            l_end = line.portions[-1].char_offset + line.portions[-1].length
            x = x0 + self.line_geometry(line).offset_to_pt(pos.offset)
            if l_start <= pos.offset <= l_end:
                return page_idx, QPointF(x, y), h
            fallback = (page_idx, QPointF(x, y), h)
        if fallback is not None:
            return fallback
        return page_idx, QPointF(fb.x + 7.2, fb.y + 3.6), 14.0

    def _drawing_canvas_to_pos(self, owner: Any, fb: Any, point_pt: QPointF) -> DocPos:
        best: tuple[Paragraph, Any, float] | None = None
        best_dy = float("inf")
        ty = point_pt.y()
        for para, line, x0, y in self.drawing_lines(owner, fb):
            bottom = y + max(line.height, 14.0)
            dy = 0.0 if y <= ty <= bottom else min(abs(ty - y), abs(ty - bottom))
            if dy < best_dy:
                best_dy, best = dy, (para, line, x0)
                if dy == 0.0:
                    break
        if best is None:
            first = next((b for b in owner.story.blocks if isinstance(b, Paragraph)), None)
            return DocPos(first.id if first else self.pos.para_id, 0)
        para, line, x0 = best
        if not line.portions:
            return DocPos(para.id, 0)
        return DocPos(para.id, self.line_geometry(line).pt_to_offset(point_pt.x() - x0))

    # -----------------------------------------------------------------------
    # Header / footer stories (#517)
    # -----------------------------------------------------------------------

    def hf_story(self, pos: DocPos | None = None) -> Any | None:
        """The header or footer story holding ``pos`` (default: the caret), else None."""
        inf = info(self.doc, (pos or self.pos).para_id)
        story = inf.get("story") if inf else None
        if story is None or inf.get("owner") is not None:
            return None
        return story if any(story is s for s in self.doc.hf.values()) else None

    def hf_frame(self, story: Any, page_idx: int | None = None) -> tuple[int, Any] | None:
        """``(page_index, PageHeaderFooter)`` showing ``story``, preferring ``page_idx``."""
        pages = self.pagination.pages if self.pagination else []
        order = list(range(len(pages)))
        pref = self.hf_page if page_idx is None else page_idx
        if pref is not None and 0 <= pref < len(pages):
            order.remove(pref)
            order.insert(0, pref)
        for idx in order:
            for hf in (pages[idx].header, pages[idx].footer):
                if hf is not None and hf.story is story:
                    return idx, hf
        return None

    def hf_lines(self, page: Any, hf: Any) -> Iterator[tuple[Paragraph, Any, float, float]]:
        """``(paragraph, line, line_left_pt, line_top_pt)`` of a page header or footer."""
        for frag in hf.fragments:
            top = hf.y + frag.top
            if frag.table_layout is not None:
                tl = frag.table_layout
                for para, playout, p_top, cell_x in iter_table_paragraphs(
                    tl, page.body_left + tl.x, top
                ):
                    for line in playout.lines:
                        yield para, line, cell_x + line.indent_left, p_top + line.top
                continue
            if frag.paragraph is None:
                continue
            for line in frag.lines:
                yield frag.paragraph, line, page.body_left + line.indent_left, top + line.top

    def hf_frames(self, page: Any, hf: Any) -> dict[int, TurnedFrame]:
        """The turned table cells of a page header or footer, by paragraph id."""
        return fragment_frames(hf.fragments, page.body_left, hf.y)

    def note_story(self, pos: DocPos | None = None) -> Any | None:
        """The footnote story holding ``pos`` (default: the caret), else None (#519)."""
        inf = info(self.doc, (pos or self.pos).para_id)
        story = inf.get("story") if inf else None
        if story is None or inf.get("owner") is not None:
            return None
        return story if any(story is s for s in self.doc.fn.values()) else None

    def footnote_lines(self, page: Any) -> Iterator[tuple[Paragraph, Any, float, float]]:
        """``(paragraph, line, left, top)`` of the footnotes laid out at the foot of ``page``."""
        area = getattr(page, "footnote_area", None)
        if area is None:
            return
        for frag in area.fragments:
            top = area.y + frag.top
            if frag.table_layout is not None:
                tl = frag.table_layout
                for para, playout, p_top, cell_x in iter_table_paragraphs(
                    tl, page.body_left + tl.x, top
                ):
                    for line in playout.lines:
                        yield para, line, cell_x + line.indent_left, p_top + line.top
                continue
            if frag.paragraph is None:
                continue
            for line in frag.lines:
                yield frag.paragraph, line, page.body_left + line.indent_left, top + line.top

    def _footnote_page(self, para_id: int) -> int | None:
        for idx, page in enumerate(self.pagination.pages if self.pagination else []):
            if any(para.id == para_id for para, _line, _x, _y in self.footnote_lines(page)):
                return idx
        return None

    def _lines_pos_to_canvas(
        self, page_idx: int, lines: Iterator[tuple[Paragraph, Any, float, float]], pos: DocPos
    ) -> tuple[int, QPointF, float] | None:
        fallback: tuple[int, QPointF, float] | None = None
        for para, line, x0, y in lines:
            if para.id != pos.para_id:
                continue
            h = max(line.height, 14.0)
            if not line.portions:
                return page_idx, QPointF(x0, y), h
            l_start = line.portions[0].char_offset
            l_end = line.portions[-1].char_offset + line.portions[-1].length
            x = x0 + self.line_geometry(line).offset_to_pt(pos.offset)
            if l_start <= pos.offset <= l_end:
                return page_idx, QPointF(x, y), h
            fallback = (page_idx, QPointF(x, y), h)
        return fallback

    def _lines_canvas_to_pos(
        self,
        lines: Iterator[tuple[Paragraph, Any, float, float]],
        point_pt: QPointF,
        frames: dict[int, TurnedFrame] | None = None,
    ) -> DocPos | None:
        """The position under ``point_pt``; ``frames`` are those of the turned cells (#1108)."""
        boxes = [_LineBox(y, max(line.height, 14.0), x0, line, para) for para, line, x0, y in lines]
        if frames:
            hit = next((f for f in frames.values() if f.holds(point_pt.x(), point_pt.y())), None)
            boxes = [b for b in boxes if frames.get(b.para.id) == hit] or boxes
            if hit is not None:
                point_pt = QPointF(*hit.from_page(point_pt.x(), point_pt.y()))
        box = _closest_line(boxes, point_pt.x(), point_pt.y())
        if box is None:
            return None
        if not box.line.portions:
            return DocPos(box.para.id, 0)
        offset = self.line_geometry(box.line).pt_to_offset(point_pt.x() - box.left)
        return DocPos(box.para.id, offset)

    def enter_drawing_story(self, owner: Any, point_pt: QPointF | None = None) -> bool:
        """Place the caret in ``owner``'s story: at ``point_pt`` (page points) or its end."""
        story = getattr(owner, "story", None)
        paras = [b for b in story.blocks if isinstance(b, Paragraph)] if story else []
        if not paras:
            return False
        frame = self.drawing_frame(owner)
        if point_pt is not None and frame is not None:
            pos = self._drawing_canvas_to_pos(owner, frame[1], point_pt)
        else:
            pos = DocPos(paras[-1].id, plen(paras[-1]))
        self.set_pos(pos)
        return True

    def leave_drawing_story(self) -> Any | None:
        """Move the caret out of a shape story to the shape's anchor; return the shape."""
        owner = self.drawing_owner()
        if owner is None:
            return None
        for entry in list(self.doc._idx.values()):
            para = entry["p"]
            offset = 0
            for run in para.runs:
                if run is owner:
                    self.set_pos(DocPos(para.id, offset))
                    return owner
                offset += ilen(run)
        first_p = self._first_paragraph()
        if first_p is not None:
            self.set_pos(DocPos(first_p.id, 0))
        return owner

    # -----------------------------------------------------------------------
    # Track Changes (#518)
    # -----------------------------------------------------------------------

    def tracking(self) -> bool:
        """True when Track Changes records edits as revisions."""
        return bool(self.doc.settings.get("track", False))

    def revision_stamp(self) -> RevisionStamp:
        """Author and minute of a new revision (equal stamps merge into one revision)."""
        import datetime as _dt

        now = _dt.datetime.now(_dt.UTC).strftime("%Y-%m-%dT%H:%M:00Z")
        return RevisionStamp(author=self.revision_author or "User", date=now)

    def _tracked_insert_props(self, p: Paragraph, offset: int) -> RunProperties:
        """Run properties for text typed at ``offset`` with Track Changes on."""
        base = self.pending_r_pr
        if base is None:
            pos = 0
            for it in p.runs:
                n = ilen(it)
                if it.t == "text" and pos < offset <= pos + n:
                    base = it.r_pr
                    break
                pos += n
        rp = copy.deepcopy(base) if base is not None else copy.deepcopy(p.r_pr) or RunProperties()
        rp.del_rev = None
        rp.ins = self.revision_stamp()
        return rp

    def _ensure_valid_pos(self) -> None:
        p = self._paragraph_by_id(self.pos.para_id)
        if not p:
            first_p = self._first_paragraph()
            if first_p:
                self.pos = DocPos(first_p.id, 0)
                self.selection = Selection(self.pos, self.pos)
        else:
            length = plen(p)
            if self.pos.offset > length:
                self.pos = DocPos(p.id, length)
            if self.selection.is_collapsed:
                self.selection = Selection(self.pos, self.pos)

    def _toggle_blink(self) -> None:
        self.caret_visible = not self.caret_visible
        self.caret_changed.emit()

    def _restart_blink(self) -> None:
        """Restart blink cycle so caret is visible without emitting ``caret_changed``."""
        self.caret_visible = True
        self.start_blink()

    def reset_blink(self) -> None:
        """Reset blink cycle so caret is instantly visible upon user activity."""
        self._restart_blink()
        self.caret_changed.emit()

    # -----------------------------------------------------------------------
    # Coordinate Mapping & Hit-Testing
    # -----------------------------------------------------------------------

    def pos_to_canvas(self, pos: DocPos) -> tuple[int, QPointF, float]:
        """Convert a document position to page index, page point (pt), and caret height (pt)."""
        if not self.pagination or not self.pagination.pages:
            return 0, QPointF(90.0, 72.0), 15.6

        owner = self.drawing_owner(pos)
        if owner is not None:
            in_shape = self._drawing_pos_to_canvas(owner, pos)
            if in_shape is not None:
                return in_shape
        if self.note_story(pos) is not None:
            fn_page = self._footnote_page(pos.para_id)
            if fn_page is not None:
                found = self._lines_pos_to_canvas(
                    fn_page, self.footnote_lines(self.pagination.pages[fn_page]), pos
                )
                if found is not None:
                    return found
        hf_story = self.hf_story(pos)
        if hf_story is not None:
            frame = self.hf_frame(hf_story)
            if frame is not None:
                page = self.pagination.pages[frame[0]]
                found = self._lines_pos_to_canvas(frame[0], self.hf_lines(page, frame[1]), pos)
                if found is not None:
                    return found

        target_pid = pos.para_id
        target_off = pos.offset
        at_start = pos == self.line_start_pos
        pages = self.pagination.pages
        n_pages = len(pages)
        candidate_pages = self._find_para_pages(target_pid)
        last_fallback: tuple[int, QPointF, float] | None = None

        for p_idx in candidate_pages:
            if not (0 <= p_idx < n_pages):
                continue
            page = pages[p_idx]
            for reg in page.regions:
                for col in reg.columns:
                    for frag in col.fragments:
                        if frag.paragraph is None:
                            if frag.table_layout is not None:
                                tl = frag.table_layout
                                frag_x = page.body_left + col.left
                                frag_y = page.body_top + col.top + frag.top
                                for block, playout, p_top, cell_inner_x in iter_table_paragraphs(
                                    tl, frag_x + tl.x, frag_y
                                ):
                                    if block.id == target_pid:
                                        for line in playout.lines:
                                            line_y = p_top + line.top
                                            line_h = max(line.height, 14.0)
                                            if not line.portions:
                                                return (
                                                    p_idx,
                                                    QPointF(
                                                        cell_inner_x + line.indent_left,
                                                        line_y,
                                                    ),
                                                    line_h,
                                                )
                                            l_start = line.portions[0].char_offset
                                            l_end = (
                                                line.portions[-1].char_offset
                                                + line.portions[-1].length
                                            )
                                            is_exact = l_start <= target_off <= l_end and not (
                                                at_start and l_start < target_off == l_end
                                            )
                                            if is_exact or line is playout.lines[-1]:
                                                x = (
                                                    cell_inner_x
                                                    + line.indent_left
                                                    + self.line_geometry(line).offset_to_pt(
                                                        target_off
                                                    )
                                                )
                                                if is_exact:
                                                    return p_idx, QPointF(x, line_y), line_h
                                                last_fallback = (p_idx, QPointF(x, line_y), line_h)
                            continue
                        if frag.paragraph.id != target_pid:
                            continue

                        cur_line_top = page.body_top + col.top + frag.top
                        for line in frag.lines:
                            line_y = cur_line_top + line.top
                            line_h = max(line.height, 14.0)

                            # Determine line character span
                            if not line.portions:
                                # Empty line
                                return (
                                    p_idx,
                                    QPointF(page.body_left + col.left + line.indent_left, line_y),
                                    line_h,
                                )

                            l_start = line.portions[0].char_offset
                            l_end = line.portions[-1].char_offset + line.portions[-1].length

                            is_exact = l_start <= target_off <= l_end and not (
                                at_start and l_start < target_off == l_end
                            )
                            if is_exact or line is frag.lines[-1]:
                                x = (
                                    page.body_left
                                    + col.left
                                    + line.indent_left
                                    + self.line_geometry(line).offset_to_pt(target_off)
                                )
                                if is_exact:
                                    return p_idx, QPointF(x, line_y), line_h
                                last_fallback = (p_idx, QPointF(x, line_y), line_h)

        if last_fallback is not None:
            return last_fallback

        # Fallback to page 0
        p0 = pages[0]
        return 0, QPointF(p0.body_left, p0.body_top), 15.6

    def canvas_to_pos(self, page_idx: int, point_pt: QPointF) -> DocPos:
        """Convert physical page coordinates (pt) to nearest DocPos via binary search."""
        if not self.pagination or not self.pagination.pages:
            first_p = self._first_paragraph()
            return DocPos(first_p.id if first_p else 0, 0)

        clamped_page = max(0, min(page_idx, len(self.pagination.pages) - 1))
        page = self.pagination.pages[clamped_page]

        # While editing a shape's text, hit-testing on its page stays inside that story.
        owner = self.drawing_owner()
        if owner is not None:
            frame = self.drawing_frame(owner)
            if frame is not None and frame[0] == clamped_page:
                return self._drawing_canvas_to_pos(owner, frame[1], point_pt)

        # The footnote area at the foot of the page, and editing inside a footnote (#519).
        area = getattr(page, "footnote_area", None)
        if (
            area is not None
            and area.fragments
            and (point_pt.y() >= area.y or self.note_story() is not None)
        ):
            found = self._lines_canvas_to_pos(
                self.footnote_lines(page),
                point_pt,
                fragment_frames(area.fragments, page.body_left, area.y),
            )
            if found is not None:
                return found

        # While editing a header / footer, hit-testing stays in that page's header / footer.
        hf_story = self.hf_story()
        if hf_story is not None:
            frame = self.hf_frame(hf_story)
            kind = (
                "header"
                if frame is not None and frame[1] is self.pagination.pages[frame[0]].header
                else "footer"
            )
            hf = page.header if kind == "header" else page.footer
            if hf is not None and hf.story is not None:
                found = self._lines_canvas_to_pos(
                    self.hf_lines(page, hf), point_pt, self.hf_frames(page, hf)
                )
                if found is not None:
                    self.hf_page = clamped_page
                    return found

        # The region under the point, then the column under it by X (#519), then the
        # closest fragment of that column by vertical position.
        target_y = point_pt.y()
        target_x = point_pt.x()
        best_col: ColumnFrame | None = None
        best_frag: PageFragment | None = None
        min_y_dist = float("inf")

        def _region_dist(reg: Any) -> float:
            top = page.body_top + reg.top
            bottom = top + reg.height
            return (
                0.0
                if top <= target_y <= bottom
                else min(abs(target_y - top), abs(target_y - bottom))
            )

        def _col_dist(col: ColumnFrame) -> float:
            left = page.body_left + col.left
            right = left + col.width
            return (
                0.0
                if left <= target_x <= right
                else min(abs(target_x - left), abs(target_x - right))
            )

        # A floating table takes only the clicks on it: beside and below it is text (#945).
        floating, flowing = split_floating(page)
        for col, frag in reversed(floating):  # a later one covers those before it
            f_left = page.body_left + col.left + frag.table_layout.x
            f_top = page.body_top + col.top + frag.top
            if (
                f_left <= target_x <= f_left + frag.table_layout.width
                and f_top <= target_y <= f_top + frag.height
            ):
                best_col, best_frag = col, frag
                break

        def _in_flow(col: ColumnFrame) -> list[PageFragment]:
            return flowing.get(id(col), col.fragments)

        regions = sorted(
            (r for r in page.regions if any(_in_flow(c) for c in r.columns)), key=_region_dist
        )
        for reg in regions[:1] if best_frag is None else ():
            for col in sorted((c for c in reg.columns if _in_flow(c)), key=_col_dist)[:1]:
                col_base_y = page.body_top + col.top
                for frag in _in_flow(col):
                    f_top = col_base_y + frag.top
                    f_bottom = f_top + frag.height
                    if f_top <= target_y <= f_bottom:
                        best_col, best_frag = col, frag
                        break
                    dist = min(abs(target_y - f_top), abs(target_y - f_bottom))
                    if dist < min_y_dist:
                        min_y_dist = dist
                        best_col, best_frag = col, frag

        if best_col is None or best_frag is None:
            if floating:  # nothing but floating tables: the text they are anchored to
                anchor = paragraph_after(self.doc, floating[-1][1].table_layout.table)
                if anchor is not None:
                    return DocPos(anchor.id, 0)
            first_p = self._first_paragraph()
            return DocPos(first_p.id if first_p else 0, 0)

        if best_frag.paragraph is None:
            if best_frag.table_layout is not None:
                tl = best_frag.table_layout
                frag_x = page.body_left + best_col.left + tl.x
                frag_y = page.body_top + best_col.top + best_frag.top
                target_x = point_pt.x()

                # The cell under the point, the innermost one in nested tables, then the
                # closest line in it. Outside every cell all the lines count.
                hit_cell = innermost_cell(tl, frag_x, frag_y, target_x, target_y)
                cell_paras = paragraph_ids(hit_cell) if hit_cell is not None else set()
                if hit_cell is not None:
                    turned = turned_frames(tl, frag_x, frag_y)
                    frame = next((turned[i] for i in cell_paras if i in turned), None)
                    if frame is not None:
                        target_x, target_y = frame.from_page(target_x, target_y)
                table_lines: list[_LineBox] = []
                for para, playout, p_top, cell_inner_x in iter_table_paragraphs(tl, frag_x, frag_y):
                    if cell_paras and para.id not in cell_paras:
                        continue
                    for line in playout.lines:
                        table_lines.append(
                            _LineBox(
                                p_top + line.top,
                                max(line.height, 14.0),
                                cell_inner_x + line.indent_left,
                                line,
                                para,
                            )
                        )
                box = _closest_line(table_lines, target_x, target_y)
                if box is not None:
                    if not box.line.portions:
                        return DocPos(box.para.id, 0)
                    # Geometry clamps clicks left of the line itself (RTL-aware).
                    offset = self.line_geometry(box.line).pt_to_offset(target_x - box.left)
                    return DocPos(box.para.id, offset)

                if hit_cell is not None:
                    for block in hit_cell.blocks:
                        if isinstance(block, Paragraph):
                            return DocPos(block.id, 0)
                if tl.rows and tl.rows[0].cells and tl.rows[0].cells[0].cell.blocks:
                    fb = tl.rows[0].cells[0].cell.blocks[0]
                    if isinstance(fb, Paragraph):
                        return DocPos(fb.id, 0)
            return DocPos(self.doc.main.blocks[0].id if self.doc.main.blocks else 1, 0)

        if not best_frag.lines:
            return DocPos(best_frag.paragraph.id, 0)

        # The closest line of best_frag; beside an object a row has a line on each side.
        cur_frag_top = page.body_top + best_col.top + best_frag.top
        col_left = page.body_left + best_col.left
        box = _closest_line(
            [
                _LineBox(
                    cur_frag_top + line.top,
                    line.height,
                    col_left + line.indent_left,
                    line,
                    best_frag.paragraph,
                )
                for line in best_frag.lines
            ],
            point_pt.x(),
            target_y,
        )
        if box is None or not box.line.portions:
            return DocPos(best_frag.paragraph.id, 0)

        # Geometry clamps clicks left of the line itself; on RTL lines that is the end.
        return DocPos(
            best_frag.paragraph.id,
            self.line_geometry(box.line).pt_to_offset(point_pt.x() - box.left),
        )

    # -----------------------------------------------------------------------
    # Selection & Navigation Methods
    # -----------------------------------------------------------------------

    def set_caret(
        self,
        para_id: int,
        offset: int = 0,
        extend_selection: bool = False,
    ) -> None:
        """Position caret at specified paragraph ID and character offset."""
        self.set_pos(DocPos(para_id, offset), extend_selection=extend_selection)

    def set_pos(
        self,
        pos: DocPos,
        extend_selection: bool = False,
        reset_preferred_x: bool = True,
    ) -> None:
        """Set active caret position, optionally extending selection."""
        p = self._paragraph_by_id(pos.para_id)
        if p:
            pos = DocPos(p.id, max(0, min(pos.offset, plen(p))))
        if pos != self.pos:
            self.pending_r_pr = None
        if pos != self.line_start_pos or reset_preferred_x:
            self.line_start_pos = None
        self.pos = pos
        if extend_selection:
            self.selection.focus = pos
        else:
            self.selection = Selection(pos, pos)

        if reset_preferred_x:
            self.preferred_x = None

        self._restart_blink()
        self.selection_changed.emit()
        self.caret_changed.emit()

    def select_word_at(self, pos: DocPos) -> None:
        """Select the word (or CJK character) around pos."""
        p = self._paragraph_by_id(pos.para_id)
        if not p:
            return
        txt = ptext(p)
        off = pos.offset
        if not txt:
            self.set_pos(pos)
            return

        # Separate Latin/digit words from individual CJK characters so double-clicking
        # Chinese text selects a single CJK character instead of the whole sentence.
        matches = list(_WORD_TOKEN_RE.finditer(txt))
        for m in matches:
            if m.start() <= off < m.end() or (off == len(txt) and m.end() == off):
                self.pending_r_pr = None
                self.selection = Selection(DocPos(p.id, m.start()), DocPos(p.id, m.end()))
                self.pos = self.selection.focus
                self.preferred_x = None
                self._restart_blink()
                self.selection_changed.emit()
                self.caret_changed.emit()
                return

        self.set_pos(pos)

    def select_paragraph_at(self, pos: DocPos) -> None:
        """Select the entire paragraph containing pos."""
        p = self._paragraph_by_id(pos.para_id)
        if not p:
            return
        self.pending_r_pr = None
        self.selection = Selection(DocPos(p.id, 0), DocPos(p.id, plen(p)))
        self.pos = self.selection.focus
        self.preferred_x = None
        self._restart_blink()
        self.selection_changed.emit()
        self.caret_changed.emit()

    def select_all(self) -> None:
        """Select all text in the caret's story (the body, or a shape / header story)."""
        paras = self._story_paras(self.pos.para_id)
        first_p = paras[0] if paras else None
        last_p = paras[-1] if paras else None
        if not first_p or not last_p:
            return
        self.pending_r_pr = None
        self.selection = Selection(DocPos(first_p.id, 0), DocPos(last_p.id, plen(last_p)))
        self.pos = self.selection.focus
        self.preferred_x = None
        self._restart_blink()
        self.selection_changed.emit()
        self.caret_changed.emit()

    def move_left(self, extend: bool = False) -> None:
        """Move caret one character to the left."""
        if not extend and not self.selection.is_collapsed:
            start_pos, _ = self.selection.ordered_range(self.doc)
            self.set_pos(start_pos, extend_selection=False)
            return

        if self.pos.offset > 0:
            self.set_pos(DocPos(self.pos.para_id, self.pos.offset - 1), extend_selection=extend)
        else:
            # Move to end of previous paragraph
            inf = info(self.doc, self.pos.para_id)
            if inf and "p" in inf:
                paras = self._story_paras(self.pos.para_id)
                idx = inf["p"]._o
                if idx > 0:
                    prev_p = paras[idx - 1]
                    self.set_pos(DocPos(prev_p.id, plen(prev_p)), extend_selection=extend)

    def move_right(self, extend: bool = False) -> None:
        """Move caret one character to the right."""
        if not extend and not self.selection.is_collapsed:
            _, end_pos = self.selection.ordered_range(self.doc)
            self.set_pos(end_pos, extend_selection=False)
            return

        p = self._paragraph_by_id(self.pos.para_id)
        if not p:
            return

        if self.pos.offset < plen(p):
            self.set_pos(DocPos(self.pos.para_id, self.pos.offset + 1), extend_selection=extend)
        else:
            # Move to start of next paragraph
            inf = info(self.doc, self.pos.para_id)
            if inf and "p" in inf:
                paras = self._story_paras(self.pos.para_id)
                idx = inf["p"]._o
                if idx + 1 < len(paras):
                    next_p = paras[idx + 1]
                    self.set_pos(DocPos(next_p.id, 0), extend_selection=extend)

    def move_up(self, extend: bool = False) -> None:
        """Move caret up to the line above, maintaining preferred horizontal coordinate."""
        page_idx, pt, _ = self.pos_to_canvas(self.pos)
        if self.preferred_x is None:
            self.preferred_x = pt.x()
        if self._move_in_table(page_idx, pt.y(), False, extend):
            return

        # Target point ~15pt above current line top
        target_pt = QPointF(self.preferred_x, pt.y() - 15.0)
        target_page = page_idx
        if target_pt.y() < 0 and page_idx > 0:
            target_page = page_idx - 1
            prev_page = self.pagination.pages[target_page]
            target_pt.setY(prev_page.height - 20.0)

        new_pos = self._leave_line(
            self.canvas_to_pos(target_page, target_pt),
            (target_page, target_pt.y()),
            (page_idx, pt.y()),
            down=False,
        )
        self.set_pos(new_pos, extend_selection=extend, reset_preferred_x=False)

    def _move_in_table(self, page_idx: int, y: float, down: bool, extend: bool) -> bool:
        """Up or Down from a table cell; False when the caret is not in one."""
        if not in_table(self):
            return False
        old, self.line_start_pos = self.line_start_pos, None
        target = vertical_step(self, page_idx, y, self.preferred_x or 0.0, down)
        if target is None:  # nothing above or below the table
            self.line_start_pos = old
            if self.note_story() is not None:
                return False  # the notes above and below it are in reach by position
            target = self.pos
        self.set_pos(target, extend_selection=extend, reset_preferred_x=False)
        return True

    def _leave_line(
        self, found: DocPos, aim: tuple[int, float], here: tuple[int, float], *, down: bool
    ) -> DocPos:
        """``found`` at page and height ``aim``, or the next line by structure if the caret
        would stay on its line ``here``, or stray into a table beside the text."""
        page_idx, y = here
        old, self.line_start_pos = self.line_start_pos, None

        def off_aim(at: tuple[int, QPointF, float]) -> tuple[bool, float]:
            return at[0] != aim[0], abs(at[1].y() - aim[1])

        drawn = self.pos_to_canvas(found)
        self.line_start_pos = found
        as_start = self.pos_to_canvas(found)
        if off_aim(as_start) < off_aim(drawn):  # it starts the line that was aimed at
            drawn = as_start
        else:
            self.line_start_pos = None
        moved = drawn[0] != page_idx or abs(drawn[1].y() - y) > 0.5
        if moved and not in_floating_table(self, found):
            return found
        self.line_start_pos = None
        target = vertical_step(self, page_idx, y, self.preferred_x or 0.0, down)
        if target is None:
            self.line_start_pos = old
            return self.pos if moved else found
        return target

    def move_down(self, extend: bool = False) -> None:
        """Move caret down to the line below, maintaining preferred horizontal coordinate."""
        page_idx, pt, h = self.pos_to_canvas(self.pos)
        if self.preferred_x is None:
            self.preferred_x = pt.x()
        if self._move_in_table(page_idx, pt.y(), True, extend):
            return

        # Target point ~15pt below current line bottom
        target_pt = QPointF(self.preferred_x, pt.y() + h + 10.0)
        target_page = page_idx
        if target_pt.y() > self.pagination.pages[page_idx].height and page_idx + 1 < len(
            self.pagination.pages
        ):
            target_page = page_idx + 1
            target_pt.setY(20.0)

        new_pos = self._leave_line(
            self.canvas_to_pos(target_page, target_pt),
            (target_page, target_pt.y()),
            (page_idx, pt.y()),
            down=True,
        )
        self.set_pos(new_pos, extend_selection=extend, reset_preferred_x=False)

    def move_page(self, down: bool, extend: bool = False) -> None:
        """PageUp/PageDown: move the caret one screen, keeping its horizontal position."""
        pages = self.pagination.pages
        if not pages:
            return
        page_idx, pt, _h = self.pos_to_canvas(self.pos)
        if self.preferred_x is None:
            self.preferred_x = pt.x()
        y = pt.y() + (self.page_step_pt if down else -self.page_step_pt)
        while y > pages[page_idx].height and page_idx + 1 < len(pages):
            y -= pages[page_idx].height
            page_idx += 1
        while y < 0 and page_idx > 0:
            page_idx -= 1
            y += pages[page_idx].height
        y = max(0.0, min(y, pages[page_idx].height))
        new_pos = self.canvas_to_pos(page_idx, QPointF(self.preferred_x, y))
        self.set_pos(new_pos, extend_selection=extend, reset_preferred_x=False)

    def move_paragraph(self, down: bool, extend: bool = False) -> None:
        """Ctrl+Up/Down: start of this (or the previous) paragraph, or of the next one."""
        p = self._paragraph_by_id(self.pos.para_id)
        if p is None:
            return
        paras = self._story_paras(p.id)
        idx = next((i for i, q in enumerate(paras) if q is p), -1)
        if down:
            target = DocPos(paras[idx + 1].id, 0) if 0 <= idx < len(paras) - 1 else None
            if target is None:
                target = DocPos(p.id, plen(p))
        elif self.pos.offset > 0 or idx <= 0:
            target = DocPos(p.id, 0)
        else:
            target = DocPos(paras[idx - 1].id, 0)
        self.set_pos(target, extend_selection=extend)

    def _word_pos_left(self, pos: DocPos) -> DocPos:
        """Find the previous word boundary for Ctrl/Option+Left."""
        p = self._paragraph_by_id(pos.para_id)
        if not p:
            return pos
        if pos.offset == 0:
            inf = info(self.doc, p.id)
            if inf and "p" in inf:
                paras = self._story_paras(p.id)
                idx = inf["p"]._o
                if idx > 0:
                    prev_p = paras[idx - 1]
                    return DocPos(prev_p.id, plen(prev_p))
            return pos
        txt = ptext(p)[: pos.offset]
        tokens = list(_NON_WS_WORD_RE.finditer(txt))
        if tokens:
            return DocPos(p.id, tokens[-1].start())
        return DocPos(p.id, 0)

    def _word_pos_right(self, pos: DocPos) -> DocPos:
        """Find the next word boundary for Ctrl/Option+Right."""
        p = self._paragraph_by_id(pos.para_id)
        if not p:
            return pos
        txt = ptext(p)
        if pos.offset >= len(txt):
            inf = info(self.doc, p.id)
            if inf and "p" in inf:
                paras = self._story_paras(p.id)
                idx = inf["p"]._o
                if idx + 1 < len(paras):
                    next_p = paras[idx + 1]
                    return DocPos(next_p.id, 0)
            return pos
        m = _NON_WS_WORD_RE.search(txt[pos.offset :])
        if m:
            return DocPos(p.id, pos.offset + m.end())
        return DocPos(p.id, len(txt))

    def move_word_left(self, extend: bool = False) -> None:
        self.set_pos(self._word_pos_left(self.pos), extend_selection=extend)

    def move_word_right(self, extend: bool = False) -> None:
        self.set_pos(self._word_pos_right(self.pos), extend_selection=extend)

    @_text_edit("删除")
    def delete_word_backward(self) -> None:
        if not self.selection.is_collapsed:
            self.delete_selection()
            return
        target = self._word_pos_left(self.pos)
        if target == self.pos:
            return
        self.selection = Selection(self.pos, target)
        self.delete_selection()

    @_text_edit("删除")
    def delete_word_forward(self) -> None:
        if not self.selection.is_collapsed:
            self.delete_selection()
            return
        target = self._word_pos_right(self.pos)
        if target == self.pos:
            return
        self.selection = Selection(self.pos, target)
        self.delete_selection()

    def move_line_start(self, extend: bool = False) -> None:
        """Move caret to the beginning of the current layout line."""
        page_idx, pt, _ = self.pos_to_canvas(self.pos)
        new_pos = line_edge(self, page_idx, pt.y(), end=False) or self.canvas_to_pos(
            page_idx, QPointF(0.0, pt.y() + 2.0)
        )
        self.line_start_pos = new_pos
        if abs(self.pos_to_canvas(new_pos)[1].y() - pt.y()) > 0.5:
            self.line_start_pos = None
        self.preferred_x = None
        self.set_pos(new_pos, extend_selection=extend, reset_preferred_x=False)

    def move_line_end(self, extend: bool = False) -> None:
        """Move caret to the end of the current layout line."""
        page_idx, pt, _ = self.pos_to_canvas(self.pos)
        page = self.pagination.pages[page_idx]
        new_pos = line_edge(self, page_idx, pt.y(), end=True) or self.canvas_to_pos(
            page_idx, QPointF(page.width, pt.y() + 2.0)
        )
        self.set_pos(new_pos, extend_selection=extend)

    def move_doc_start(self, extend: bool = False) -> None:
        """Move caret to start of the caret's story."""
        paras = self._story_paras(self.pos.para_id)
        first_p = paras[0] if paras else None
        if first_p:
            self.set_pos(DocPos(first_p.id, 0), extend_selection=extend)

    def move_doc_end(self, extend: bool = False) -> None:
        """Move caret to end of the caret's story."""
        paras = self._story_paras(self.pos.para_id)
        last_p = paras[-1] if paras else None
        if last_p:
            self.set_pos(DocPos(last_p.id, plen(last_p)), extend_selection=extend)

    # -----------------------------------------------------------------------
    # Editing Operations
    # -----------------------------------------------------------------------

    def get_selected_text(self) -> str:
        """Return the plain text contained within the current selection."""
        if self.selection.is_collapsed:
            return ""
        start, end = self.selection.ordered_range(self.doc)
        p_start = self._paragraph_by_id(start.para_id)
        p_end = self._paragraph_by_id(end.para_id)
        if not p_start or not p_end:
            return ""
        if start.para_id == end.para_id:
            return ptext(p_start)[start.offset : end.offset]
        from atboffice.modules.writer.models.document import paras_between

        paras = paras_between(self.doc, p_start, p_end)
        parts = []
        for i, p in enumerate(paras):
            pt = ptext(p)
            if i == 0:
                parts.append(pt[start.offset :])
            elif i == len(paras) - 1:
                parts.append(pt[: end.offset])
            else:
                parts.append(pt)
        return "\n".join(parts)

    @_text_edit("删除")
    def delete_selection(self) -> bool:
        """Delete active selection range if non-collapsed (container-safe for tables)."""
        if self.selection.is_collapsed:
            return False

        start, end = self.selection.ordered_range(self.doc)
        p_start = self._paragraph_by_id(start.para_id)
        p_end = self._paragraph_by_id(end.para_id)

        if not p_start or not p_end:
            return False

        same_para = start.para_id == end.para_id
        if self.tracking():
            track_delete_span(self.doc, start, end, self.revision_stamp())
            self.pos = start
            self.selection = Selection(start, start)
            self.repaginate_and_refresh()
            return True
        delete_span(self.doc, start, end)

        self.pos = start
        self.selection = Selection(start, start)
        if same_para:
            self.repaginate_and_refresh(dirty_para_ids={p_start.id}, structural=False)
        else:
            self.repaginate_and_refresh()
        return True

    def type_text(self, text: str) -> None:
        """Type ``text`` from the keyboard or the IME, through :attr:`text_sink` when set."""
        sink = self.text_sink
        if sink is not None:
            sink(text)
        else:
            self.insert_text(text)

    @_text_edit("键入", in_place=True)
    def insert_text(self, text: str, *, r_pr_override: RunProperties | None = None) -> None:
        """Insert text at caret position, advancing caret."""
        if not text:
            return

        if not self.selection.is_collapsed:
            self.delete_selection()

        created_para = False
        p = self._paragraph_by_id(self.pos.para_id)
        if not p:
            first_p = self._first_paragraph()
            if not first_p:
                first_p = Paragraph()
                self.doc.main.blocks.append(first_p)
                reindex(self.doc)
                created_para = True
            p = first_p
            self.pos = DocPos(p.id, 0)

        # Apply Smart Quotes for single character quote insertions
        if len(text) == 1 and text in ('"', "'"):
            prev_ch = ""
            if self.pos.offset > 0:
                full_t = ptext(p)
                if self.pos.offset - 1 < len(full_t):
                    prev_ch = full_t[self.pos.offset - 1]
            text = self.autocorrect.smart_char(text, prev_ch)

        effective_pr = r_pr_override if r_pr_override is not None else self.pending_r_pr
        if self.tracking():
            effective_pr = self._tracked_insert_props(p, self.pos.offset)
            if r_pr_override is not None:
                effective_pr = copy.deepcopy(r_pr_override)
                effective_pr.ins = self.revision_stamp()
        insert_text_in_paragraph(p, self.pos.offset, text, r_pr=effective_pr)
        self.pos = DocPos(p.id, self.pos.offset + len(text))
        self.selection = Selection(self.pos, self.pos)

        # Apply AutoCorrect as-you-type substitutions (symbols, typos, fractions, dashes)
        full_text = ptext(p)
        text_before = full_text[: self.pos.offset]
        match = self.autocorrect.process_typing(text_before, text)
        if match is not None:
            rep_start, rep_end, replacement = match
            delete_range_in_paragraph(p, rep_start, rep_end)
            insert_text_in_paragraph(p, rep_start, replacement, r_pr=effective_pr)
            new_offset = rep_start + len(replacement)
            self.pos = DocPos(p.id, new_offset)
            self.selection = Selection(self.pos, self.pos)

        self.preferred_x = None
        if created_para:
            self.repaginate_and_refresh()
        else:
            self.repaginate_and_refresh(dirty_para_ids={p.id}, structural=False)

    @_text_edit("粘贴")
    def insert_multiline_text(self, text: str) -> None:
        """Insert plain text, splitting newlines into separate paragraphs."""
        if not text:
            return
        if not self.selection.is_collapsed:
            self.delete_selection()
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        for idx, line in enumerate(lines):
            if idx > 0:
                self.break_paragraph()
            if line:
                parts = line.split("\t")
                for t_idx, part in enumerate(parts):
                    if t_idx > 0:
                        self.insert_tab()
                    if part:
                        self.insert_text(part)

    def _insert_run_item_at(self, p: Paragraph, offset: int, item: Any) -> None:
        """Insert a non-text RunItem (TabItem/BreakItem) at character offset."""
        cur = 0
        for i, it in enumerate(p.runs):
            item_len = ilen(it)
            if cur <= offset <= cur + item_len:
                if it.t == "text":
                    local_off = offset - cur
                    txt = getattr(it, "text", "")
                    if local_off == 0:
                        p.runs.insert(i, item)
                    elif local_off == len(txt):
                        p.runs.insert(i + 1, item)
                    else:
                        left = TextItem(txt[:local_off], copy.deepcopy(it.r_pr))
                        right = TextItem(txt[local_off:], copy.deepcopy(it.r_pr))
                        p.runs[i : i + 1] = [left, item, right]
                    return
                if offset == cur:
                    p.runs.insert(i, item)
                    return
            cur += item_len
        p.runs.append(item)

    @_text_edit("制表符")
    def insert_tab(self) -> None:
        """Insert a TabItem at the caret."""
        if not self.selection.is_collapsed:
            self.delete_selection()
        p = self._paragraph_by_id(self.pos.para_id)
        if not p:
            return
        r_pr = copy.deepcopy(self.pending_r_pr if self.pending_r_pr is not None else p.r_pr)
        self._insert_run_item_at(p, self.pos.offset, TabItem(r_pr=r_pr))
        self.pos = DocPos(p.id, self.pos.offset + 1)
        self.selection = Selection(self.pos, self.pos)
        self.preferred_x = None
        self.repaginate_and_refresh(dirty_para_ids={p.id}, structural=False)

    @_text_edit("分隔符")
    def insert_break(self, break_type: str = "line") -> None:
        """Insert a line, page, or column BreakItem at the caret."""
        if not self.selection.is_collapsed:
            self.delete_selection()
        p = self._paragraph_by_id(self.pos.para_id)
        if not p:
            return
        r_pr = copy.deepcopy(self.pending_r_pr if self.pending_r_pr is not None else p.r_pr)
        self._insert_run_item_at(p, self.pos.offset, BreakItem(break_type=break_type, r_pr=r_pr))
        self.pos = DocPos(p.id, self.pos.offset + 1)
        self.selection = Selection(self.pos, self.pos)
        self.preferred_x = None
        self.repaginate_and_refresh()

    def handle_tab(self, backward: bool = False) -> bool:
        """Handle Tab / Shift+Tab: navigate table cells, indent lists, or insert tab."""
        p = self._paragraph_by_id(self.pos.para_id)
        if not p:
            return False
        inf = info(self.doc, p.id)
        if inf and inf.get("parents"):
            for parent in reversed(inf["parents"]):  # the innermost table first
                if isinstance(parent, dict) and "tbl" in parent:
                    tbl = parent["tbl"]
                    cur_cell = parent.get("cell")
                    ordered_cells: list[Any] = []
                    seen_ids: set[int] = set()
                    for row in tbl.rows:
                        for cell in row.cells:
                            # Cells continuing a vertical merge are hidden: Tab skips them.
                            if getattr(cell.tc_pr, "v_merge", None) == "continue":
                                continue
                            if id(cell) not in seen_ids:
                                seen_ids.add(id(cell))
                                ordered_cells.append(cell)
                    cur_idx = next(
                        (i for i, c in enumerate(ordered_cells) if c is cur_cell),
                        0,
                    )
                    if backward:
                        if cur_idx > 0:
                            target_cell = ordered_cells[cur_idx - 1]
                        else:
                            return True
                    else:
                        if cur_idx + 1 < len(ordered_cells):
                            target_cell = ordered_cells[cur_idx + 1]
                        else:
                            from atboffice.modules.writer.models.table import insert_rows

                            if self.refuses_edit():
                                return True
                            with self.edit_scope("插入行"):
                                insert_rows(tbl, len(tbl.rows) - 1, count=1, above=False)
                                reindex(self.doc)
                                target_cell = tbl.rows[-1].cells[0]
                                target_p = next(
                                    (b for b in target_cell.blocks if isinstance(b, Paragraph)),
                                    None,
                                )
                                if target_p is None:
                                    target_p = Paragraph()
                                    target_cell.blocks.append(target_p)
                                    reindex(self.doc)
                                self.pos = DocPos(target_p.id, 0)
                                self.selection = Selection(self.pos, self.pos)
                                self.repaginate_and_refresh()
                            return True
                    target_p = next(
                        (b for b in target_cell.blocks if isinstance(b, Paragraph)),
                        None,
                    )
                    if target_p is not None:
                        self.set_pos(DocPos(target_p.id, 0), extend_selection=False)
                    return True

        if p.p_pr is not None and p.p_pr.num is not None and self.pos.offset == 0:
            lvl = p.p_pr.num.lvl
            new_lvl = max(0, lvl - 1) if backward else min(8, lvl + 1)
            if new_lvl != lvl and not self.refuses_edit():
                with self.edit_scope("列表缩进"):
                    p.p_pr.num.lvl = new_lvl
                    self.repaginate_and_refresh()
            return True

        if not backward:
            self.insert_tab()
            return True
        return True

    @_text_edit("删除")
    def delete_backspace(self) -> None:
        """Handle Backspace key: delete selection, delete char, or merge paragraphs."""
        if not self.selection.is_collapsed:
            self.delete_selection()
            return

        p = self._paragraph_by_id(self.pos.para_id)
        if not p:
            return

        if self.pos.offset > 0:
            if self.tracking():
                track_delete_in_paragraph(
                    p, self.pos.offset - 1, self.pos.offset, self.revision_stamp()
                )
            else:
                delete_range_in_paragraph(p, self.pos.offset - 1, self.pos.offset)
            self.pos = DocPos(p.id, self.pos.offset - 1)
            self.selection = Selection(self.pos, self.pos)
            self.preferred_x = None
            self.repaginate_and_refresh(dirty_para_ids={p.id}, structural=False)
        elif self.tracking():
            # The previous paragraph's mark is marked deleted instead of merging.
            paras = self._story_paras(p.id)
            idx = p._o
            if idx > 0:
                prev_p = paras[idx - 1]
                prev_p.mark_del = self.revision_stamp()
                self.pos = DocPos(prev_p.id, plen(prev_p))
                self.selection = Selection(self.pos, self.pos)
                self.repaginate_and_refresh()
        else:
            # At offset 0: merge with preceding paragraph ONLY within the same container
            inf = info(self.doc, p.id)
            if not inf or "p" not in inf:
                return
            paras = self._story_paras(p.id)
            idx = inf["p"]._o
            if idx > 0:
                prev_p = paras[idx - 1]
                prev_inf = info(self.doc, prev_p.id)
                cont = inf.get("cont")
                if prev_inf is None or prev_inf.get("cont") is not cont or cont is None:
                    return
                target_offset = plen(prev_p)
                prev_p.runs.extend(p.runs)

                cont.blocks = [
                    b for b in cont.blocks if not (isinstance(b, Paragraph) and b.id == p.id)
                ]
                self.pos = DocPos(prev_p.id, target_offset)
                self.selection = Selection(self.pos, self.pos)
                self.preferred_x = None
                self.repaginate_and_refresh()

    @_text_edit("删除")
    def delete_forward(self) -> None:
        """Handle Delete key: delete selection, delete char forward, or merge next paragraph."""
        if not self.selection.is_collapsed:
            self.delete_selection()
            return

        p = self._paragraph_by_id(self.pos.para_id)
        if not p:
            return

        length = plen(p)
        if self.pos.offset < length:
            if self.tracking():
                removed = track_delete_in_paragraph(
                    p, self.pos.offset, self.pos.offset + 1, self.revision_stamp()
                )
                if not removed:  # the struck-through character stays: step over it
                    self.pos = DocPos(p.id, self.pos.offset + 1)
                    self.selection = Selection(self.pos, self.pos)
            else:
                delete_range_in_paragraph(p, self.pos.offset, self.pos.offset + 1)
            self.preferred_x = None
            self.repaginate_and_refresh(dirty_para_ids={p.id}, structural=False)
        elif self.tracking():
            p.mark_del = self.revision_stamp()
            self.repaginate_and_refresh()
        else:
            # At offset == plen: merge next paragraph ONLY within the same container
            inf = info(self.doc, p.id)
            if not inf or "p" not in inf:
                return
            paras = self._story_paras(p.id)
            idx = inf["p"]._o
            if idx + 1 < len(paras):
                next_p = paras[idx + 1]
                next_inf = info(self.doc, next_p.id)
                cont = inf.get("cont")
                if next_inf is None or next_inf.get("cont") is not cont or cont is None:
                    return
                p.runs.extend(next_p.runs)

                cont.blocks = [
                    b for b in cont.blocks if not (isinstance(b, Paragraph) and b.id == next_p.id)
                ]
                self.preferred_x = None
                self.repaginate_and_refresh()

    def _leading_table(self) -> Table | None:
        """The table with no paragraph above it that the caret is at the very start of."""
        if not self.selection.is_collapsed or self.pos.offset > 0:
            return None
        inf = info(self.doc, self.pos.para_id)
        if not inf or not inf["parents"]:
            return None
        table, cell = inf["parents"][-1]["tbl"], inf["parents"][-1]["cell"]
        if cell is not table.rows[0].cells[0] or cell.blocks[0] is not inf["p"]:
            return None
        blocks = blocks_holding(self.doc, table) or []
        at = next((i for i, b in enumerate(blocks) if b is table), 0)
        return None if at > 0 and isinstance(blocks[at - 1], Paragraph) else table

    @_text_edit("键入")
    def insert_paragraph_break(self) -> None:
        """Handle Enter / Return key.

        At the start of a table that nothing stands above, it makes a paragraph there, as
        in Word. Anywhere else it splits the paragraph.
        """
        table = self._leading_table()
        if table is None:
            self.break_paragraph()
            return
        self._split_table(table, 0)

    @_text_edit("拆分表格")
    def split_table(self) -> bool:
        """Ctrl+Shift+Enter: split the caret's table above its row; False outside a table."""
        inf = info(self.doc, self.pos.para_id)
        if not inf or not inf["parents"]:
            return False
        table, row = inf["parents"][-1]["tbl"], inf["parents"][-1]["row"]
        self._split_table(table, next(i for i, r in enumerate(table.rows) if r is row))
        return True

    def _split_table(self, table: Table, row: int) -> None:
        between = split_table_in(self.doc, table, row)
        if between is None:
            return
        if self.tracking():
            between.mark_ins = self.revision_stamp()
        self.pos = DocPos(between.id, 0)
        self.selection = Selection(self.pos, self.pos)
        self.preferred_x = None
        self.repaginate_and_refresh()

    def type_below_table(self, page_idx: int, point_pt: QPointF) -> bool:
        """Click and Type below a table that ends its page: a new paragraph there (#944).

        False, and nothing changes, when ``point_pt`` is not in such an empty place.
        """
        if self.drawing_owner() or self.note_story() or self.hf_story():
            return False
        table = table_above_gap(self, page_idx, point_pt.x(), point_pt.y())
        if table is None:
            return False
        self._add_paragraph_below(table)
        return True

    @_text_edit("键入")
    def _add_paragraph_below(self, table: Table) -> None:
        blocks = self.doc.main.blocks
        at = next(i for i, b in enumerate(blocks) if b is table)
        below = Paragraph()
        if self.tracking():
            below.mark_ins = self.revision_stamp()
        blocks.insert(at + 1, below)
        self.pos = DocPos(below.id, 0)
        self.selection = Selection(self.pos, self.pos)
        self.preferred_x = None
        self.repaginate_and_refresh()

    @_text_edit("键入")
    def break_paragraph(self) -> None:
        """Split the paragraph at the caret into two in its owning container."""
        if not self.selection.is_collapsed:
            self.delete_selection()

        p = self._paragraph_by_id(self.pos.para_id)
        if not p:
            return

        # Check for AutoFormat lists on Enter (e.g. "1. Hello" or "* Hello")
        para_raw = ptext(p)
        list_match = self.autocorrect.process_enter(para_raw)
        if list_match is not None:
            kind, stripped_text = list_match
            if p.p_pr is None:
                p.p_pr = ParagraphProperties()
            num_target = "1" if kind == "bullet" else "2"
            p.p_pr.num = NumberingRef(id=num_target, lvl=0)
            p.runs = [TextItem(stripped_text, copy.deepcopy(p.r_pr))] if stripped_text else []
            self.pos = DocPos(p.id, len(stripped_text))

        p2 = split_paragraph(p, self.pos.offset)
        if self.tracking():
            p.mark_ins = self.revision_stamp()  # the new paragraph mark is an insertion

        # Insert p2 after p in its owning container (main story, table cell, hf, etc.)
        inf = info(self.doc, p.id)
        cont = inf["cont"] if inf and inf.get("cont") is not None else self.doc.main
        blocks = cont.blocks
        if inf is not None and 0 <= inf["i"] < len(blocks) and blocks[inf["i"]] is p:
            blocks.insert(inf["i"] + 1, p2)
        else:
            for i, b in enumerate(blocks):
                if isinstance(b, Paragraph) and b.id == p.id:
                    blocks.insert(i + 1, p2)
                    break
            else:
                blocks.append(p2)

        self.pos = DocPos(p2.id, 0)
        self.selection = Selection(self.pos, self.pos)
        self.preferred_x = None
        self.repaginate_and_refresh()

    def repaginate_and_refresh(
        self,
        dirty_para_ids: set[int] | None = None,
        *,
        structural: bool = True,
    ) -> None:
        """Reindex document DOM (if structural), repaginate, and notify listeners.

        When ``structural=False`` and ``dirty_para_ids`` is given (e.g. typing or
        deleting inside a single paragraph), skips the full-document ``reindex``
        pass (unless the DOM index is missing/dirty) and delegates incremental
        repagination via ``prev_result`` + ``dirty_para_ids`` when supported.
        """
        self._last_edit_structural = structural
        self.doc._web_layout_width = self.web_width  # type: ignore[attr-defined]
        if structural:
            reindex(self.doc)
        else:
            idx = self.doc._idx
            if (
                self.doc._idx_dirty
                or not idx
                or (dirty_para_ids and any(pid not in idx for pid in dirty_para_ids))
            ):
                reindex(self.doc)
        if self._refresh_drawing_text(dirty_para_ids, structural):
            return

        prev_pagination = self.pagination
        if (
            not structural
            and dirty_para_ids
            and prev_pagination is not None
            and _supports_incremental_pagination(paginate_document)
        ):
            self.pagination = paginate_document(
                self.doc,
                prev_result=prev_pagination,
                dirty_para_ids=dirty_para_ids,
            )
        elif dirty_para_ids and _supports_incremental_pagination(paginate_document):
            self.pagination = paginate_document(
                self.doc,
                prev_result=None,
                dirty_para_ids=dirty_para_ids,
            )
        else:
            self.pagination = paginate_document(self.doc)

        # If PaginationResult owns an index, drop any stale local fallback cache.
        if callable(getattr(self.pagination, "find_para_pages", None)):
            self._invalidate_local_para_index()

        # Restart the blink without reset_blink(): caret_changed is emitted once below,
        # and emitting it here as well doubled every caret-driven UI refresh per edit.
        self._restart_blink()
        self.document_modified.emit()
        self.selection_changed.emit()
        self.caret_changed.emit()

    def _refresh_drawing_text(self, dirty_para_ids: set[int] | None, structural: bool) -> bool:
        """Re-lay out shape text after an edit; True when the page layout is unaffected.

        Text inside a floating shape never moves body text, so a plain typing edit there
        only drops the shape's cached text layout instead of repaginating the document.
        """
        from atboffice.modules.writer.views.shape_painter import invalidate_shape_text

        touched = [self.drawing_owner(DocPos(pid, 0)) for pid in dirty_para_ids or ()]
        caret_owner = self.drawing_owner()
        for owner in [*touched, caret_owner]:
            if owner is not None:
                invalidate_shape_text(owner)
                owner._story_edited = True
        if structural:
            from atboffice.modules.writer.models.document import drawing_stories

            for owner, _story in drawing_stories(self.doc):
                invalidate_shape_text(owner)
            return False
        if not touched or any(owner is None for owner in touched):
            return False
        if any(self.drawing_frame(owner) is None for owner in touched):
            return False
        self._restart_blink()
        self.document_modified.emit()
        self.selection_changed.emit()
        self.caret_changed.emit()
        return True

    def handle_key_event(self, event: QKeyEvent) -> bool:
        """Process keyboard navigation and editing shortcuts."""
        key = event.key()
        modifiers = event.modifiers()
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        ctrl = bool(
            modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier)
        )
        is_mac = sys.platform == "darwin"
        if self.extend_mode and key in _CARET_MOVE_KEYS:
            shift = True  # F8 extend selection: caret moves extend it (Q48)

        if key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self.move_page(down=key == Qt.Key.Key_PageDown, extend=shift)
            return True
        if key == Qt.Key.Key_Insert and not (ctrl or shift or alt):
            self.overtype = not self.overtype
            self.caret_changed.emit()
            return True
        if key == Qt.Key.Key_Left:
            if is_mac and ctrl and not alt:
                self.move_line_start(extend=shift)
            elif (alt if is_mac else ctrl) or (ctrl and alt):
                self.move_word_left(extend=shift)
            else:
                self.move_left(extend=shift)
            return True
        if key == Qt.Key.Key_Right:
            if is_mac and ctrl and not alt:
                self.move_line_end(extend=shift)
            elif (alt if is_mac else ctrl) or (ctrl and alt):
                self.move_word_right(extend=shift)
            else:
                self.move_right(extend=shift)
            return True
        # Paragraph jumps: Ctrl+Up/Down (Option+Up/Down on macOS, where Cmd+Up/Down
        # go to the start and end of the document).
        para_jump = (alt and not ctrl) if is_mac else (ctrl and not alt)
        if key == Qt.Key.Key_Up:
            if is_mac and ctrl:
                self.move_doc_start(extend=shift)
            elif para_jump:
                self.move_paragraph(down=False, extend=shift)
            else:
                self.move_up(extend=shift)
            return True
        if key == Qt.Key.Key_Down:
            if is_mac and ctrl:
                self.move_doc_end(extend=shift)
            elif para_jump:
                self.move_paragraph(down=True, extend=shift)
            else:
                self.move_down(extend=shift)
            return True
        if key == Qt.Key.Key_Home:
            if ctrl:
                self.move_doc_start(extend=shift)
            else:
                self.move_line_start(extend=shift)
            return True
        if key == Qt.Key.Key_End:
            if ctrl:
                self.move_doc_end(extend=shift)
            else:
                self.move_line_end(extend=shift)
            return True
        if key == Qt.Key.Key_Backspace:
            if alt or (not is_mac and ctrl):
                self.delete_word_backward()
            else:
                self.delete_backspace()
            return True
        if key == Qt.Key.Key_Delete:
            if alt or (not is_mac and ctrl):
                self.delete_word_forward()
            else:
                self.delete_forward()
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if ctrl and shift:
                inf = info(self.doc, self.pos.para_id)
                if inf and inf["parents"]:
                    self.split_table()
                else:
                    self.insert_break("column")
            elif ctrl:
                self.insert_break("page")
            elif shift:
                self.insert_break("line")
            else:
                self.insert_paragraph_break()
            return True
        if key == Qt.Key.Key_Tab:
            return self.handle_tab(backward=shift)
        if key == Qt.Key.Key_Backtab:
            return self.handle_tab(backward=True)
        if ctrl and key == Qt.Key.Key_A:
            self.select_all()
            return True
        if key == Qt.Key.Key_Escape:
            if self.extend_mode:
                self.extend_mode = False
                return True
            if not self.selection.is_collapsed:
                self.selection.anchor = self.pos
                self.selection_changed.emit()
                self.caret_changed.emit()
                return True
            return False

        text = event.text()
        if text and text.isprintable() and not ctrl:
            p = self._paragraph_by_id(self.pos.para_id)
            if self.overtype and self.selection.is_collapsed and p is not None:
                # Overtype: the typed text replaces the characters after the caret.
                end = min(plen(p), self.pos.offset + len(text))
                if end > self.pos.offset:
                    self.selection = Selection(self.pos, DocPos(p.id, end))
                    self.pos = DocPos(p.id, end)
            self.type_text(text)
            return True

        return False
