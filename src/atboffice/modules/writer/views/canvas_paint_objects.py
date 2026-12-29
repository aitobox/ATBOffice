# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Writer canvas painting of objects: pictures, charts, shapes, tables, comments, headers."""

from __future__ import annotations

import logging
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
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)

from atboffice.core.i18n import safe_tr
from atboffice.drawing.dml_painter import paint_blurred_path_effect
from atboffice.modules.presentation.chart.painter import ChartPainter
from atboffice.modules.writer.layout.cell_direction import (
    TurnedFrame,
    keeps_letters_upright,
    turned_frame,
)
from atboffice.modules.writer.layout.pagination import (
    Page,
    PageFootnoteArea,
    PageHeaderFooter,
)
from atboffice.modules.writer.layout.portions import (
    PortionType,
)
from atboffice.modules.writer.layout.table_layout import (
    TableLayout,
    iter_table_paragraphs,
    turned_frames,
)
from atboffice.modules.writer.layout.wrap import FloatBox
from atboffice.modules.writer.models.document import (
    Paragraph,
    info,
)
from atboffice.modules.writer.models.drawing import ChartItem, PictureItem, ShapeItem
from atboffice.modules.writer.models.properties import RevisionStamp
from atboffice.modules.writer.models.revision import comment_order as revision_comment_order
from atboffice.modules.writer.views import picture_effects, wrap_points
from atboffice.modules.writer.views.canvas_common import (
    COLOR_MARKUP_AREA,
    COLOR_PAGE_PAPER,
    COLOR_SHADOW_DARK,
    COLOR_SHADOW_LIGHT,
)
from atboffice.modules.writer.views.canvas_paint import _resolve_font_family
from atboffice.modules.writer.views.comment_balloons import fit_balloon_texts, paint_overflow_pill
from atboffice.modules.writer.views.compound_borders import paint_compound_border
from atboffice.modules.writer.views.shape_painter import outline_pen, paint_shape, shape_view
from atboffice.modules.writer.views.view_modes import ViewMode

logger = logging.getLogger(__name__)


# Opacity of headers and footers in Print Layout while the body is being edited.
HF_DIM_OPACITY = 0.5


