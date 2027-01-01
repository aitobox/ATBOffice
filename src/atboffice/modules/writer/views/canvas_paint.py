# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Writer canvas painting of pages, text, selection and caret."""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import (
    QPointF,
    QRectF,
    Qt,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QGradient,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
    QTextCharFormat,
    QTextLayout,
    QTextOption,
    QTransform,
)
from PySide6.QtWidgets import QApplication

from atboffice.core.fault_guard import guard_qt_event
from atboffice.drawing.compound_border import border_width, compound_widths
from atboffice.drawing.dml_painter import paint_dml_fill
from atboffice.drawing.text_painter import paint_text_path
from atboffice.modules.writer.layout.math_layout import paint_math
from atboffice.modules.writer.layout.pagination import (
    Page,
    PageRegion,
)
from atboffice.modules.writer.layout.portions import (
    PortionType,
    compute_font_metrics,
)
from atboffice.modules.writer.models.document import (
    NoteRefItem,
    info,
    plen,
)
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.models.omml import OfficeMathItem
from atboffice.modules.writer.models.styles import (
    resolve_p_props_readonly,
    style_resolution_scope,
)
from atboffice.modules.writer.views import layout_options, table_handles
from atboffice.modules.writer.views.canvas_common import (
    _UNDERLINE_PEN_STYLES,
    _WAVY_UNDERLINES,
    COLOR_CARET,
    COLOR_FIELD_SHADE,
    COLOR_PAGE_BORDER,
    COLOR_PAGE_PAPER,
    COLOR_SELECTION,
    COLOR_WORKSPACE_BG,
    WORD_HIGHLIGHT_COLORS,
)
from atboffice.modules.writer.views.caret_controller import (
    DocPos,
)
from atboffice.modules.writer.views.line_geometry import (
    LineVisualGeometry,
    rtl_base_portion,
    trim_trailing_blanks,
)
from atboffice.modules.writer.views.paragraph_frame import (
    FrameEntry,
    FrameLine,
    frame_shadows,
    paragraph_frame_ops,
    shadow_strips,
)
from atboffice.modules.writer.views.table_caret import caret_frame
from atboffice.modules.writer.views.text_warp import scaled_effects
from atboffice.modules.writer.views.view_modes import ViewMode
from atboffice.utils.font_registry import (
    document_font_design,
    document_font_families,
    font_style_hint,
)
from atboffice.utils.font_registry import resolve_font_family as _resolve_font_family

# Points between the text area and Word's changed-lines mark in the outside margin.
CHANGE_BAR_GAP = 12.0

#: How far a paragraph border can be from its text: the largest w:space, and its width (pt).
_FRAME_REACH = 40.0

#: Points of the page per pixel of o:targetscreensize, as Word 2010 tiles a background.
_SCREEN_TILE_PT = 0.48
#: More tiles than this across a page are not drawn.
_MAX_SCREEN_TILES = 40


def _collect_table_paragraphs(tl: Any, seen: set[int], out: list[Any]) -> None:
    """Collect unique Paragraph objects rendered inside a TableLayout slice (including nested)."""
    for rl in getattr(tl, "rows", ()):
        for cl in getattr(rl, "cells", ()):
            for item in getattr(cl, "block_layouts", ()):
                if hasattr(item, "rows"):
                    _collect_table_paragraphs(item, seen, out)
                else:
                    para = getattr(item, "paragraph", None)
                    if para is not None and para.id not in seen:
                        seen.add(para.id)
                        out.append(para)


def _same_band(po: Any, after: Any) -> bool:
    """Whether the shading of ``after`` continues that of ``po`` at the same height."""

    def band(p: Any) -> tuple[Any, ...]:
        return p.shading, p.font_family, p.font_size, p.baseline_shift

    text = (PortionType.TEXT, PortionType.BLANK)
    return bool(po.shading) and po.type in text and after.type in text and band(po) == band(after)


def _same_comment(po: Any, after: Any) -> bool:
    """Whether ``after`` is shaded for the same comment as ``po`` (#959)."""
    shaded = (PortionType.TEXT, PortionType.BLANK)
    return bool(
        after.comment_ids and po.comment_ids[-1:] == after.comment_ids[-1:] and after.type in shaded
    )


def _page_border_space(border: Any) -> float:
    """From the text or the edge of the page to the middle of a page border, in points."""
    space = float(border.space or 0.0)
    if border.val == "double" or not compound_widths(border):
        return space
    # As near as a single line of the same w:sz; the rest of the lines lie beyond it.
    return space + (border_width(border) - float(border.sz or 0.5)) / 2.0


class _QtRtlLine:
    """A laid-out RTL QTextLine that keeps its owning QTextLayout alive."""

    def __init__(self, layout: QTextLayout, line: Any) -> None:
        self._layout = layout
        self._line = line
        #: Device units the spacing right of the line grew by when it was evened out.
        self.extra_tail = 0.0

    def cursorToX(self, cursor_pos: int) -> Any:  # noqa: N802 - Qt API name
        return self._line.cursorToX(cursor_pos)

    def xToCursor(self, x: float) -> int:  # noqa: N802 - Qt API name
        return int(self._line.xToCursor(x))

    def ascent(self) -> float:
        return float(self._line.ascent())

    def natural_width(self) -> float:
        return float(self._line.naturalTextWidth())

    def draw(self, painter: QPainter, pos: QPointF) -> None:
        self._line.draw(painter, pos)


#: Han, kana and Hangul; the marks between them, such as brackets, turn with the line.
_UPRIGHT_LETTER = re.compile(
    "[\u2e80-\u2fdf\u3005-\u3007\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff\uac00-\ud7af\uf900-\ufaff]"
)


