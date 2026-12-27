# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Up and Down by document structure: through table cells, and in and out of tables (#935).

A point some distance above or below the caret finds the wrong text when a row is tall,
or when its cells are padded or centred. Here the caret goes to the next line of its cell,
then to the next row, then out of the table.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from atboffice.modules.writer.layout.cell_direction import (
    TurnedFrame,
    is_turned,
    turned_frame,
)
from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.layout.table_layout import CellLayout, TableLayout, turned_frames
from atboffice.modules.writer.models.document import Cell, Document, Paragraph, Table, info
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.table import cell_coords, table_map

if TYPE_CHECKING:
    from atboffice.modules.writer.views.caret_controller import CaretController

_SAME_ROW = 0.5  # points two lines of one row may differ in height


@dataclass
class _Stop:
    """Where Up and Down halt in a cell or the body: a row of text, or a nested table."""

    page: int = 0
    top: float = 0.0
    lines: list[tuple[Paragraph, Any, float]] = field(default_factory=list)  # with left edge
    table: Table | None = None


def _cell_items(cl: CellLayout, x: float, y: float) -> Iterator[tuple[Any, Any, float, float]]:
    """``(paragraph or None, layout, left, top)`` of what is in ``cl``, a cell of a table at
    (``x``, ``y``)."""
    left = x + cl.x + cl.mar_l
    top = y + cl.y + cl.content_offset_y + cl.mar_t
    paras = iter([b for b in cl.cell.blocks if isinstance(b, Paragraph)])
    for k, (item, item_top) in enumerate(zip(cl.block_layouts, cl.block_tops, strict=True)):
        if isinstance(item, TableLayout):
            yield None, item, left + item.x, top + item_top
            continue
        if cl.block_indices is None:
            para = next(paras, None)
        else:
            at = cl.block_indices[k]
            para = cl.cell.blocks[at] if 0 <= at < len(cl.cell.blocks) else None  # type: ignore[assignment]
        if isinstance(para, Paragraph):
            yield para, item, left, top + item_top + item.effective_space_before


def innermost_cell(tl: TableLayout, x: float, y: float, px: float, py: float) -> Cell | None:
    """The cell under point (``px``, ``py``) of a table at (``x``, ``y``), nested ones first."""
    for rl in tl.rows:
        for cl in rl.cells:
            left, top = x + cl.x, y + cl.y
            if not (left <= px <= left + cl.width and top <= py <= top + cl.height):
                continue
            frame = turned_frame(cl, x, y)
            in_x, in_y = (px, py) if frame is None else frame.from_page(px, py)
            for _para, item, ix, iy in _cell_items(cl, x, y):
                if isinstance(item, TableLayout):
                    inner = innermost_cell(item, ix, iy, in_x, in_y)
                    if inner is not None:
                        return inner
            return cl.cell
    return None


def fragment_frames(fragments: Any, left: float, top: float) -> dict[int, TurnedFrame]:
    """The :func:`turned_frames` of the tables among ``fragments``, laid out at a point."""
    out: dict[int, TurnedFrame] = {}
    for frag in fragments:
        if frag.table_layout is not None:
            tl = frag.table_layout
            out.update(turned_frames(tl, left + tl.x, top + frag.top))
    return out


def paragraph_ids(cell: Cell) -> set[int]:
    """Ids of the paragraphs in ``cell``, those in nested tables included."""
    out: set[int] = set()
    for block in cell.blocks:
        if isinstance(block, Paragraph):
            out.add(block.id)
        else:
            for row in block.rows:
                for inner in row.cells:
                    out |= paragraph_ids(inner)
    return out


def paragraph_after(doc: Document, table: Table) -> Paragraph | None:
    """The paragraph that follows ``table`` in the body, which a floating table is anchored to."""
    blocks = iter(doc.main.blocks)
    for block in blocks:
        if block is table:
            return next((b for b in blocks if isinstance(b, Paragraph)), None)
    return None


