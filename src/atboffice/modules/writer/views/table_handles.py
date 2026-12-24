# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word's table handles: move at the top left corner, resize at the bottom right (#840).

They show on the table under the pointer and on the one the caret is in. Dragging the
move handle makes the table float (``w:tblpPr``) where it is dropped, and a click on it
selects the table. Dragging the corner scales the columns and rows.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.layout.table_autofit import columns_follow_text
from atboffice.modules.writer.models.document import Paragraph, Table, info
from atboffice.modules.writer.models.table import (
    float_table_at,
    scale_table,
    set_column_widths,
)
from atboffice.modules.writer.views import float_edit
from atboffice.ui.styles.luna_2003 import theme_tokens

_MOVE_PX = 13.0
_CORNER_PX = 8.0
_OFFSET_PX = 3.0  # between the table and its handles
_HOVER_PX = 20.0  # the handles stay while the pointer travels to them
_CLICK_PT = 2.0  # a shorter drag is a click
_MIN_COL_PT = 12.0
_MIN_ROW_PT = 8.0


@dataclass
class TableBox:
    """The part of a table on one page, in page points."""

    table: Table
    page_index: int
    x: float
    y: float
    w: float
    h: float
    first: bool  # no part of the table comes before this one
    last: bool
    max_w: float  # widest the layout lets the table be

    @property
    def rect(self) -> tuple[float, float, float, float]:
        return self.x, self.y, self.w, self.h


@dataclass
class TableDrag:
    kind: str  # "move" or "size"
    box: TableBox
    start: QPointF  # points on the page of ``box``
    current: QPointF


def _page_tables(page: Any) -> Iterator[tuple[Any, Any]]:
    for region in page.regions:
        for col in region.columns:
            for frag in col.fragments:
                if frag.table_layout is not None:
                    yield col, frag


def shown_grid(canvas: Any, table: Table) -> list[float] | None:
    """The column widths ``table`` is laid out with."""
    for page in canvas.pagination.pages:
        for _col, frag in _page_tables(page):
            if frag.table_layout.table is table:
                return list(frag.table_layout.grid[: len(table.grid)])
    return None


def table_boxes(canvas: Any, page_idx: int) -> list[TableBox]:
    """The top-level tables of the body on page ``page_idx``."""
    pages = canvas.pagination.pages if canvas.pagination else []
    if not 0 <= page_idx < len(pages):
        return []
    page = pages[page_idx]
    here = list(_page_tables(page))
    ids = [frag.table_layout.table.id for _col, frag in here]
    before = after = None
    if page_idx > 0:
        prev = [f.table_layout.table.id for _c, f in _page_tables(pages[page_idx - 1])]
        before = prev[-1] if prev else None
    if page_idx + 1 < len(pages):
        following = [f.table_layout.table.id for _c, f in _page_tables(pages[page_idx + 1])]
        after = following[0] if following else None
    out = []
    for i, (col, frag) in enumerate(here):
        tl = frag.table_layout
        pr = tl.table.tbl_pr
        free = pr.tblp is not None or pr.jc in ("center", "right", "end")
        out.append(
            TableBox(
                table=tl.table,
                page_index=page_idx,
                x=page.body_left + col.left + tl.x,
                y=page.body_top + col.top + frag.top,
                w=tl.width,
                h=tl.height,
                first=ids[i] not in ids[:i] and ids[i] != before,
                last=ids[i] not in ids[i + 1 :] and ids[i] != after,
                max_w=page.width if free else col.width,
            )
        )
    return out


def _caret_table_id(canvas: Any) -> int | None:
    inf = info(canvas.doc, canvas.controller.pos.para_id) or {}
    parents = inf.get("parents") or ()
    if parents and isinstance(parents[0], dict) and "tbl" in parents[0]:
        return int(parents[0]["tbl"].id)
    return None


def _box_vp(canvas: Any, box: TableBox) -> QRectF:
    page = canvas.page_rect_canvas(box.page_index)
    return QRectF(
        page.left() - canvas.horizontalScrollBar().value() + canvas.pt_to_px(box.x),
        page.top() - canvas.verticalScrollBar().value() + canvas.pt_to_px(box.y),
        canvas.pt_to_px(box.w),
        canvas.pt_to_px(box.h),
    )


def move_handle_rect(canvas: Any, box: TableBox) -> QRectF:
    vp = _box_vp(canvas, box)
    off = _MOVE_PX + _OFFSET_PX
    return QRectF(vp.left() - off, vp.top() - off, _MOVE_PX, _MOVE_PX)


def corner_handle_rect(canvas: Any, box: TableBox) -> QRectF:
    vp = _box_vp(canvas, box)
    return QRectF(vp.right() + _OFFSET_PX, vp.bottom() + _OFFSET_PX, _CORNER_PX, _CORNER_PX)


