# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""High-fidelity GDI metafile playback engine targeting PySide6 QPainter."""

from __future__ import annotations

import logging
import math

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

from .constants import (
    AC_SRC_ALPHA,
    RGN_AND,
    RGN_COPY,
    RGN_DIFF,
    RGN_OR,
    RGN_XOR,
    ROP_BLACKNESS,
    ROP_PATCOPY,
    ROP_SRCAND,
    ROP_SRCINVERT,
    ROP_SRCPAINT,
    ROP_WHITENESS,
)
from .dib import compose_mask_paint, compose_mask_xor
from .state import GdiBrush, GdiPen, GdiState, gdi_color_to_qcolor

logger = logging.getLogger(__name__)


class MetafilePlayer:
    """Plays WMF and EMF vector graphics commands onto a PySide6 QPainter."""

    def __init__(
        self,
        painter: QPainter | None = None,
        target_rect: QRectF | None = None,
    ) -> None:
        self.painter = painter
        self.target_rect = target_rect or QRectF(0, 0, 1000, 1000)
        self.state = GdiState()
        self.stack: list[GdiState] = []
        self.path: QPainterPath | None = None
        self.last_path: QPainterPath | None = None
        self._wmf_mode = False
        self._wmf_bbox = [0, 0, 1000, 1000]
        self._emf_fr = [0.0, 0.0, 1000.0, 1000.0]
        self._pending_mask: dict | None = None

    @property
    def in_path(self) -> bool:
        """Whether the player is currently recording commands into a path bracket."""
        return self.path is not None

    def setup_wmf_mapping(self, bbox: list[int]) -> None:
        """Set up coordinate mapping for 16-bit WMF."""
        self._wmf_mode = True
        self._wmf_bbox = list(bbox)
        self.state = GdiState()
        self.stack.clear()
        self.path = None
        self.last_path = None
        self._pending_mask = None

    def setup_emf_mapping(self, fr: list[float]) -> None:
        """Set up coordinate mapping for 32-bit EMF."""
        self._wmf_mode = False
        self._emf_fr = list(fr)
        self.state = GdiState()
        self.stack.clear()
        self.path = None
        self.last_path = None
        self._pending_mask = None

    # ---------- Coordinate transforms ----------

    def pt(self, x: float, y: float) -> tuple[float, float]:
        """Convert logical GDI coordinates (x, y) to canvas pixel coordinates."""
        s = self.state
        tr = self.target_rect

        if self._wmf_mode:
            bbox = self._wmf_bbox
            bw = (bbox[2] - bbox[0]) or 1.0
            bh = (bbox[3] - bbox[1]) or 1.0

            if s.we is not None:
                we_x = s.we[0] or 1.0
                we_y = s.we[1] or 1.0
                big_x = bbox[0] + ((x - s.wo[0]) * bw) / we_x
                big_y = bbox[1] + ((y - s.wo[1]) * bh) / we_y
            else:
                big_x = x
                big_y = y

            cx = tr.left() + ((big_x - bbox[0]) * tr.width()) / bw
            cy = tr.top() + ((big_y - bbox[1]) * tr.height()) / bh
            return cx, cy

        # EMF mapping
        xf = s.xf
        big_x = xf[0] * x + xf[2] * y + xf[4]
        big_y = xf[1] * x + xf[3] * y + xf[5]

        if s.we is not None and s.map_mode >= 7:
            ve = s.ve or s.we
            we_x = s.we[0] or 1.0
            we_y = s.we[1] or 1.0
            dx = ((big_x - s.wo[0]) * ve[0]) / we_x + s.vo[0]
            dy = ((big_y - s.wo[1]) * ve[1]) / we_y + s.vo[1]
        else:
            dx = big_x - s.wo[0] + s.vo[0]
            dy = big_y - s.wo[1] + s.vo[1]

        fr = self._emf_fr
        fw = (fr[2] - fr[0]) or 1.0
        fh = (fr[3] - fr[1]) or 1.0

        cx = tr.left() + ((dx - fr[0]) * tr.width()) / fw
        cy = tr.top() + ((dy - fr[1]) * tr.height()) / fh
        return cx, cy

    def dev_pt(self, dx: float, dy: float) -> tuple[float, float]:
        """Convert EMF device coordinates to canvas pixel coordinates."""
        tr = self.target_rect
        fr = self._emf_fr
        fw = (fr[2] - fr[0]) or 1.0
        fh = (fr[3] - fr[1]) or 1.0
        cx = tr.left() + ((dx - fr[0]) * tr.width()) / fw
        cy = tr.top() + ((dy - fr[1]) * tr.height()) / fh
        return cx, cy

    def scale_factor(self) -> tuple[float, float]:
        """Compute horizontal and vertical scaling factors from logical units to canvas pixels."""
        p0 = self.pt(0.0, 0.0)
        p1 = self.pt(1000.0, 1000.0)
        sx = abs(p1[0] - p0[0]) / 1000.0
        sy = abs(p1[1] - p0[1]) / 1000.0
        return max(sx, 1e-6), max(sy, 1e-6)

    # ---------- Styling helpers ----------

    def is_pen_on(self) -> bool:
        p = self.state.pen
        return p is not None and (p.style & 0xF) != 5

    def is_brush_on(self) -> bool:
        b = self.state.brush
        return b is not None and b.style != 1

    def make_qpen(self) -> QPen:
        p = self.state.pen
        sx, sy = self.scale_factor()
        color = gdi_color_to_qcolor(p.color)
        lw = max(1.0, (p.w or 0) * (sx + sy) / 2.0)

        st = p.style & 0xF
        pen_style = Qt.PenStyle.SolidLine
        if st == 1:
            pen_style = Qt.PenStyle.DashLine
        elif st == 2:
            pen_style = Qt.PenStyle.DotLine
        elif st == 3:
            pen_style = Qt.PenStyle.DashDotLine
        elif st == 4:
            pen_style = Qt.PenStyle.DashDotDotLine
        elif st == 5:
            pen_style = Qt.PenStyle.NoPen

        cap_raw = (p.style >> 8) & 0xF
        cap = Qt.PenCapStyle.RoundCap
        if cap_raw == 1:
            cap = Qt.PenCapStyle.SquareCap
        elif cap_raw == 2:
            cap = Qt.PenCapStyle.FlatCap

        join_raw = (p.style >> 12) & 0xF
        join = Qt.PenJoinStyle.RoundJoin
        if join_raw == 1:
            join = Qt.PenJoinStyle.BevelJoin
        elif join_raw == 2:
            join = Qt.PenJoinStyle.MiterJoin

        pen = QPen(color, lw, pen_style, cap, join)
        return pen

    def make_qbrush(self) -> QBrush:
        b = self.state.brush
        if b.style == 2:  # HATCHED
            hatch_styles = [
                Qt.BrushStyle.HorPattern,
                Qt.BrushStyle.VerPattern,
                Qt.BrushStyle.FDiagPattern,
                Qt.BrushStyle.BDiagPattern,
                Qt.BrushStyle.CrossPattern,
                Qt.BrushStyle.DiagCrossPattern,
            ]
            if b.hatch is not None:
                style = hatch_styles[b.hatch % len(hatch_styles)]
            else:
                style = Qt.BrushStyle.HorPattern
            return QBrush(gdi_color_to_qcolor(b.color), style)
        elif b.style in (3, 5, 6) and b.pat is not None:
            if isinstance(b.pat, QImage):
                return QBrush(b.pat)
        elif b.style == 1:
            return QBrush(Qt.BrushStyle.NoBrush)

        return QBrush(gdi_color_to_qcolor(b.color))

    # ---------- State Management ----------

    def save(self) -> None:
        self.stack.append(self.state.clone())
        if self.painter:
            self.painter.save()

    def restore(self, count: int = 1) -> None:
        if count == 0 or not self.stack:
            return
        if count < 0:
            pops = -count
            if pops > len(self.stack):
                return
        else:
            if count > len(self.stack):
                return
            pops = len(self.stack) - count + 1

        st: GdiState | None = None
        while pops > 0 and self.stack:
            st = self.stack.pop()
            if self.painter:
                self.painter.restore()
            pops -= 1
        if st is not None:
            self.state = st

    def _apply_clip(self, painter: QPainter) -> None:
        if self.state.clip is not None:
            painter.setClipPath(self.state.clip)

    def combine_clip(self, region: QPainterPath, mode: int = RGN_COPY) -> None:
        """Combine `region` (in canvas pixel coordinates) into the active DC clip path."""
        s = self.state
        if mode == RGN_COPY:
            s.clip = QPainterPath(region)
        elif mode == RGN_AND:
            s.clip = s.clip.intersected(region) if s.clip is not None else QPainterPath(region)
        elif mode == RGN_OR:
            s.clip = s.clip.united(region) if s.clip is not None else QPainterPath(region)
        elif mode == RGN_XOR:
            if s.clip is not None:
                s.clip = s.clip.united(region).subtracted(s.clip.intersected(region))
            else:
                s.clip = QPainterPath(region)
        elif mode == RGN_DIFF:
            if s.clip is None:
                base = QPainterPath()
                base.addRect(self.target_rect)
                s.clip = base.subtracted(region)
            else:
                s.clip = s.clip.subtracted(region)

    def intersect_clip(self, left: float, top: float, right: float, bottom: float) -> None:
        p0 = self.pt(left, top)
        p1 = self.pt(right, bottom)
        region = QPainterPath()
        region.addRect(
            QRectF(min(p0[0], p1[0]), min(p0[1], p1[1]), abs(p1[0] - p0[0]), abs(p1[1] - p0[1]))
        )
        self.combine_clip(region, RGN_AND)

    def exclude_clip_rect(self, left: float, top: float, right: float, bottom: float) -> None:
        """Exclude the logical rectangle from the active DC clip region (RGN_DIFF)."""
        p0 = self.pt(left, top)
        p1 = self.pt(right, bottom)
        region = QPainterPath()
        region.addRect(
            QRectF(min(p0[0], p1[0]), min(p0[1], p1[1]), abs(p1[0] - p0[0]), abs(p1[1] - p0[1]))
        )
        self.combine_clip(region, RGN_DIFF)

    def select_clip_path(self, mode: int) -> None:
        """Select the current bracketed/closed path as the DC clipping region."""
        target = self.path or self.last_path
        if target is not None:
            fill_rule = Qt.FillRule.OddEvenFill if self.state.fill == 1 else Qt.FillRule.WindingFill
            region = QPainterPath(target)
            region.setFillRule(fill_rule)
            self.combine_clip(region, mode)
            self.path = None
            self.last_path = None
        elif mode in (0, RGN_COPY):
            self.state.clip = None

    def ext_select_clip_rgn(
        self, rects_dev: list[tuple[float, float, float, float]], mode: int = RGN_COPY
    ) -> None:
        """Apply an EMR_EXTSELECTCLIPRGN region defined by device-space rectangles."""
        if not rects_dev:
            if mode == RGN_COPY:
                self.state.clip = None
            return
        region = QPainterPath()
        for left, top, right, bottom in rects_dev:
            p0 = self.dev_pt(left, top)
            p1 = self.dev_pt(right, bottom)
            region.addRect(
                QRectF(
                    min(p0[0], p1[0]),
                    min(p0[1], p1[1]),
                    abs(p1[0] - p0[0]),
                    abs(p1[1] - p0[1]),
                )
            )
        self.combine_clip(region, mode)

    # ---------- Path Operations ----------

    def begin_path(self) -> None:
        self.path = QPainterPath()

    def end_path(self) -> None:
        self.last_path = self.path
        self.path = None

    def close_figure(self) -> None:
        if self.path is not None:
            self.path.closeSubpath()

    def abort_path(self) -> None:
        self.path = None
        self.last_path = None

    def path_move_to(self, x: float, y: float) -> None:
        if self.path is not None:
            px, py = self.pt(x, y)
            self.path.moveTo(px, py)

    def path_line_to(self, x: float, y: float) -> None:
        if self.path is not None:
            px, py = self.pt(x, y)
            self.path.lineTo(px, py)

    def fill_path(self, mode: str = "both") -> None:
        target_path = self.path or self.last_path
        self.path = None
        self.last_path = None
        if target_path is None or not self.painter:
            return

        fill_rule = Qt.FillRule.OddEvenFill if self.state.fill == 1 else Qt.FillRule.WindingFill
        target_path.setFillRule(fill_rule)

        self._render_path(target_path, fill_it=(mode != "stroke"), stroke_it=(mode != "fill"))

    # ---------- Drawing Primitives ----------

    def _render_path(
        self, path: QPainterPath, fill_it: bool = True, stroke_it: bool = True
    ) -> None:
        if not self.painter:
            return

        p = self.painter
        p.save()

        # Apply clipping if present
        self._apply_clip(p)

        if fill_it and self.is_brush_on():
            p.setBrush(self.make_qbrush())
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPath(path)

        if stroke_it and self.is_pen_on():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(self.make_qpen())
            p.drawPath(path)

        p.restore()

    def draw_rect(
        self,
        left: float,
        top: float,
        right: float,
        bottom: float,
        rx: float | None = None,
        ry: float | None = None,
    ) -> None:
        p0 = self.pt(left, top)
        p1 = self.pt(right, bottom)
        x = min(p0[0], p1[0])
        y = min(p0[1], p1[1])
        w = abs(p1[0] - p0[0])
        h = abs(p1[1] - p0[1])

        path = QPainterPath()
        if rx and ry and rx > 0 and ry > 0:
            sx, sy = self.scale_factor()
            cx = min(w / 2.0, (rx * sx) / 2.0)
            cy = min(h / 2.0, (ry * sy) / 2.0)
            path.addRoundedRect(QRectF(x, y, w, h), cx, cy)
        else:
            path.addRect(QRectF(x, y, w, h))

        if self.in_path:
            self.path.addPath(path)
        else:
            self._render_path(path, fill_it=True, stroke_it=True)

    def draw_ellipse(self, left: float, top: float, right: float, bottom: float) -> None:
        p0 = self.pt(left, top)
        p1 = self.pt(right, bottom)
        x = min(p0[0], p1[0])
        y = min(p0[1], p1[1])
        w = abs(p1[0] - p0[0])
        h = abs(p1[1] - p0[1])

        path = QPainterPath()
        path.addEllipse(QRectF(x, y, w, h))

        if self.in_path:
            self.path.addPath(path)
        else:
            self._render_path(path, fill_it=True, stroke_it=True)

    def draw_poly(self, pts: list[list[float]], closed: bool = True) -> None:
        if len(pts) < 2:
            return

        canvas_pts = [self.pt(p[0], p[1]) for p in pts]
        path = QPainterPath()
        path.moveTo(QPointF(canvas_pts[0][0], canvas_pts[0][1]))
        for i in range(1, len(canvas_pts)):
            path.lineTo(QPointF(canvas_pts[i][0], canvas_pts[i][1]))
        if closed:
            path.closeSubpath()

        if self.in_path:
            self.path.addPath(path)
        else:
            self._render_path(path, fill_it=closed, stroke_it=True)

    def draw_poly_poly(self, polys: list[list[list[float]]], closed: bool = True) -> None:
        valid_polys = [p for p in polys if len(p) > 1]
        if not valid_polys:
            return

        path = QPainterPath()
        for poly in valid_polys:
            cpts = [self.pt(pt[0], pt[1]) for pt in poly]
            path.moveTo(QPointF(cpts[0][0], cpts[0][1]))
            for i in range(1, len(cpts)):
                path.lineTo(QPointF(cpts[i][0], cpts[i][1]))
            if closed:
                path.closeSubpath()

        if self.in_path:
            self.path.addPath(path)
        else:
            self._render_path(path, fill_it=closed, stroke_it=True)

    def draw_bezier(self, pts: list[list[float]], from_current: bool = False) -> None:
        all_pts = [[self.state.x, self.state.y]] + pts if from_current else pts
        if len(all_pts) < 4:
            return

        cpts = [self.pt(p[0], p[1]) for p in all_pts]
        # PolyBezierTo in a path goes on with its outline; a new one would not close with it.
        joined = from_current and self.in_path and self.path is not None
        path = self.path if joined and self.path is not None else QPainterPath()
        if not joined or path.elementCount() == 0:
            path.moveTo(QPointF(cpts[0][0], cpts[0][1]))

        i = 1
        while i + 2 < len(cpts):
            path.cubicTo(
                QPointF(cpts[i][0], cpts[i][1]),
                QPointF(cpts[i + 1][0], cpts[i + 1][1]),
                QPointF(cpts[i + 2][0], cpts[i + 2][1]),
            )
            i += 3

        last = all_pts[-1]
        self.state.x = last[0]
        self.state.y = last[1]

        if joined:
            return
        if self.in_path:
            self.path.addPath(path)
        else:
            self._render_path(path, fill_it=False, stroke_it=True)

    def draw_arc(
        self,
        left: float,
        top: float,
        right: float,
        bottom: float,
        xs: float,
        ys: float,
        xe: float,
        ye: float,
        kind: str = "arc",
    ) -> None:
        p0 = self.pt(left, top)
        p1 = self.pt(right, bottom)
        s0 = self.pt(xs, ys)
        e0 = self.pt(xe, ye)

        cx = (p0[0] + p1[0]) / 2.0
        cy = (p0[1] + p1[1]) / 2.0
        rx = abs(p1[0] - p0[0]) / 2.0
        ry = abs(p1[1] - p0[1]) / 2.0
        if rx <= 0 or ry <= 0:
            return

        a0 = math.atan2((s0[1] - cy) / ry, (s0[0] - cx) / rx)
        a1 = math.atan2((e0[1] - cy) / ry, (e0[0] - cx) / rx)

        start_deg = -math.degrees(a0)
        end_deg = -math.degrees(a1)
        sweep_deg = (end_deg - start_deg) % 360.0
        if sweep_deg == 0 and a0 != a1:
            sweep_deg = 360.0

        rect = QRectF(cx - rx, cy - ry, rx * 2.0, ry * 2.0)
        path = QPainterPath()

        if kind == "pie":
            path.moveTo(QPointF(cx, cy))
            path.arcTo(rect, start_deg, sweep_deg)
            path.closeSubpath()
        elif kind == "chord":
            path.arcMoveTo(rect, start_deg)
            path.arcTo(rect, start_deg, sweep_deg)
            path.closeSubpath()
        else:
            path.arcMoveTo(rect, start_deg)
            path.arcTo(rect, start_deg, sweep_deg)

        if self.in_path:
            self.path.addPath(path)
        else:
            self._render_path(path, fill_it=(kind != "arc"), stroke_it=True)

    def draw_text(
        self,
        x: float,
        y: float,
        txt: str,
        dxs: list[int] | None = None,
    ) -> None:
        if not txt or not self.painter:
            return

        p = self.painter
        s = self.state
        f = s.font
        sx, sy = self.scale_factor()

        size = max(1.0, abs(f.h or 12) * sy * (0.82 if f.h > 0 else 1.0))
        weight = QFont.Weight.Bold if f.w >= 600 else QFont.Weight.Normal
        font = QFont(f.face or "Arial")
        font.setPixelSize(max(1, round(size)))
        font.setWeight(weight)
        font.setItalic(f.i)

        p.save()
        self._apply_clip(p)

        p.setFont(font)
        p.setPen(gdi_color_to_qcolor(s.text))

        fm = QFontMetricsF(font)
        total_w = (
            sum(dx * sx for dx in dxs)
            if (dxs and len(dxs) == len(txt))
            else fm.horizontalAdvance(txt)
        )

        use_cp = bool(s.align & 1)
        pt_x, pt_y = (s.x, s.y) if use_cp else (x, y)
        cx, cy = self.pt(pt_x, pt_y)

        p.translate(cx, cy)
        if f.esc:
            p.rotate(-f.esc / 10.0)

        # GDI Text Alignment:
        # TA_LEFT=0, TA_RIGHT=2, TA_CENTER=6; TA_TOP=0, TA_BOTTOM=8, TA_BASELINE=24
        ha = s.align & 6
        va = s.align & 24

        if ha == 6:
            ox = -total_w / 2.0
        elif ha == 2:
            ox = -total_w
        else:
            ox = 0.0

        if va == 24:
            oy = 0.0
        elif va == 8:
            oy = -fm.descent()
        else:
            oy = fm.ascent()

        if s.bk_mode == 2 and total_w > 0:
            p.fillRect(
                QRectF(ox, oy - fm.ascent(), total_w, fm.height()),
                gdi_color_to_qcolor(s.bk),
            )

        if dxs and len(dxs) == len(txt):
            cur_x = ox
            for char, dx in zip(txt, dxs):
                p.drawText(QPointF(cur_x, oy), char)
                cur_x += dx * sx
        else:
            p.drawText(QPointF(ox, oy), txt)

        p.restore()

        if use_cp:
            if ha == 2:
                s.x -= total_w / sx
            elif ha == 0:
                s.x += total_w / sx

    def draw_blit(
        self,
        img: QImage | None,
        sx: int,
        sy: int,
        sw: int,
        sh: int,
        dx: int,
        dy: int,
        dw: int,
        dh: int,
        rop: int,
    ) -> None:
        if img is None:
            return

        key = (dx, dy, dw, dh)
        if rop == ROP_SRCAND:
            self._pending_mask = {
                "img": img,
                "sx": sx,
                "sy": sy,
                "sw": sw,
                "sh": sh,
                "key": key,
            }
            return

        if rop == ROP_SRCINVERT and self._pending_mask and self._pending_mask["key"] == key:
            m = self._pending_mask
            self._pending_mask = None
            composed = compose_mask_xor(m["img"], img, sw, sh, m["sw"], m["sh"])
            self._paint_image(composed, 0, 0, composed.width(), composed.height(), dx, dy, dw, dh)
            return

        if rop == ROP_SRCPAINT and self._pending_mask and self._pending_mask["key"] == key:
            # Icons: the mask clears their pixels, then the sprite is ORed in (#1225).
            m = self._pending_mask
            self._pending_mask = None
            composed = compose_mask_paint(
                m["img"],
                img,
                (m["sx"], m["sy"], m["sw"], m["sh"]),
                (sx, sy, sw, sh),
            )
            self._paint_image(composed, 0, 0, composed.width(), composed.height(), dx, dy, dw, dh)
            return

        self._pending_mask = None
        self._paint_image(img, sx, sy, sw, sh, dx, dy, dw, dh)

    def _paint_image(
        self,
        img: QImage,
        sx: int,
        sy: int,
        sw: int,
        sh: int,
        dx: int,
        dy: int,
        dw: int,
        dh: int,
    ) -> None:
        if not self.painter:
            return

        p0 = self.pt(dx, dy)
        p1 = self.pt(dx + dw, dy + dh)
        x = min(p0[0], p1[0])
        y = min(p0[1], p1[1])
        w = abs(p1[0] - p0[0])
        h = abs(p1[1] - p0[1])

        p = self.painter
        p.save()
        self._apply_clip(p)

        src_rect = QRectF(
            max(0, sx),
            max(0, sy),
            max(1, abs(sw) or img.width()),
            max(1, abs(sh) or img.height()),
        )
        p.drawImage(QRectF(x, y, w, h), img, src_rect)
        p.restore()

    def draw_alpha_blend(
        self,
        img: QImage | None,
        sx: int,
        sy: int,
        sw: int,
        sh: int,
        dx: int,
        dy: int,
        dw: int,
        dh: int,
        const_alpha: int = 255,
        alpha_format: int = 0,
    ) -> None:
        """Render an EMR_ALPHABLEND bitmap with constant and/or per-pixel alpha."""
        if img is None or not self.painter or dw == 0 or dh == 0 or sw == 0 or sh == 0:
            return
        src_img = (
            img
            if (alpha_format & AC_SRC_ALPHA)
            else img.convertToFormat(QImage.Format.Format_RGB32)
        )
        p0 = self.pt(dx, dy)
        p1 = self.pt(dx + dw, dy + dh)
        dst_rect = QRectF(
            min(p0[0], p1[0]),
            min(p0[1], p1[1]),
            abs(p1[0] - p0[0]),
            abs(p1[1] - p0[1]),
        )
        src_rect = QRectF(
            max(0, sx),
            max(0, sy),
            max(1, abs(sw) or src_img.width()),
            max(1, abs(sh) or src_img.height()),
        )
        p = self.painter
        p.save()
        self._apply_clip(p)
        p.setOpacity(max(0.0, min(1.0, const_alpha / 255.0)))
        p.drawImage(dst_rect, src_img, src_rect)
        p.restore()

    def draw_gradient_fill(
        self,
        vertices: list[tuple[float, float, int, int, int, int]],
        primitives: list[tuple[int, ...]],
        mode: int,
    ) -> None:
        """Render EMR_GRADIENTFILL rectangles (H/V) and Gouraud-shaded triangles."""
        if not self.painter or not vertices or not primitives:
            return
        all_zero_alpha = all(v[5] == 0 for v in vertices)

        def v_color(v: tuple[float, float, int, int, int, int]) -> QColor:
            return QColor(v[2], v[3], v[4], 255 if all_zero_alpha else v[5])

        p = self.painter
        p.save()
        self._apply_clip(p)
        p.setPen(Qt.PenStyle.NoPen)

        if mode in (0, 1):
            for prim in primitives:
                if len(prim) < 2:
                    continue
                i0, i1 = prim[0], prim[1]
                if not (0 <= i0 < len(vertices) and 0 <= i1 < len(vertices)):
                    continue
                v0, v1 = vertices[i0], vertices[i1]
                p0 = self.pt(v0[0], v0[1])
                p1 = self.pt(v1[0], v1[1])
                rect = QRectF(
                    min(p0[0], p1[0]),
                    min(p0[1], p1[1]),
                    abs(p1[0] - p0[0]),
                    abs(p1[1] - p0[1]),
                )
                if rect.isEmpty():
                    continue
                if mode == 0:
                    grad = QLinearGradient(p0[0], rect.top(), p1[0], rect.top())
                else:
                    grad = QLinearGradient(rect.left(), p0[1], rect.left(), p1[1])
                grad.setColorAt(0.0, v_color(v0))
                grad.setColorAt(1.0, v_color(v1))
                p.fillRect(rect, QBrush(grad))
        elif mode == 2:
            for prim in primitives:
                if len(prim) < 3:
                    continue
                i0, i1, i2 = prim[0], prim[1], prim[2]
                if not (
                    0 <= i0 < len(vertices) and 0 <= i1 < len(vertices) and 0 <= i2 < len(vertices)
                ):
                    continue
                va, vb, vc = vertices[i0], vertices[i1], vertices[i2]
                pa = self.pt(va[0], va[1])
                pb = self.pt(vb[0], vb[1])
                pc = self.pt(vc[0], vc[1])
                denom = (pb[1] - pc[1]) * (pa[0] - pc[0]) + (pc[0] - pb[0]) * (pa[1] - pc[1])
                if abs(denom) < 1e-6:
                    continue
                ca, cb, cc = v_color(va), v_color(vb), v_color(vc)
                xs = (pa[0], pb[0], pc[0])
                ys = (pa[1], pb[1], pc[1])
                bbox = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
                if bbox.isEmpty():
                    continue
                gw, gh = 64, 64
                tri_img = QImage(gw, gh, QImage.Format.Format_RGBA8888)
                buf = bytearray(gw * gh * 4)
                for row in range(gh):
                    py = bbox.top() + ((row + 0.5) / gh) * bbox.height()
                    for col in range(gw):
                        px = bbox.left() + ((col + 0.5) / gw) * bbox.width()
                        w0 = (
                            (pb[1] - pc[1]) * (px - pc[0]) + (pc[0] - pb[0]) * (py - pc[1])
                        ) / denom
                        w1 = (
                            (pc[1] - pa[1]) * (px - pc[0]) + (pa[0] - pc[0]) * (py - pc[1])
                        ) / denom
                        w2 = 1.0 - w0 - w1
                        w0c = max(0.0, min(1.0, w0))
                        w1c = max(0.0, min(1.0, w1))
                        w2c = max(0.0, min(1.0, w2))
                        wsum = (w0c + w1c + w2c) or 1.0
                        w0n, w1n, w2n = w0c / wsum, w1c / wsum, w2c / wsum
                        o = (row * gw + col) * 4
                        buf[o] = min(
                            255, max(0, round(ca.red() * w0n + cb.red() * w1n + cc.red() * w2n))
                        )
                        buf[o + 1] = min(
                            255,
                            max(0, round(ca.green() * w0n + cb.green() * w1n + cc.green() * w2n)),
                        )
                        buf[o + 2] = min(
                            255, max(0, round(ca.blue() * w0n + cb.blue() * w1n + cc.blue() * w2n))
                        )
                        buf[o + 3] = min(
                            255,
                            max(0, round(ca.alpha() * w0n + cb.alpha() * w1n + cc.alpha() * w2n)),
                        )
                tri_img = QImage(bytes(buf), gw, gh, gw * 4, QImage.Format.Format_RGBA8888).copy()
                tri_path = QPainterPath()
                tri_path.addPolygon(
                    QPolygonF([QPointF(pa[0], pa[1]), QPointF(pb[0], pb[1]), QPointF(pc[0], pc[1])])
                )
                tri_path.closeSubpath()
                p.save()
                p.setClipPath(tri_path, Qt.ClipOperation.IntersectClip)
                p.drawImage(bbox, tri_img)
                p.restore()

        p.restore()

    def fill_opaque_rect(self, left: float, top: float, right: float, bottom: float) -> None:
        """ExtTextOut's ETO_OPAQUE: fill the rectangle with the background colour.

        Form controls use it with no characters to paint their background.
        """
        keep_pen = self.state.pen
        keep_brush = self.state.brush
        self.state.brush = GdiBrush("brush", 0, self.state.bk)
        self.state.pen = GdiPen("pen", 5)  # NULL_PEN
        try:
            self.draw_rect(left, top, right, bottom)
        finally:
            self.state.pen = keep_pen
            self.state.brush = keep_brush

    def pat_blt(self, rop: int, x: float, y: float, w: float, h: float) -> None:
        keep_pen = self.state.pen
        keep_brush = self.state.brush

        if rop == ROP_PATCOPY:
            pass
        elif rop == ROP_WHITENESS:
            self.state.brush = GdiBrush("brush", 0, 0xFFFFFF)
        elif rop == ROP_BLACKNESS:
            self.state.brush = GdiBrush("brush", 0, 0x000000)
        else:
            return

        self.state.pen = GdiPen("pen", 5)  # NULL_PEN
        self.draw_rect(x, y, x + w, y + h)
        self.state.pen = keep_pen
        self.state.brush = keep_brush

    # ---------- High-Level Playback & Rendering API ----------

    def play(
        self,
        data: bytes,
        painter: QPainter,
        target_rect: QRectF | None = None,
        kind: str = "auto",
    ) -> bool:
        """Play metafile data onto the given QPainter."""
        if not data or len(data) < 18:
            return False

        from .emf_parser import EMFParser
        from .wmf_parser import WMFParser

        self.painter = painter
        self.target_rect = target_rect or QRectF(0, 0, 1000, 1000)

        is_emf = kind == "emf" or (kind == "auto" and EMFParser.is_emf(data))
        is_wmf = kind == "wmf" or (kind == "auto" and WMFParser.is_wmf(data))

        self.stack.clear()
        painter.save()
        try:
            if is_emf:
                return EMFParser.parse_and_play(data, self)
            elif is_wmf:
                return WMFParser.parse_and_play(data, self)
            return False
        finally:
            while self.stack:
                self.stack.pop()
                painter.restore()
            painter.restore()

    def render_to_image(
        self,
        data: bytes,
        kind: str = "auto",
        max_px: int = 1200,
    ) -> QImage | None:
        """Render metafile data to a high-resolution QImage."""
        if not data or len(data) < 18:
            return None

        from .emf_parser import EMFParser
        from .wmf_parser import WMFParser

        is_emf = kind == "emf" or (kind == "auto" and EMFParser.is_emf(data))
        is_wmf = kind == "wmf" or (kind == "auto" and WMFParser.is_wmf(data))

        if is_emf:
            metrics = EMFParser.get_bounds_and_metrics(data, max_px=max_px)
            if not metrics:
                return None
            _, cw, ch = metrics
        elif is_wmf:
            metrics = WMFParser.get_bounds_and_metrics(data, max_px=max_px)
            if not metrics:
                return None
            _, _, cw, ch = metrics
        else:
            return None

        cw = max(1, min(cw, max_px))
        ch = max(1, min(ch, max_px))

        img = QImage(cw, ch, QImage.Format.Format_ARGB32)
        img.fill(0)  # Transparent background

        painter = QPainter(img)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        play_kind = "emf" if is_emf else "wmf"
        ok = self.play(data, painter, target_rect=QRectF(0, 0, cw, ch), kind=play_kind)
        painter.end()

        return img if ok else None

    def render_to_bytes(
        self,
        data: bytes,
        kind: str = "auto",
        format: str = "PNG",
        max_px: int = 1200,
    ) -> bytes | None:
        """Render metafile to compressed image bytes (PNG, JPEG, etc.)."""
        img = self.render_to_image(data, kind=kind, max_px=max_px)
        if img is None or img.isNull():
            return None

        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        ok = img.save(buf, format)
        buf.close()

        return bytes(buf.data()) if ok else None

    def get_dimensions(self, data: bytes, kind: str = "auto") -> tuple[int, int] | None:
        """Get calculated pixel width and height of metafile without rasterizing."""
        if not data or len(data) < 18:
            return None

        from .emf_parser import EMFParser
        from .wmf_parser import WMFParser

        is_emf = kind == "emf" or (kind == "auto" and EMFParser.is_emf(data))
        is_wmf = kind == "wmf" or (kind == "auto" and WMFParser.is_wmf(data))

        if is_emf:
            metrics = EMFParser.get_bounds_and_metrics(data)
            return (metrics[1], metrics[2]) if metrics else None
        elif is_wmf:
            metrics = WMFParser.get_bounds_and_metrics(data)
            return (metrics[2], metrics[3]) if metrics else None
        return None