class CanvasObjectPaintMixin:
    """Paints pictures, charts, shapes, floating boxes, tables, comments, footnotes and headers."""

    #: East Asian letters are drawn upright: the cell being painted has text that runs down.
    _upright_cjk = False

    def _get_border_pen(self, bp: Any, zoom: float) -> QPen | None:
        """Resolve a QPen for a BorderProperties object under active zoom."""
        if not bp or getattr(bp, "val", "none") in ("none", "nil", "hidden", "", None):
            return None
        val = str(bp.val).lower()
        sz_pt = max(0.5, float(getattr(bp, "sz", 0.5) or 0.5))
        pen_w = max(1.0, sz_pt * self.pt_to_px_ratio * zoom)
        color_val = getattr(bp, "color", "auto") or "auto"
        if color_val in ("auto", "none", ""):
            # "auto" border colour resolves to black (Word renders it as windowText).
            color = QColor(0, 0, 0)
        else:
            hex_c = color_val if color_val.startswith("#") else f"#{color_val}"
            color = QColor(hex_c)
        pen = QPen(color, pen_w)
        if "dash" in val:
            pen.setStyle(Qt.PenStyle.DashLine)
        elif "dot" in val:
            pen.setStyle(Qt.PenStyle.DotLine)
        else:
            pen.setStyle(Qt.PenStyle.SolidLine)
        return pen

    def _paint_compound_border(
        self,
        painter: QPainter,
        border: Any,
        side: str,
        at: float,
        start: float,
        end: float,
        ends: tuple[Any, Any] = (None, None),
    ) -> bool:
        """Paint a border of several lines; False for one that a pen can draw (#1137)."""
        pen = self._get_border_pen(border, self._zoom)
        return pen is not None and paint_compound_border(
            painter, border, pen.color(), side, at, start, end, self.pt_to_px(1.0), ends
        )

    def _paint_page_shadow(self, painter: QPainter, page_rect: QRectF) -> None:
        """Draw classic Word 2003 physical paper drop shadow."""
        # Multi-layer shadow offset
        offset_x = 4.0
        offset_y = 4.0

        # Light ambient outer shadow
        outer_shadow = QRectF(
            page_rect.left() + 1.0,
            page_rect.top() + 1.0,
            page_rect.width() + offset_x + 1.0,
            page_rect.height() + offset_y + 1.0,
        )
        painter.fillRect(outer_shadow, COLOR_SHADOW_LIGHT)

        # Dark primary shadow
        primary_shadow = QRectF(
            page_rect.left() + 2.0,
            page_rect.top() + 2.0,
            page_rect.width() + offset_x - 1.0,
            page_rect.height() + offset_y - 1.0,
        )
        painter.fillRect(primary_shadow, COLOR_SHADOW_DARK)

    @staticmethod
    def _decode_pixmap_bytes(data: bytes | bytearray, part_name: str = "") -> QPixmap | None:
        """Decode raster bytes or EMF/WMF metafile bytes into a QPixmap."""
        raw_bytes = bytes(data)
        pm = QPixmap()
        if pm.loadFromData(raw_bytes) and not pm.isNull():
            return pm
        try:
            from atboffice.vfs.metafile import is_emf, is_wmf, render_metafile_to_image

            low = part_name.lower()
            kind = (
                "emf"
                if (is_emf(raw_bytes) or low.endswith(".emf"))
                else ("wmf" if (is_wmf(raw_bytes) or low.endswith(".wmf")) else "")
            )
            if kind:
                img = render_metafile_to_image(raw_bytes, kind=kind, max_px=1600)
                if img is not None and not img.isNull():
                    return QPixmap.fromImage(img)
        except Exception:
            logger.debug("Metafile decoding failed for %s", part_name, exc_info=True)
        return None

    def _resolve_pixmap(self, pic: Any) -> QPixmap | None:
        """Resolve QPixmap for a PictureItem from cache, package, file, or raw data."""
        cache_key = getattr(pic, "image_part", "") or str(id(pic))
        if cache_key in self._pixmap_cache:
            return self._pixmap_cache[cache_key]

        part_name = getattr(pic, "image_part", "") or ""

        # 1. Check raw_data dict
        raw = getattr(pic, "raw_data", None)
        if isinstance(raw, dict):
            if "pixmap" in raw and isinstance(raw["pixmap"], QPixmap):
                if not raw["pixmap"].isNull():
                    self._pixmap_cache[cache_key] = raw["pixmap"]
                    return raw["pixmap"]
            if "image" in raw and isinstance(raw["image"], QImage) and not raw["image"].isNull():
                pm = QPixmap.fromImage(raw["image"])
                self._pixmap_cache[cache_key] = pm
                return pm
            if "bytes" in raw and isinstance(raw["bytes"], (bytes, bytearray)):
                pm = self._decode_pixmap_bytes(raw["bytes"], part_name)
                if pm is not None:
                    self._pixmap_cache[cache_key] = pm
                    return pm

        # 2. Check source package parts
        if part_name:
            pkg = getattr(self.doc, "_source_pkg", None) or self.doc.keep.get("source_pkg")
            if pkg is not None:
                candidates = [part_name, part_name.lstrip("/"), f"word/{part_name.lstrip('/')}"]
                for c in candidates:
                    try:
                        if hasattr(pkg, "has_part") and pkg.has_part(c):
                            data = pkg.read_part(c)
                            pm = self._decode_pixmap_bytes(data, c)
                            if pm is not None:
                                self._pixmap_cache[cache_key] = pm
                                return pm
                    except Exception:
                        logger.debug("Could not load picture part %s", c, exc_info=True)

            # 3. Check local filesystem path
            import os

            if os.path.isfile(part_name):
                pm = QPixmap(part_name)
                if not pm.isNull():
                    self._pixmap_cache[cache_key] = pm
                    return pm
                try:
                    with open(part_name, "rb") as f:
                        pm = self._decode_pixmap_bytes(f.read(), part_name)
                    if pm is not None:
                        self._pixmap_cache[cache_key] = pm
                        return pm
                except Exception:
                    logger.debug("Could not load picture %s", part_name, exc_info=True)

            # 4. Check doc.keep media dictionary
            media_dict = self.doc.keep.get("media", {})
            if isinstance(media_dict, dict) and part_name in media_dict:
                media_val = media_dict[part_name]
                if isinstance(media_val, (bytes, bytearray)):
                    pm = self._decode_pixmap_bytes(media_val, part_name)
                    if pm is not None:
                        self._pixmap_cache[cache_key] = pm
                        return pm

        return None

    def _paint_picture(
        self,
        painter: QPainter,
        pic: Any,
        dest_rect: QRectF,
        zoom: float = 1.0,
        is_vector: bool = False,
    ) -> None:
        """Render a PictureItem onto the canvas with DPR awareness, cropping, and rotation."""
        if dest_rect.width() <= 0 or dest_rect.height() <= 0 or getattr(pic, "hidden", False):
            return

        if isinstance(pic, ShapeItem) and not pic.image_part:
            self._paint_shape(painter, pic, dest_rect, is_vector)
            return

        if isinstance(pic, ChartItem) and pic.chart is not None:
            self._paint_chart(painter, pic, dest_rect, is_vector)
            return

        pixmap = self._resolve_pixmap(pic)
        if pixmap is not None and not pixmap.isNull() and picture_effects.has_adjustments(pic):
            pixmap = self._adjusted_pixmap(pic, pixmap)
        if pixmap is not None and not pixmap.isNull():
            self._paint_object_shadow(painter, pic, dest_rect)
            painter.save()
            try:
                # Enable high-quality bilinear filtering for DPR scaling
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

                # Device pixel ratio awareness
                dpr = 1.0
                if hasattr(self, "devicePixelRatioF"):
                    try:
                        dpr = float(self.devicePixelRatioF())
                    except Exception:
                        dpr = 1.0
                elif painter.device() is not None and hasattr(
                    painter.device(), "devicePixelRatioF"
                ):
                    try:
                        dpr = float(painter.device().devicePixelRatioF())
                    except Exception:
                        dpr = 1.0
                if dpr > 1.0 and hasattr(pixmap, "setDevicePixelRatio"):
                    pixmap.setDevicePixelRatio(dpr)

                # Calculate source rect taking Crop into account
                pw = float(pixmap.width())
                ph = float(pixmap.height())
                crop = getattr(pic, "crop", None)
                if crop and (
                    getattr(crop, "left", 0.0)
                    or getattr(crop, "top", 0.0)
                    or getattr(crop, "right", 0.0)
                    or getattr(crop, "bottom", 0.0)
                ):
                    cl = max(0.0, float(getattr(crop, "left", 0.0) or 0.0))
                    ct = max(0.0, float(getattr(crop, "top", 0.0) or 0.0))
                    cr = max(0.0, float(getattr(crop, "right", 0.0) or 0.0))
                    cb = max(0.0, float(getattr(crop, "bottom", 0.0) or 0.0))
                    src_x = pw * cl
                    src_y = ph * ct
                    src_w = max(1.0, pw * max(0.01, 1.0 - cl - cr))
                    src_h = max(1.0, ph * max(0.01, 1.0 - ct - cb))
                    src_rect = QRectF(src_x, src_y, src_w, src_h)
                else:
                    src_rect = QRectF(0.0, 0.0, pw, ph)

                # Handle rotation and mirroring
                rot = float(getattr(pic, "rotation", 0.0) or 0.0)
                flip_h = bool(getattr(pic, "flip_h", False))
                flip_v = bool(getattr(pic, "flip_v", False))
                turned = rot != 0.0 or flip_h or flip_v
                if turned:
                    center = dest_rect.center()
                    painter.translate(center)
                    painter.rotate(rot)
                    # DrawingML mirrors the picture in its own box, then rotates it (#837).
                    painter.scale(-1.0 if flip_h else 1.0, -1.0 if flip_v else 1.0)
                    draw_box = QRectF(
                        -dest_rect.width() / 2.0,
                        -dest_rect.height() / 2.0,
                        dest_rect.width(),
                        dest_rect.height(),
                    )
                    painter.drawPixmap(draw_box, pixmap, src_rect)
                else:
                    painter.drawPixmap(dest_rect, pixmap, src_rect)
                line = getattr(pic, "line", None)
                if line is not None and getattr(line, "visible", False):
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.setPen(outline_pen(line, self.pt_to_px(1.0)))
                    if turned:
                        painter.drawRect(draw_box)
                    else:
                        painter.drawRect(dest_rect)
            finally:
                painter.restore()
        else:
            # Fallback placeholder for missing or unresolvable image
            painter.save()
            try:
                painter.fillRect(dest_rect, QColor("#F4F4F4"))
                painter.setPen(QPen(QColor("#B0B0B0"), 1.0, Qt.PenStyle.DashLine))
                painter.drawRect(dest_rect)
                painter.setPen(QPen(QColor("#777777")))
                font = QFont("Helvetica", max(7, int(9 * zoom)))
                painter.setFont(font)
                label = (
                    getattr(pic, "alt_text", "") or getattr(pic, "name", "") or self.tr("Picture")
                )
                painter.drawText(dest_rect, Qt.AlignmentFlag.AlignCenter, label)
            finally:
                painter.restore()

    def _adjusted_pixmap(self, pic: Any, pixmap: QPixmap) -> QPixmap:
        """``pixmap`` with the picture's brightness, contrast and colour mode applied."""
        cache: dict[Any, QPixmap] = self.__dict__.setdefault("_effect_pixmap_cache", {})
        key = (pixmap.cacheKey(), picture_effects.picture_adjustments(pic))
        cached = cache.get(key)
        if cached is None:
            b, c, mode = key[1]
            image = picture_effects.apply_adjustments(pixmap.toImage(), b, c, mode)
            cached = QPixmap.fromImage(image)
            if len(cache) > 64:
                cache.clear()
            cache[key] = cached
        return cached

    def _paint_object_shadow(self, painter: QPainter, item: Any, rect: QRectF) -> None:
        """Glow and offset drop shadow behind a picture (Picture Effects, Shadow button)."""
        raw = getattr(item, "raw_data", None)
        glow = raw.get("glow") if isinstance(raw, dict) else None
        if isinstance(glow, dict):
            path = QPainterPath()
            path.addRect(rect)
            color = QColor(str(glow.get("color", "#FFC000")))
            color.setAlphaF(max(0.0, min(1.0, float(glow.get("alpha", 0.6)))))
            radius = self.pt_to_px(float(glow.get("rad", 4.0)))
            paint_blurred_path_effect(painter, path, color, radius, expand_px=max(1.0, radius / 2))
        spec = picture_effects.shadow_spec(item)
        if spec is None:
            return
        rad = math.radians(float(spec["angle"]))
        dist = self.pt_to_px(float(spec["dist"]))
        color = QColor(str(spec["color"]))
        color.setAlphaF(max(0.0, min(1.0, float(spec["alpha"]))))
        painter.fillRect(rect.translated(dist * math.cos(rad), dist * math.sin(rad)), color)

    def _paint_chart(
        self,
        painter: QPainter,
        item: ChartItem,
        dest_rect: QRectF,
        is_vector: bool = False,
    ) -> None:
        """Paint an embedded chart with the shared chart painter.

        The chart is laid out in points (fonts, insets) and scaled to the device so it
        looks the same at every zoom and in print.
        """
        scale = 1.0 if is_vector else self.pt_to_px(1.0)
        if scale <= 0:
            return
        painter.save()
        try:
            painter.translate(dest_rect.topLeft())
            painter.scale(scale, scale)
            ChartPainter.paint_chart_in_points(
                painter,
                item.chart,
                QRectF(0.0, 0.0, dest_rect.width() / scale, dest_rect.height() / scale),
            )
        except Exception:
            logger.debug("Chart painting failed for %s", item.name, exc_info=True)
        finally:
            painter.restore()

    def _paint_shape(
        self,
        painter: QPainter,
        shape: ShapeItem,
        dest_rect: QRectF,
        is_vector: bool = False,
    ) -> None:
        """Render a DrawingML/VML shape: geometry, fill, outline and text box content."""
        if is_vector:
            scale = 1.0

            def line_cb(p: QPainter, origin: QPointF, line: Any, x: float, y: float) -> None:
                self._paint_vector_line(p, line, origin.x() + x, origin.y() + y)

            table_cb = None
        else:
            scale = self.pt_to_px(1.0)

            def line_cb(p: QPainter, origin: QPointF, line: Any, x: float, y: float) -> None:
                self._paint_line_portions(
                    p, QRectF(origin.x(), origin.y(), 0.0, 0.0), line, x, y, check_spell=False
                )

            def table_cb(p: QPainter, origin: QPointF, tl: Any, x: float, y: float) -> None:
                self._paint_table_layout(p, QRectF(origin.x(), origin.y(), 0.0, 0.0), tl, x, y)

        def image_cb(p: QPainter, item: ShapeItem | ChartItem, rect: QRectF) -> None:
            self._paint_picture(p, item, rect, self._zoom if not is_vector else 1.0, is_vector)

        paint_shape(
            painter,
            shape,
            dest_rect,
            scale,
            paint_line=line_cb,
            paint_table=table_cb,
            paint_image=image_cb,
            doc=getattr(self, "doc", None),
        )

    def _paint_vector_line(self, painter: QPainter, line: Any, x_pt: float, y_pt: float) -> None:
        """Paint the text portions of one laid-out line in point coordinates (print/PDF)."""
        baseline = y_pt + (line.baseline - line.top)
        cur_x = x_pt
        for po in line.portions:
            if po.type == PortionType.TEXT and po.text:
                font = QFont(_resolve_font_family(po.font_family or "Times New Roman"))
                font.setPointSizeF(po.font_size or 12.0)
                font.setBold(bool(getattr(po, "bold", False)))
                font.setItalic(bool(getattr(po, "italic", False)))
                painter.setFont(font)
                painter.setPen(QPen(self._resolve_color(getattr(po, "color", None))))
                if not po.pieces:
                    painter.drawText(QPointF(cur_x, baseline - po.baseline_shift), po.text)
                for piece in po.pieces:
                    font.setFamily(_resolve_font_family(piece.family))
                    font.setPointSizeF(piece.size)
                    painter.setFont(font)
                    at = QPointF(cur_x + piece.x, baseline - po.baseline_shift - piece.rise)
                    painter.drawText(at, piece.text)
            cur_x += po.width

    def _paint_header_footer(
        self,
        painter: QPainter,
        page_rect: QRectF,
        page: Page,
        hf: PageHeaderFooter | None,
        is_header: bool,
    ) -> None:
        """Render header/footer paragraphs, tables and floating shapes with their own formatting.

        Print Layout shows them dimmed while the body is edited, as Word does (#763).
        """
        if not hf or (not hf.fragments and not getattr(hf, "float_boxes", None)):
            return
        dim = (
            not self.hf_edit_kind
            and self.view_mode == ViewMode.PRINT
            and not getattr(self, "_printing", False)
        )
        painter.save()
        if dim:
            painter.setOpacity(painter.opacity() * HF_DIM_OPACITY)
        try:
            self._paint_header_footer_content(painter, page_rect, page, hf)
        finally:
            painter.restore()

    def _paint_header_footer_content(
        self, painter: QPainter, page_rect: QRectF, page: Page, hf: PageHeaderFooter
    ) -> None:
        for fb in getattr(hf, "float_boxes", ()):
            self._paint_float_box(painter, page_rect, page, fb)

        self._paint_paragraph_frames(
            painter, page_rect, hf.fragments, page.body_left, hf.width, hf.y
        )
        for frag in hf.fragments:
            frag_top = hf.y + frag.top
            if frag.table_layout is not None:
                tl = frag.table_layout
                self._paint_table_layout(painter, page_rect, tl, page.body_left + tl.x, frag_top)
                continue
            for line in frag.lines:
                self._paint_line_portions(
                    painter,
                    page_rect,
                    line,
                    page.body_left + line.indent_left,
                    frag_top + line.top,
                    check_spell=False,
                )

    def _paint_float_box(
        self,
        painter: QPainter,
        page_rect: QRectF,
        page: Page,
        fb: FloatBox,
    ) -> None:
        """Render a floating drawing, picture, or shape object on screen canvas."""
        item = fb.item
        if not item or getattr(item, "hidden", False):
            return
        x_px = page_rect.left() + self.pt_to_px(fb.x)
        y_px = page_rect.top() + self.pt_to_px(fb.y)
        w_px = self.pt_to_px(fb.w)
        h_px = self.pt_to_px(fb.h)
        dest_rect = QRectF(x_px, y_px, w_px, h_px)

        if fb.lines:
            painter.save()
            if fb.clip_lines:  # exact lines cut off what reaches out above and below
                band = QRectF(page_rect.left(), y_px, page_rect.width(), h_px)
                painter.setClipRect(band, Qt.ClipOperation.IntersectClip)
            for line in fb.lines:
                line_y = fb.y + line.top
                cur_x = fb.x + line.indent_left
                self._paint_line_portions(
                    painter, page_rect, line, cur_x, line_y, check_spell=False
                )
            painter.restore()
            return

        if isinstance(item, PictureItem) or getattr(item, "t", "") in ("picture", "img"):
            self._paint_picture(painter, item, dest_rect, self._zoom)
        elif getattr(item, "t", "") == "textbox":
            self._paint_shape(painter, shape_view(item), dest_rect)
        else:
            fill_color = getattr(item, "fill_color", None) or "#E8EEF5"
            stroke_color = getattr(item, "stroke_color", None) or "#4A709C"
            stroke_width = getattr(item, "stroke_width", 1.0) or 1.0

            painter.save()
            painter.setBrush(QColor(fill_color))
            painter.setPen(QPen(QColor(stroke_color), self.pt_to_px(stroke_width)))
            painter.drawRect(dest_rect)
            painter.restore()

    def _author_comment_color(self, author: str) -> QColor:
        """Return deterministic author color matching .vibeoffice review palette."""
        palette = (
            "#B5382B",
            "#1F5EA8",
            "#2A7B4F",
            "#7B3E94",
            "#B36B00",
            "#0E7490",
        )
        key = author or "Author"
        idx = sum(ord(ch) for ch in key) % len(palette)
        return QColor(palette[idx])

    def _page_paragraph_tops(self, page: Page) -> list[tuple[Paragraph, float]]:
        """Each body paragraph on ``page``, table cells included, with its first line's top (pt)."""
        out: list[tuple[Paragraph, float]] = []
        for reg in page.regions:
            for col in reg.columns:
                for frag in col.fragments:
                    frag_top = page.body_top + col.top + frag.top
                    if frag.paragraph is not None:
                        first = frag.lines[0].top if frag.lines else 0.0
                        out.append((frag.paragraph, frag_top + first))
                    elif frag.table_layout is not None:
                        tl = frag.table_layout
                        x0 = page.body_left + col.left + tl.x
                        turned = turned_frames(tl, x0, frag_top)
                        for para, playout, p_top, _x in iter_table_paragraphs(tl, x0, frag_top):
                            first = playout.lines[0].top if playout.lines else 0.0
                            frame = turned.get(para.id)
                            out.append((para, p_top + first if frame is None else frame.y))
        return out

    def _paint_comments(self, painter: QPainter, page_rect: QRectF, page: Page) -> None:
        """Render comment and formatting-change balloons with their connector lines.

        Word 2010's Final Showing Markup lists tracked formatting changes in balloons
        ("Formatted: Font: Bold") beside the comments (#758).
        """
        if not getattr(self, "doc", None):
            return
        from atboffice.modules.writer.layout import revisions

        self._paint_markup_area(painter, page_rect)
        comments_dict = getattr(self.doc, "comments", None) or {}
        format_entries = self._format_change_balloons(page)
        if not comments_dict and not format_entries:
            return

        placed_balloons: list[tuple[str, float]] = []
        placed_set: set[str] = set()
        for para, anchor_y in self._page_paragraph_tops(page):
            for item in getattr(para, "runs", []):
                c_id = getattr(item, "comment_id", None)
                if c_id is None or str(c_id) not in comments_dict:
                    continue
                cid_str = str(c_id)
                if cid_str in placed_set:
                    continue
                placed_balloons.append((cid_str, anchor_y))
                placed_set.add(cid_str)
                for k, st in comments_dict.items():
                    if getattr(st, "parent_id", "") == cid_str and k not in placed_set:
                        placed_balloons.append((k, anchor_y))
                        placed_set.add(k)

        if not placed_balloons and not format_entries:
            return

        # 1-based document comment order, as Review numbers them (table cells included).
        comment_order = revision_comment_order(self.doc)

        painter.save()
        # Word 2010 markup area: compact balloons sized to their text, each next to its
        # anchor line, pushed down past the one above and back up off the page bottom.
        balloon_x_px = page_rect.right() + 12.0 * self._zoom
        balloon_w_px = max(60.0, self._comment_gutter_px() - 24.0 * self._zoom) or (
            200.0 * self._zoom
        )
        pad_px = 3.0 * self._zoom
        header_font, header_fm = self._get_font_and_metrics("Tahoma", 7.5, bold=True)
        body_font, body_fm = self._get_font_and_metrics("Tahoma", 7.5)
        text_w_px = balloon_w_px - 2 * pad_px
        wrap_flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop) | int(
            Qt.TextFlag.TextWordWrap
        )

        entries: list[tuple[str, str, str, float, float, str]] = []
        body_heights: list[float] = []
        for cid_str, anchor_y_pt in placed_balloons:
            story = comments_dict[cid_str]
            num_val = comment_order.get(cid_str)
            if num_val is None:
                try:
                    num_val = int(cid_str) + 1
                except ValueError:
                    num_val = 1
            initials = story.initials or story.author or ""
            is_reply = bool(getattr(story, "parent_id", ""))
            head_text = f"Comment [{initials}{num_val}]{' (reply):' if is_reply else ':'}"
            body_text = " ".join(
                t
                for b in getattr(story, "blocks", [])
                if isinstance(b, Paragraph)
                and (t := "".join(r.text for r in b.runs if hasattr(r, "text")).strip())
            )
            head_h = header_fm.boundingRect(
                QRectF(0.0, 0.0, text_w_px, 1e6), wrap_flags, head_text
            ).height()
            body_h = (
                body_fm.boundingRect(
                    QRectF(0.0, 0.0, text_w_px, 1e6), wrap_flags, body_text
                ).height()
                if body_text
                else 0.0
            )
            body_heights.append(body_h)
            height = max(head_h, header_fm.height()) + 2 * pad_px
            anchor_px = page_rect.top() + self.pt_to_px(anchor_y_pt)
            entries.append(
                (cid_str, head_text, body_text, anchor_px, height, getattr(story, "author", ""))
            )
        for key, head_text, author, anchor_y_pt in format_entries:
            head_h = header_fm.boundingRect(
                QRectF(0.0, 0.0, text_w_px, 1e6), wrap_flags, head_text
            ).height()
            height = max(head_h, header_fm.height()) + 2 * pad_px
            anchor_px = page_rect.top() + self.pt_to_px(anchor_y_pt)
            body_heights.append(0.0)
            entries.append((key, head_text, "", anchor_px, height, author))
        # Too much text for the page: the long comments show their first lines only.
        gap_px = 2.0 * self._zoom
        page_area = QRectF(0.0, 0.0, text_w_px, 1e6)
        one, two = (body_fm.boundingRect(page_area, wrap_flags, t).height() for t in ("x", "x\nx"))
        shown = fit_balloon_texts(
            [e[4] for e in entries], body_heights, two - one, page_rect.height(), gap_px
        )
        order = sorted(range(len(entries)), key=lambda i: entries[i][3])
        cut = [shown[i] < body_heights[i] for i in order]
        entries = [(*entries[i][:4], entries[i][4] + shown[i], entries[i][5]) for i in order]

        tops = stack_balloons(
            [e[3] for e in entries],
            [e[4] for e in entries],
            page_rect.top(),
            page_rect.bottom(),
            gap_px,
        )

        for (key, head_text, body_text, anchor_y_px, height, author), top_px, is_cut in zip(
            entries, tops, cut, strict=True
        ):
            if key.startswith("fmt:"):  # the colour of the author's other changes (#985)
                stamp = RevisionStamp(author=author)
                border_col = QColor(revisions.author_color(stamp, self.doc))
            else:
                border_col = self._author_comment_color(author)
            bg_col = self._pale_tint(border_col)

            # Dashed connector from the anchor line in the right margin to the balloon
            connector_pen = QPen(border_col, 1.0, Qt.PenStyle.DashLine)
            painter.setPen(connector_pen)
            line_start_x = page_rect.right() - self.pt_to_px(10.0)
            line_y = anchor_y_px + 10.0 * self._zoom
            mid_y = top_px + min(height / 2.0, 8.0 * self._zoom)
            if abs(line_y - mid_y) > 2.0:
                elbow_x = page_rect.right() + 2.0
                painter.drawLine(QPointF(line_start_x, line_y), QPointF(elbow_x, line_y))
                painter.drawLine(QPointF(elbow_x, line_y), QPointF(elbow_x, mid_y))
                painter.drawLine(QPointF(elbow_x, mid_y), QPointF(balloon_x_px, mid_y))
            else:
                painter.drawLine(QPointF(line_start_x, mid_y), QPointF(balloon_x_px, mid_y))

            balloon_rect = QRectF(balloon_x_px, top_px, balloon_w_px, height)
            painter.setBrush(bg_col)
            painter.setPen(QPen(border_col, 1.0))
            painter.drawRoundedRect(balloon_rect, 4.0, 4.0)

            painter.setPen(QPen(QColor(0, 0, 0)))
            painter.setFont(header_font)
            head_rect = QRectF(
                balloon_rect.left() + pad_px, balloon_rect.top() + pad_px, text_w_px, 1e6
            )
            used = painter.boundingRect(head_rect, wrap_flags, head_text)
            painter.drawText(head_rect, wrap_flags, head_text)
            if body_text:
                painter.setFont(body_font)
                painter.drawText(
                    QRectF(
                        balloon_rect.left() + pad_px,
                        used.bottom(),
                        text_w_px,
                        max(0.0, balloon_rect.bottom() - pad_px - used.bottom()),
                    ),
                    wrap_flags,
                    body_text,
                )
            if is_cut:
                paint_overflow_pill(painter, balloon_rect, border_col, bg_col, self._zoom)

        painter.restore()

    def _paint_markup_area(self, painter: QPainter, page_rect: QRectF) -> None:
        """The pale strip beside the page on which Word 2010 lists the balloons (#1021)."""
        gutter = self._comment_gutter_px()
        if gutter > 0 and not getattr(self, "_printing", False):
            strip = QRectF(page_rect.right() + 1.0, page_rect.top(), gutter, page_rect.height())
            painter.fillRect(strip, COLOR_MARKUP_AREA)

    def _format_change_balloons(self, page: Page) -> list[tuple[str, str, str, float]]:
        """``(key, text, author, anchor y)`` for the formatting changes shown on ``page``."""
        from atboffice.modules.writer.layout import revisions

        if self.view_mode != ViewMode.PRINT or not revisions.shows_format_balloons(self.doc):
            return []
        out: list[tuple[str, str, str, float]] = []
        for para, anchor_y in self._page_paragraph_tops(page):
            group: list[Any] = []
            runs = list(getattr(para, "runs", []))
            for idx, item in enumerate([*runs, None]):
                chg = (
                    getattr(getattr(item, "r_pr", None), "chg", None) if item is not None else None
                )
                if chg is not None and getattr(item, "text", ""):
                    group.append(item)
                    continue
                if not group:
                    continue
                first = group[0]
                parts: list[str] = []
                for run in group:
                    for part in revisions.format_change_parts(run.r_pr.chg.old or {}, run.r_pr):
                        if part not in parts:
                            parts.append(part)
                text = safe_tr("带格式的")
                if parts:
                    text += ": " + safe_tr("字体") + ": " + ", ".join(safe_tr(x) for x in parts)
                out.append((f"fmt:{para.id}:{idx}", text, first.r_pr.chg.author or "", anchor_y))
                group = []
        return out

    def _paint_footnote_area(
        self,
        painter: QPainter,
        page_rect: QRectF,
        page: Page,
        fn_area: PageFootnoteArea,
    ) -> None:
        """Render the 2-inch footnote separator rule and footnote paragraph text."""
        if fn_area.rule_y is not None:
            self._paint_footnote_rule(painter, page_rect, page, fn_area)

        # Footnote paragraphs with the same text painting as the body (colours,
        # decorations, tabs, inline graphics) (#519), below the text of the separator (#1275)
        for frag in [*fn_area.separator_fragments, *fn_area.fragments]:
            frag_top = fn_area.y + frag.top
            tl = frag.table_layout
            if tl is not None:
                self._paint_table_layout(painter, page_rect, tl, page.body_left + tl.x, frag_top)
                continue
            for line in frag.lines:
                self._paint_line_portions(
                    painter,
                    page_rect,
                    line,
                    page.body_left + line.indent_left,
                    frag_top + line.top,
                    check_spell=False,
                )

    def _paint_footnote_rule(
        self, painter: QPainter, page_rect: QRectF, page: Page, fn_area: PageFootnoteArea
    ) -> None:
        """Word's own footnote separator, a rule 2 inches (144 pt) long."""
        sep_left = page.body_left
        first = next(iter(fn_area.fragments), None)
        if first is not None and first.lines and first.lines[0].is_rtl:
            # Over the start of the notes: at the right margin for right-to-left ones (#1199).
            sep_left += page.body_width - fn_area.separator_width
        sep_x = page_rect.left() + self.pt_to_px(sep_left)
        sep_y = page_rect.top() + self.pt_to_px(fn_area.y + (fn_area.rule_y or 0.0))
        sep_w = self.pt_to_px(fn_area.separator_width)

        sep_pen = QPen(QColor(0, 0, 0), max(0.75, self.pt_to_px(0.75)))
        painter.setPen(sep_pen)
        painter.drawLine(QPointF(sep_x, sep_y), QPointF(sep_x + sep_w, sep_y))

    def _turn_painter(self, painter: QPainter, origin: QPointF, frame: TurnedFrame) -> None:
        """Turn ``painter`` so what is drawn in a lying cell lands in ``frame`` (#1108).

        ``origin`` is where the page begins.
        """
        left = origin.x() + self.pt_to_px(frame.x)
        top = origin.y() + self.pt_to_px(frame.y)
        if frame.up:
            painter.translate(left, top + self.pt_to_px(frame.height))
            painter.rotate(-90.0)
        else:
            painter.translate(left + self.pt_to_px(frame.width), top)
            painter.rotate(90.0)
        painter.translate(-left, -top)

    def _paint_table_layout(
        self,
        painter: QPainter,
        page_rect: QRectF,
        tl: TableLayout,
        frag_x: float,
        frag_y: float,
    ) -> None:
        """Paint a table, and recursively its nested tables, at origin (frag_x, frag_y) in pt.

        Renders in three passes (shading -> cell content -> borders) so neighboring
        cell fills and text never clip or paint over table borders.
        """
        from atboffice.modules.writer.layout import revisions

        check_spell = not getattr(self, "_printing", False)

        # Precompute per-cell geometry once for all three passes.
        cell_entries: list[tuple[Any, Any, QRectF]] = []
        for rl in tl.rows:
            for cl in rl.cells:
                cell_x_px = page_rect.left() + self.pt_to_px(frag_x + cl.x)
                cell_y_px = page_rect.top() + self.pt_to_px(frag_y + cl.y)
                cell_w_px = self.pt_to_px(cl.width)
                cell_h_px = self.pt_to_px(cl.height)
                cell_entries.append((rl, cl, QRectF(cell_x_px, cell_y_px, cell_w_px, cell_h_px)))

        # Pass 1: Cell background shading. A floating table (w:tblpPr) is opaque: the
        # shading of paragraphs that wrap around it never shows through its cells (#763).
        tbl_pr = getattr(getattr(tl, "table", None), "tbl_pr", None)
        floating = (
            getattr(tbl_pr, "tblp", None) is not None
            and getattr(getattr(self, "doc", None), "background", None) is None
        )
        # Cells of one colour are filled as one path: filled one by one, two antialiased
        # edges meeting inside a pixel let the paper show through as a faint line (#928).
        fills: dict[int, QPainterPath] = {}
        for rl, cl, cell_rect in cell_entries:
            shd = getattr(cl, "shd", None)
            fill_val = shd.effective_fill() if shd is not None else None
            if not fill_val:
                fill_val = revisions.row_tint(self.doc, rl.row)
            if fill_val:
                color = QColor(fill_val if fill_val.startswith("#") else f"#{fill_val}")
            elif floating:
                color = QColor(COLOR_PAGE_PAPER)
            else:
                continue
            path = fills.get(color.rgba())
            if path is None:
                path = fills[color.rgba()] = QPainterPath()
                path.setFillRule(Qt.FillRule.WindingFill)
            path.addRect(cell_rect)
        for rgba, path in fills.items():
            painter.fillPath(path, QColor.fromRgba(rgba))

        # Pass 2: Cell text content and nested tables.
        for rl, cl, cell_rect in cell_entries:
            mar_l = getattr(cl, "mar_l", 5.4)
            mar_t = getattr(cl, "mar_t", 0.0)
            cell_inner_x = frag_x + cl.x + mar_l
            content_y = frag_y + cl.y + cl.content_offset_y + mar_t
            clip_cell = getattr(rl.row.tr_pr, "h_rule", "auto") == "exact"
            frame = turned_frame(cl, frag_x, frag_y)
            if clip_cell or frame is not None:
                painter.save()
                painter.setClipRect(cell_rect, Qt.ClipOperation.IntersectClip)
            if frame is not None:
                self._turn_painter(painter, page_rect.topLeft(), frame)
                # The cell lying on its side, for what is clipped to it.
                cell_rect = QRectF(cell_rect.topLeft(), cell_rect.size().transposed())
            was_upright = self._upright_cjk
            self._upright_cjk = keeps_letters_upright(cl.text_direction)

            for item, item_top in zip(cl.block_layouts, cl.block_tops):
                if isinstance(item, TableLayout):
                    # Nested table: recurse, clipped to the parent cell.
                    painter.save()
                    painter.setClipRect(cell_rect, Qt.ClipOperation.IntersectClip)
                    self._paint_table_layout(
                        painter, page_rect, item, cell_inner_x + item.x, content_y + item_top
                    )
                    painter.restore()
                    continue
                playout = item
                p_top = content_y + item_top + playout.effective_space_before
                for line in playout.lines:
                    self._paint_line_portions(
                        painter,
                        page_rect,
                        line,
                        cell_inner_x + line.indent_left,
                        p_top + line.top,
                        check_spell=check_spell,
                    )

            self._upright_cjk = was_upright
            if clip_cell or frame is not None:
                painter.restore()

        # Pass 3: Cell borders drawn on top of fills and text.
        for _rl, cl, cell_rect in cell_entries:
            bds = getattr(cl, "borders", {}) or {}
            has_explicit_borders = any(
                getattr(b, "val", "none") not in ("none", "nil", "hidden", "", None)
                for b in (*bds.values(), *(b for seg in cl.side_borders for b in seg[2:]))
            )
            if has_explicit_borders:
                ends = (bds.get("left"), bds.get("right"))
                span = (cell_rect.left(), cell_rect.right())
                top_p = self._get_border_pen(bds.get("top"), self._zoom)
                if top_p and not self._paint_compound_border(
                    painter, bds.get("top"), "top", cell_rect.top(), *span, ends
                ):
                    painter.setPen(top_p)
                    painter.drawLine(
                        QPointF(cell_rect.left(), cell_rect.top()),
                        QPointF(cell_rect.right(), cell_rect.top()),
                    )
                bot_p = self._get_border_pen(bds.get("bottom"), self._zoom)
                if bot_p and not self._paint_compound_border(
                    painter, bds.get("bottom"), "bottom", cell_rect.bottom(), *span, ends
                ):
                    painter.setPen(bot_p)
                    painter.drawLine(
                        QPointF(cell_rect.left(), cell_rect.bottom()),
                        QPointF(cell_rect.right(), cell_rect.bottom()),
                    )
                # A merged cell may have other sides in each row it spans (#1109).
                full = (0.0, cl.height, bds.get("left"), bds.get("right"))
                for top, bottom, *sides in cl.side_borders or [full]:
                    y1 = cell_rect.top() + self.pt_to_px(top)
                    y2 = cell_rect.top() + self.pt_to_px(min(bottom, cl.height))
                    if bottom >= cl.height:
                        y2 = cell_rect.bottom()
                    if y2 <= y1:
                        continue
                    ends = (
                        bds.get("top") if top <= 0 else None,
                        bds.get("bottom") if bottom >= cl.height else None,
                    )
                    for side, border, x in zip(("left", "right"), sides, span, strict=True):
                        side_p = self._get_border_pen(border, self._zoom)
                        if side_p and not self._paint_compound_border(
                            painter, border, side, x, y1, y2, ends
                        ):
                            painter.setPen(side_p)
                            painter.drawLine(QPointF(x, y1), QPointF(x, y2))
                tl2br_p = self._get_border_pen(bds.get("tl2br"), self._zoom)
                if tl2br_p:
                    painter.setPen(tl2br_p)
                    painter.drawLine(cell_rect.topLeft(), cell_rect.bottomRight())
                tr2bl_p = self._get_border_pen(bds.get("tr2bl"), self._zoom)
                if tr2bl_p:
                    painter.setPen(tr2bl_p)
                    painter.drawLine(cell_rect.topRight(), cell_rect.bottomLeft())
            elif getattr(self, "show_gridlines", False) and not getattr(self, "_printing", False):
                # Word draws nothing for a borderless cell; gridlines are an on-screen aid
                # shown only while View > Gridlines is on (#762).
                painter.setPen(QPen(QColor(160, 190, 230), 1.0, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(cell_rect)

    def _paint_hf_edit_overlay(self, painter: QPainter, page_rect: QRectF, page: Page) -> None:
        body = QRectF(
            page_rect.left(),
            page_rect.top() + self.pt_to_px(page.body_top),
            page_rect.width(),
            self.pt_to_px(page.height - page.body_top - page.body_bottom_gap),
        )
        painter.save()
        painter.fillRect(body, QColor(255, 255, 255, 150))
        pen = QPen(QColor(128, 128, 128), 1.0, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        left = page_rect.left() + self.pt_to_px(page.body_left)
        width = self.pt_to_px(page.body_width)
        if self.hf_edit_kind == "hdr":
            top = page_rect.top() + self.pt_to_px(float(getattr(page.section, "hdr", 36.0)))
            painter.drawRect(QRectF(left, top, width, max(0.0, body.top() - top)))
        else:
            bottom = page_rect.bottom() - self.pt_to_px(float(getattr(page.section, "ftr", 36.0)))
            painter.drawRect(QRectF(left, body.bottom(), width, max(0.0, bottom - body.bottom())))
        painter.restore()

    def _paint_float_selection(
        self, painter: QPainter, p_idx: int, page_rect: QRectF, page: Page
    ) -> None:
        from atboffice.modules.writer.views import float_edit

        drag = self._float_drag
        if drag is not None and drag.page_index == p_idx and drag.current is not None:
            angle = 0.0
            if getattr(drag.item, "float_pr", None) is not None:
                angle = float(getattr(drag.item, "rotation", 0.0) or 0.0)
            float_edit.paint_selection(
                painter,
                page_rect,
                self.pt_to_px,
                float_edit.preview_box(drag),
                dashed=True,
                angle=angle,
            )
        drawing = self.shape_draw_rect()
        if drawing is not None and drawing[0] == p_idx:
            r = drawing[1]
            box = (r.x(), r.y(), r.width(), r.height())
            float_edit.paint_selection(painter, page_rect, self.pt_to_px, box, dashed=True)
        marquee = self._marquee
        if marquee is not None and marquee[0] == p_idx:
            float_edit.paint_marquee(
                painter, page_rect, self.pt_to_px, QRectF(marquee[1], marquee[2])
            )
        editing_points = wrap_points.paint(self, painter, p_idx, page_rect)
        for i, (sel_page, fb) in enumerate(self._selected_boxes()):
            if sel_page != p_idx or (i == 0 and editing_points):
                continue
            box, angle = float_edit.selection_frame(fb)
            # Handles follow the rotation; only floating objects can be turned (#568).
            float_edit.paint_selection(
                painter,
                page_rect,
                self.pt_to_px,
                box,
                rotate=i == 0 and getattr(fb.item, "float_pr", None) is not None,
                crop=i == 0 and self.crop_mode,
                angle=angle,
            )
        hf_story = self.controller.hf_story()
        hf_frame = self.controller.hf_frame(hf_story) if hf_story is not None else None
        if hf_frame is not None and hf_frame[0] == p_idx:
            self._paint_lines_selection(
                painter,
                page_rect,
                self.controller.hf_lines(page, hf_frame[1]),
                self.controller.hf_frames(page, hf_frame[1]),
            )
        owner = self.controller.drawing_owner()
        frame = self.controller.drawing_frame(owner) if owner is not None else None
        if frame is not None and frame[0] == p_idx:
            fb = frame[1]
            self._paint_drawing_selection(painter, page_rect, owner, fb)
            float_edit.paint_selection(
                painter, page_rect, self.pt_to_px, (fb.x, fb.y, fb.w, fb.h), dashed=True
            )

    def _paint_drawing_selection(
        self, painter: QPainter, page_rect: QRectF, owner: Any, fb: FloatBox
    ) -> None:
        """Highlight the selected text inside the shape whose story is being edited."""
        self._paint_lines_selection(painter, page_rect, self.controller.drawing_lines(owner, fb))

    def _paint_lines_selection(
        self,
        painter: QPainter,
        page_rect: QRectF,
        lines: Any,
        frames: dict[int, TurnedFrame] | None = None,
    ) -> None:
        """Highlight the selection over ``(paragraph, line, left, top)`` laid-out lines.

        ``frames`` are the turned table cells among them, by paragraph id.
        """
        sel = self.controller.selection
        if sel.is_collapsed:
            return
        start, end = sel.ordered_range(self.doc)
        inf_s = info(self.doc, start.para_id)
        inf_e = info(self.doc, end.para_id)
        if not inf_s or not inf_e:
            return
        for para, line, x0, y in lines:
            frame = (frames or {}).get(para.id)
            if frame is not None:
                painter.save()
                self._turn_painter(painter, page_rect.topLeft(), frame)
            self._paint_para_selection_lines(
                painter,
                page_rect,
                para,
                [line],
                x0 - line.indent_left,
                y - line.top,
                inf_s["p"]._o,
                inf_e["p"]._o,
                start.offset,
                end.offset,
                inf_s.get("story"),
            )
            if frame is not None:
                painter.restore()


def stack_balloons(
    anchors: list[float], heights: list[float], top: float, bottom: float, gap: float
) -> list[float]:
    """Top edge of each comment balloon, kept in order, apart and inside ``top..bottom``.

    Each balloon starts at its anchor and is pushed below the one above (Word's markup
    area); the column is then pushed back up so the last one ends at ``bottom``. When the
    balloons are taller than the page together they start at ``top`` and run past
    ``bottom`` rather than overlap.
    """
    out: list[float] = []
    prev_bottom = top - gap
    for anchor, h in zip(anchors, heights, strict=True):
        y = max(anchor, prev_bottom + gap, top)
        out.append(y)
        prev_bottom = y + h
    limit = bottom
    for i in range(len(out) - 1, -1, -1):
        if out[i] + heights[i] > limit:
            out[i] = limit - heights[i]
        limit = out[i] - gap
    # Too many to fit: restore order from the top instead of running above the page
    prev_bottom = top - gap
    for i, h in enumerate(heights):
        if out[i] < prev_bottom + gap:
            out[i] = prev_bottom + gap
        prev_bottom = out[i] + h
    return out