def floats_beside_text(page: Any, frag: Any, x: float, y: float) -> bool:
    """Whether the table ``frag``, laid out at (``x``, ``y``) of ``page``, is out of the text.

    A table set to float that is taller than its column flows with the text instead.
    """
    if frag.table_layout is None or frag.table_layout.table.tbl_pr.tblp is None:
        return False
    return any(
        abs(fb.x - x) < _SAME_ROW and abs(fb.y - y) < _SAME_ROW for fb in page.table_wrap_boxes
    )


def split_floating(page: Any) -> tuple[list[tuple[Any, Any]], dict[int, list[Any]]]:
    """The floating tables of ``page`` as ``(column, fragment)``, and by id of each column
    that has any the fragments that flow in it."""
    floating: list[tuple[Any, Any]] = []
    flowing: dict[int, list[Any]] = {}
    if not page.table_wrap_boxes:
        return floating, flowing
    for region in page.regions:
        for col in region.columns:
            left, top = page.body_left + col.left, page.body_top + col.top
            found = [
                frag
                for frag in col.fragments
                if frag.table_layout is not None
                and floats_beside_text(page, frag, left + frag.table_layout.x, top + frag.top)
            ]
            if found:
                floating += [(col, frag) for frag in found]
                flowing[id(col)] = [f for f in col.fragments if not any(f is g for g in found)]
    return floating, flowing


def table_above_gap(ctl: CaretController, page_idx: int, px: float, py: float) -> Table | None:
    """The body table that ends the text of its page above point (``px``, ``py``).

    None unless the point is in the empty room below that table, the room holds a line, and
    the table does not go on in the next column or page.
    """
    pages = ctl.pagination.pages if ctl.pagination else []
    if not 0 <= page_idx < len(pages) or not pages[page_idx].regions:
        return None
    page = pages[page_idx]
    columns = page.regions[-1].columns
    at = next(
        (
            i
            for i, c in enumerate(columns)
            if c.fragments and 0.0 <= px - page.body_left - c.left <= c.width
        ),
        None,
    )
    if at is None:
        return None
    col = columns[at]
    top = page.body_top + col.top
    frags = split_floating(page)[1].get(id(col), col.fragments)
    if not frags or frags[-1].table_layout is None:
        return None
    line = layout_paragraph(
        p=Paragraph(), container_width=col.width, section_props=page.section, doc=ctl.doc
    )
    below = top + frags[-1].top + frags[-1].height
    bottom = top + col.height
    if not below < py <= bottom or bottom - below < line.height + line.space_before:
        return None
    table: Table = frags[-1].table_layout.table
    following = columns[at + 1 :]
    if page_idx + 1 < len(pages):
        following = [*following, *(c for r in pages[page_idx + 1].regions for c in r.columns)]
    after = next((c.fragments[0] for c in following if c.fragments), None)
    goes_on = after is not None and after.table_layout is not None
    return None if goes_on and after.table_layout.table is table else table


#: A paragraph with lines of it, or else a table, and its place on a page (page, x, y).
_Piece = tuple[int, Any, Any, float, float]


def _fragment_pieces(page: int, fragments: Any, left: float, top: float) -> Iterator[_Piece]:
    for frag in fragments:
        tl = frag.table_layout
        if tl is not None:
            yield page, None, tl, left + tl.x, top + frag.top
        elif frag.paragraph is not None:
            yield page, frag.paragraph, frag.lines, left, top + frag.top


