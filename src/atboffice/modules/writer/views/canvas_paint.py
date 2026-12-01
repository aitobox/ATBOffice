# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Writer canvas painting of pages, text, selection and caret."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import (
    QPointF,
    QRectF,
    Qt,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QTextLayout,
    QTextOption,
)

from atboffice.core.fault_guard import guard_qt_event
from atboffice.modules.writer.layout.math_layout import paint_math
from atboffice.modules.writer.layout.pagination import (
    Page,
)
from atboffice.modules.writer.layout.portions import (
    PortionType,
    is_cjk_char,
    measure_text_width,
)
from atboffice.modules.writer.models.document import (
    info,
    plen,
)
from atboffice.modules.writer.models.drawing import PictureItem
from atboffice.modules.writer.models.omml import OfficeMathItem
from atboffice.modules.writer.views.canvas_common import (
    _UNDERLINE_PEN_STYLES,
    _WAVY_UNDERLINES,
    COLOR_CARET,
    COLOR_PAGE_BORDER,
    COLOR_PAGE_PAPER,
    COLOR_SELECTION,
    COLOR_WORKSPACE_BG,
    WORD_HIGHLIGHT_COLORS,
)
from atboffice.modules.writer.views.caret_controller import (
    DocPos,
)
from atboffice.modules.writer.views.view_modes import ViewMode
from atboffice.utils.font_registry import SUBSTITUTES as _FONT_SUBSTITUTES

_CJK_FONT_FALLBACKS: dict[str, tuple[str, ...]] = {
    "宋体": ("SimSun", "Songti SC", "STSong", "SimSong", "Noto Serif CJK SC", "PingFang SC"),
    "SimSun": ("宋体", "Songti SC", "STSong", "SimSong", "Noto Serif CJK SC", "PingFang SC"),
    "新宋体": ("NSimSun", "SimSun", "Songti SC", "STSong", "Noto Serif CJK SC", "PingFang SC"),
    "NSimSun": ("新宋体", "SimSun", "Songti SC", "STSong", "Noto Serif CJK SC", "PingFang SC"),
    "黑体": ("SimHei", "Heiti SC", "STHeiti", "PingFang SC", "Noto Sans CJK SC"),
    "SimHei": ("黑体", "Heiti SC", "STHeiti", "PingFang SC", "Noto Sans CJK SC"),
    "微软雅黑": ("Microsoft YaHei", "PingFang SC", "Heiti SC", "Noto Sans CJK SC"),
    "Microsoft YaHei": ("微软雅黑", "PingFang SC", "Heiti SC", "Noto Sans CJK SC"),
    "楷体": ("KaiTi", "Kaiti SC", "STKaiti", "Songti SC", "PingFang SC"),
    "楷体_GB2312": ("KaiTi", "Kaiti SC", "STKaiti", "Songti SC", "PingFang SC"),
    "KaiTi": ("楷体", "Kaiti SC", "STKaiti", "Songti SC", "PingFang SC"),
    "仿宋": ("FangSong", "STFangsong", "Songti SC", "STSong", "PingFang SC"),
    "仿宋_GB2312": ("FangSong", "STFangsong", "Songti SC", "STSong", "PingFang SC"),
    "FangSong": ("仿宋", "STFangsong", "Songti SC", "STSong", "PingFang SC"),
    "等线": ("DengXian", "PingFang SC", "Heiti SC", "Noto Sans CJK SC"),
    "DengXian": ("等线", "PingFang SC", "Heiti SC", "Noto Sans CJK SC"),
    "华文宋体": ("STSong", "Songti SC", "SimSun", "Noto Serif CJK SC"),
    "华文黑体": ("STHeiti", "Heiti SC", "PingFang SC", "Noto Sans CJK SC"),
    "华文楷体": ("STKaiti", "Kaiti SC", "KaiTi"),
    "华文仿宋": ("STFangsong", "FangSong", "Songti SC"),
    "Tahoma": ("Arial", "Helvetica", "Arimo", "Liberation Sans"),
}