def _available(canvas: Any) -> bool:
    return (
        canvas.hf_edit_kind is None
        and not getattr(canvas, "_printing", False)
        and getattr(canvas, "_table_tool", None) is None
        and canvas.shape_tool is None
        and not canvas.object_select_mode()
    )


def _active_boxes(canvas: Any, page_idx: int) -> list[TableBox]:
    if not _available(canvas):
        return []
    shown = {canvas._table_hover, _caret_table_id(canvas)} - {None}
    if not shown:
        return []
    return [b for b in table_boxes(canvas, page_idx) if b.table.id in shown]


def handle_at(canvas: Any, page_idx: int, vp_pt: QPoint) -> tuple[str, TableBox] | None:
    pt = QPointF(vp_pt)
    for box in _active_boxes(canvas, page_idx):
        if box.first and move_handle_rect(canvas, box).contains(pt):
            return "move", box
        if box.last and corner_handle_rect(canvas, box).contains(pt):
            return "size", box
    return None


# -- mouse ---------------------------------------------------------------------------


def hover(canvas: Any, page_idx: int, vp_pt: QPoint) -> bool:
    """Show the handles of the table under the pointer. True when it is on a handle."""
    if not _available(canvas):
        return False
    pt = QPointF(vp_pt)
    found = None
    for box in table_boxes(canvas, page_idx):
        area = _box_vp(canvas, box).adjusted(-_HOVER_PX, -_HOVER_PX, _HOVER_PX, _HOVER_PX)
        if area.contains(pt):
            found = box.table.id
            break
    if found != canvas._table_hover:
        canvas._table_hover = found
        canvas.viewport().update()
    hit = handle_at(canvas, page_idx, vp_pt)
    if hit is None:
        return False
    canvas.viewport().setCursor(
        Qt.CursorShape.SizeAllCursor if hit[0] == "move" else Qt.CursorShape.SizeFDiagCursor
    )
    return True


def press(canvas: Any, page_idx: int, vp_pt: QPoint, pt: QPointF) -> bool:
    hit = handle_at(canvas, page_idx, vp_pt)
    if hit is None:
        return False
    canvas.setFocus()
    canvas._table_drag = TableDrag(hit[0], hit[1], QPointF(pt), QPointF(pt))
    return True


def _on_drag_page(canvas: Any, drag: TableDrag, page_idx: int, pt: QPointF) -> QPointF:
    """``pt`` of page ``page_idx`` in the points of the page the drag started on."""
    src = canvas.page_rect_canvas(drag.box.page_index)
    dst = canvas.page_rect_canvas(page_idx)
    return QPointF(
        pt.x() + canvas.px_to_pt(dst.left() - src.left()),
        pt.y() + canvas.px_to_pt(dst.top() - src.top()),
    )


def move(canvas: Any, page_idx: int, pt: QPointF) -> bool:
    drag = canvas._table_drag
    if drag is None:
        return False
    drag.current = _on_drag_page(canvas, drag, page_idx, pt)
    canvas.viewport().update()
    return True


def cancel(canvas: Any) -> bool:
    """Escape: leave the table as it was."""
    if canvas._table_drag is None:
        return False
    canvas._table_drag = None
    canvas.viewport().update()
    return True


def release(canvas: Any, page_idx: int, pt: QPointF) -> bool:
    drag = canvas._table_drag
    if drag is None:
        return False
    drag.current = _on_drag_page(canvas, drag, page_idx, pt)
    canvas._table_drag = None
    dx = drag.current.x() - drag.start.x()
    dy = drag.current.y() - drag.start.y()
    if abs(dx) < _CLICK_PT and abs(dy) < _CLICK_PT:
        if drag.kind == "move":
            _select(canvas, drag.box.table)
    elif drag.kind == "size":
        _resize(canvas, drag)
    elif drag.box.first and drag.box.last:  # a table over several pages cannot float
        offset = QPointF(drag.start.x() - drag.box.x, drag.start.y() - drag.box.y)
        _move(canvas, drag.box, page_idx, pt.x() - offset.x(), pt.y() - offset.y())
    canvas.viewport().update()
    return True


def _select(canvas: Any, table: Table) -> None:
    from atboffice.modules.writer.models.position import DocPos
    from atboffice.modules.writer.views import doc_actions

    first = next((b for b in table.rows[0].cells[0].blocks if isinstance(b, Paragraph)), None)
    if first is not None:
        canvas.controller.set_pos(DocPos(first.id, 0))
        doc_actions.select_table(canvas)


# -- edits ---------------------------------------------------------------------------


def _find_box(canvas: Any, table: Table, page_idx: int) -> TableBox | None:
    count = len(canvas.pagination.pages)
    for idx in [page_idx, *(i for i in range(count) if i != page_idx)]:
        for box in table_boxes(canvas, idx):
            if box.table is table:
                return box
    return None