class _Walker:
    """One Up or Down step of the caret of ``ctl`` in its story."""

    def __init__(self, ctl: CaretController, x: float, down: bool) -> None:
        self.ctl = ctl
        self.x = x
        self.down = down
        inf = info(ctl.doc, ctl.pos.para_id) or {}
        self.owner = inf.get("owner")
        self.story = inf.get("story")
        self._table_pages: dict[int, list[int]] = {}

    # -- what is laid out ------------------------------------------------------------

    def _pieces(self, pages: list[int]) -> Iterator[_Piece]:
        """What is laid out of the caret's story: of the body, on ``pages``."""
        ctl = self.ctl
        if self.owner is not None:
            frame = ctl.drawing_frame(self.owner)
            if frame is None:
                return
            page, fb = frame
            for tb in ctl._drawing_text_blocks(self.owner):
                x, y = fb.x + tb.x, fb.y + tb.y
                if tb.kind == "table":
                    yield page, None, tb.layout, x, y
                elif tb.para is not None:
                    line = tb.layout
                    yield page, tb.para, [line], x - line.indent_left, y - line.top
            return
        all_pages = ctl.pagination.pages
        if self.story is not ctl.doc.main:
            hf = ctl.hf_frame(self.story)
            if hf is not None:
                left = all_pages[hf[0]].body_left
                yield from _fragment_pieces(hf[0], hf[1].fragments, left, hf[1].y)
                return
            at = ctl._footnote_page(ctl.pos.para_id)
            area = all_pages[at].footnote_area if at is not None else None
            if at is not None and area is not None:
                yield from _fragment_pieces(at, area.fragments, all_pages[at].body_left, area.y)
            return
        for i in pages:
            page = all_pages[i]
            for region in page.regions:
                for col in region.columns:
                    yield from _fragment_pieces(
                        i, col.fragments, page.body_left + col.left, page.body_top + col.top
                    )

    def _pages_of(self, table: Table) -> list[int]:
        """The pages ``table`` is on, however many."""
        if id(table) not in self._table_pages:
            ids = {pid for row in table.rows for cell in row.cells for pid in paragraph_ids(cell)}
            pages = {page for pid in ids for page in self.ctl._find_para_pages(pid)}
            self._table_pages[id(table)] = sorted(pages)
        return self._table_pages[id(table)]

    def _layouts(self, table: Table) -> list[tuple[int, TableLayout, float, float]]:
        """Each part of ``table`` on the pages, with its page and place."""
        out: list[tuple[int, TableLayout, float, float]] = []

        def search(page: int, tl: TableLayout, x: float, y: float) -> None:
            if tl.table is table:
                out.append((page, tl, x, y))
                return
            for rl in tl.rows:
                for cl in rl.cells:
                    for _para, item, ix, iy in _cell_items(cl, x, y):
                        if isinstance(item, TableLayout):
                            search(page, item, ix, iy)

        for page, para, laid, x, y in self._pieces(self._pages_of(table)):
            if para is None:
                search(page, laid, x, y)
        return out

    @staticmethod
    def _add_lines(
        stops: list[_Stop], page: int, para: Paragraph, lines: Any, x: float, y: float
    ) -> None:
        for line in lines:
            top = y + line.top
            last = stops[-1] if stops else None
            if (
                last is None
                or last.table is not None
                or last.page != page
                or last.lines[0][0] is not para
                or abs(last.top - top) > _SAME_ROW
            ):
                last = _Stop(page, top)
                stops.append(last)
            last.lines.append((para, line, x + line.indent_left))

    def _cell_stops(self, table: Table, cell: Cell) -> list[_Stop]:
        stops: list[_Stop] = []
        for page, tl, x, y in self._layouts(table):
            for rl in tl.rows:
                if rl.is_repeated_header:
                    continue
                for cl in rl.cells:
                    if cl.cell is not cell:
                        continue
                    for para, item, ix, iy in _cell_items(cl, x, y):
                        if para is not None:
                            self._add_lines(stops, page, para, item.lines, ix, iy)
                        elif not (stops and stops[-1].table is item.table):
                            stops.append(_Stop(page, iy, table=item.table))
        return stops

    def _body_stops(self, para: Paragraph) -> list[_Stop]:
        stops: list[_Stop] = []
        for page, found, lines, x, y in self._pieces(list(self.ctl._find_para_pages(para.id))):
            if found is not None and found.id == para.id:
                self._add_lines(stops, page, para, lines, x, y)
        return stops

    # -- where to go -----------------------------------------------------------------

    def _land(self, stops: list[_Stop], at: int) -> DocPos | None:
        if not 0 <= at < len(stops):
            return None
        stop = stops[at]
        if stop.table is not None:
            return self._enter(stop.table, None)

        def gap(entry: tuple[Paragraph, Any, float]) -> float:
            _para, line, left = entry
            return max(left - self.x, self.x - left - line.width, 0.0)

        para, line, left = min(stop.lines, key=gap)
        offset = self.ctl.line_geometry(line).pt_to_offset(self.x - left) if line.portions else 0
        pos = DocPos(para.id, offset)
        if line.portions and offset == line.portions[0].char_offset:
            self.ctl.line_start_pos = pos
        return pos

    def _enter(self, table: Table, row: int | None) -> DocPos | None:
        """Into ``table`` from outside, or its row ``row``, in the cell nearest to ``x``."""
        if row is None:
            row = 0 if self.down else len(table.rows) - 1
        layouts = self._layouts(table)
        if not layouts:
            return None
        _page, tl, left, _y = layouts[0]

        def gap(entry: Any) -> float:
            x0 = left + sum(tl.grid[: entry.col_idx])
            x1 = x0 + sum(tl.grid[entry.col_idx : entry.col_idx + entry.span])
            if table.tbl_pr.bidi_visual:
                x0, x1 = 2 * left + tl.width - x1, 2 * left + tl.width - x0
            return max(x0 - self.x, self.x - x1, 0.0)

        here = [
            e
            for cells in table_map(table)[: row + 1]
            for e in cells
            if not e.is_hidden and e.row_idx <= row < e.row_idx + e.rowspan
        ]
        if not here:
            return None
        cell = min(here, key=gap).cell
        stops = self._cell_stops(table, cell)
        found = self._land(stops, 0 if self.down else len(stops) - 1)
        if found is not None:
            return found
        first = next((b for b in cell.blocks if isinstance(b, Paragraph)), None)
        return DocPos(first.id, 0) if first is not None else None

    def _beside(self, block: Paragraph | Table) -> DocPos | None:
        """Into the block of the story after ``block``, or before it."""
        blocks = self.story.blocks if self.story is not None else []
        at = next((i for i, b in enumerate(blocks) if b is block), None)
        if at is None:
            return None
        at += 1 if self.down else -1
        if not 0 <= at < len(blocks):
            return None
        target = blocks[at]
        if isinstance(target, Table):
            return self._enter(target, None)
        stops = self._body_stops(target)
        found = self._land(stops, 0 if self.down else len(stops) - 1)
        return found or DocPos(target.id, 0)

    def line_edge(self, pos: DocPos, page: int, y: float, end: bool) -> DocPos | None:
        """Where the line of ``pos``, drawn on ``page`` at ``y``, begins or ends."""
        inf = info(self.ctl.doc, pos.para_id)
        if inf is None or inf["story"] is not self.ctl.doc.main:
            return None
        parents = inf["parents"]
        stops = (
            self._cell_stops(parents[-1]["tbl"], parents[-1]["cell"])
            if parents
            else self._body_stops(inf["p"])
        )
        for stop in stops:
            if stop.page != page or abs(stop.top - y) > _SAME_ROW:
                continue
            for para, line, _left in stop.lines:
                if para is not inf["p"]:
                    continue
                if not line.portions:
                    return DocPos(para.id, 0)
                last = line.portions[-1]
                if line.portions[0].char_offset <= pos.offset <= last.char_offset + last.length:
                    far = 1e6 if end else -1e6
                    return DocPos(para.id, self.ctl.line_geometry(line).pt_to_offset(far))
        return None

    def step(self, pos: DocPos, page: int, y: float) -> DocPos | None:
        """Where the caret at ``pos``, drawn on ``page`` at ``y``, goes; None if nowhere."""
        inf = info(self.ctl.doc, pos.para_id)
        if inf is None or not _is_laid_out(self.ctl, inf):
            return None
        parents = inf["parents"]
        para = inf["p"]
        stops = (
            self._cell_stops(parents[-1]["tbl"], parents[-1]["cell"])
            if parents
            else self._body_stops(para)
        )
        at = next(
            (
                i
                for i, s in enumerate(stops)
                if s.page == page
                and abs(s.top - y) <= _SAME_ROW
                and any(entry[0] is para for entry in s.lines)
            ),
            None,
        )
        by = 1 if self.down else -1
        for depth in range(len(parents) - 1, -1, -1):
            if at is None:
                return None
            if 0 <= at + by < len(stops):
                return self._land(stops, at + by)
            table = parents[depth]["tbl"]
            entry = cell_coords(table, parents[depth]["cell"])
            if entry is None:
                return None
            row = entry.row_idx + entry.rowspan if self.down else entry.row_idx - 1
            if 0 <= row < len(table.rows):
                return self._enter(table, row)
            if depth == 0:
                return self._beside(table)
            stops = self._cell_stops(parents[depth - 1]["tbl"], parents[depth - 1]["cell"])
            at = next((i for i, s in enumerate(stops) if s.table is table), None)
        if at is None:
            return None
        if 0 <= at + by < len(stops):
            return self._land(stops, at + by)
        return self._beside(para)