_GENERIC_CJK_FALLBACKS: tuple[str, ...] = (
    "Songti SC",
    "STSong",
    "PingFang SC",
    "SimSun",
    "Noto Serif CJK SC",
    "Noto Sans CJK SC",
    "Heiti SC",
)
_GENERIC_LATIN_FALLBACKS: tuple[str, ...] = (
    "Times New Roman",
    "Tinos",
    "Liberation Serif",
    "Arial",
    "Helvetica",
    "Arimo",
)

_AVAILABLE_FONT_FAMILIES: set[str] | None = None
_AVAILABLE_FONT_FAMILIES_LOWER: dict[str, str] = {}
_FONT_FAMILY_MAP: dict[str, str] = {}


def _resolve_font_family(family: str) -> str:
    """Resolve a requested font family to an installed family to avoid Qt's slow alias scan."""
    global _AVAILABLE_FONT_FAMILIES, _AVAILABLE_FONT_FAMILIES_LOWER
    cached = _FONT_FAMILY_MAP.get(family)
    if cached is not None:
        return cached
    if QGuiApplication.instance() is None:
        return family
    if _AVAILABLE_FONT_FAMILIES is None:
        fams = QFontDatabase.families()
        if not fams:
            return family
        _AVAILABLE_FONT_FAMILIES = set(fams)
        _AVAILABLE_FONT_FAMILIES_LOWER = {f.lower(): f for f in fams}

    available = _AVAILABLE_FONT_FAMILIES
    if family in available:
        _FONT_FAMILY_MAP[family] = family
        return family

    for table in (_FONT_SUBSTITUTES, _CJK_FONT_FALLBACKS):
        candidates = table.get(family)
        if candidates:
            for cand in candidates:
                if cand in available:
                    _FONT_FAMILY_MAP[family] = cand
                    return cand

    lower_match = _AVAILABLE_FONT_FAMILIES_LOWER.get(family.lower())
    if lower_match is not None:
        _FONT_FAMILY_MAP[family] = lower_match
        return lower_match

    is_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in family)
    fallback_list = _GENERIC_CJK_FALLBACKS if is_cjk else _GENERIC_LATIN_FALLBACKS
    for cand in fallback_list:
        if cand in available:
            _FONT_FAMILY_MAP[family] = cand
            return cand

    _FONT_FAMILY_MAP[family] = family
    return family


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


