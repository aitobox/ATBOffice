# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Grid painting outside the cells: headers, page breaks, audit arrows, pivot chrome."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import (
    QPoint,
    QPointF,
    QRect,
    QRectF,
    Qt,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPen,
    QPolygonF,
    QRegion,
)

from atboffice.core.i18n import get_i18n_manager, safe_tr
from atboffice.modules.spreadsheet.calc.references import (
    col_name,
)
from atboffice.modules.spreadsheet.models.filter_model import filtering_ranges
from atboffice.modules.spreadsheet.models.pivot_view import (
    OUTLINE_BUTTON_INSET,
    FilterMark,
    filter_button_size,
    pivot_indent_px,
)
from atboffice.modules.spreadsheet.views.filter_glyphs import (
    paint_filter_button,
    paint_filter_funnel,
    paint_sort_arrow,
)
from atboffice.ui.styles.luna_2003 import GRID_SCROLLBAR_HBORDER, current_theme_tokens
from atboffice.utils.font_registry import with_glyph_fallbacks

if TYPE_CHECKING:
    pass


class GridOverlayPaintMixin:
    """Paints headers, page-break preview, audit arrows, spill borders and pivot chrome."""

    def _paint_spill_border(self, painter: QPainter, psx: int, psy: int, clip: QRect) -> None:
        from atboffice.modules.spreadsheet.calc.grid_spill import spill_rect_at

        ar, ac = self.selection.active_cell
        rect = spill_rect_at(self.model, ar, ac)
        if rect is None:
            return
        r1, c1, r2, c2 = rect
        geo = self.geometry_mapper
        x1 = self.row_header_width + geo.col_pos(c1) - psx
        y1 = self.col_header_height + geo.row_pos(r1) - psy
        x2 = self.row_header_width + geo.col_end(c2) - psx
        y2 = self.col_header_height + geo.row_end(r2) - psy
        painter.save()
        painter.setClipRect(clip)
        painter.setPen(QPen(QColor(68, 114, 196), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRect(x1, y1, x2 - x1 - 1, y2 - y1 - 1))
        painter.restore()

    def _comment_anchor_rect(self, r: int, c: int, cm: Any, psx: int, psy: int) -> QRect | None:
        """Where the file puts the note of cell (r, c), or None if it does not say."""
        from atboffice.modules.spreadsheet.io.xlsx_comments import note_anchor

        anchor = note_anchor((r, c), cm)
        if anchor is None:
            return None
        c1, x1, r1, y1, c2, x2, r2, y2 = anchor
        geo = self.geometry_mapper
        left, top = geo.col_pos(c1) + x1, geo.row_pos(r1) + y1
        width, height = geo.col_pos(c2) + x2 - left, geo.row_pos(r2) + y2 - top
        if width <= 0 or height <= 0:
            return None  # its columns or rows are hidden
        return QRect(
            self.row_header_width + left - psx, self.col_header_height + top - psy, width, height
        )

    def _comment_area(self, r: int, c: int) -> tuple[int, int, int, int]:
        """The cells a comment at (r, c) belongs to: one, or a merged range."""
        if self._is_merged_cell(r, c):
            for merge in self.model.merges:
                r1, c1, r2, c2 = area = self._normalize_merge(merge)
                if r1 <= r <= r2 and c1 <= c <= c2:
                    return area
        return (r, c, r, c)

    def _comment_areas(self) -> dict[tuple[int, int], tuple[int, int, int, int]]:
        """:meth:`_comment_area` of every cell with a comment."""
        first = {area[:2]: area for area in map(self._normalize_merge, self.model.merges)}
        return {(r, c): first.get((r, c), (r, c, r, c)) for r, c in self.model.comments}

    def _area_rect(self, area: tuple[int, int, int, int], psx: int, psy: int) -> QRect:
        """Viewport rect of a range of cells at a pane's scroll position."""
        r1, c1, r2, c2 = area
        geo = self.geometry_mapper
        left, top = geo.col_pos(c1), geo.row_pos(r1)
        return QRect(
            self.row_header_width + left - psx,
            self.col_header_height + top - psy,
            geo.col_end(c2) - left,
            geo.row_end(r2) - top,
        )

    def _comment_callout_rect(self, r: int, c: int, cm: Any, cell: QRect | None = None) -> QRect:
        """Viewport rect of the note callout for cell (r, c).

        The box sits to the right of the cell; it flips to the left when it
        would overflow the right edge and shifts up to stay above the bottom.
        """
        if cell is None:
            cell = self.cell_rect(r, c)
        bw = int(getattr(cm, "w", 140) or 140)
        bh = int(getattr(cm, "h", 65) or 65)
        view_w, view_h = self._view_size()
        right = cell.x() + cell.width()

        bx = right + self._COMMENT_GAP
        if bx + bw > view_w:
            left_x = cell.x() - self._COMMENT_GAP - bw
            if left_x >= self.row_header_width:
                bx = left_x
            else:
                bx = max(self.row_header_width, view_w - bw - 1)

        top_min = self.col_header_height + 2
        by = max(top_min, cell.y() - 6)
        if by + bh > view_h:
            by = max(top_min, view_h - bh - 1)
        return QRect(bx, by, bw, bh)

    def _paint_page_breaks_normal(
        self, painter: QPainter, cell_clip: QRect, sx: int, sy: int
    ) -> None:
        """Options > View "Page breaks": dashed lines where pages break in Normal view."""
        if not getattr(self, "show_page_breaks", False) or self._view_mode == "page_break":
            return
        try:
            row_bounds, col_bounds = self.page_break_bounds()
        except (ValueError, ZeroDivisionError):
            return  # nothing printable on the sheet
        painter.save()
        painter.setClipRect(cell_clip)
        pen = QPen(QColor(GRID_SCROLLBAR_HBORDER))
        pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        for r in row_bounds[1:]:
            y = self.col_header_height + self.geometry_mapper.row_pos(r) - sy
            painter.drawLine(cell_clip.left(), y, cell_clip.right(), y)
        for c in col_bounds[1:]:
            x = self.row_header_width + self.geometry_mapper.col_pos(c) - sx
            painter.drawLine(x, cell_clip.top(), x, cell_clip.bottom())
        painter.restore()

    def _page_layout_bounds(self) -> tuple[list[int], list[int], float, float]:
        """Page start rows and columns (+ end) in Page Layout view, and the printable
        (width, height) of a page in grid pixels.

        Excel shows every page at its full paper size, so the last page in each direction
        runs on past the printed cells as far as its paper reaches.
        """
        from atboffice.modules.spreadsheet.printing.layout import paginate
        from atboffice.modules.spreadsheet.printing.setup import get_print_setup

        setup = get_print_setup(self.model)
        layout = paginate(self.model, setup)
        m = setup.margins
        paper_w, paper_h = setup.paper_size()
        avail_w = max(1.0, (paper_w - m["left"] - m["right"]) / layout.scale)
        avail_h = max(1.0, (paper_h - m["top"] - m["bottom"]) / layout.scale)
        rows, cols = self.page_break_bounds()
        geo = self.model.geometry

        def fill(bounds: list[int], avail: float, is_row: bool) -> None:
            size = geo.row_size if is_row else geo.col_size
            limit = geo.max_rows if is_row else geo.max_cols
            start, idx = bounds[-2], bounds[-1]
            used = float(sum(size(i) for i in range(start, idx)))
            steps = 0
            while idx < limit and steps < 5000 and used + size(idx) <= avail:
                used += size(idx)
                idx += 1
                steps += 1
            bounds[-1] = idx

        fill(rows, avail_h, True)
        fill(cols, avail_w, False)
        return rows, cols, avail_w, avail_h

    def _page_layout_rect(
        self, rows: tuple[int, int], cols: tuple[int, int], scroll_x: int, scroll_y: int
    ) -> QRect:
        """Paper of the page holding ``rows`` x ``cols`` (end exclusive), margins included."""
        m = self.page_layout_margins()
        gutter = self.page_layout_gutter()
        geo = self.geometry_mapper
        left, right, top, bottom = (
            round(m[side] * 4 / 3) for side in ("left", "right", "top", "bottom")
        )
        x1, x2 = geo.col_pos(cols[0]), geo.col_end(cols[1] - 1)
        y1, y2 = geo.row_pos(rows[0]), geo.row_end(rows[1] - 1)
        # The paper keeps its size when the cells do not fill it.
        if cols[1] < geo.max_cols:
            x2 = max(x2, geo.col_pos(cols[1]) - left - right - gutter)
        if rows[1] < geo.max_rows:
            y2 = max(y2, geo.row_pos(rows[1]) - top - bottom - gutter)
        return QRect(
            self.row_header_width + x1 - scroll_x - left,
            self.col_header_height + y1 - scroll_y - top,
            x2 - x1 + left + right,
            y2 - y1 + top + bottom,
        )

    def _page_layout_pages(self, scroll_x: int, scroll_y: int) -> list[tuple[QRect, int, int, int]]:
        """(page rect in viewport pixels, page number, page row, page column) per printed page."""
        from atboffice.modules.spreadsheet.printing.setup import get_print_setup

        axes = self.geometry_mapper.rows, self.geometry_mapper.cols
        n_rows, n_cols = axes[0].printed, axes[1].printed
        across = get_print_setup(self.model).page_order == "over_then_down"
        pages = []
        for py in range(n_rows):
            for px in range(n_cols):
                number = py * n_cols + px + 1 if across else px * n_rows + py + 1
                rows = axes[0].starts[py], axes[0].starts[py + 1]
                cols = axes[1].starts[px], axes[1].starts[px + 1]
                rect = self._page_layout_rect(rows, cols, scroll_x, scroll_y)
                pages.append((rect, number, py, px))
        return pages

    def _visible_page_axes(
        self, cell_clip: QRect, scroll_x: int, scroll_y: int
    ) -> tuple[list[tuple[int, int, int]], list[tuple[int, int, int]]]:
        """The page rows and page columns in ``cell_clip``: (number, first line, end)."""
        geo = self.geometry_mapper
        x = scroll_x + cell_clip.left() - self.row_header_width
        y = scroll_y + cell_clip.top() - self.col_header_height
        return (
            geo.rows.pages(geo.find_row_at(y), self._line_near(geo.rows, y + cell_clip.height())),
            geo.cols.pages(geo.find_col_at(x), self._line_near(geo.cols, x + cell_clip.width())),
        )

    def _line_near(self, axis: Any, px: int) -> int:
        """The line at ``px``, or the next page's first one when its paper starts there."""
        line = axis.line_at(px)
        return min(axis.limit - 1, max(line, axis.line_at(px + axis.lead)))

    def _page_layout_blank_pages(
        self, cell_clip: QRect, scroll_x: int, scroll_y: int
    ) -> list[QRect]:
        """Empty pages that tile the desk right of and below the printed pages.

        Excel lays the whole sheet out as pages, so the cells past the printed area sit on
        blank paper of the same size rather than on the grey desk.
        """
        geo = self.geometry_mapper
        page_rows, page_cols = self._visible_page_axes(cell_clip, scroll_x, scroll_y)
        return [
            self._page_layout_rect((r1, r2), (c1, c2), scroll_x, scroll_y)
            for py, r1, r2 in page_rows
            for px, c1, c2 in page_cols
            if py >= geo.rows.printed or px >= geo.cols.printed
        ]

    def _page_layout_panes(
        self, cell_clip: QRect, scroll_x: int, scroll_y: int
    ) -> list[tuple[int, int, int, int, int, int, QRect]]:
        """The cells of each visible page as a pane of its own, clipped to them."""
        geo = self.geometry_mapper
        rows, cols = self._visible_page_axes(cell_clip, scroll_x, scroll_y)
        # Cells before a print area are on no page, but are cells of the sheet all the same.
        for pages, start in ((rows, geo.rows.starts[0]), (cols, geo.cols.starts[0])):
            if start > 0:
                pages.insert(0, (-1, 0, start))
        panes = []
        for _py, r1, r2 in rows:
            for _px, c1, c2 in cols:
                x = self.row_header_width + geo.col_pos(c1) - scroll_x
                y = self.col_header_height + geo.row_pos(r1) - scroll_y
                w = geo.col_end(c2 - 1) - geo.col_pos(c1)
                h = geo.row_end(r2 - 1) - geo.row_pos(r1)
                clip = QRect(x, y, w + 1, h + 1).intersected(cell_clip)
                if clip.isEmpty():
                    continue
                left = scroll_x + clip.left() - self.row_header_width
                top = scroll_y + clip.top() - self.col_header_height
                pane = (
                    max(r1, geo.find_row_at(top)),
                    min(r2 - 1, geo.find_row_at(top + clip.height())),
                    max(c1, geo.find_col_at(left)),
                    min(c2 - 1, geo.find_col_at(left + clip.width())),
                )
                panes.append((*pane, scroll_x, scroll_y, clip))
        return panes

    def _col_spans(self) -> tuple[Any, Any, Any]:
        """Where a column starts in this view, and where it starts and ends without pages."""
        flat = self.model.geometry
        return self.geometry_mapper.col_pos, flat.col_pos, flat.col_end

    def _row_spans(self) -> tuple[Any, Any, Any]:
        """The same as :meth:`_col_spans` for rows."""
        flat = self.model.geometry
        return self.geometry_mapper.row_pos, flat.row_pos, flat.row_end

    @staticmethod
    def _merge_on_page(
        spans: tuple[Any, Any, Any], first: int, last: int, page_line: int, length: int
    ) -> tuple[int, int]:
        """Lay out lines ``first`` to ``last`` of a merged cell for one page (#1221).

        Returns how far to move its start, and its length. A merge that runs over a page
        break is as long as its lines, without the margins and the desk between the pages.
        It is placed so that its lines on this page, from ``page_line`` on, are where they
        belong; the rest lies past the page's cells, where the pane clips it.
        """
        shown, flat, flat_end = spans
        own = flat_end(last) - flat(first)
        if own == length:
            return 0, length
        line = max(first, page_line)
        return (shown(line) - shown(first)) - (flat(line) - flat(first)), own

    def _paint_past_sheet_end(
        self, painter: QPainter, scroll_x: int, scroll_y: int, vw: int, vh: int
    ) -> None:
        """Fill the window past the sheet's last visible column and row with the workspace color.

        Dashboards hide every column after their last one; Excel then shows its gray
        workspace there, headers included, instead of white paper.
        """
        if self._view_mode == "page_layout":
            return  # draws its own desk around the pages
        geo = self.geometry_mapper
        end_x = self.row_header_width + geo.col_pos(geo.max_cols) - scroll_x
        end_y = self.col_header_height + geo.row_pos(geo.max_rows) - scroll_y
        if end_x >= vw and end_y >= vh:
            return
        tokens = current_theme_tokens(self)
        color = QColor(tokens.workspace)
        end_x, end_y = max(0, end_x), max(0, end_y)
        painter.save()
        painter.setPen(QPen(QColor(tokens.workspace_edge), 1))
        if end_x < vw:
            painter.fillRect(end_x, 0, vw - end_x, vh, color)
            painter.drawLine(end_x, 0, end_x, min(vh, end_y))
        if end_y < vh:
            painter.fillRect(0, end_y, vw, vh - end_y, color)
            painter.drawLine(0, end_y, min(vw, end_x), end_y)
        painter.restore()

    def _paint_page_layout_sheets(
        self, painter: QPainter, cell_clip: QRect, scroll_x: int, scroll_y: int
    ) -> None:
        """Page Layout view background: the desk and the paper of each page.

        Paper with nothing to print is dimmed, as in Excel.
        """
        if self._view_mode != "page_layout":
            return
        tokens = current_theme_tokens(self)
        painter.save()
        painter.setClipRect(cell_clip)
        painter.fillRect(cell_clip, QColor(tokens.page_desk))
        painter.setPen(QPen(QColor(tokens.page_edge), 1))
        # Pages without margins form one sheet, which Excel shows white throughout.
        white = QColor(Qt.GlobalColor.white)
        blank = QColor(tokens.page_blank) if self.shows_white_space else white
        papers = [(r, blank) for r in self._page_layout_blank_pages(cell_clip, scroll_x, scroll_y)]
        papers += [
            (rect, white) for rect, _n, _py, _px in self._page_layout_pages(scroll_x, scroll_y)
        ]
        for rect, color in papers:
            if rect.intersects(cell_clip):
                painter.fillRect(rect, color)
                painter.drawRect(rect.adjusted(-1, -1, 0, 0))
        painter.restore()

    def _paint_page_layout_margins(
        self, painter: QPainter, cell_clip: QRect, scroll_x: int, scroll_y: int
    ) -> None:
        """Page Layout view: header text in the top margin, footer text in the bottom one."""
        if self._view_mode != "page_layout":
            return
        from atboffice.modules.spreadsheet.printing import header_footer
        from atboffice.modules.spreadsheet.printing.header_footer_paint import draw_section
        from atboffice.modules.spreadsheet.printing.setup import get_print_setup

        setup = get_print_setup(self.model)
        theme = getattr(getattr(self, "workbook", None), "theme_colors", None)
        pages = self._page_layout_pages(scroll_x, scroll_y)
        m = self.page_layout_margins()
        pt = 4 / 3
        font = with_glyph_fallbacks(QFont("Calibri"))
        font.setPointSizeF(11.0)
        line_h = QFontMetrics(font).height()
        aligns = (
            Qt.AlignmentFlag.AlignLeft,
            Qt.AlignmentFlag.AlignHCenter,
            Qt.AlignmentFlag.AlignRight,
        )
        placeholders = (safe_tr("单击可添加页眉"), safe_tr("单击可添加页脚"))
        prompt = QColor(current_theme_tokens(self).page_prompt)
        sheet_name = str(getattr(self.model, "name", "") or "")
        painter.save()
        painter.setClipRect(cell_clip)
        painter.setFont(font)
        for rect, number, _py, _px in pages:
            if not self.shows_white_space or not rect.intersects(cell_clip):
                continue  # a page without its margins has no room for header and footer
            inner = rect.adjusted(round(m["left"] * pt), 0, -round(m["right"] * pt), 0)
            header, footer = setup.header_footer_for(number)
            top = rect.top() + round(setup.margins["header"] * pt)
            bottom = rect.bottom() - round(setup.margins["footer"] * pt)
            bands = (
                (header, QRect(inner.left(), top, inner.width(), line_h), placeholders[0]),
                (
                    footer,
                    QRect(inner.left(), bottom - line_h, inner.width(), line_h),
                    placeholders[1],
                ),
            )
            for text, band, placeholder in bands:
                if not text:
                    # Excel marks an empty header or footer with a grey prompt
                    painter.setPen(prompt)
                    painter.drawText(band, int(Qt.AlignmentFlag.AlignCenter), placeholder)
                    continue
                for section, align in zip(header_footer.split_sections(text), aligns):
                    if section:
                        more = (header_footer.line_count(section) - 1) * line_h
                        lines = (
                            band.adjusted(0, 0, 0, more)
                            if band.top() == top
                            else band.adjusted(0, -more, 0, 0)
                        )
                        runs = header_footer.expand_runs(
                            section, number, len(pages), sheet_name, theme_colors=theme
                        )
                        draw_section(
                            painter, lines, align, runs, QColor(0, 0, 0), footer=band.top() != top
                        )
        # A page with nothing on it asks for data where its first cell is (#990), in the
        # thin strokes Excel gives Chinese text beside a Latin default font (#1028). On a
        # sheet with data only the page in use does (#1261).
        font.setPointSizeF(18.0)
        if get_i18n_manager().current_locale == "zh-CN":
            font.setFamily("宋体")
        painter.setFont(font)
        painter.setPen(QColor(current_theme_tokens(self).page_data_prompt))
        no_data = all(cell.value in (None, "") for cell in self.model.cells.values())
        for rect in self._page_layout_blank_pages(cell_clip, scroll_x, scroll_y):
            if not (no_data or self._page_in_use(rect, scroll_x, scroll_y)):
                continue
            if setup.print_area and self._page_has_data(rect, scroll_x, scroll_y):
                continue  # cells outside the print area still show their content
            cells = rect.adjusted(
                round(m["left"] * pt), round(m["top"] * pt), -round(m["right"] * pt), 0
            )
            painter.drawText(
                cells.adjusted(6, 3, 0, 0),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                safe_tr("单击可添加数据"),
            )
        painter.restore()

    def _page_in_use(self, paper: QRect, scroll_x: int, scroll_y: int) -> bool:
        """Whether the pointer or the active cell is on an empty page of Page Layout view."""
        if self._hover_blank_page == paper.topLeft() + QPoint(scroll_x, scroll_y):
            return True
        geo = self.geometry_mapper
        r, c = self.selection.active_cell
        return paper.contains(
            self.row_header_width + geo.col_pos(c) - scroll_x,
            self.col_header_height + geo.row_pos(r) - scroll_y,
        )

    def _track_blank_page(self, pos: QPoint | None) -> None:
        """Note the empty page of Page Layout view under ``pos``, whose prompt then shows."""
        page = None
        if pos is not None and self._view_mode == "page_layout":
            sx, sy = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
            area = QRect(pos, pos)
            if pos.x() >= self.row_header_width and pos.y() >= self.col_header_height:
                for paper in self._page_layout_blank_pages(area, sx, sy):
                    if paper.contains(pos):
                        page = paper.topLeft() + QPoint(sx, sy)
                        break
        if page != self._hover_blank_page:
            self._hover_blank_page = page
            self.viewport().update()

    def _page_has_data(self, paper: QRect, scroll_x: int, scroll_y: int) -> bool:
        """Whether a cell on this page of Page Layout view has a value."""
        geo = self.geometry_mapper
        x, y = scroll_x - self.row_header_width, scroll_y - self.col_header_height
        c1, c2 = geo.find_col_at(paper.left() + x), geo.find_col_at(paper.right() + x)
        r1, r2 = geo.find_row_at(paper.top() + y), geo.find_row_at(paper.bottom() + y)
        # The margins before the first cell belong to the page before.
        return any(
            r1 <= r <= r2
            and c1 <= c <= c2
            and cell.value not in (None, "")
            and paper.contains(
                self.row_header_width + geo.col_pos(c) - scroll_x,
                self.col_header_height + geo.row_pos(r) - scroll_y,
            )
            for (r, c), cell in self.model.cells.items()
        )

    # Excel greys the cells outside the print area; their content still shows on top.
    PAGE_BREAK_OUTSIDE = QColor(217, 217, 217)

    def _paint_page_break_outside(
        self, painter: QPainter, cell_clip: QRect, scroll_x: int, scroll_y: int
    ) -> None:
        """Page Break Preview: grey background for the cells outside the print area."""
        if self._view_mode != "page_break":
            return
        row_bounds, col_bounds = self.page_break_bounds()
        geo = self.geometry_mapper
        x1 = self.row_header_width + geo.col_pos(col_bounds[0]) - scroll_x
        y1 = self.col_header_height + geo.row_pos(row_bounds[0]) - scroll_y
        x2 = self.row_header_width + geo.col_pos(col_bounds[-1]) - scroll_x
        y2 = self.col_header_height + geo.row_pos(row_bounds[-1]) - scroll_y
        outside = QRegion(cell_clip).subtracted(QRegion(QRect(x1, y1, x2 - x1, y2 - y1)))
        painter.save()
        painter.setClipRegion(outside)
        painter.fillRect(cell_clip, self.PAGE_BREAK_OUTSIDE)
        painter.restore()

    def _paint_page_break_preview(
        self,
        painter: QPainter,
        cell_clip: QRect,
        scroll_x: int,
        scroll_y: int,
        vw: int,
        vh: int,
    ) -> None:
        """Render Excel 2003 Page Break Preview mode."""
        if self._view_mode != "page_break":
            return

        row_bounds, col_bounds = self.page_break_bounds()
        page_rows = row_bounds[-1]
        page_cols = col_bounds[-1]

        print_x1 = self.row_header_width + self.geometry_mapper.col_pos(col_bounds[0]) - scroll_x
        print_y1 = self.col_header_height + self.geometry_mapper.row_pos(row_bounds[0]) - scroll_y
        print_x2 = self.row_header_width + self.geometry_mapper.col_pos(page_cols) - scroll_x
        print_y2 = self.col_header_height + self.geometry_mapper.row_pos(page_rows) - scroll_y
        total_print_rect = QRect(print_x1, print_y1, print_x2 - print_x1, print_y2 - print_y1)

        painter.save()
        painter.setClipRect(cell_clip)

        # 2. Draw Page Watermarks and internal dashed lines
        # Excel's watermark is a large, plain serif face in mid grey (with per-script
        # fallbacks, so "第 1 页" never shows as tofu).
        watermark_font = with_glyph_fallbacks(QFont("SimSun"))
        watermark_font.setStyleHint(QFont.StyleHint.Serif)
        watermark_color = QColor(128, 128, 128, 160)
        from atboffice.modules.spreadsheet.printing.setup import get_print_setup

        across = get_print_setup(self.model).page_order == "over_then_down"
        n_rows, n_cols = len(row_bounds) - 1, len(col_bounds) - 1

        for py in range(len(row_bounds) - 1):
            r_start, r_end = row_bounds[py], row_bounds[py + 1]
            for px in range(len(col_bounds) - 1):
                c_start, c_end = col_bounds[px], col_bounds[px + 1]

                pg_x1 = self.row_header_width + self.geometry_mapper.col_pos(c_start) - scroll_x
                pg_y1 = self.col_header_height + self.geometry_mapper.row_pos(r_start) - scroll_y
                pg_x2 = self.row_header_width + self.geometry_mapper.col_pos(c_end) - scroll_x
                pg_y2 = self.col_header_height + self.geometry_mapper.row_pos(r_end) - scroll_y
                pg_rect = QRect(pg_x1, pg_y1, pg_x2 - pg_x1, pg_y2 - pg_y1)

                page_num = py * n_cols + px + 1 if across else px * n_rows + py + 1
                if pg_rect.intersects(cell_clip):
                    # Excel sizes the number to the page: about an eighth of its width
                    size = min(128, pg_rect.width() // 8, pg_rect.height() // 2)
                    watermark_font.setPixelSize(max(12, size))
                    painter.setFont(watermark_font)
                    painter.setPen(QPen(watermark_color))
                    painter.drawText(
                        pg_rect, Qt.AlignmentFlag.AlignCenter, safe_tr("第 {0} 页", page_num)
                    )

                    # Internal dashed break lines
                    if px > 0:
                        dash_pen = QPen(QColor(0, 0, 255), 1, Qt.PenStyle.DashLine)
                        painter.setPen(dash_pen)
                        painter.drawLine(pg_x1, pg_y1, pg_x1, pg_y2)
                    if py > 0:
                        dash_pen = QPen(QColor(0, 0, 255), 1, Qt.PenStyle.DashLine)
                        painter.setPen(dash_pen)
                        painter.drawLine(pg_x1, pg_y1, pg_x2, pg_y1)

        # 3. Outer boundary: bold solid blue border
        outer_pen = QPen(QColor(0, 0, 255), 2, Qt.PenStyle.SolidLine)
        painter.setPen(outer_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(total_print_rect)

        # 4. Break line being dragged (solid: it becomes a manual break)
        drag = getattr(self, "_page_break_drag", None)
        if drag is not None and drag.get("target") is not None:
            painter.setPen(QPen(QColor(0, 0, 255), 3, Qt.PenStyle.SolidLine))
            if drag["axis"] == "row":
                y = self.col_header_height + self.geometry_mapper.row_pos(drag["target"]) - scroll_y
                painter.drawLine(total_print_rect.left(), y, total_print_rect.right(), y)
            else:
                x = self.row_header_width + self.geometry_mapper.col_pos(drag["target"]) - scroll_x
                painter.drawLine(x, total_print_rect.top(), x, total_print_rect.bottom())

        painter.restore()

    def _paint_audit_arrows(
        self,
        painter: QPainter,
        clip_rect: QRect,
        scroll_x: int,
        scroll_y: int,
    ) -> None:
        """Render formula auditing tracer arrows connecting precedents and dependents."""
        arrows = getattr(self.model, "audit_arrows", [])
        if not arrows:
            return

        painter.save()
        painter.setClipRect(clip_rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        cur_sheet = getattr(self.model, "name", "Sheet1")

        def cell_center(r: int, c: int) -> QPointF:
            cr = self.cell_rect(r, c)
            return QPointF(cr.center().x() + 0.5, cr.center().y() + 0.5)

        def draw_arrow_head(p_from: QPointF, p_to: QPointF, color: QColor) -> None:
            angle = math.atan2(p_to.y() - p_from.y(), p_to.x() - p_from.x())
            arrow_len = 8.0
            arrow_angle = math.pi / 6.0
            p1 = QPointF(
                p_to.x() - arrow_len * math.cos(angle - arrow_angle),
                p_to.y() - arrow_len * math.sin(angle - arrow_angle),
            )
            p2 = QPointF(
                p_to.x() - arrow_len * math.cos(angle + arrow_angle),
                p_to.y() - arrow_len * math.sin(angle + arrow_angle),
            )
            poly = QPolygonF([p_to, p1, p2])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(color))
            painter.drawPolygon(poly)

        for a in arrows:
            col = QColor(255, 0, 0) if a.is_error else QColor(0, 0, 255)
            pen = QPen(col, 1.5)

            # Case 1: Intra-sheet: both on current sheet
            if a.from_sheet == cur_sheet and a.to_sheet == cur_sheet:
                p_to = cell_center(a.to_r, a.to_c)
                p_from = cell_center(a.from_r1, a.from_c1)

                if a.is_range:
                    r_min = min(a.from_r1, a.from_r2)
                    r_max = max(a.from_r1, a.from_r2)
                    c_min = min(a.from_c1, a.from_c2)
                    c_max = max(a.from_c1, a.from_c2)
                    x1 = self.row_header_width + self.geometry_mapper.col_pos(c_min) - scroll_x
                    y1 = self.col_header_height + self.geometry_mapper.row_pos(r_min) - scroll_y
                    x2 = (
                        self.row_header_width
                        + self.geometry_mapper.col_pos(c_max)
                        + self.geometry_mapper.col_size(c_max)
                        - scroll_x
                    )
                    y2 = (
                        self.col_header_height
                        + self.geometry_mapper.row_pos(r_max)
                        + self.geometry_mapper.row_size(r_max)
                        - scroll_y
                    )
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRect(QRectF(x1, y1, x2 - x1, y2 - y1))

                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(col))
                painter.drawEllipse(p_from, 3.0, 3.0)

                painter.setPen(pen)
                painter.drawLine(p_from, p_to)
                draw_arrow_head(p_from, p_to, col)

            # Case 2: Cross-sheet incoming: from another sheet into current sheet
            elif a.to_sheet == cur_sheet and a.from_sheet != cur_sheet:
                p_to = cell_center(a.to_r, a.to_c)
                p_origin = QPointF(p_to.x() - 40.0, p_to.y() - 30.0)

                dash_pen = QPen(QColor(0, 0, 0), 1.2, Qt.PenStyle.DashLine)
                painter.setPen(dash_pen)
                painter.drawLine(p_origin, p_to)
                draw_arrow_head(p_origin, p_to, QColor(0, 0, 0))

                sheet_rect = QRectF(p_to.x() - 52.0, p_to.y() - 40.0, 14.0, 11.0)
                painter.setPen(QPen(QColor(0, 0, 0), 1.0))
                painter.setBrush(QBrush(QColor(255, 255, 255)))
                painter.drawRect(sheet_rect)
                painter.drawLine(
                    QPointF(sheet_rect.left() + 2, sheet_rect.top() + 3),
                    QPointF(sheet_rect.right() - 2, sheet_rect.top() + 3),
                )
                painter.drawLine(
                    QPointF(sheet_rect.left() + 2, sheet_rect.top() + 6),
                    QPointF(sheet_rect.right() - 2, sheet_rect.top() + 6),
                )

            # Case 3: Cross-sheet outgoing: from current sheet to another sheet
            elif a.from_sheet == cur_sheet and a.to_sheet != cur_sheet:
                p_from = cell_center(a.from_r1, a.from_c1)
                p_dest = QPointF(p_from.x() + 40.0, p_from.y() + 30.0)

                dash_pen = QPen(QColor(0, 0, 0), 1.2, Qt.PenStyle.DashLine)
                painter.setPen(dash_pen)
                painter.drawLine(p_from, p_dest)
                draw_arrow_head(p_from, p_dest, QColor(0, 0, 0))

                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(col))
                painter.drawEllipse(p_from, 3.0, 3.0)

                sheet_rect = QRectF(p_dest.x() + 2.0, p_dest.y() - 5.0, 14.0, 11.0)
                painter.setPen(QPen(QColor(0, 0, 0), 1.0))
                painter.setBrush(QBrush(QColor(255, 255, 255)))
                painter.drawRect(sheet_rect)
                painter.drawLine(
                    QPointF(sheet_rect.left() + 2, sheet_rect.top() + 3),
                    QPointF(sheet_rect.right() - 2, sheet_rect.top() + 3),
                )
                painter.drawLine(
                    QPointF(sheet_rect.left() + 2, sheet_rect.top() + 6),
                    QPointF(sheet_rect.right() - 2, sheet_rect.top() + 6),
                )

        painter.restore()

    def _header_font(self) -> QFont:
        """Header label font: Arial 10pt (13.33 css px), as render.js ``hdrFont``."""
        font = QFont("Arial")
        font.setPixelSize(13)
        return font

    def update_header_dimensions(self) -> bool:
        """Size the headers like render.js RD.frame; return True when they changed.

        Row header width fits the last visible row number plus 10px (at least 25px);
        the column header is as tall as a row of the default font (at least 17px), which a
        sheet's own default row height does not change (#920).
        """
        model = getattr(self, "model", None)
        geo = getattr(self, "geometry_mapper", None)
        if model is None or geo is None:
            return False
        z = self.zoom if self.zoom > 0 else 1.0
        view_h = self.viewport().height() / z
        scroll_y = max(0, self.verticalScrollBar().value())
        last_row = geo.find_row_at(int(scroll_y + view_h)) + 2
        metrics = QFontMetrics(self._header_font())
        label_w = metrics.horizontalAdvance(str(last_row))
        extra = getattr(model, "extra", None) or {}
        width = max(
            self.MIN_ROW_HEADER_WIDTH,
            math.ceil(label_w + 10),
            int(extra.get("row_header_px") or 0),
        )
        row_h = extra.get("header_row_height")
        height = max(self.MIN_COL_HEADER_HEIGHT, int(round(row_h or geo.default_row_height)))
        if not getattr(self, "show_headers", True):
            width = height = 0  # Tools > Options > View: Row & column headers off
        changed = (width, height) != (self.row_header_width, self.col_header_height)
        self.row_header_width = width
        self.col_header_height = height
        if changed:
            self.header_dimensions_changed.emit(width, height)
        return changed

    def _fill_header_cell(
        self, painter: QPainter, rect: QRect, selected: bool, vertical: bool
    ) -> None:
        """Fill a header cell with the render.js gradient (top-down or left-right)."""
        if vertical:
            grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        else:
            grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
        top = self.COLOR_HDR_SEL_TOP if selected else self.COLOR_HDR_TOP
        bottom = self.COLOR_HDR_SEL_BG if selected else self.COLOR_HDR_BG
        grad.setColorAt(0.0, top)
        grad.setColorAt(1.0, bottom)
        painter.fillRect(rect, QBrush(grad))

    def _draw_col_header_band(
        self,
        painter: QPainter,
        c_start: int,
        c_end: int,
        psx: int,
        clip: QRect,
    ) -> None:
        if clip.width() <= 0 or clip.height() <= 0:
            return
        painter.save()
        painter.setClipRect(clip)
        for c in range(c_start, c_end + 1):
            cx = self.row_header_width + self.geometry_mapper.col_pos(c) - psx
            cw = self.geometry_mapper.col_size(c)
            if cw <= 0:
                continue
            is_sel = self.selection.is_col_selected(c)
            self._fill_header_cell(
                painter, QRect(cx, 0, cw, self.col_header_height), is_sel, vertical=True
            )
            painter.setPen(QPen(self.COLOR_HDR_BORDER, 1))
            painter.drawLine(cx + cw, 0, cx + cw, self.col_header_height)
            painter.drawLine(
                cx,
                self.col_header_height - 1,
                cx + cw,
                self.col_header_height - 1,
            )
            painter.setPen(self.COLOR_HDR_TEXT)
            painter.drawText(
                QRect(cx, 0, cw, self.col_header_height),
                Qt.AlignmentFlag.AlignCenter,
                col_name(c),
            )
        painter.restore()

    def _draw_row_header_band(
        self,
        painter: QPainter,
        r_start: int,
        r_end: int,
        psy: int,
        clip: QRect,
    ) -> None:
        if clip.width() <= 0 or clip.height() <= 0:
            return
        painter.save()
        painter.setClipRect(clip)
        filtering = filtering_ranges(self.model)
        for r in range(r_start, r_end + 1):
            ry = self.col_header_height + self.geometry_mapper.row_pos(r) - psy
            rh = self.geometry_mapper.row_size(r)
            if rh <= 0:
                continue
            is_sel = self.selection.is_row_selected(r)
            self._fill_header_cell(
                painter, QRect(0, ry, self.row_header_width, rh), is_sel, vertical=False
            )
            painter.setPen(QPen(self.COLOR_HDR_BORDER, 1))
            painter.drawLine(0, ry + rh, self.row_header_width, ry + rh)
            painter.drawLine(
                self.row_header_width - 1,
                ry,
                self.row_header_width - 1,
                ry + rh,
            )
            passed = any(first <= r <= last for first, last in filtering)
            painter.setPen(self.COLOR_HDR_FILTERED if passed else self.COLOR_HDR_TEXT)
            painter.drawText(
                QRect(0, ry, self.row_header_width, rh),
                Qt.AlignmentFlag.AlignCenter,
                str(r + 1),
            )
        painter.restore()

    def _paint_headers(
        self,
        painter: QPainter,
        start_row: int,
        end_row: int,
        start_col: int,
        end_col: int,
        scroll_x: int,
        scroll_y: int,
        vw: int,
        vh: int,
    ) -> None:
        """Render column headers, row headers, and corner box."""
        fz_r = self.freeze_rows
        fz_c = self.freeze_cols
        fz_r_h = self.geometry_mapper.row_pos(fz_r) if fz_r > 0 else 0
        fz_c_w = self.geometry_mapper.col_pos(fz_c) if fz_c > 0 else 0
        sp_c_w, sp_r_h, bar_w, bar_h, tl_sx, tl_sy = self._split_pane_geometry()

        painter.setFont(self._header_font())
        # A. Top-Left Corner Box
        self._fill_header_cell(
            painter,
            QRect(0, 0, self.row_header_width, self.col_header_height),
            False,
            vertical=True,
        )
        painter.setPen(QPen(self.COLOR_HDR_BORDER, 1))
        painter.drawRect(0, 0, self.row_header_width, self.col_header_height)

        # Draw diagonal triangle in corner box
        painter.setBrush(QBrush(QColor(160, 160, 160)))
        corner_poly = [
            QPoint(self.row_header_width - 8, self.col_header_height - 3),
            QPoint(self.row_header_width - 3, self.col_header_height - 3),
            QPoint(self.row_header_width - 3, self.col_header_height - 8),
        ]
        painter.drawPolygon(corner_poly)

        # B. Column Headers (A, B, C...)
        if sp_c_w > 0:
            tl_c1 = self.geometry_mapper.find_col_at(tl_sx)
            tl_c2 = max(tl_c1, self.geometry_mapper.find_col_at(tl_sx + sp_c_w))
            self._draw_col_header_band(
                painter,
                tl_c1,
                tl_c2,
                tl_sx,
                QRect(self.row_header_width, 0, sp_c_w, self.col_header_height),
            )
            main_c1 = self.geometry_mapper.find_col_at(scroll_x)
            right_w = max(0, vw - self.row_header_width - sp_c_w - bar_w)
            main_c2 = max(main_c1, self.geometry_mapper.find_col_at(scroll_x + right_w))
            self._draw_col_header_band(
                painter,
                main_c1,
                main_c2,
                scroll_x - (sp_c_w + bar_w),
                QRect(
                    self.row_header_width + sp_c_w + bar_w,
                    0,
                    right_w,
                    self.col_header_height,
                ),
            )
            bar_x = self.row_header_width + sp_c_w
            painter.save()
            painter.fillRect(QRect(bar_x, 0, bar_w, self.col_header_height), QColor("#DCE1EE"))
            painter.setPen(QPen(QColor("#808080"), 1))
            painter.drawLine(bar_x, 0, bar_x, self.col_header_height)
            painter.drawLine(bar_x + bar_w - 1, 0, bar_x + bar_w - 1, self.col_header_height)
            painter.restore()
        else:
            self._draw_col_header_band(
                painter,
                max(fz_c, start_col),
                max(fz_c, end_col),
                scroll_x,
                QRect(
                    self.row_header_width + fz_c_w,
                    0,
                    max(0, vw - self.row_header_width - fz_c_w),
                    self.col_header_height,
                ),
            )
            if fz_c > 0:
                self._draw_col_header_band(
                    painter,
                    0,
                    fz_c - 1,
                    0,
                    QRect(self.row_header_width, 0, fz_c_w, self.col_header_height),
                )

        # C. Row Headers (1, 2, 3...)
        if sp_r_h > 0:
            tl_r1 = self.geometry_mapper.find_row_at(tl_sy)
            tl_r2 = max(tl_r1, self.geometry_mapper.find_row_at(tl_sy + sp_r_h))
            self._draw_row_header_band(
                painter,
                tl_r1,
                tl_r2,
                tl_sy,
                QRect(0, self.col_header_height, self.row_header_width, sp_r_h),
            )
            main_r1 = self.geometry_mapper.find_row_at(scroll_y)
            bot_h = max(0, vh - self.col_header_height - sp_r_h - bar_h)
            main_r2 = max(main_r1, self.geometry_mapper.find_row_at(scroll_y + bot_h))
            self._draw_row_header_band(
                painter,
                main_r1,
                main_r2,
                scroll_y - (sp_r_h + bar_h),
                QRect(
                    0,
                    self.col_header_height + sp_r_h + bar_h,
                    self.row_header_width,
                    bot_h,
                ),
            )
            bar_y = self.col_header_height + sp_r_h
            painter.save()
            painter.fillRect(QRect(0, bar_y, self.row_header_width, bar_h), QColor("#DCE1EE"))
            painter.setPen(QPen(QColor("#808080"), 1))
            painter.drawLine(0, bar_y, self.row_header_width, bar_y)
            painter.drawLine(0, bar_y + bar_h - 1, self.row_header_width, bar_y + bar_h - 1)
            painter.restore()
        else:
            self._draw_row_header_band(
                painter,
                max(fz_r, start_row),
                max(fz_r, end_row),
                scroll_y,
                QRect(
                    0,
                    self.col_header_height + fz_r_h,
                    self.row_header_width,
                    max(0, vh - self.col_header_height - fz_r_h),
                ),
            )
            if fz_r > 0:
                self._draw_row_header_band(
                    painter,
                    0,
                    fz_r - 1,
                    0,
                    QRect(0, self.col_header_height, self.row_header_width, fz_r_h),
                )

        # D. Freeze Dividers across headers
        if fz_c > 0:
            painter.save()
            painter.setPen(QPen(QColor(128, 128, 128), 2))
            painter.drawLine(
                self.row_header_width + fz_c_w,
                0,
                self.row_header_width + fz_c_w,
                self.col_header_height,
            )
            painter.restore()

        if fz_r > 0:
            painter.save()
            painter.setPen(QPen(QColor(128, 128, 128), 2))
            painter.drawLine(
                0,
                self.col_header_height + fz_r_h,
                self.row_header_width,
                self.col_header_height + fz_r_h,
            )
            painter.restore()

    def _paint_pivot_reports(
        self,
        painter: QPainter,
        pr_start: int,
        pr_end: int,
        pc_start: int,
        pc_end: int,
        psx: int,
        psy: int,
        pane_clip: QRect,
    ) -> None:
        """Render dynamic pivot headers, banded rows, subtotals, and grand totals."""
        reports = getattr(self.model, "pivot_reports", [])
        if not reports:
            return

        painter.save()
        painter.setClipRect(pane_clip)

        color_head = QColor("#DCE6F2")
        color_band = QColor("#F4F7FC")
        color_subtotal = QColor("#E9EDF4")
        color_grand = QColor("#D9E1F2")
        pen_head = QPen(QColor("#9EB6CE"), 1)
        pen_subtotal = QPen(QColor("#8EA9DB"), 1)
        pen_grand = QPen(QColor("#4F81BD"), 1)

        for report in reports:
            meta = getattr(report, "meta", None)
            bbox = getattr(report, "bbox", None)
            if meta is None or bbox is None:
                continue
            b_r1, b_c1, b_r2, b_c2 = bbox
            vis_r1 = max(pr_start, b_r1)
            vis_r2 = min(pr_end, b_r2)
            vis_c1 = max(pc_start, b_c1)
            vis_c2 = min(pc_end, b_c2)
            if vis_r1 > vis_r2 or vis_c1 > vis_c2:
                continue

            band_parity_map = {r: idx % 2 for idx, r in enumerate(meta.data_rows)}

            for r in range(vis_r1, vis_r2 + 1):
                row_y = self.col_header_height + self.geometry_mapper.row_pos(r) - psy
                row_h = self.geometry_mapper.row_size(r)
                if row_h <= 0:
                    continue

                is_header = r in meta.header_rows
                is_subtotal = r in meta.subtotal_rows
                is_grand = r in meta.grand_total_rows
                is_odd_band = band_parity_map.get(r, 0) == 1

                for c in range(vis_c1, vis_c2 + 1):
                    col_x = self.row_header_width + self.geometry_mapper.col_pos(c) - psx
                    col_w = self.geometry_mapper.col_size(c)
                    if col_w <= 0:
                        continue
                    rect = QRect(col_x, row_y, col_w, row_h)

                    if is_header:
                        painter.fillRect(rect, color_head)
                        painter.setPen(pen_head)
                        painter.drawLine(col_x, row_y + row_h - 1, col_x + col_w, row_y + row_h - 1)
                    elif is_grand:
                        painter.fillRect(rect, color_grand)
                        painter.setPen(pen_grand)
                        painter.drawLine(col_x, row_y, col_x + col_w, row_y)
                        painter.drawLine(col_x, row_y + row_h - 3, col_x + col_w, row_y + row_h - 3)
                        painter.drawLine(col_x, row_y + row_h - 1, col_x + col_w, row_y + row_h - 1)
                    elif is_subtotal:
                        painter.fillRect(rect, color_subtotal)
                        painter.setPen(pen_subtotal)
                        painter.drawLine(col_x, row_y, col_x + col_w, row_y)
                        painter.drawLine(col_x, row_y + row_h - 1, col_x + col_w, row_y + row_h - 1)
                    elif c in meta.grand_total_cols and r not in meta.filter_rows:
                        painter.fillRect(rect, color_band)
                    elif is_odd_band:
                        painter.fillRect(rect, color_band)

        painter.restore()

    def _paint_pivot_dropdowns(
        self,
        painter: QPainter,
        pr_start: int,
        pr_end: int,
        pc_start: int,
        pc_end: int,
        psx: int,
        psy: int,
        pane_clip: QRect,
    ) -> None:
        """Draw dropdown buttons on PivotTable filter/header cells and active pivot outline."""
        self._paint_imported_pivot_chrome(
            painter, pr_start, pr_end, pc_start, pc_end, psx, psy, pane_clip
        )
        reports = getattr(self.model, "pivot_reports", [])
        if not reports:
            return

        ar, ac = self.selection.active_cell
        painter.save()
        painter.setClipRect(pane_clip)

        for report in reports:
            meta = getattr(report, "meta", None)
            layout = getattr(report, "layout", None)
            if meta is None or layout is None:
                continue

            # Map col_idx -> whether filter is active
            active_filters: set[int] = set()
            for f_list in (layout.filters, layout.rows, layout.columns):
                for fs in f_list:
                    if fs.selected_values is not None:
                        active_filters.add(fs.col_idx)

            for (r_cell, c_cell), (_zone_type, col_idx) in meta.filter_dropdown_cells.items():
                if not (pr_start <= r_cell <= pr_end and pc_start <= c_cell <= pc_end):
                    continue
                row_y = self.col_header_height + self.geometry_mapper.row_pos(r_cell) - psy
                row_h = self.geometry_mapper.row_size(r_cell)
                col_x = self.row_header_width + self.geometry_mapper.col_pos(c_cell) - psx
                col_w = self.geometry_mapper.col_size(c_cell)
                btn_size = min(16, max(12, row_h - 2))
                if col_w <= btn_size or row_h <= 0:
                    continue

                bx = col_x + col_w - btn_size - 1
                by = row_y + row_h - btn_size - 1

                painter.fillRect(bx, by, btn_size, btn_size, QColor(236, 233, 216))
                painter.setPen(QPen(QColor(128, 128, 128), 1))
                painter.drawRect(bx, by, btn_size - 1, btn_size - 1)
                painter.setPen(QPen(Qt.GlobalColor.white, 1))
                painter.drawLine(bx + 1, by + 1, bx + btn_size - 2, by + 1)
                painter.drawLine(bx + 1, by + 1, bx + 1, by + btn_size - 2)

                arrow_color = QColor(0, 0, 255) if col_idx in active_filters else QColor(0, 0, 0)
                painter.setBrush(QBrush(arrow_color))
                painter.setPen(QPen(arrow_color, 1))
                cx = bx + btn_size // 2
                cy = by + btn_size // 2
                painter.drawPolygon(
                    [
                        QPoint(cx - 3, cy - 1),
                        QPoint(cx + 3, cy - 1),
                        QPoint(cx, cy + 2),
                    ]
                )

            # Active PivotTable outline when active cell is inside this report
            if hasattr(report, "contains_cell") and report.contains_cell(ar, ac):
                b_r1, b_c1, b_r2, b_c2 = report.bbox
                ox1 = self.row_header_width + self.geometry_mapper.col_pos(b_c1) - psx
                oy1 = self.col_header_height + self.geometry_mapper.row_pos(b_r1) - psy
                ox2 = self.row_header_width + self.geometry_mapper.col_end(b_c2) - psx
                oy2 = self.col_header_height + self.geometry_mapper.row_end(b_r2) - psy
                painter.setPen(QPen(QColor("#4F81BD"), 1, Qt.PenStyle.DotLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(QRect(ox1, oy1, ox2 - ox1 - 1, oy2 - oy1 - 1))

        painter.restore()

    def _paint_imported_pivot_chrome(
        self,
        painter: QPainter,
        pr_start: int,
        pr_end: int,
        pc_start: int,
        pc_end: int,
        psx: int,
        psy: int,
        pane_clip: QRect,
    ) -> None:
        """[-] outline buttons and field filter arrows of PivotTables read from a file."""
        views = getattr(self.model, "pivot_views", None)
        if not views:
            return
        geo = self.geometry_mapper
        painter.save()
        painter.setClipRect(pane_clip)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for view in views:
            for r, c in view.buttons:
                if not (pr_start <= r <= pr_end and pc_start <= c <= pc_end):
                    continue
                row_h, col_w = geo.row_size(r), geo.col_size(c)
                if row_h < 9 or col_w < 12:
                    continue
                indent = pivot_indent_px(self.model, r, c)
                if indent + 12 > col_w:
                    continue  # the item itself is out of view too
                x = self.row_header_width + geo.col_pos(c) - psx + 3 + indent
                text_w = self._right_aligned_text_width(r, c)
                if text_w is not None:  # beside its item, unless that fills the cell (#1291)
                    merge = self.model.get_merge_range(r, c)
                    end = self.row_header_width + geo.col_end(merge[3] if merge else c) - psx
                    x = max(x, end - 3 - indent - text_w - OUTLINE_BUTTON_INSET)
                y = self.col_header_height + geo.row_pos(r) - psy + (row_h - 9) // 2
                paint_outline_button(painter, x, y)
            for r, c in view.filter_cells:
                if not (pr_start <= r <= pr_end and pc_start <= c <= pc_end):
                    continue
                cell = self.model.cells.get((r, c))
                if cell is None or cell.value in (None, ""):
                    # Excel writes each field's caption in its header cell; an empty
                    # header cell (Row Labels over outline columns) shows no button.
                    continue
                row_h, col_w = geo.row_size(r), geo.col_size(c)
                btn = filter_button_size(row_h)
                if col_w <= btn or row_h <= 0:
                    continue
                bx = self.row_header_width + geo.col_end(c) - psx - btn - 1
                by = self.col_header_height + geo.row_pos(r) - psy + row_h - btn - 1
                mark = view.filter_marks.get((r, c)) or FilterMark()
                if mark.filtered:
                    paint_filter_funnel(painter, bx, by, btn, mark.descending)
                elif mark.descending is not None:
                    paint_filter_button(painter, bx, by, btn, arrow=False)
                    paint_sort_arrow(painter, bx, by, btn, mark.descending)
                else:
                    paint_filter_button(painter, bx, by, btn)
        painter.restore()


def paint_outline_button(painter: QPainter, x: int, y: int) -> None:
    """Excel's 9 x 9 px [-] button that collapses a PivotTable item."""
    painter.fillRect(x, y, 9, 9, QColor(255, 255, 255))
    painter.setPen(QPen(QColor(128, 128, 128), 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(x, y, 8, 8)
    painter.setPen(QPen(QColor(0, 0, 0), 1))
    painter.drawLine(x + 2, y + 4, x + 6, y + 4)