def _is_laid_out(ctl: CaretController, inf: dict[str, Any]) -> bool:
    """Whether the lines of the story of ``inf`` can be walked: those of the body, a header,
    footer or footnote, and the text of a shape."""
    if inf["story"] is ctl.doc.main or inf.get("owner") is not None:
        return True
    return any(inf["story"] is s for s in (*ctl.doc.hf.values(), *ctl.doc.fn.values()))


def in_table(ctl: CaretController) -> bool:
    """Whether the caret is in a table that Up and Down can cross row by row."""
    inf = info(ctl.doc, ctl.pos.para_id)
    if not (inf and inf["parents"] and _is_laid_out(ctl, inf)):
        return False
    if inf["story"] is ctl.doc.main:
        return True
    # The text of linked boxes flows as paragraphs, without a table layout.
    return bool(_Walker(ctl, 0.0, True)._layouts(inf["parents"][-1]["tbl"]))


def in_floating_table(ctl: CaretController, pos: DocPos) -> bool:
    """Whether ``pos`` is in a table that text wraps around."""
    inf = info(ctl.doc, pos.para_id)
    return bool(inf and inf["parents"] and inf["parents"][0]["tbl"].tbl_pr.tblp is not None)


def line_edge(ctl: CaretController, page: int, y: float, end: bool) -> DocPos | None:
    """Home or End for the caret drawn on ``page`` at height ``y``; None outside the body."""
    return _Walker(ctl, 0.0, end).line_edge(ctl.pos, page, y, end)