class CanvasPaintMixin:
    """Paints pages, text runs and their decorations, the selection and the caret."""

    @guard_qt_event("writer_canvas", "paint")
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint workspace background, paper pages, shadow, text portions, selection, and caret."""
        painter = QPainter(self.viewport())
        self._frame_spell_enabled = None
        self._frame_spell_enabled = self._is_spell_check_enabled()
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

            # 1. Paint Workspace Background
            painter.fillRect(self.viewport().rect(), COLOR_WORKSPACE_BG)

            if not self.pagination or not self.pagination.pages:
                return

            visible_rect = self.viewport().rect()
            visible_rect_f = QRectF(visible_rect)
            scroll_x = self.horizontalScrollBar().value()
            scroll_y = self.verticalScrollBar().value()

            paper_view = self.view_mode in (ViewMode.PRINT, ViewMode.READING)
            if not paper_view:
                # Normal / Web layout: one continuous sheet, no paper
                self._paint_page_background(painter, QRectF(visible_rect))

            # O(log N) lookup of pages overlapping the vertical viewport (including drop shadow)
            vis_top = float(scroll_y) - 8.0
            vis_bottom = float(scroll_y + visible_rect.height()) + 8.0
            visible_indices = self.visible_page_indices(vis_top, vis_bottom)
            slots = self._page_slots_cache
            pages = self.pagination.pages

            # Render only visible pages
            for p_idx in visible_indices:
                page = pages[p_idx]
                rect_canvas, clip_canvas = slots[p_idx]
                if rect_canvas.isEmpty():
                    continue
                rect_vp = QRectF(
                    rect_canvas.left() - scroll_x,
                    rect_canvas.top() - scroll_y,
                    rect_canvas.width(),
                    rect_canvas.height(),
                )
                if paper_view:
                    clip_vp = rect_vp
                else:
                    clip_vp = QRectF(
                        clip_canvas.left() - scroll_x,
                        clip_canvas.top() - scroll_y,
                        clip_canvas.width(),
                        clip_canvas.height(),
                    )

                # Viewport culling (horizontal + exact Reading-mode row bounds)
                if not clip_vp.intersects(visible_rect_f):
                    continue

                painter.save()
                if not paper_view:
                    painter.setClipRect(clip_vp)

                # 2. Paint Page Drop Shadow (only in PRINT and READING modes)
                if paper_view:
                    self._paint_page_shadow(painter, rect_vp)

                    # 3. Paint Page Sheet Background & Border
                    self._paint_page_background(painter, rect_vp)
                    painter.setPen(QPen(COLOR_PAGE_BORDER, 1.0))
                    painter.drawRect(rect_vp)

                    # 3.1 Classic Word 2003 Page Margin Crop Marks at text-area corners
                    if getattr(self, "show_crop_marks", True) and not getattr(
                        self, "_printing", False
                    ):
                        self._paint_page_crop_marks(painter, rect_vp, page)

                    # 3.2 Optional Drawing / Alignment Gridlines
                    if getattr(self, "show_gridlines", False) and not getattr(
                        self, "_printing", False
                    ):
                        self._paint_page_gridlines(painter, rect_vp, page)

                # 4. Paint Selection Highlights on this page
                self._paint_selection(painter, p_idx, rect_vp, page)

                # 5. Paint Document Content (Text Lines & Portions)
                self._paint_page_content(painter, rect_vp, page)

                # 5.05 Header/footer editing: dim the body, frame the header/footer area
                if self.hf_edit_kind and paper_view:
                    self._paint_hf_edit_overlay(painter, rect_vp, page)

                # 5.06 Selected floating object: frame and sizing handles
                self._paint_float_selection(painter, p_idx, rect_vp, page)

                # 5.07 Move and resize handles of the table in use (#840)
                table_handles.paint(self, painter, p_idx, rect_vp)

                # 5.1 Paint Comment Balloons & Range Annotations
                if self.show_comments and paper_view:
                    self._paint_comments(painter, rect_vp, page)
                painter.restore()

                # Normal view: a dotted line where one page ends and the next begins
                if self.view_mode == ViewMode.NORMAL and p_idx > 0:
                    painter.setPen(QPen(QColor(128, 128, 128), 1.0, Qt.PenStyle.DotLine))
                    painter.drawLine(
                        QPointF(0.0, clip_vp.top()),
                        QPointF(float(self.viewport().width()), clip_vp.top()),
                    )

            # The Layout Options button of the selected object, over every page (#839)
            layout_options.paint_badge(self, painter)

            # 5.2 Formatting marks (¶ at each paragraph end) when toggled on
            if self.show_formatting_marks:
                self._paint_formatting_marks(painter, visible_indices=visible_indices)

            # 6. Paint Blinking Caret or Active IME Preedit Composition
            if self._should_paint_caret():
                if getattr(self, "_ime_preedit", ""):
                    self._paint_ime_preedit(painter)
                elif self.controller.caret_visible:
                    self._paint_caret(painter)

            # 7. Paint Table Resize Guide Line
            if self._resizing_table and self._resize_guide_pos and self._resize_info:
                guide_pen = QPen(QColor(0, 51, 153), 1.5, Qt.PenStyle.DashLine)
                painter.setPen(guide_pen)
                if self._resize_info.get("kind") == "col":
                    gx = float(self._resize_guide_pos.x())
                    painter.drawLine(QPointF(gx, 0), QPointF(gx, self.viewport().height()))
                elif self._resize_info.get("kind") == "row":
                    gy = float(self._resize_guide_pos.y())
                    painter.drawLine(QPointF(0, gy), QPointF(self.viewport().width(), gy))

            # 8. Paint Ruler Guide Line
            if self._ruler_guide_x is not None or self._ruler_guide_y is not None:
                ruler_pen = QPen(QColor(60, 60, 60, 200), 1.0, Qt.PenStyle.DashLine)
                painter.setPen(ruler_pen)
                if self._ruler_guide_x is not None:
                    gx = self._ruler_guide_x - scroll_x
                    painter.drawLine(QPointF(gx, 0), QPointF(gx, float(self.viewport().height())))
                if self._ruler_guide_y is not None:
                    gy = self._ruler_guide_y - scroll_y
                    painter.drawLine(QPointF(0, gy), QPointF(float(self.viewport().width()), gy))

            # 9. Paint Interactive Draw Table Overlay
            if getattr(self, "_table_tool", None) == "draw":
                from atboffice.modules.writer.views.canvas_table_tool import (
                    paint_table_tool_overlay,
                )

                paint_table_tool_overlay(self, painter)
        finally:
            self._frame_spell_enabled = None
            if painter.isActive():
                painter.end()

    def _paint_page_gridlines(
        self,
        painter: QPainter,
        page_rect: QRectF,
        page: Page,
    ) -> None:
        """Draw subtle 18pt alignment gridlines inside the page's text area."""
        step_px = max(8.0, self.pt_to_px(18.0))
        left_x = page_rect.left() + self.pt_to_px(page.body_left)
        right_x = left_x + self.pt_to_px(page.body_width)
        top_y = page_rect.top() + self.pt_to_px(abs(page.body_top))
        bottom_y = page_rect.bottom() - self.pt_to_px(abs(page.body_bottom_gap))
        if right_x <= left_x or bottom_y <= top_y:
            return
        painter.save()
        painter.setPen(QPen(QColor(210, 218, 232), 0.75, Qt.PenStyle.DotLine))
        x = left_x + step_px
        while x < right_x:
            painter.drawLine(QPointF(x, top_y), QPointF(x, bottom_y))
            x += step_px
        y = top_y + step_px
        while y < bottom_y:
            painter.drawLine(QPointF(left_x, y), QPointF(right_x, y))
            y += step_px
        painter.restore()

    def _header_footer_ink(self, page_rect: QRectF, page: Page) -> QPainterPath:
        """Where the header and footer have tables and text lines, in device units (#895).

        A tall header reaches down past the corner of the text area. Its cells have no
        fill, so a crop mark painted before it would show through.
        """
        ink = QPainterPath()
        ink.setFillRule(Qt.FillRule.WindingFill)

        def add(x: float, y: float, w: float, h: float, room: float = 1.0) -> None:
            left, top = page_rect.left() + self.pt_to_px(x), page_rect.top() + self.pt_to_px(y)
            # One pixel more: a table's border is drawn along the edge of its box.
            ink.addRect(
                QRectF(left, top, self.pt_to_px(w), self.pt_to_px(h)).adjusted(-room, -1, room, 1)
            )

        for hf in (page.header, page.footer):
            above: tuple[float, float, float] | None = None  # x, bottom and width of a line
            for frag in hf.fragments if hf is not None else ():
                table = frag.table_layout
                if table is not None:
                    # A mark that touched a side border would look like a part of it (#1021).
                    add(page.body_left + table.x, hf.y + frag.top, table.width, table.height, 4.0)
                    above = None
                    continue
                for line in frag.lines:
                    if line.width <= 0:
                        above = None
                        continue
                    x, y = page.body_left + line.indent_left, hf.y + frag.top + line.top
                    if above is not None and above[1] < y:
                        # The space between two lines: a piece of the mark left standing
                        # there reads as part of the text (#959).
                        add(above[0], above[1], above[2], y - above[1])
                    add(x, y, line.width, line.height)
                    above = (x, y + line.height, line.width)
        return ink

    def _body_frame_ink(self, page_rect: QRectF, page: Page, edges: list[float]) -> QPainterPath:
        """Where paragraph boxes and shading of the text meet ``edges``, in device units (#985).

        ``edges`` are the heights of the crop marks in points. A mark that ran into the corner
        of a box would look like a part of its border, so a little room is left around it.
        """
        ink = QPainterPath()
        ink.setFillRule(Qt.FillRule.WindingFill)
        room = 3.0
        for reg in page.regions:
            for col in reg.columns:
                y_pt = page.body_top + col.top
                for edge in edges:
                    near = [
                        frag
                        for frag in col.fragments
                        if frag.lines
                        and y_pt + frag.top + frag.lines[0].top - _FRAME_REACH <= edge
                        and y_pt + frag.top + frag.lines[-1].bottom + _FRAME_REACH >= edge
                    ]
                    for run in self._paragraph_frame_runs(
                        near, page.body_left + col.left, col.width, y_pt
                    ):
                        fills, lines = paragraph_frame_ops(run)
                        boxes = [(f.x, f.y, f.x + f.w, f.y + f.h) for f in fills]
                        boxes += [(ln.x1, ln.y1, ln.x2, ln.y2) for ln in lines]
                        if not boxes:
                            continue
                        x1, y1 = min(b[0] for b in boxes), min(b[1] for b in boxes)
                        x2, y2 = max(b[2] for b in boxes), max(b[3] for b in boxes)
                        box = QRectF(
                            QPointF(self.pt_to_px(x1), self.pt_to_px(y1)),
                            QPointF(self.pt_to_px(x2), self.pt_to_px(y2)),
                        ).translated(page_rect.topLeft())
                        ink.addRect(box.adjusted(-room, -room, room, room))
        return ink

    def _paint_page_crop_marks(
        self,
        painter: QPainter,
        page_rect: QRectF,
        page: Page,
    ) -> None:
        """Draw subtle Word 2003 corner crop marks around the page's text margin area."""
        sect = getattr(page, "section", None)
        mt = float(getattr(sect, "mt", page.body_top)) if sect is not None else page.body_top
        mb = (
            float(getattr(sect, "mb", page.body_bottom_gap))
            if sect is not None
            else page.body_bottom_gap
        )
        left_x = page_rect.left() + self.pt_to_px(page.body_left)
        right_x = left_x + self.pt_to_px(page.body_width)
        top_y = page_rect.top() + self.pt_to_px(abs(mt))
        bottom_y = page_rect.bottom() - self.pt_to_px(abs(mb))
        if right_x <= left_x or bottom_y <= top_y:
            return

        arm = max(6.0, 14.0 * float(getattr(self, "_zoom", 1.0) or 1.0))
        try:
            from atboffice.core.settings import get_app_settings
            from atboffice.ui.styles.luna_2003 import theme_tokens

            theme_name = get_app_settings().get_value("ui/theme", "blue")
            crop_color = QColor(theme_tokens(theme_name).tb_border)
            if not crop_color.isValid():
                crop_color = QColor(COLOR_PAGE_BORDER)
            crop_color.setAlpha(150)
        except Exception:
            crop_color = QColor(COLOR_PAGE_BORDER)

        painter.save()
        try:
            behind = self._header_footer_ink(page_rect, page)
            behind.addPath(self._body_frame_ink(page_rect, page, [abs(mt), page.height - abs(mb)]))
            if not behind.isEmpty():
                around = QPainterPath()
                around.addRect(page_rect)
                painter.setClipPath(around.subtracted(behind), Qt.ClipOperation.IntersectClip)
            painter.setPen(QPen(crop_color, 1.0))
            # Top-left corner (┘ pointing outward into margin)
            painter.drawLine(
                QPointF(max(page_rect.left(), left_x - arm), top_y),
                QPointF(left_x, top_y),
            )
            painter.drawLine(
                QPointF(left_x, max(page_rect.top(), top_y - arm)),
                QPointF(left_x, top_y),
            )
            # Top-right corner (└)
            painter.drawLine(
                QPointF(right_x, top_y),
                QPointF(min(page_rect.right(), right_x + arm), top_y),
            )
            painter.drawLine(
                QPointF(right_x, max(page_rect.top(), top_y - arm)),
                QPointF(right_x, top_y),
            )
            # Bottom-left corner (┐)
            painter.drawLine(
                QPointF(max(page_rect.left(), left_x - arm), bottom_y),
                QPointF(left_x, bottom_y),
            )
            painter.drawLine(
                QPointF(left_x, bottom_y),
                QPointF(left_x, min(page_rect.bottom(), bottom_y + arm)),
            )
            # Bottom-right corner (┌)
            painter.drawLine(
                QPointF(right_x, bottom_y),
                QPointF(min(page_rect.right(), right_x + arm), bottom_y),
            )
            painter.drawLine(
                QPointF(right_x, bottom_y),
                QPointF(right_x, min(page_rect.bottom(), bottom_y + arm)),
            )
        finally:
            painter.restore()

    def _draw_wavy_line(
        self,
        painter: QPainter,
        x1: float,
        x2: float,
        y: float,
        color: QColor = QColor(255, 0, 0),
        amplitude: float = 1.2,
        pen_width: float = 1.0,
    ) -> None:
        """Draw a wavy line; the defaults are the classic red spellcheck squiggle."""
        if x2 <= x1:
            return
        path = QPainterPath()
        path.moveTo(x1, y)
        step = max(2.0, amplitude * 5.0 / 3.0)
        curr_x = x1
        up = True
        while curr_x < x2:
            next_x = min(curr_x + step, x2)
            target_y = y - amplitude if up else y + amplitude
            path.lineTo(next_x, target_y)
            curr_x = next_x
            up = not up

        old_pen = painter.pen()
        painter.setPen(QPen(color, pen_width))
        painter.drawPath(path)
        painter.setPen(old_pen)

    def _is_spell_check_enabled(self) -> bool:
        """Return whether check-as-you-type spelling is enabled (cached per paintEvent frame)."""
        if self.is_spellcheck_disabled():
            return False
        cached = getattr(self, "_frame_spell_enabled", None)
        if cached is not None:
            return cached
        return self.spell_engine.is_enabled("spelling/check_as_you_type", True)

    def _resolve_color(self, color_str: str | None) -> QColor:
        """Resolve and cache QColor objects for CSS/hex color strings."""
        key = color_str or "#000000"
        if key == "auto":
            key = "#000000"
        cache = getattr(self, "_color_cache", None)
        if cache is None:
            cache = {}
            self._color_cache = cache
        col = cache.get(key)
        if col is None:
            col = QColor(key)
            if not col.isValid():  # "0563C1", as Office files and some importers write it
                col = QColor(f"#{key}")
            if len(cache) >= 512:
                cache.clear()
            cache[key] = col
        return col

    def _screen_paint_device(self) -> Any:
        """Return the widget the screen canvas paints on, or None when there is none."""
        viewport = getattr(self, "viewport", None)
        return viewport() if callable(viewport) else None

    def _screen_logical_dpi(self) -> float:
        """Logical DPI Qt uses to turn screen font points into pixels (72 on macOS)."""
        device = self._screen_paint_device()
        dpi = float(device.logicalDpiY()) if device is not None else 0.0
        if dpi <= 0:
            screen = QGuiApplication.primaryScreen()
            dpi = float(screen.logicalDotsPerInchY()) if screen is not None else 96.0
        return dpi if dpi > 0 else 96.0

    def _font_dpi_scale(self) -> float:
        """Factor that makes a QFont point render at ``pt_to_px(1)`` pixels on screen.

        Layout coordinates use ``pt_to_px_ratio`` (96/72) whatever the screen, but Qt
        converts font points with the device's logical DPI, which is 72 on macOS. Print
        mode sets ``pt_to_px_ratio`` from the printer DPI, so the factor there is 1.
        """
        if getattr(self, "_print_device", None) is not None:
            return 1.0
        return (self.pt_to_px_ratio * 72.0) / self._screen_logical_dpi()

    def _font_point_size(self, font_size_pt: float) -> float:
        """QFont point size for ``font_size_pt`` under zoom and screen DPI normalization."""
        return round(font_size_pt * self._zoom * self._font_dpi_scale(), 3)

    def _build_qfont(
        self,
        font_family: str,
        pt_size: float,
        bold: bool,
        italic: bool,
    ) -> QFont:
        families = document_font_families(font_family) or [_resolve_font_family(font_family)]
        font = QFont()
        font.setFamilies(families)
        font.setStyleHint(font_style_hint(font_family, document_font_design(font_family)))
        font.setPointSizeF(pt_size)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        if bold:
            font.setBold(True)
        if italic:
            font.setItalic(True)
        return font

    def _get_font_and_metrics(
        self,
        font_family: str,
        font_size_pt: float,
        bold: bool = False,
        italic: bool = False,
    ) -> tuple[QFont, QFontMetricsF]:
        """Return cached (QFont, QFontMetricsF) for the resolved family, size, style and device."""
        pt_size = self._font_point_size(font_size_pt)
        device = getattr(self, "_print_device", None)
        key = (font_family, pt_size, bold, italic)
        if device is not None:
            pcache = getattr(self, "_print_font_metrics_cache", None)
            if pcache is not None:
                hit = pcache.get(key)
                if hit is not None:
                    return hit
            font = self._build_qfont(font_family, pt_size, bold, italic)
            entry = (font, QFontMetricsF(font, device))
            if pcache is not None:
                pcache[key] = entry
            return entry

        cache = getattr(self, "_font_metrics_cache", None)
        if cache is None:
            cache = {}
            self._font_metrics_cache = cache
        hit = cache.get(key)
        if hit is not None:
            return hit
        font = self._build_qfont(font_family, pt_size, bold, italic)
        vp = self._screen_paint_device()
        entry = (font, QFontMetricsF(font, vp) if vp is not None else QFontMetricsF(font))
        if len(cache) >= 512:
            cache.clear()
        cache[key] = entry
        return entry

    def _get_portion_font_and_metrics(self, po: Any) -> tuple[QFont, QFontMetricsF, QColor]:
        """Return cached (QFont, QFontMetricsF, QColor) for a layout portion under active zoom."""
        font_family = getattr(po, "font_family", None) or "Times New Roman"
        font_size_pt = getattr(po, "font_size", None) or 12.0
        bold = bool(getattr(po, "bold", False))
        italic = bool(getattr(po, "italic", False))
        font, fm = self._get_font_and_metrics(font_family, font_size_pt, bold, italic)
        spacing_pt = getattr(po, "letter_spacing", 0.0)
        if spacing_pt:
            font, fm = self._spaced_font(font, spacing_pt)
        color = self._resolve_color(getattr(po, "color", None))
        return font, fm, color

    def _spaced_font(self, font: QFont, spacing_pt: float) -> tuple[QFont, QFontMetricsF]:
        """``font`` with w:spacing character spacing, so measuring and drawing agree."""
        spaced = QFont(font)
        spaced.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, self.pt_to_px(spacing_pt))
        return spaced, self._metrics(spaced)

    def _build_portion_font(self, po: Any) -> tuple[QFont, QColor]:
        """Construct styled QFont and QColor for a layout portion under active zoom."""
        font, _fm, color = self._get_portion_font_and_metrics(po)
        return font, color

    def _paint_tab_leader(
        self,
        painter: QPainter,
        leader: str,
        x1: float,
        x2: float,
        baseline: float,
        fm: QFontMetricsF,
        color: QColor,
    ) -> None:
        """Tab leaders in the text colour at a line weight that prints (Q40).

        ``dot`` and ``middleDot`` are round dots on the baseline / at mid x-height,
        ``hyphen`` a row of hyphens at the height and pitch of the font's own (#869),
        ``underscore`` a thin and ``heavy`` a thick rule.
        """
        weight = self.pt_to_px(1.5 if leader == "heavy" else 0.5)
        pen = QPen(color, max(weight, 0.5))
        y = baseline
        if leader == "middleDot":
            y = baseline - fm.xHeight() / 2.0
        elif leader == "hyphen":
            y = baseline - fm.xHeight() * 0.45
        elif leader in ("underscore", "heavy"):
            y = baseline + max(1.0, fm.underlinePos())
        if leader in ("dot", "middleDot"):
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            # Without antialiasing a dot only gets the pixels whose centres it covers. At
            # 1.5 px across it always covers one; a smaller dot can miss every pixel when
            # the pitch is a whole number of pixels (Arial's period on Windows).
            smallest = 0.8 if painter.testRenderHint(QPainter.RenderHint.Antialiasing) else 1.5
            width = max(self.pt_to_px(1.0), smallest)
            # As far apart as the font's own periods and set against the text after the tab,
            # so the dots of lines with the same tab stop stand under each other (#1022).
            pitch = max(fm.horizontalAdvance("."), 2.0 * width)
            pen.setWidthF(width)
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([0.01, pitch / width - 0.01])
            x1 = x2 - pitch * (int((x2 - x1) / pitch) - 0.5)
            x2 -= pitch * 0.25
            if x1 > x2:
                return  # no room for a dot
        elif leader == "hyphen":
            # The pattern counts in pen widths: three quarters of a hyphen's advance is
            # ink. Whole hyphens only, set against the text after the tab, as Word does.
            width = max(fm.xHeight() * 0.16, 0.8)
            pitch = max(fm.horizontalAdvance("-"), 3.0 * width)
            pen.setWidthF(width)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([0.75 * pitch / width, 0.25 * pitch / width])
            x1 = x2 - pitch * int((x2 - x1) / pitch)
        painter.save()
        painter.setPen(pen)
        painter.drawLine(QPointF(x1, y), QPointF(x2, y))
        painter.restore()

    def _draw_text_decorations(
        self,
        painter: QPainter,
        po: Any,
        font: QFont,
        color: QColor,
        x1_px: float,
        x2_px: float,
        baseline_px: float,
        fm: QFontMetricsF | None = None,
    ) -> None:
        """Draw a portion's underline and strike over the given horizontal span."""
        self._draw_underline_decoration(painter, po, font, color, x1_px, x2_px, baseline_px, fm=fm)
        self._draw_strike_decoration(painter, po, font, color, x1_px, x2_px, baseline_px, fm=fm)

    def _draw_underline_decoration(
        self,
        painter: QPainter,
        po: Any,
        font: QFont,
        color: QColor,
        x1_px: float,
        x2_px: float,
        baseline_px: float,
        fm: QFontMetricsF | None = None,
    ) -> None:
        """Draw a portion's underline in its Word style; unknown styles draw a single line."""
        style = getattr(po, "underline", None)
        if not style or style == "none" or x2_px <= x1_px:
            return
        if style == "words" and po.type == PortionType.BLANK:
            return
        own_color = getattr(po, "underline_color", None)
        if own_color:
            color = QColor(own_color)
        font_size_pt = getattr(po, "font_size", None) or 12.0
        y_px = baseline_px + self.pt_to_px(font_size_pt * 0.12)
        metrics = fm if fm is not None else self._metrics(font)
        thickness = max(0.75 * self._zoom, metrics.lineWidth())
        if style == "thick" or "Heavy" in style:
            thickness *= 2.0
        if style in _WAVY_UNDERLINES:
            self._draw_wavy_line(painter, x1_px, x2_px, y_px, color, max(1.2, thickness), thickness)
            return
        pen = QPen(color, thickness, _UNDERLINE_PEN_STYLES.get(style, Qt.PenStyle.SolidLine))
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(x1_px, y_px), QPointF(x2_px, y_px))
        if style == "double":
            second_y = y_px + max(1.5 * self._zoom, thickness * 2.0)
            painter.drawLine(QPointF(x1_px, second_y), QPointF(x2_px, second_y))

    def _paint_effect_text(
        self, painter: QPainter, po: Any, font: QFont, color: QColor, at: QPointF, h_scale: float
    ) -> None:
        """Draw the letters of a portion with their w14 effects (outline, shadow, glow...)."""
        path = QPainterPath()
        path.addText(QPointF(0.0, 0.0), font, po.text)
        path = QTransform.fromTranslate(at.x(), at.y()).scale(h_scale, 1.0).map(path)
        scaled = scaled_effects(po.text_fx, self.pt_to_px(1.0), po.font_size)
        fm = self._metrics(font)
        width = fm.horizontalAdvance(po.text) * h_scale
        box = QRectF(at.x(), at.y() - fm.ascent(), width, fm.ascent() + fm.descent())
        paint_text_path(painter, path, scaled, color.name(), at.y(), box)

    def _paint_run_shading(
        self,
        painter: QPainter,
        po: Any,
        x_px: float,
        adv_px: float,
        baseline_px: float,
        fm: QFontMetricsF,
    ) -> None:
        """Fill run shading (w:rPr/w:shd) behind a portion."""
        if adv_px <= 0:
            return
        painter.fillRect(
            QRectF(x_px, baseline_px - fm.ascent(), adv_px, fm.ascent() + fm.descent()),
            self._resolve_color(po.shading),
        )

    def _paint_comment_range(
        self, painter: QPainter, po: Any, x_px: float, adv_px: float, baseline_px: float
    ) -> None:
        """Shade commented text in its author's pale balloon colour, as Word's markup does."""
        paper = self.view_mode in (ViewMode.PRINT, ViewMode.READING)
        if adv_px <= 0 or not self.show_comments or not paper:
            return
        if getattr(self, "_printing", False):
            return
        comments = getattr(self.doc, "comments", None) or {}
        story = comments.get(po.comment_ids[-1])
        if story is None:
            return
        _font, fm, _col = self._get_portion_font_and_metrics(po)
        painter.fillRect(
            QRectF(x_px, baseline_px - fm.ascent(), adv_px, fm.ascent() + fm.descent()),
            self._comment_fill_color(getattr(story, "author", "")),
        )

    def _merge_field_shade(self) -> QColor | None:
        """The grey behind merge fields while Highlight Merge Fields is on (#961)."""
        engine = getattr(self.doc, "mailmerge_engine", None)
        if not getattr(engine, "highlight", False) or getattr(self, "_printing", False):
            return None
        return COLOR_FIELD_SHADE

    def _comment_fill_color(self, author: str) -> QColor:
        """The pale tint of an author's comment colour used for balloons and ranges."""
        return self._pale_tint(self._author_comment_color(author))

    @staticmethod
    def _pale_tint(color: QColor) -> QColor:
        """15 percent of ``color`` on white."""
        return QColor(
            int(color.red() * 0.15 + 255 * 0.85),
            int(color.green() * 0.15 + 255 * 0.85),
            int(color.blue() * 0.15 + 255 * 0.85),
        )

    def _paint_run_border(
        self,
        painter: QPainter,
        po: Any,
        rect: QRectF,
    ) -> None:
        """Draw the character border (w:rPr/w:bdr, Home > Font > Character Border) around ``rect``.

        ``rect`` spans all neighbouring portions with the border of ``po``: they share one
        box, as in Word.
        """
        if rect.width() <= 0:
            return
        style, width_pt, color = po.border
        ink = QColor(self._resolve_color(None if color == "auto" else color))
        width = self.pt_to_px(width_pt)
        if 0.0 < width < 1.0 and not getattr(self, "_printing", False):
            # A line thinner than a pixel is a paler one, as in Word: half a point is grey.
            ink.setAlphaF(ink.alphaF() * width)
        pen = QPen(ink)
        pen.setWidthF(max(1.0, width))
        if style in ("dotted", "dashed", "dotDash"):
            pen.setStyle(Qt.PenStyle.DotLine if style == "dotted" else Qt.PenStyle.DashLine)
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        if not getattr(self, "_printing", False):  # on whole pixels, so a thin box is crisp
            half = 0.5 if round(pen.widthF()) % 2 else 0.0
            rect = QRectF(
                QPointF(math.floor(rect.left()) + half, math.floor(rect.top()) + half),
                QPointF(math.floor(rect.right()) + half, math.floor(rect.bottom()) + half),
            )
        painter.save()
        try:
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
        finally:
            painter.restore()

    def _paragraph_frame_runs(
        self, fragments: list[Any], x_pt: float, width_pt: float, y_pt: float
    ) -> list[list[FrameEntry]]:
        """The neighbouring paragraphs of ``fragments`` with a border or shading, in points.

        ``x_pt`` / ``width_pt`` are the column (or story) bounds and ``y_pt`` the
        origin that fragment tops are relative to.
        """
        entries: list[FrameEntry | None] = []
        with style_resolution_scope(self.doc):
            for frag in fragments:
                para = frag.paragraph
                if frag.table_layout is not None or para is None or not frag.lines:
                    entries.append(None)  # a table breaks a bordered group
                    continue
                p_pr = resolve_p_props_readonly(self.doc, para)
                if not p_pr.borders and p_pr.shd is None:
                    entries.append(None)
                    continue
                ind = p_pr.ind
                frag_top = y_pt + frag.top
                p_layout = getattr(frag, "p_layout", None)
                entries.append(
                    FrameEntry(
                        p_pr=p_pr,
                        left=x_pt + ind.left + min(0.0, ind.first_line),
                        right=x_pt + width_pt - ind.right,
                        top=frag_top + frag.lines[0].top,
                        bottom=frag_top + frag.lines[-1].bottom,
                        starts_paragraph=frag.line_start_idx == 0,
                        ends_paragraph=p_layout is None or frag.line_end_idx >= len(p_layout.lines),
                    )
                )
        runs: list[list[FrameEntry]] = [[]]
        for e in entries:
            if e is None:
                runs.append([])
            else:
                runs[-1].append(e)
        return [run for run in runs if run]

    def _paint_paragraph_frames(
        self,
        painter: QPainter,
        page_rect: QRectF,
        fragments: list[Any],
        x_pt: float,
        width_pt: float,
        y_pt: float,
    ) -> None:
        """Paint paragraph shading and borders (w:pBdr) behind a run of fragments."""
        left, top = page_rect.left(), page_rect.top()
        px = self.pt_to_px(1.0)

        def painted_width(border: Any) -> float:
            if compound_widths(border):
                return border_width(border)
            pen = self._get_border_pen(border, self._zoom)
            return pen.widthF() / px if pen is not None else 0.0

        for run in self._paragraph_frame_runs(fragments, x_pt, width_pt, y_pt):
            fills, lines = paragraph_frame_ops(run)
            for f in fills:
                painter.fillRect(
                    QRectF(
                        left + self.pt_to_px(f.x),
                        top + self.pt_to_px(f.y),
                        self.pt_to_px(f.w),
                        self.pt_to_px(f.h),
                    ),
                    self._resolve_color(f.color),
                )
            for x, y, w, h in frame_shadows(lines, painted_width):
                painter.fillRect(
                    QRectF(left + x * px, top + y * px, w * px, h * px), Qt.GlobalColor.black
                )
            for ln in lines:
                pen = self._get_border_pen(ln.border, self._zoom)
                if pen is None:
                    continue
                if compound_widths(ln.border):
                    self._paint_frame_line(painter, ln, lines, left, top)
                    continue
                painter.setPen(pen)
                painter.drawLine(
                    QPointF(left + self.pt_to_px(ln.x1), top + self.pt_to_px(ln.y1)),
                    QPointF(left + self.pt_to_px(ln.x2), top + self.pt_to_px(ln.y2)),
                )

    def _paint_frame_line(
        self, painter: QPainter, ln: FrameLine, lines: list[FrameLine], left: float, top: float
    ) -> None:
        """Paint a paragraph border of several lines, joined to those it meets (#1137)."""
        across = ln.side not in ("left", "right")
        around = {
            other.side: other.border
            for other in lines
            if other is not ln
            and {(ln.x1, ln.y1), (ln.x2, ln.y2)} & {(other.x1, other.y1), (other.x2, other.y2)}
        }
        ends = ("left", "right") if across else ("top", "bottom")
        x1, x2 = left + self.pt_to_px(ln.x1), left + self.pt_to_px(ln.x2)
        y1, y2 = top + self.pt_to_px(ln.y1), top + self.pt_to_px(ln.y2)
        self._paint_compound_border(
            painter,
            ln.border,
            ln.side,
            *((y1, x1, x2) if across else (x1, y1, y2)),
            (around.get(ends[0]), around.get(ends[1])),
        )

    def _paint_highlight(
        self,
        painter: QPainter,
        po: Any,
        font: QFont,
        x1: float,
        x2: float,
        baseline: float,
        fm: QFontMetricsF | None = None,
    ) -> None:
        """Fill the text-highlight colour (w:highlight) behind a portion."""
        name = getattr(po, "highlight", None)
        if not name or name == "none" or x2 <= x1:
            return
        hex_color = WORD_HIGHLIGHT_COLORS.get(name, name if str(name).startswith("#") else None)
        if not hex_color:
            return
        metrics = fm if fm is not None else self._metrics(font)
        painter.fillRect(
            QRectF(x1, baseline - metrics.ascent(), x2 - x1, metrics.ascent() + metrics.descent()),
            self._resolve_color(hex_color),
        )

    def _draw_strike_decoration(
        self,
        painter: QPainter,
        po: Any,
        font: QFont,
        color: QColor,
        x1_px: float,
        x2_px: float,
        baseline_px: float,
        fm: QFontMetricsF | None = None,
    ) -> None:
        """Draw a portion's strike; double strike wins when both flags are set."""
        is_double = bool(getattr(po, "dstrike", False))
        if not is_double and not getattr(po, "strikethrough", False):
            return
        font_size_pt = getattr(po, "font_size", None) or 12.0
        mid_y = baseline_px - self.pt_to_px(font_size_pt * 0.3)
        metrics = fm if fm is not None else self._metrics(font)
        thickness = max(0.75 * self._zoom, metrics.lineWidth())
        pen = QPen(color, thickness)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        gap = max(1.5 * self._zoom, thickness)
        for offset in (-gap, gap) if is_double else (0.0,):
            painter.drawLine(QPointF(x1_px, mid_y + offset), QPointF(x2_px, mid_y + offset))

    def _draw_spellcheck_for_text(
        self,
        painter: QPainter,
        font: QFont,
        text: str,
        x_px: float,
        baseline_px: float,
        fm: QFontMetricsF | None = None,
    ) -> None:
        """Draw wavy red spellcheck underlines for misspelled tokens in text."""
        if getattr(self, "_printing", False):
            return
        metrics = fm if fm is not None else self._metrics(font)
        for w, w_start, w_end in self.spell_engine.tokenize_words(text):
            if not self.spell_engine.is_valid_word(w):
                w_x1 = x_px + metrics.horizontalAdvance(text[:w_start])
                w_x2 = x_px + metrics.horizontalAdvance(text[:w_end])
                self._draw_wavy_line(painter, w_x1, w_x2, baseline_px + 2.5, QColor(255, 0, 0))

    def _paint_line_portions(
        self,
        painter: QPainter,
        page_rect: QRectF,
        line: Any,
        start_x_pt: float,
        line_y_pt: float,
        check_spell: bool = True,
    ) -> None:
        """Render line portions with RTL BiDi, style coalescing, tabs, graphics, and spellcheck."""
        y_px = page_rect.top() + self.pt_to_px(line_y_pt)
        baseline_px = y_px + self.pt_to_px(line.baseline - line.top)
        should_spell = (
            check_spell
            and not getattr(self.doc, "hide_spelling_errors", False)
            and self._is_spell_check_enabled()
        )

        geom = self._line_geometry(line)
        line_left_px = page_rect.left() + self.pt_to_px(start_x_pt)

        if geom.mode == "rtl":
            texts = [(geom.rtl_line, geom.rtl_left, geom.rtl_portions)]
            if geom.rtl_label is not None:
                slot, label_line, label_left = geom.rtl_label
                texts.append((label_line, label_left, [slot.portion]))
            for rtl, left, shown in texts:
                if rtl is None:
                    continue
                font, _fm, pen_col = self._get_portion_font_and_metrics(rtl_base_portion(shown))
                painter.setFont(font)
                painter.setPen(QPen(pen_col))
                rtl.draw(painter, QPointF(line_left_px + left, baseline_px - rtl.ascent()))
            for slot in geom.slots:
                po_font, po_fm, po_col = self._get_portion_font_and_metrics(slot.portion)
                x1 = line_left_px + slot.x
                self._draw_text_decorations(
                    painter,
                    slot.portion,
                    po_font,
                    po_col,
                    x1,
                    x1 + slot.advance,
                    baseline_px,
                    fm=po_fm,
                )
            return

        justified = geom.mode in ("justify_cjk", "justify_latin")
        drawn = geom.slots
        if justified:
            # Trailing blanks of a justified line keep caret offsets but are not drawn.
            n_ink = len(trim_trailing_blanks(line.portions))
            drawn = geom.slots[:n_ink]
        portions = line.portions
        last_ink_idx = max(
            (i for i, po in enumerate(portions) if po.type != PortionType.BLANK), default=-1
        )
        # Character borders go on top, once the shading of every portion is down (#928).
        boxes: list[tuple[Any, QRectF]] = []
        prev_box = None
        merge_shade = self._merge_field_shade()
        for po_idx, slot in enumerate(drawn):
            po = slot.portion
            cur_px = line_left_px + slot.x
            adv_px = slot.advance
            box = po.border if po.type in (PortionType.TEXT, PortionType.BLANK) else None
            if box is not None and adv_px > 0:
                box_base = baseline_px - self.pt_to_px(po.baseline_shift)
                above, below = self.pt_to_px(po.ascent), self.pt_to_px(po.descent)
                if po.shading:  # the box runs along the edge of the shading
                    box_fm = self._get_portion_font_and_metrics(po)[1]
                    above, below = box_fm.ascent(), box_fm.descent()
                rect = QRectF(cur_px, box_base - above, adv_px, above + below)
                if boxes and prev_box == box:
                    boxes[-1] = (po, boxes[-1][1].united(rect))
                else:
                    boxes.append((po, rect))
            prev_box = box
            shade_px = comment_px = adv_px
            if po_idx + 1 < len(drawn) and (justified or po_idx < last_ink_idx):
                after = drawn[po_idx + 1]
                if _same_band(po, after.portion):
                    # One band with the next portion, over the gap that justifying left. It
                    # overlaps by a pixel on screen: two antialiased edges meeting inside a
                    # pixel show as a light line.
                    shade_px = max(adv_px, after.x - slot.x)
                    shade_px += 0.0 if getattr(self, "_printing", False) else 1.0
            if po.merge_field and merge_shade is not None:
                _font, band_fm, _col = self._get_portion_font_and_metrics(po)
                top = baseline_px - band_fm.ascent()
                painter.fillRect(
                    QRectF(cur_px, top, adv_px, band_fm.ascent() + band_fm.descent()), merge_shade
                )
            if po.comment_ids and po.type in (PortionType.TEXT, PortionType.BLANK):
                if po_idx + 1 < len(drawn) and _same_comment(po, drawn[po_idx + 1].portion):
                    comment_px = max(adv_px, drawn[po_idx + 1].x - slot.x) + 1.0  # as above
                self._paint_comment_range(painter, po, cur_px, comment_px, baseline_px)
            if po.type == PortionType.TEXT and po.text:
                font, fm, pen_col = self._get_portion_font_and_metrics(po)
                po_base_px = baseline_px - self.pt_to_px(po.baseline_shift)
                if getattr(po, "shading", None):
                    self._paint_run_shading(painter, po, cur_px, shade_px, po_base_px, fm)
                if getattr(po, "highlight", None):
                    self._paint_highlight(
                        painter, po, font, cur_px, cur_px + adv_px, po_base_px, fm=fm
                    )
                painter.setFont(font)
                painter.setPen(QPen(pen_col))
                h_scale = float(getattr(po, "h_scale", 1.0) or 1.0)
                ruby_txt = getattr(po, "ruby_text", "") or ""
                if po.pieces:
                    for piece in po.pieces:
                        piece_font, _fm = self._get_font_and_metrics(
                            piece.family, piece.size, po.bold, po.italic
                        )
                        painter.setFont(piece_font)
                        painter.drawText(
                            QPointF(
                                cur_px + self.pt_to_px(piece.x),
                                po_base_px - self.pt_to_px(piece.rise),
                            ),
                            piece.text,
                        )
                    painter.setFont(font)
                elif ruby_txt:
                    base_w_px = fm.horizontalAdvance(po.text)
                    base_x_px = cur_px + max(0.0, (adv_px - base_w_px) / 2.0)
                    painter.drawText(QPointF(base_x_px, po_base_px), po.text)
                    rt_sz = float(
                        getattr(po, "ruby_font_size", 0.0) or max(5.0, po.font_size * 0.5)
                    )
                    rt_font, rt_fm = self._get_font_and_metrics(po.font_family, rt_sz)
                    rt_w_px = rt_fm.horizontalAdvance(ruby_txt)
                    rt_x_px = cur_px + max(0.0, (adv_px - rt_w_px) / 2.0)
                    # Where the line made room for it: other faces stand in for missing fonts
                    # with an ascent of their own.
                    rise = po.ruby_raise_pt
                    if rise is None:
                        rt_ascent, _descent = compute_font_metrics(rt_sz, po.font_family)
                        rise = po.ascent - po.baseline_shift - rt_ascent
                    rt_base_px = po_base_px - self.pt_to_px(rise)
                    painter.setFont(rt_font)
                    painter.drawText(QPointF(rt_x_px, rt_base_px), ruby_txt)
                    painter.setFont(font)
                elif po.text_fx:
                    self._paint_effect_text(
                        painter, po, font, pen_col, QPointF(cur_px, po_base_px), h_scale
                    )
                elif abs(h_scale - 1.0) > 0.005:
                    painter.save()
                    painter.translate(cur_px, po_base_px)
                    painter.scale(h_scale, 1.0)
                    painter.drawText(QPointF(0.0, 0.0), po.text)
                    painter.restore()
                elif self._upright_cjk and _UPRIGHT_LETTER.match(po.text):
                    # Turned back about its middle, in a cell whose text runs down (#1108).
                    painter.save()
                    painter.translate(
                        cur_px + adv_px / 2.0, po_base_px - (fm.ascent() - fm.descent()) / 2.0
                    )
                    painter.rotate(-90.0)
                    painter.drawText(
                        QPointF(
                            -fm.horizontalAdvance(po.text) / 2.0,
                            (fm.ascent() - fm.descent()) / 2.0,
                        ),
                        po.text,
                    )
                    painter.restore()
                else:
                    painter.drawText(QPointF(cur_px, po_base_px), po.text)
                if should_spell and not po.pieces and not isinstance(po.data, NoteRefItem):
                    self._draw_spellcheck_for_text(
                        painter, font, po.text, cur_px, po_base_px, fm=fm
                    )
                self._draw_text_decorations(
                    painter, po, font, pen_col, cur_px, cur_px + adv_px, po_base_px, fm=fm
                )
            elif po.type == PortionType.BLANK and (po.text or justified):
                if justified or po_idx < last_ink_idx:
                    font, fm, pen_col = self._get_portion_font_and_metrics(po)
                    if getattr(po, "shading", None):
                        self._paint_run_shading(painter, po, cur_px, shade_px, baseline_px, fm)
                    self._draw_text_decorations(
                        painter, po, font, pen_col, cur_px, cur_px + adv_px, baseline_px, fm=fm
                    )
            elif po.type == PortionType.TAB and adv_px > 0:
                tab_data = getattr(po, "data", None)
                leader = getattr(tab_data, "leader", "none") if tab_data else "none"
                if leader and leader != "none":
                    _font, fm, pen_col = self._get_portion_font_and_metrics(po)
                    self._paint_tab_leader(
                        painter, leader, cur_px, cur_px + adv_px, baseline_px, fm, pen_col
                    )
            elif po.type == PortionType.GRAPHIC:
                if isinstance(po.data, OfficeMathItem):
                    # Layout points become pixels at pt_to_px(1); fonts keep their DPI fix (#760).
                    px_per_pt = self.pt_to_px(1.0)
                    paint_math(
                        painter,
                        po.data,
                        cur_px,
                        baseline_px,
                        px_per_pt,
                        self._font_point_size(1.0) / px_per_pt if px_per_pt else 1.0,
                    )
                elif isinstance(po.data, PictureItem) or getattr(po.data, "t", "") in (
                    "picture",
                    "img",
                ):
                    if po.width <= 0 or po.ascent <= 0:
                        # The anchor of a floating picture takes no room in the line; the
                        # picture itself paints from the page's float boxes (#833).
                        continue
                    pic_h_px = self.pt_to_px(po.ascent)
                    dest_rect = QRectF(cur_px, baseline_px - pic_h_px, adv_px, pic_h_px)
                    if float(getattr(po.data, "rotation", 0.0) or 0.0) % 360.0:
                        # The portion holds the rotated bounds; the picture keeps its size.
                        w_px = self.pt_to_px(float(getattr(po.data, "width", 0.0) or 0.0))
                        h_px = self.pt_to_px(float(getattr(po.data, "height", 0.0) or 0.0))
                        if w_px > 0 and h_px > 0:
                            c = dest_rect.center()
                            dest_rect = QRectF(c.x() - w_px / 2, c.y() - h_px / 2, w_px, h_px)
                    if getattr(line, "clip_graphics", False):
                        painter.save()
                        painter.setClipRect(
                            QRectF(cur_px - 1.0, y_px, adv_px + 2.0, self.pt_to_px(line.height)),
                            Qt.ClipOperation.IntersectClip,
                        )
                        self._paint_picture(painter, po.data, dest_rect, self._zoom)
                        painter.restore()
                    else:
                        self._paint_picture(painter, po.data, dest_rect, self._zoom)
        for po, rect in boxes:
            self._paint_run_border(painter, po, rect)

    def _line_geometry(self, line: Any) -> LineVisualGeometry:
        """Visual geometry of ``line`` in device units with the fonts painting uses."""

        def measure(po: Any, text: str) -> float:
            _font, fm, _color = self._get_portion_font_and_metrics(po)
            return fm.horizontalAdvance(text)

        return LineVisualGeometry(line, measure, self.pt_to_px(1.0), self._rtl_text_line)

    def _rtl_text_line(
        self, portions: Sequence[Any], box_w: float, fill: float | None, by_letter: bool = False
    ) -> _QtRtlLine | None:
        """``portions`` as one right-to-left line, against the right side of ``box_w``.

        With ``fill`` the line spans that width: its spaces are widened, or with
        ``by_letter`` the spacing of its distributed letters is evened out. Layout measured
        the letters in the stand-in face, the installed face may be a little narrower or
        wider (Times New Roman's Hebrew on macOS).
        """
        text = "".join(po.text for po in portions)
        line = self._set_rtl_line(text, portions, box_w, 0.0)
        if line is None or fill is None:
            return line
        if by_letter:
            spaced = [po for po in portions if po.letter_spacing]
            gaps = sum(len(po.text) for po in spaced) - (1 if portions[-1] in spaced else 0)
            # Qt sets each letter's spacing on its right: the first letter's is the tail
            # on the right of the line, not between letters.
            ends = [line.cursorToX(i) for i in (0, len(text))]
            first, last = (float(x[0] if isinstance(x, tuple) else x) for x in ends)
            shown = abs(first - last) - self.pt_to_px(portions[0].letter_spacing)
            extra = (fill - shown) / gaps if gaps > 0 else 0.0
            if abs(extra) < 0.01:
                return line
            evened = self._set_rtl_line(text, portions, box_w, 0.0, extra)
            if evened is not None and portions[0].letter_spacing:
                evened.extra_tail = extra
            return evened
        gaps = len(re.findall(" +", text))  # Qt widens a run of spaces once
        if not gaps:
            return line
        return self._set_rtl_line(text, portions, box_w, (fill - line.natural_width()) / gaps)

    def _set_rtl_line(
        self,
        text: str,
        portions: Sequence[Any],
        box_w: float,
        word_spacing: float,
        letter_extra: float = 0.0,
    ) -> _QtRtlLine | None:
        def look(po: Any) -> tuple[QFont, QColor, float]:
            font, _fm, color = self._get_portion_font_and_metrics(po)
            if word_spacing or (letter_extra and po.letter_spacing):
                font = QFont(font)
            if word_spacing:
                font.setWordSpacing(word_spacing)
            if letter_extra and po.letter_spacing:
                font.setLetterSpacing(
                    QFont.SpacingType.AbsoluteSpacing, font.letterSpacing() + letter_extra
                )
            return font, color, po.baseline_shift

        base = look(rtl_base_portion(portions))
        tl = self._text_layout(text, base[0])
        # Only what differs gets a format, so that a line in one font is shaped as one piece.
        formats: list[QTextLayout.FormatRange] = []
        prev: tuple[QFont, QColor, float] | None = None
        start = 0
        for po in portions:
            own = look(po)
            if own == prev and own != base:
                formats[-1].length += len(po.text)
            elif own != base:
                formats.append(self._rtl_format(start, len(po.text), *own))
            prev = own
            start += len(po.text)
        if formats:
            tl.setFormats(formats)
        opt = QTextOption(Qt.AlignmentFlag.AlignRight)
        opt.setTextDirection(Qt.LayoutDirection.RightToLeft)
        # Layout broke the line already; wrapping here would drop its last word (#795).
        opt.setWrapMode(QTextOption.WrapMode.NoWrap)
        tl.setTextOption(opt)
        tl.beginLayout()
        tline = tl.createLine()
        if tline.isValid():
            tline.setLineWidth(box_w)
        tl.endLayout()
        return _QtRtlLine(tl, tline) if tline.isValid() else None

    def _rtl_format(
        self, start: int, length: int, font: QFont, color: QColor, shift_pt: float
    ) -> QTextLayout.FormatRange:
        """The look of one stretch of an RTL line, raised by ``shift_pt`` (#1199)."""
        device = getattr(self, "_print_device", None) or self._screen_paint_device()
        fmt = QTextCharFormat()
        fmt.setFont(QFont(font, device) if device is not None else font)
        fmt.setForeground(color)
        if shift_pt:
            metrics = self._metrics(font)
            height = metrics.ascent() + metrics.descent()
            if height > 0:  # Qt takes the offset in percent of the height of the font
                fmt.setBaselineOffset(100.0 * self.pt_to_px(shift_pt) / height)
        out = QTextLayout.FormatRange()
        out.start, out.length, out.format = start, length, fmt
        return out

    def _paint_page_background(self, painter: QPainter, rect: QRectF) -> None:
        """Fill ``rect`` with paper white and the document's ``w:background`` fill if active."""
        painter.fillRect(rect, COLOR_PAGE_PAPER)
        doc = getattr(self, "doc", None)
        if doc is None:
            return
        bg = getattr(doc, "background", None)
        if bg is None or getattr(bg, "kind", "none") == "none":
            return
        settings = getattr(doc, "settings", None)
        if isinstance(settings, dict) and settings.get("displayBackgroundShape") is False:
            return
        if self._paint_screen_gradient_background(painter, rect, bg):
            return
        path = QPainterPath()
        path.addRect(rect)
        paint_dml_fill(painter, path, rect, bg)

    def _paint_screen_gradient_background(self, painter: QPainter, rect: QRectF, bg: Any) -> bool:
        """Word's sheen for a two-colour gradient background with o:targetscreensize (#763).

        Word renders such a background for a screen of that size, so the gradient repeats
        down the page in mirrored diagonal bands. The bands run parallel to the screen's
        diagonal (for the angle Word wrote), a band is a quarter of the span across that
        screen wide, and the second colour runs through the page centre.
        """
        screen = getattr(self.doc, "background_screen_size", None)
        stops = list(getattr(bg, "stops", None) or ())
        if screen and getattr(bg, "grad_type", "lin") in ("circle", "rect"):
            return self._paint_screen_tiles_background(painter, rect, bg, screen)
        if (
            not screen
            or getattr(bg, "kind", "") != "gradient"
            or getattr(bg, "grad_type", "lin") != "lin"
            or len(stops) != 2
        ):
            return False
        w, h = screen
        rad = math.radians(float(getattr(bg, "angle", 90.0) or 0.0))
        nx, ny = math.cos(rad) / w, math.sin(rad) / h
        norm = math.hypot(nx, ny)
        if norm <= 0:
            return False
        nx, ny = nx / norm, ny / norm
        band_pt = (abs(nx) * w + abs(ny) * h) / 4.0
        scale = self.pt_to_px(1.0)
        centre = rect.center()
        end = QPointF(centre.x() + nx * band_pt * scale, centre.y() + ny * band_pt * scale)
        grad = QLinearGradient(centre, end)
        grad.setSpread(QGradient.Spread.ReflectSpread)
        (_p1, c1, a1), (_p2, c2, a2) = stops
        first, second = QColor(c1), QColor(c2)
        first.setAlphaF(float(a1))
        second.setAlphaF(float(a2))
        grad.setColorAt(0.0, second)
        grad.setColorAt(1.0, first)
        painter.fillRect(rect, QBrush(grad))
        return True

    def _paint_screen_tiles_background(
        self, painter: QPainter, rect: QRectF, bg: Any, screen: tuple[float, float]
    ) -> bool:
        """A gradient background "from center" with o:targetscreensize (#1093).

        Word repeats the screen from the top left corner of the page. In each tile the colours
        run straight from the focus to the four edges, which meet in the tile's diagonals.
        """
        stops = list(getattr(bg, "stops", None) or ())
        w = self.pt_to_px(screen[0] * _SCREEN_TILE_PT)
        h = self.pt_to_px(screen[1] * _SCREEN_TILE_PT)
        if getattr(bg, "kind", "") != "gradient" or len(stops) < 2:
            return False
        if w * _MAX_SCREEN_TILES < rect.width() or h * _MAX_SCREEN_TILES < rect.height():
            return False  # no real screen is this small
        left, top, _right, _bottom = getattr(bg, "fill_to_rect", None) or (0.5, 0.5, 0.5, 0.5)
        fx, fy = max(0.0, min(1.0, left)) * w, max(0.0, min(1.0, top)) * h
        colours = []
        for pos, name, alpha in stops:
            colour, paper, a = QColor(name), QColor(COLOR_PAGE_PAPER), float(alpha)
            mixed = [
                round(c * a + p * (1.0 - a))
                for c, p in zip(colour.getRgb()[:3], paper.getRgb()[:3])
            ]
            colours.append((max(0.0, min(1.0, float(pos))), QColor(*mixed)))

        def brush(focus: QPointF, edge: QPointF) -> QBrush:
            grad = QLinearGradient(focus, edge)
            for pos, colour in colours:
                grad.setColorAt(pos, colour)
            return QBrush(grad)

        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        painter.setPen(Qt.PenStyle.NoPen)
        # Without soft edges the four triangles of a tile meet without a seam.
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for row in range(math.ceil(rect.height() / h)):
            for column in range(math.ceil(rect.width() / w)):
                tile = QRectF(rect.left() + column * w, rect.top() + row * h, w, h)
                focus = QPointF(tile.left() + fx, tile.top() + fy)
                for a, b, edge in (
                    (tile.topLeft(), tile.topRight(), QPointF(focus.x(), tile.top())),
                    (tile.topRight(), tile.bottomRight(), QPointF(tile.right(), focus.y())),
                    (tile.bottomRight(), tile.bottomLeft(), QPointF(focus.x(), tile.bottom())),
                    (tile.bottomLeft(), tile.topLeft(), QPointF(tile.left(), focus.y())),
                ):
                    if focus == edge:
                        continue  # the focus is on this edge
                    painter.setBrush(brush(focus, edge))
                    painter.drawPolygon(QPolygonF([focus, a, b]))
        painter.restore()
        return True

    def _paint_page_borders(self, painter: QPainter, page_rect: QRectF, page: Page) -> None:
        """Format > Borders and Shading > Page Border: a box around the text area (#520)."""
        borders = getattr(getattr(page, "section", None), "pg_borders", None) or {}
        if not borders:
            return
        styles = {
            "dashed": Qt.PenStyle.DashLine,
            "dotted": Qt.PenStyle.DotLine,
        }
        body_w = getattr(page, "body_width", page.width - 2 * page.body_left)
        body_h = page.height - page.body_top - page.body_bottom_gap
        left, top = page.body_left, page.body_top
        right, bottom = left + body_w, top + body_h
        from_page = getattr(page.section, "pg_borders_offset_from", "text") == "page"

        def box(space: float) -> tuple[float, float, float, float]:
            """Left, top, right and bottom of the border lines on the page, in points."""
            if from_page:
                # offsetFrom="page": ``space`` points in from each page edge (#763)
                return space, space, page.width - space, page.height - space
            return left - space, top - space, right + space, bottom + space

        painter.save()
        try:
            self._paint_page_border_shadow(painter, page_rect, borders, box)
            for side, bp in borders.items():
                if bp is None or bp.val in ("none", "nil"):
                    continue
                space = _page_border_space(bp)
                color = self._resolve_color(bp.color if bp.color not in ("auto", "") else None)
                pen = QPen(color, max(1.0, self.pt_to_px(float(bp.sz or 0.5))))
                pen.setStyle(styles.get(bp.val, Qt.PenStyle.SolidLine))
                painter.setPen(pen)
                x0, y0, x1, y1 = box(space)
                ends = {
                    "top": ((x0, y0), (x1, y0)),
                    "bottom": ((x0, y1), (x1, y1)),
                    "left": ((x0, y0), (x0, y1)),
                    "right": ((x1, y0), (x1, y1)),
                }.get(side)
                if ends is None:
                    continue
                (ax, ay), (bx, by) = ends
                if bp.val != "double" and compound_widths(bp):
                    across = side in ("top", "bottom")
                    met = ("left", "right") if across else ("top", "bottom")
                    corner = page_rect.left(), page_rect.top()
                    px = [corner[i % 2] + self.pt_to_px(v) for i, v in enumerate((ax, ay, bx, by))]
                    self._paint_compound_border(
                        painter,
                        bp,
                        side,
                        *((px[1], px[0], px[2]) if across else (px[0], px[1], px[3])),
                        (borders.get(met[0]), borders.get(met[1])),
                    )
                    continue
                gap = self.pt_to_px(2.0) if bp.val == "double" else 0.0
                for shift in (-gap / 2, gap / 2) if gap else (0.0,):
                    dx = shift if side in ("left", "right") else 0.0
                    dy = shift if side in ("top", "bottom") else 0.0
                    painter.drawLine(
                        QPointF(
                            page_rect.left() + self.pt_to_px(ax) + dx,
                            page_rect.top() + self.pt_to_px(ay) + dy,
                        ),
                        QPointF(
                            page_rect.left() + self.pt_to_px(bx) + dx,
                            page_rect.top() + self.pt_to_px(by) + dy,
                        ),
                    )
        finally:
            painter.restore()

    def _paint_page_border_shadow(
        self,
        painter: QPainter,
        page_rect: QRectF,
        borders: dict[str, Any],
        box: Callable[[float], tuple[float, float, float, float]],
    ) -> None:
        """The black strips outside the right and bottom page borders with ``w:shadow`` (#1047)."""
        scale = self.pt_to_px(1.0)

        def shadow_width(side: str) -> float:
            bp = borders.get(side)
            if bp is None or not bp.shadow or bp.val in ("none", "nil"):
                return 0.0
            lines = max(1.0 / scale, float(bp.sz or 0.5))
            if bp.val == "double":
                return lines + 2.0
            return border_width(bp) if compound_widths(bp) else lines

        right_w, bottom_w = shadow_width("right"), shadow_width("bottom")
        if not (right_w or bottom_w):
            return
        x0, y0, x1, y1 = box(_page_border_space(borders.get("right") or borders["bottom"]))
        if borders.get("bottom") is not None:
            y1 = box(_page_border_space(borders["bottom"]))[3]
        for x, y, w, h in shadow_strips((x0, y0, x1, y1), right_w, bottom_w):
            painter.fillRect(
                QRectF(
                    page_rect.left() + x * scale, page_rect.top() + y * scale, w * scale, h * scale
                ),
                Qt.GlobalColor.black,
            )

    def _paint_page_content(self, painter: QPainter, page_rect: QRectF, page: Page) -> None:
        """Render lines, formatted portions, and table structures on a single page."""
        self._paint_page_borders(painter, page_rect, page)
        # 1. Render Header if present
        if page.header:
            self._paint_header_footer(painter, page_rect, page, page.header, is_header=True)

        # Header and Footer > Show/Hide Document Text hides the body while editing (#517).
        if self.hf_edit_kind and self.doc.settings.get("hideBodyText"):
            if page.footer:
                self._paint_header_footer(painter, page_rect, page, page.footer, is_header=False)
            return

        # 1.5. Render background floating shapes (behind == True), lowest z first, in the
        # same order ``float_edit.float_at`` hit-tests them (#515).
        boxes = sorted(getattr(page, "float_boxes", []), key=lambda b: (not b.behind, b.z_index))
        for fb in boxes:
            if fb.behind:
                self._paint_float_box(painter, page_rect, page, fb)

        # 2. Render Page Regions and Paragraphs/Tables
        line_no = self._first_line_number(page)
        for reg in page.regions:
            if reg.col_sep:
                self._paint_column_separators(painter, page_rect, page, reg)
            for col in reg.columns:
                self._paint_paragraph_frames(
                    painter,
                    page_rect,
                    col.fragments,
                    page.body_left + col.left,
                    col.width,
                    page.body_top + col.top,
                )
                for frag in col.fragments:
                    if frag.table_layout is not None:
                        tl = frag.table_layout
                        frag_x = page.body_left + col.left
                        frag_y = page.body_top + col.top + frag.top

                        self._paint_table_layout(painter, page_rect, tl, frag_x + tl.x, frag_y)
                        continue

                    frag_top = page.body_top + col.top + frag.top
                    for line in frag.lines:
                        line_y = frag_top + line.top
                        cur_x = page.body_left + col.left + line.indent_left
                        self._paint_line_portions(
                            painter, page_rect, line, cur_x, line_y, check_spell=True
                        )
                        if any(pt.revised for pt in line.portions):
                            self._paint_change_bar(painter, page_rect, page, line, line_y)
                        if line_no is not None:
                            self._paint_line_number(
                                painter, page_rect, page, line, line_y, col.left, line_no
                            )
                            line_no += 1

        # 2.5. Render foreground floating shapes (behind == False)
        for fb in boxes:
            if not fb.behind:
                self._paint_float_box(painter, page_rect, page, fb)

        # 2.6. Render Footnote Area if present
        if getattr(page, "footnote_area", None) and page.footnote_area.fragments:
            self._paint_footnote_area(painter, page_rect, page, page.footnote_area)

        # 2.7. The 2-inch rule above endnotes at the end of the document (#519)
        for sep_x, sep_y in getattr(page, "endnote_separators", None) or ():
            x = page_rect.left() + self.pt_to_px(sep_x)
            y = page_rect.top() + self.pt_to_px(sep_y)
            painter.setPen(QPen(QColor(0, 0, 0), max(0.75, self.pt_to_px(0.75))))
            painter.drawLine(QPointF(x, y), QPointF(x + self.pt_to_px(144.0), y))

        # 3. Render Footer if present
        if page.footer:
            self._paint_header_footer(painter, page_rect, page, page.footer, is_header=False)

    def _paint_column_separators(
        self, painter: QPainter, page_rect: QRectF, page: Page, reg: PageRegion
    ) -> None:
        """Format > Columns > Line between: as tall as the longest column (#1090).

        As in Word, a gap has its line once there is text in a column after it.
        """
        used = [i for i, col in enumerate(reg.columns) if col.fragments]
        height = max((col.used_height for col in reg.columns), default=0.0)
        if not used or height <= 0.0:
            return
        painter.save()
        painter.setPen(QPen(QColor(0, 0, 0), max(1.0, self.pt_to_px(0.75))))
        y1 = page_rect.top() + self.pt_to_px(page.body_top + reg.top)
        y2 = y1 + self.pt_to_px(height)
        for col, following in zip(reg.columns[: used[-1]], reg.columns[1:]):
            middle = (col.left + col.width + following.left) / 2.0
            x = page_rect.left() + self.pt_to_px(page.body_left + middle)
            painter.drawLine(QPointF(x, y1), QPointF(x, y2))
        painter.restore()

    def _first_line_number(self, page: Page) -> int | None:
        """Line number of ``page``'s first body line (Page Layout > Line Numbers), or None.

        Counts the body lines of the earlier pages that share the numbering: all of them
        for ``continuous``, the section's for ``newSection``; ``newPage`` starts again.
        """
        ln = getattr(page.section, "ln_num", None)
        if ln is None:
            return None
        try:
            first = int(ln.get("start") or 0) + 1
        except ValueError:
            first = 1
        restart = ln.get("restart") or "newPage"
        if restart == "newPage":
            return first
        pages = getattr(getattr(self, "pagination", None), "pages", None) or []
        count = 0
        for other in pages:
            if other is page or other.index >= page.index:
                break
            if restart == "newSection" and other.section_index != page.section_index:
                count = 0
                continue
            if getattr(other.section, "ln_num", None) is None:
                continue
            count += sum(
                len(frag.lines)
                for reg in other.regions
                for col in reg.columns
                for frag in col.fragments
                if frag.table_layout is None
            )
        return first + count

    def _paint_line_number(
        self,
        painter: QPainter,
        page_rect: QRectF,
        page: Page,
        line: Any,
        line_y: float,
        col_left: float,
        number: int,
    ) -> None:
        """Draw ``number`` in the margin left of a body line, every ``countBy`` lines."""
        ln = page.section.ln_num or {}
        try:
            count_by = max(1, int(ln.get("countBy") or 1))
        except ValueError:
            count_by = 1
        if number % count_by:
            return
        try:
            distance = float(ln["distance"]) / 20.0 if ln.get("distance") else 18.0
        except ValueError:
            distance = 18.0
        text_po = next((po for po in line.portions if po.type == PortionType.TEXT), None)
        size = text_po.font_size if text_po is not None else 10.5
        family = text_po.font_family if text_po is not None else "Calibri"
        font, fm = self._get_font_and_metrics(family, size)
        label = str(number)
        right_px = page_rect.left() + self.pt_to_px(page.body_left + col_left - distance)
        base_px = page_rect.top() + self.pt_to_px(line_y + line.ascent)
        painter.save()
        try:
            painter.setFont(font)
            painter.setPen(QPen(QColor(0, 0, 0)))
            painter.drawText(QPointF(right_px - fm.horizontalAdvance(label), base_px), label)
        finally:
            painter.restore()

    def _paint_change_bar(
        self, painter: QPainter, page_rect: QRectF, page: Page, line: Any, line_y: float
    ) -> None:
        """Word's changed-lines mark: a rule in the outside margin beside a revised line.

        The outside margin is the left one, or the right one on an even page when the
        document mirrors its margins.
        """
        settings = self.doc.settings
        mirrored = settings.get("mirror", False) or settings.get("mirrorMargins", False)
        if mirrored and page.page_number % 2 == 0:
            x_pt = page.body_left + page.body_width + CHANGE_BAR_GAP
        else:
            x_pt = page.body_left - CHANGE_BAR_GAP
        x = page_rect.left() + self.pt_to_px(x_pt)
        top = page_rect.top() + self.pt_to_px(line_y)
        painter.save()
        painter.setPen(QPen(QColor(0, 0, 0), max(1.0, self.pt_to_px(0.75))))
        painter.drawLine(QPointF(x, top), QPointF(x, top + self.pt_to_px(line.height)))
        painter.restore()

    def _metrics(self, font: QFont) -> QFontMetricsF:
        """Font metrics for the device being painted (the printer while printing)."""
        device = getattr(self, "_print_device", None)
        return QFontMetricsF(font, device) if device is not None else QFontMetricsF(font)

    def _text_layout(self, text: str, font: QFont) -> QTextLayout:
        device = getattr(self, "_print_device", None)
        if device is None:
            device = self._screen_paint_device()
        return QTextLayout(text, font, device) if device is not None else QTextLayout(text, font)

    def render_page_to_painter(
        self,
        painter: QPainter,
        page: Page,
        origin_x: float = 0.0,
        origin_y: float = 0.0,
    ) -> None:
        """Paint ``page`` in points onto ``painter`` (printer, PDF, image) with screen fidelity.

        Uses the on-screen page painter (bullets, highlights, justification, borders and
        shading, watermarks, charts, shapes, headers/footers) in a print mode: coordinates
        are points, fonts are sized for the target device, and editing aids (selection,
        caret, spell-check squiggles, comments, formatting marks) are not drawn.
        """
        device = painter.device()
        dpi = float(device.logicalDpiY()) if device is not None else 72.0
        if dpi <= 0:
            dpi = 72.0
        saved = (
            self.pt_to_px_ratio,
            self._zoom,
            getattr(self, "_printing", False),
            getattr(self, "_print_device", None),
        )
        self.pt_to_px_ratio = dpi / 72.0
        self._zoom = 72.0 / dpi
        self._printing = True
        self._print_device = device
        self._print_font_metrics_cache = {}
        painter.save()
        try:
            painter.translate(origin_x, origin_y)
            page_rect = QRectF(0.0, 0.0, float(page.width), float(page.height))
            self._paint_page_background(painter, page_rect)
            self._paint_page_content(painter, page_rect, page)
        finally:
            painter.restore()
            self._print_font_metrics_cache = None
            (self.pt_to_px_ratio, self._zoom, self._printing, self._print_device) = saved

    def _paint_para_selection_lines(
        self,
        painter: QPainter,
        page_rect: QRectF,
        para: Any,
        lines: list[Any],
        origin_x_pt: float,
        origin_y_pt: float,
        order_s: int,
        order_e: int,
        start_offset: int,
        end_offset: int,
        story: Any = None,
    ) -> None:
        inf = info(self.doc, para.id)
        if not inf or "p" not in inf:
            return
        if story is not None and inf.get("story") is not story:
            return  # paragraph orders are per story: never highlight another story
        p_order = inf["p"]._o
        if p_order < order_s or p_order > order_e:
            return
        p_len = plen(para)
        sel_start_in_p = start_offset if p_order == order_s else 0
        sel_end_in_p = end_offset if p_order == order_e else p_len

        for line in lines:
            if not line.portions:
                continue
            l_start = line.portions[0].char_offset
            l_end = line.portions[-1].char_offset + line.portions[-1].length
            inter_start = max(l_start, sel_start_in_p)
            inter_end = min(l_end, sel_end_in_p)
            if inter_start < inter_end:
                geom = self._line_geometry(line)
                line_left_pt = origin_x_pt + line.indent_left
                x1 = line_left_pt + self.px_to_pt(geom.offset_to_x(inter_start))
                x2 = line_left_pt + self.px_to_pt(geom.offset_to_x(inter_end))
                if x2 < x1:
                    x1, x2 = x2, x1

                rect_x = page_rect.left() + self.pt_to_px(x1)
                rect_y = page_rect.top() + self.pt_to_px(origin_y_pt + line.top)
                rect_w = max(4.0, self.pt_to_px(x2 - x1))
                rect_h = self.pt_to_px(max(line.height, 14.0))
                painter.fillRect(QRectF(rect_x, rect_y, rect_w, rect_h), COLOR_SELECTION)

    def _paint_selection(
        self, painter: QPainter, page_idx: int, page_rect: QRectF, page: Page
    ) -> None:
        """Render selection highlight rects for active text selection (including tables)."""
        sel = self.controller.selection
        if sel.is_collapsed:
            return

        start, end = sel.ordered_range(self.doc)
        inf_s = info(self.doc, start.para_id)
        inf_e = info(self.doc, end.para_id)
        order_s = inf_s["p"]._o if inf_s and "p" in inf_s else 0
        order_e = inf_e["p"]._o if inf_e and "p" in inf_e else 0
        sel_story = inf_s.get("story") if inf_s else None

        from atboffice.modules.writer.layout.table_layout import (
            iter_table_paragraphs,
            turned_frames,
        )

        for reg in page.regions:
            for col in reg.columns:
                for frag in col.fragments:
                    frag_top = page.body_top + col.top + frag.top
                    if frag.paragraph is None:
                        if frag.table_layout is not None:
                            tl = frag.table_layout
                            frag_x = page.body_left + col.left + tl.x
                            turned = turned_frames(tl, frag_x, frag_top)
                            for t_para, playout, p_top, cell_inner_x in iter_table_paragraphs(
                                tl, frag_x, frag_top
                            ):
                                frame = turned.get(t_para.id)
                                if frame is not None:
                                    painter.save()
                                    self._turn_painter(painter, page_rect.topLeft(), frame)
                                self._paint_para_selection_lines(
                                    painter,
                                    page_rect,
                                    t_para,
                                    playout.lines,
                                    cell_inner_x,
                                    p_top,
                                    order_s,
                                    order_e,
                                    start.offset,
                                    end.offset,
                                    sel_story,
                                )
                                if frame is not None:
                                    painter.restore()
                        continue
                    self._paint_para_selection_lines(
                        painter,
                        page_rect,
                        frag.paragraph,
                        frag.lines,
                        page.body_left + col.left,
                        frag_top,
                        order_s,
                        order_e,
                        start.offset,
                        end.offset,
                        sel_story,
                    )

    def _paint_formatting_marks(
        self,
        painter: QPainter,
        visible_indices: list[int] | None = None,
    ) -> None:
        """Draw a pilcrow at the end of every visible paragraph (Show/Hide ¶)."""
        if not self.pagination or not self.pagination.pages:
            return
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()
        vp_h = self.viewport().height()
        if visible_indices is None:
            visible_indices = self.visible_page_indices(
                float(scroll_y) - 8.0, float(scroll_y + vp_h) + 8.0
            )
        if not visible_indices:
            return

        # Collect only paragraphs laid out on the currently visible pages
        pages = self.pagination.pages
        seen: set[int] = set()
        visible_paras: list[Any] = []
        for p_idx in visible_indices:
            if not (0 <= p_idx < len(pages)):
                continue
            page = pages[p_idx]
            for reg in page.regions:
                for col in reg.columns:
                    for frag in col.fragments:
                        if frag.paragraph is not None and frag.paragraph.id not in seen:
                            seen.add(frag.paragraph.id)
                            visible_paras.append(frag.paragraph)
                        elif frag.table_layout is not None:
                            _collect_table_paragraphs(frag.table_layout, seen, visible_paras)

        if not visible_paras:
            return

        painter.save()
        mark_font = QFont(_resolve_font_family("Arial"))
        painter.setPen(QColor(74, 111, 165))
        for p in visible_paras:
            end = plen(p)
            try:
                page_idx, pt_page, h_pt = self.controller.pos_to_canvas(DocPos(p.id, end))
            except Exception:
                continue
            page_rect = self.page_rect_canvas(page_idx)
            frame = caret_frame(self.controller, DocPos(p.id, end), page_idx)
            x = page_rect.left() - scroll_x + self.pt_to_px(pt_page.x()) + 1
            y = page_rect.top() - scroll_y + self.pt_to_px(pt_page.y())
            h = max(6.0, self.pt_to_px(h_pt))
            if frame is None and (y + h < 0 or y > vp_h):
                continue
            mark_font.setPixelSize(max(6, int(h * 0.8)))
            painter.setFont(mark_font)
            if frame is not None:
                painter.save()
                origin = page_rect.topLeft() - QPointF(scroll_x, scroll_y)
                self._turn_painter(painter, origin, frame)
            painter.drawText(QPointF(x, y + h * 0.8), "\u00b6")
            if frame is not None:
                painter.restore()
        painter.restore()

    def _paint_ime_preedit(self, painter: QPainter) -> None:
        """Render active IME composition string inline with underlines and sub-caret."""
        preedit = getattr(self, "_ime_preedit", "")
        if not preedit:
            return
        page_idx, pt_page, h_pt = self.controller.pos_to_canvas(self.controller.pos)
        page_rect = self.page_rect_canvas(page_idx)
        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()

        x = page_rect.left() - scroll_x + self.pt_to_px(pt_page.x())
        y = page_rect.top() - scroll_y + self.pt_to_px(pt_page.y())
        h = max(12.0, self.pt_to_px(h_pt))

        font, fm = self._active_ime_font_and_metrics(preedit)
        preedit_w = max(4.0, fm.horizontalAdvance(preedit))
        box_h = max(h, fm.height())

        painter.save()
        frame = caret_frame(self.controller, self.controller.pos, page_idx)
        if frame is not None:
            self._turn_painter(painter, page_rect.topLeft() - QPointF(scroll_x, scroll_y), frame)
        painter.fillRect(QRectF(x, y, preedit_w + 2.0, box_h), COLOR_PAGE_PAPER)
        painter.setFont(font)
        painter.setPen(QColor(20, 20, 20))
        baseline_y = y + min(box_h - fm.descent(), fm.ascent())
        painter.drawText(QPointF(x, baseline_y), preedit)

        underline_y = min(y + box_h - 1.0, baseline_y + 2.0)
        base_pen = QPen(QColor(60, 60, 60), 1.0, Qt.PenStyle.DotLine)
        painter.setPen(base_pen)
        painter.drawLine(QPointF(x, underline_y), QPointF(x + preedit_w, underline_y))

        target = getattr(self, "_ime_target_range", None)
        if target is not None:
            t_start, t_len = target
            t_start = max(0, min(len(preedit), t_start))
            t_end = max(t_start, min(len(preedit), t_start + t_len))
            if t_end > t_start:
                tx1 = x + fm.horizontalAdvance(preedit[:t_start])
                tx2 = x + fm.horizontalAdvance(preedit[:t_end])
                painter.setPen(QPen(QColor(0, 82, 204), 2.0, Qt.PenStyle.SolidLine))
                painter.drawLine(QPointF(tx1, underline_y), QPointF(tx2, underline_y))

        cursor_idx = max(0, min(len(preedit), getattr(self, "_ime_cursor", len(preedit))))
        cx = x + fm.horizontalAdvance(preedit[:cursor_idx])
        painter.setPen(QPen(COLOR_CARET, 1.5))
        painter.drawLine(QPointF(cx, y), QPointF(cx, y + box_h))
        painter.restore()

    def _should_paint_caret(self) -> bool:
        """Whether this canvas should draw its blinking caret or IME preedit.

        Normally true whenever ``self.hasFocus()`` holds. Also permits painting during
        active editing when macOS Cocoa leaves ``QApplication.activeWindow()`` as ``None``
        after a native file dialog even though this window is receiving keyboard input
        (#1342), while never painting if another widget, modal, popup, window, or OS app
        is active.
        """
        if self._read_only:
            return False
        if self.hasFocus():
            return True
        if not getattr(self, "_input_active", False):
            return False
        win = self.window()
        if win is None or not win.isVisible() or win.focusWidget() is not self:
            return False
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return False
        if app.activeModalWidget() is not None or app.activePopupWidget() is not None:
            return False
        active_win = app.activeWindow()
        if active_win is not None and active_win is not win:
            return False
        if app.applicationState() != Qt.ApplicationState.ApplicationActive:
            return False
        return True

    def _paint_caret(self, painter: QPainter) -> None:
        """Render blinking caret at active position."""
        page_idx, *ends = self.caret_line(self.controller.pos)
        page_rect = self.page_rect_canvas(page_idx)
        origin = page_rect.topLeft() - QPointF(
            self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        )

        painter.setPen(QPen(COLOR_CARET, 1.5))
        painter.drawLine(
            *(origin + QPointF(self.pt_to_px(p.x()), self.pt_to_px(p.y())) for p in ends)
        )