class CanvasPaintMixin:
    """Paints pages, text runs and their decorations, the selection and the caret."""

    @guard_qt_event("writer_canvas", "paint")
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint workspace background, paper pages, shadow, text portions, selection, and caret."""
        painter = QPainter(self.viewport())
        self._frame_spell_enabled = self.spell_engine.is_enabled("spelling/check_as_you_type", True)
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
                # Normal / Web layout: one continuous white sheet, no paper
                painter.fillRect(visible_rect, COLOR_PAGE_PAPER)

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
                    painter.fillRect(rect_vp, COLOR_PAGE_PAPER)
                    painter.setPen(QPen(COLOR_PAGE_BORDER, 1.0))
                    painter.drawRect(rect_vp)

                # 4. Paint Selection Highlights on this page
                self._paint_selection(painter, p_idx, rect_vp, page)

                # 5. Paint Document Content (Text Lines & Portions)
                self._paint_page_content(painter, rect_vp, page)

                # 5.05 Header/footer editing: dim the body, frame the header/footer area
                if self.hf_edit_kind and paper_view:
                    self._paint_hf_edit_overlay(painter, rect_vp, page)

                # 5.06 Selected floating object: frame and sizing handles
                self._paint_float_selection(painter, p_idx, rect_vp, page)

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

            # 5.2 Formatting marks (¶ at each paragraph end) when toggled on
            if self.show_formatting_marks:
                self._paint_formatting_marks(painter, visible_indices=visible_indices)

            # 6. Paint Blinking Caret or Active IME Preedit Composition
            if self.hasFocus():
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

    def _get_font_and_metrics(
        self,
        font_family: str,
        font_size_pt: float,
        bold: bool = False,
        italic: bool = False,
    ) -> tuple[QFont, QFontMetricsF]:
        """Return cached (QFont, QFontMetricsF) for the resolved family, size, style and device."""
        resolved_family = _resolve_font_family(font_family)
        pt_size = self._font_point_size(font_size_pt)
        device = getattr(self, "_print_device", None)
        if device is not None:
            pcache = getattr(self, "_print_font_metrics_cache", None)
            key = (resolved_family, pt_size, bold, italic)
            if pcache is not None:
                hit = pcache.get(key)
                if hit is not None:
                    return hit
            font = QFont(resolved_family)
            font.setPointSizeF(pt_size)
            if bold:
                font.setBold(True)
            if italic:
                font.setItalic(True)
            entry = (font, QFontMetricsF(font, device))
            if pcache is not None:
                pcache[key] = entry
            return entry

        cache = getattr(self, "_font_metrics_cache", None)
        if cache is None:
            cache = {}
            self._font_metrics_cache = cache
        key = (resolved_family, pt_size, bold, italic)
        hit = cache.get(key)
        if hit is not None:
            return hit
        font = QFont(resolved_family)
        font.setPointSizeF(pt_size)
        if bold:
            font.setBold(True)
        if italic:
            font.setItalic(True)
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
        color = self._resolve_color(getattr(po, "color", None))
        return font, fm, color

    def _build_portion_font(self, po: Any) -> tuple[QFont, QColor]:
        """Construct styled QFont and QColor for a layout portion under active zoom."""
        font, _fm, color = self._get_portion_font_and_metrics(po)
        return font, color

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

        # RTL BiDi lines: draw unified text via QTextLayout for natural Unicode BiDi shaping
        if getattr(line, "is_rtl", False):
            trimmed = list(line.portions)
            while trimmed and trimmed[-1].type == PortionType.BLANK:
                trimmed.pop()
            text_pts = [po for po in trimmed if po.type in (PortionType.TEXT, PortionType.BLANK)]
            if text_pts and len(text_pts) == len(trimmed):
                full_text = "".join(po.text for po in text_pts)
                if full_text:
                    rep_po = next(
                        (po for po in text_pts if po.type == PortionType.TEXT), text_pts[0]
                    )
                    font, _fm, pen_col = self._get_portion_font_and_metrics(rep_po)
                    painter.setFont(font)
                    painter.setPen(QPen(pen_col))
                    tl = self._text_layout(full_text, font)
                    opt = QTextOption(Qt.AlignmentFlag.AlignRight)
                    opt.setTextDirection(Qt.LayoutDirection.RightToLeft)
                    tl.setTextOption(opt)
                    tl.beginLayout()
                    box_w_px = max(20.0, self.pt_to_px(max(line.width, 10.0)) + 8.0)
                    tline = tl.createLine()
                    if tline.isValid():
                        tline.setLineWidth(box_w_px)
                    tl.endLayout()
                    if tline.isValid():
                        right_px = page_rect.left() + self.pt_to_px(start_x_pt + line.width)
                        left_px = right_px - box_w_px
                        tline.draw(painter, QPointF(left_px, baseline_px - tline.ascent()))
                        char_pos = 0
                        for po in text_pts:
                            char_end = char_pos + len(po.text)
                            edge_a = left_px + tline.cursorToX(char_pos)[0]
                            edge_b = left_px + tline.cursorToX(char_end)[0]
                            po_font, po_fm, po_col = self._get_portion_font_and_metrics(po)
                            self._draw_text_decorations(
                                painter,
                                po,
                                po_font,
                                po_col,
                                min(edge_a, edge_b),
                                max(edge_a, edge_b),
                                baseline_px,
                                fm=po_fm,
                            )
                            char_pos = char_end
                        return

        portions = line.portions
        extra_blank = getattr(line, "extra_space_per_blank", 0.0)
        extra_cjk = getattr(line, "extra_space_per_cjk_gap", 0.0)
        can_coalesce = math.isclose(extra_blank, 0.0, abs_tol=1e-6)
        is_justified = (not can_coalesce) or (extra_cjk > 1e-6)

        # For justified pure-text lines, distribute actual Qt visual slack across CJK character
        # gaps + spaces (when CJK text is present) or across spaces (Latin) so font
        # substitution differences never overlap words or leave giant holes around a lone space.
        if is_justified and portions:
            trimmed_j = list(portions)
            while trimmed_j and trimmed_j[-1].type == PortionType.BLANK:
                trimmed_j.pop()
            if trimmed_j and all(
                p.type in (PortionType.TEXT, PortionType.BLANK) for p in trimmed_j
            ):
                target_w_px = self.pt_to_px(line.width)
                adv_px: list[float] = []
                blank_indices: list[int] = []
                resolved_styles: list[tuple[QFont, QFontMetricsF, QColor]] = []
                has_cjk = False
                for p_i, pt in enumerate(trimmed_j):
                    style = self._get_portion_font_and_metrics(pt)
                    resolved_styles.append(style)
                    if pt.type == PortionType.BLANK:
                        blank_indices.append(p_i)
                        adv_px.append(style[1].horizontalAdvance(pt.text) if pt.text else 0.0)
                    else:
                        if pt.text and is_cjk_char(pt.text[0]):
                            has_cjk = True
                        adv_px.append(style[1].horizontalAdvance(pt.text) if pt.text else 0.0)

                if has_cjk:
                    cjk_gap_indices: set[int] = set()
                    for p_i in range(len(trimmed_j) - 1):
                        cur_pt = trimmed_j[p_i]
                        nxt_pt = trimmed_j[p_i + 1]
                        if (
                            cur_pt.type == PortionType.TEXT
                            and nxt_pt.type == PortionType.TEXT
                            and (
                                (cur_pt.text and is_cjk_char(cur_pt.text[0]))
                                or (nxt_pt.text and is_cjk_char(nxt_pt.text[0]))
                            )
                        ):
                            cjk_gap_indices.add(p_i)
                    n_slots = len(blank_indices) + len(cjk_gap_indices)
                    if n_slots > 0:
                        visual_slack_px = target_w_px - sum(adv_px)
                        per_slot_px = max(
                            -0.5,
                            min(visual_slack_px / float(n_slots), self.pt_to_px(12.0)),
                        )
                        cur_px = page_rect.left() + self.pt_to_px(start_x_pt)
                        for p_i, pt in enumerate(trimmed_j):
                            font, fm, pen_col = resolved_styles[p_i]
                            if pt.type == PortionType.BLANK:
                                step_px = max(2.0, adv_px[p_i] + per_slot_px)
                                self._draw_text_decorations(
                                    painter,
                                    pt,
                                    font,
                                    pen_col,
                                    cur_px,
                                    cur_px + step_px,
                                    baseline_px,
                                    fm=fm,
                                )
                                cur_px += step_px
                            elif pt.text:
                                pt_base_px = baseline_px - self.pt_to_px(pt.baseline_shift)
                                w_px = adv_px[p_i]
                                if getattr(pt, "highlight", None):
                                    self._paint_highlight(
                                        painter,
                                        pt,
                                        font,
                                        cur_px,
                                        cur_px + w_px,
                                        pt_base_px,
                                        fm=fm,
                                    )
                                painter.setFont(font)
                                painter.setPen(QPen(pen_col))
                                painter.drawText(QPointF(cur_px, pt_base_px), pt.text)
                                if should_spell:
                                    self._draw_spellcheck_for_text(
                                        painter, font, pt.text, cur_px, pt_base_px, fm=fm
                                    )
                                self._draw_text_decorations(
                                    painter,
                                    pt,
                                    font,
                                    pen_col,
                                    cur_px,
                                    cur_px + w_px,
                                    pt_base_px,
                                    fm=fm,
                                )
                                cur_px += w_px + (per_slot_px if p_i in cjk_gap_indices else 0.0)
                        return

                if blank_indices:
                    blank_set = set(blank_indices)
                    total_words_px = sum(
                        w_px for p_i, w_px in enumerate(adv_px) if p_i not in blank_set
                    )
                    per_blank_px = max(2.5, (target_w_px - total_words_px) / len(blank_indices))
                    cur_px = page_rect.left() + self.pt_to_px(start_x_pt)
                    for p_i, pt in enumerate(trimmed_j):
                        font, fm, pen_col = resolved_styles[p_i]
                        if pt.type == PortionType.BLANK:
                            self._draw_text_decorations(
                                painter,
                                pt,
                                font,
                                pen_col,
                                cur_px,
                                cur_px + per_blank_px,
                                baseline_px,
                                fm=fm,
                            )
                            cur_px += per_blank_px
                        elif pt.text:
                            pt_base_px = baseline_px - self.pt_to_px(pt.baseline_shift)
                            w_px = adv_px[p_i]
                            if getattr(pt, "highlight", None):
                                self._paint_highlight(
                                    painter, pt, font, cur_px, cur_px + w_px, pt_base_px, fm=fm
                                )
                            painter.setFont(font)
                            painter.setPen(QPen(pen_col))
                            painter.drawText(QPointF(cur_px, pt_base_px), pt.text)
                            if should_spell:
                                self._draw_spellcheck_for_text(
                                    painter, font, pt.text, cur_px, pt_base_px, fm=fm
                                )
                            self._draw_text_decorations(
                                painter,
                                pt,
                                font,
                                pen_col,
                                cur_px,
                                cur_px + w_px,
                                pt_base_px,
                                fm=fm,
                            )
                            cur_px += w_px
                    return

        cur_px = page_rect.left() + self.pt_to_px(start_x_pt)
        line_jc = getattr(line, "jc", "left")
        if can_coalesce and line_jc in ("center", "right") and portions:
            trimmed_a = list(portions)
            while trimmed_a and trimmed_a[-1].type == PortionType.BLANK:
                trimmed_a.pop()
            if trimmed_a and all(
                p.type in (PortionType.TEXT, PortionType.BLANK) for p in trimmed_a
            ):
                qt_w_px = 0.0
                for pt in trimmed_a:
                    if pt.text:
                        _f, fm_a, _c = self._get_portion_font_and_metrics(pt)
                        qt_w_px += fm_a.horizontalAdvance(pt.text)
                layout_w_px = self.pt_to_px(line.width)
                if line_jc == "center":
                    cur_px += (layout_w_px - qt_w_px) / 2.0
                else:
                    cur_px += layout_w_px - qt_w_px

        last_ink_idx = max(
            (i for i, po in enumerate(portions) if po.type != PortionType.BLANK), default=-1
        )
        for po_idx, po in enumerate(portions):
            po_w_px = self.pt_to_px(po.width)
            if po.type == PortionType.TEXT and po.text:
                font, fm, pen_col = self._get_portion_font_and_metrics(po)
                po_base_px = baseline_px - self.pt_to_px(po.baseline_shift)
                text_adv_px = fm.horizontalAdvance(po.text)
                if getattr(po, "highlight", None):
                    self._paint_highlight(
                        painter,
                        po,
                        font,
                        cur_px,
                        cur_px + text_adv_px,
                        po_base_px,
                        fm=fm,
                    )
                painter.setFont(font)
                painter.setPen(QPen(pen_col))
                painter.drawText(QPointF(cur_px, po_base_px), po.text)
                if should_spell:
                    self._draw_spellcheck_for_text(
                        painter, font, po.text, cur_px, po_base_px, fm=fm
                    )
                self._draw_text_decorations(
                    painter, po, font, pen_col, cur_px, cur_px + text_adv_px, po_base_px, fm=fm
                )
                cur_px += text_adv_px
                continue
            if po.type == PortionType.BLANK and po.text:
                font, fm, pen_col = self._get_portion_font_and_metrics(po)
                blank_adv_px = fm.horizontalAdvance(po.text) if can_coalesce else po_w_px
                if po_idx < last_ink_idx:
                    self._draw_text_decorations(
                        painter,
                        po,
                        font,
                        pen_col,
                        cur_px,
                        cur_px + blank_adv_px,
                        baseline_px,
                        fm=fm,
                    )
                cur_px += blank_adv_px
                continue
            if po.type == PortionType.TAB:
                tab_data = getattr(po, "data", None)
                tab_pos = getattr(tab_data, "pos", None) if tab_data else None
                tab_w_px = po_w_px
                if tab_pos is not None:
                    col_left_px = page_rect.left() + self.pt_to_px(
                        start_x_pt - getattr(line, "indent_left", 0.0)
                    )
                    target_px = col_left_px + self.pt_to_px(tab_pos)
                    align = getattr(tab_data, "align", "left") or "left"
                    if align in ("right", "center"):
                        seg_px = 0.0
                        for sp in portions[po_idx + 1 :]:
                            if sp.type in (PortionType.TAB, PortionType.BREAK):
                                break
                            if sp.type in (PortionType.TEXT, PortionType.BLANK) and sp.text:
                                _f, fm_s, _c = self._get_portion_font_and_metrics(sp)
                                seg_px += fm_s.horizontalAdvance(sp.text)
                            else:
                                seg_px += self.pt_to_px(sp.width)
                        if align == "right":
                            tab_w_px = max(0.0, target_px - cur_px - seg_px)
                        else:
                            tab_w_px = max(0.0, target_px - cur_px - seg_px / 2.0)
                    else:
                        tab_w_px = max(0.0, target_px - cur_px)

                if tab_w_px > 0:
                    leader = getattr(tab_data, "leader", "none") if tab_data else "none"
                    if leader and leader != "none":
                        p1 = QPointF(cur_px, baseline_px)
                        p2 = QPointF(cur_px + tab_w_px, baseline_px)
                        if leader == "dot":
                            painter.setPen(QPen(QColor(100, 100, 100), 1.0, Qt.PenStyle.DotLine))
                            painter.drawLine(p1, p2)
                        elif leader == "hyphen":
                            painter.setPen(QPen(QColor(100, 100, 100), 1.0, Qt.PenStyle.DashLine))
                            painter.drawLine(p1, p2)
                        elif leader == "underscore":
                            painter.setPen(QPen(QColor(100, 100, 100), 1.0, Qt.PenStyle.SolidLine))
                            painter.drawLine(
                                QPointF(cur_px, baseline_px + 2),
                                QPointF(cur_px + tab_w_px, baseline_px + 2),
                            )
                cur_px += tab_w_px
                continue
            elif po.type == PortionType.GRAPHIC:
                if isinstance(po.data, OfficeMathItem):
                    paint_math(
                        painter, po.data, cur_px, baseline_px, self._zoom, self._font_dpi_scale()
                    )
                elif isinstance(po.data, PictureItem) or getattr(po.data, "t", "") in (
                    "picture",
                    "img",
                ):
                    pic_h_px = self.pt_to_px(po.ascent)
                    dest_rect = QRectF(cur_px, baseline_px - pic_h_px, po_w_px, pic_h_px)
                    self._paint_picture(painter, po.data, dest_rect, self._zoom)

            cur_px += po_w_px

    def _paint_page_content(self, painter: QPainter, page_rect: QRectF, page: Page) -> None:
        """Render lines, formatted portions, and table structures on a single page."""
        # 1. Render Header if present
        if page.header:
            self._paint_header_footer(painter, page_rect, page, page.header, is_header=True)

        # 1.5. Render background floating shapes (behind == True)
        for fb in getattr(page, "float_boxes", []):
            if fb.behind:
                self._paint_float_box(painter, page_rect, page, fb)

        # 2. Render Page Regions and Paragraphs/Tables
        for reg in page.regions:
            for col in reg.columns:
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

        # 2.5. Render foreground floating shapes (behind == False)
        for fb in getattr(page, "float_boxes", []):
            if not fb.behind:
                self._paint_float_box(painter, page_rect, page, fb)

        # 2.6. Render Footnote Area if present
        if getattr(page, "footnote_area", None) and page.footnote_area.fragments:
            self._paint_footnote_area(painter, page_rect, page, page.footnote_area)

        # 3. Render Footer if present
        if page.footer:
            self._paint_header_footer(painter, page_rect, page, page.footer, is_header=False)

    def _metrics(self, font: QFont) -> QFontMetricsF:
        """Font metrics for the device being painted (the printer while printing)."""
        device = getattr(self, "_print_device", None)
        return QFontMetricsF(font, device) if device is not None else QFontMetricsF(font)

    def _text_layout(self, text: str, font: QFont) -> QTextLayout:
        device = getattr(self, "_print_device", None)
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
            painter.fillRect(page_rect, COLOR_PAGE_PAPER)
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
    ) -> None:
        inf = info(self.doc, para.id)
        if not inf or "p" not in inf:
            return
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
                x1 = origin_x_pt + line.indent_left
                for po in line.portions:
                    if inter_start >= po.char_offset + po.length:
                        x1 += po.width
                    else:
                        sub = max(0, inter_start - po.char_offset)
                        x1 += measure_text_width(
                            po.text[:sub],
                            po.font_size,
                            po.font_family,
                            bold=getattr(po, "bold", False),
                            italic=getattr(po, "italic", False),
                        )
                        break

                x2 = origin_x_pt + line.indent_left
                for po in line.portions:
                    if inter_end >= po.char_offset + po.length:
                        x2 += po.width
                    else:
                        sub = max(0, inter_end - po.char_offset)
                        x2 += measure_text_width(
                            po.text[:sub],
                            po.font_size,
                            po.font_family,
                            bold=getattr(po, "bold", False),
                            italic=getattr(po, "italic", False),
                        )
                        break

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

        from atboffice.modules.writer.layout.table_layout import iter_table_paragraphs

        for reg in page.regions:
            for col in reg.columns:
                for frag in col.fragments:
                    frag_top = page.body_top + col.top + frag.top
                    if frag.paragraph is None:
                        if frag.table_layout is not None:
                            tl = frag.table_layout
                            frag_x = page.body_left + col.left + tl.x
                            for t_para, playout, p_top, cell_inner_x in iter_table_paragraphs(
                                tl, frag_x, frag_top
                            ):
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
                                )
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
            x = page_rect.left() - scroll_x + self.pt_to_px(pt_page.x()) + 1
            y = page_rect.top() - scroll_y + self.pt_to_px(pt_page.y())
            h = max(6.0, self.pt_to_px(h_pt))
            if y + h < 0 or y > vp_h:
                continue
            mark_font.setPixelSize(max(6, int(h * 0.8)))
            painter.setFont(mark_font)
            painter.drawText(QPointF(x, y + h * 0.8), "\u00b6")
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

    def _paint_caret(self, painter: QPainter) -> None:
        """Render blinking caret at active position."""
        page_idx, pt_page, h_pt = self.controller.pos_to_canvas(self.controller.pos)
        page_rect = self.page_rect_canvas(page_idx)

        scroll_x = self.horizontalScrollBar().value()
        scroll_y = self.verticalScrollBar().value()

        caret_vp_x = page_rect.left() - scroll_x + self.pt_to_px(pt_page.x())
        caret_vp_y = page_rect.top() - scroll_y + self.pt_to_px(pt_page.y())
        caret_vp_h = self.pt_to_px(h_pt)

        painter.setPen(QPen(COLOR_CARET, 1.5))
        painter.drawLine(
            QPointF(caret_vp_x, caret_vp_y),
            QPointF(caret_vp_x, caret_vp_y + caret_vp_h),
        )