def caret_frame(ctl: CaretController, pos: DocPos, page_idx: int) -> TurnedFrame | None:
    """The frame of the turned cell that holds ``pos``, drawn on ``page_idx``.

    None for text that runs across the page. The caret moves through a turned cell as if it
    lay on its side; the frame says where that is on the page (#1108).
    """
    inf = info(ctl.doc, pos.para_id)
    if not (inf and inf["parents"]) or inf.get("owner") is not None:
        return None
    if not any(is_turned(parent["cell"].tc_pr.text_direction) for parent in inf["parents"]):
        return None
    pages = ctl.pagination.pages if ctl.pagination else []
    if not 0 <= page_idx < len(pages):
        return None
    page = pages[page_idx]
    if inf["story"] is ctl.doc.main:
        areas = [
            (col.fragments, page.body_left + col.left, page.body_top + col.top)
            for region in page.regions
            for col in region.columns
        ]
    else:
        hf = ctl.hf_frame(inf["story"])
        notes = page.footnote_area
        areas = [(hf[1].fragments, page.body_left, hf[1].y)] if hf is not None else []
        if hf is None and notes is not None:
            areas = [(notes.fragments, page.body_left, notes.y)]
    for fragments, left, top in areas:
        frame = fragment_frames(fragments, left, top).get(pos.para_id)
        if frame is not None:
            return frame
    return None


def vertical_step(ctl: CaretController, page: int, y: float, x: float, down: bool) -> DocPos | None:
    """The position one line up or down from the caret, drawn on ``page`` at height ``y``."""
    return _Walker(ctl, x, down).step(ctl.pos, page, y)