def _move(canvas: Any, box: TableBox, page_idx: int, x: float, y: float) -> None:
    """Float the table with its corner at (x, y) of page ``page_idx``.

    It is anchored to the paragraph there, so the text beside it wraps and it travels
    with that text, as in Word.
    """
    table = box.table
    anchor = float_edit.anchor_paragraph(canvas.pagination.pages[page_idx], y)

    def mutate() -> bool:
        blocks = canvas.doc.main.blocks
        at = next((i for i, b in enumerate(blocks) if b is table), None)
        if at is None:
            return False
        if anchor is not None and any(b is anchor for b in blocks):
            del blocks[at]
            at = next(i for i, b in enumerate(blocks) if b is anchor)
            blocks.insert(at, table)
        elif at + 1 >= len(blocks) or not isinstance(blocks[at + 1], Paragraph):
            blocks.insert(at + 1, Paragraph())  # a floating table needs one to hang on
        float_table_at(table, x, 0.0, "text")
        canvas.refresh_layout()
        placed = _find_box(canvas, table, page_idx)
        if placed is not None and placed.page_index == page_idx:
            float_table_at(table, x, y - placed.y, "text")
            canvas.refresh_layout()
            placed = _find_box(canvas, table, page_idx)
        if placed is None or placed.page_index != page_idx or abs(placed.y - y) > 1.0:
            float_table_at(table, x, y, "page")
        return True

    canvas.run_undoable(mutate, safe_tr("移动表格"))


def new_size(drag: TableDrag) -> tuple[float, float]:
    """Width and height the corner drag asks for, within what the table can take."""
    box = drag.box
    cols = max(1, len(box.table.grid))
    w = box.w + drag.current.x() - drag.start.x()
    h = box.h + drag.current.y() - drag.start.y()
    w = max(cols * _MIN_COL_PT, min(w, max(box.max_w, box.w)))
    return w, max(_MIN_ROW_PT, h)


def _row_heights(canvas: Any, table: Table) -> dict[int, float]:
    """Laid-out height of each row, over every page the table is on."""
    out: dict[int, float] = {}
    for page in canvas.pagination.pages:
        for _col, frag in _page_tables(page):
            if frag.table_layout.table is table:
                for row in frag.table_layout.rows:
                    out[row.row_idx] = max(out.get(row.row_idx, 0.0), row.height)
    return out


def _resize(canvas: Any, drag: TableDrag) -> None:
    box = drag.box
    w, h = new_size(drag)
    # A sideways drag leaves the rows to their content, and the other way round.
    fx = w / box.w if abs(w - box.w) >= _CLICK_PT else 1.0
    fy = h / box.h if abs(h - box.h) >= _CLICK_PT else 1.0
    if fx == fy == 1.0:
        return
    heights = _row_heights(canvas, box.table) if fy != 1.0 else {}

    def mutate() -> None:
        if fx != 1.0 and columns_follow_text(box.table):  # keep the columns' proportions
            widths = shown_grid(canvas, box.table)
            if widths is not None:
                set_column_widths(box.table, widths)
        scale_table(
            box.table,
            box.w * fx if fx != 1.0 else None,
            {i: max(_MIN_ROW_PT, rh * fy) for i, rh in heights.items()},
        )

    canvas.run_undoable(mutate, safe_tr("调整表格大小"))


# -- painting ------------------------------------------------------------------------


def paint(canvas: Any, painter: QPainter, page_idx: int, page_rect: QRectF) -> None:
    drag = canvas._table_drag
    if drag is not None:
        if drag.box.page_index == page_idx:
            x, y, w, h = drag.box.rect
            if drag.kind == "move":
                x += drag.current.x() - drag.start.x()
                y += drag.current.y() - drag.start.y()
            else:
                w, h = new_size(drag)
            float_edit.paint_selection(
                painter, page_rect, canvas.pt_to_px, (x, y, w, h), dashed=True
            )
        return
    boxes = _active_boxes(canvas, page_idx)
    if not boxes:
        return
    tokens = theme_tokens()
    painter.save()
    painter.setPen(QPen(QColor(tokens.highlight), 1.0))
    painter.setBrush(QColor(tokens.menu_face))
    for box in boxes:
        if box.first:
            _paint_move_handle(painter, move_handle_rect(canvas, box))
        if box.last:
            painter.drawRect(corner_handle_rect(canvas, box))
    painter.restore()


def _paint_move_handle(painter: QPainter, rect: QRectF) -> None:
    """A square with a four-way arrow."""
    painter.drawRect(rect)
    c, reach, tip = rect.center(), rect.width() / 2.0 - 2.0, 2.0
    for ux, uy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        end = QPointF(c.x() + ux * reach, c.y() + uy * reach)
        painter.drawLine(c, end)
        for side in (1, -1):
            painter.drawLine(
                end,
                QPointF(end.x() - ux * tip + uy * side * tip, end.y() - uy * tip + ux * side * tip),
            )
