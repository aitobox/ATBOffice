# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Layout and painting of text set in vertical columns (``eaVert`` and its kin).

East Asian characters stand upright, one below the other. In ``eaVert`` and
``mongolianVert`` Latin words lie on their side, as PowerPoint sets them; the
``wordArtVert`` modes stack every letter upright.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field, replace
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QTextLayout

from atboffice.modules.presentation.models.placeholder_resolver import evaluate_field_text
from atboffice.modules.presentation.models.text import (
    BODY_INDENT,
    BODY_MARL,
    BODY_SIZES,
    Paragraph,
    TextBody,
)
from atboffice.modules.presentation.views.text_picture_brush import run_color
from atboffice.modules.presentation.views.vertical_text import VERTICAL_FORMS, vertical_glyph
from atboffice.utils.font_registry import font_style_hint, slide_font_families

# a:bodyPr vert modes set in columns; the value says whether columns run right to left.
COLUMN_MODES: dict[str, bool] = {
    "eaVert": True,
    "mongolianVert": False,
    "wordArtVert": False,
    "wordArtVertRtl": True,
}
_SIDEWAYS_MODES = frozenset({"eaVert", "mongolianVert"})

# Distance between columns at single spacing, in font sizes.
_COLUMN_STEP = 1.15
# Where letters are stacked (``wordArtVert``) PowerPoint 2010 advances by the line height of
# each face, not by the em: measured in font sizes, down the column and between columns.
_STACKED_STEP = 1.2
_STACKED_LATIN_STEP = 1.43
_STACKED_COLUMN_STEP = 1.43
_MIN_SCALE = 0.25
# In ``eaVert`` PowerPoint 2010 lays curly quotes on their side like Latin text, about half a
# character long (#1031); it does not turn them into corner brackets.
_CURLY_QUOTES = frozenset("“”‘’")
_QUOTE_STEP = 0.5


@dataclass(frozen=True)
class _Cell:
    text: str
    font: QFont
    color: QColor
    step: float  # advance down the column
    width: float  # room across the column
    sideways: bool = False
    latin: bool = False  # part of a word, which moves to the next column as a whole
    index: int = -1  # where it is in its paragraph, in UTF-16 units; -1 for a bullet

    @property
    def after(self) -> int:
        """The place in the paragraph behind this character."""
        return self.index + (2 if ord(self.text[-1]) > 0xFFFF else 1)


@dataclass
class _Column:
    align: str
    start: float  # indent from the top of the box
    pitch: float  # distance to the next column, in column widths
    min_width: float
    gap: float = 0.0  # extra space before the column (paragraph spacing)
    paragraph: int = 0
    begin: int = 0  # the place in the paragraph where the column begins
    cells: list[_Cell] = field(default_factory=list)

    @property
    def length(self) -> float:
        return sum(c.step for c in self.cells)

    @property
    def width(self) -> float:
        return max([self.min_width, *(c.width for c in self.cells)])


def lies_sideways(ch: str) -> bool:
    """True for characters PowerPoint turns 90° in ``eaVert``: Latin letters, digits, spaces."""
    if ord(ch) >= 0x80 and ch in VERTICAL_FORMS:
        return False
    return unicodedata.east_asian_width(ch) not in ("W", "F", "A")


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def _spacing(value: Any, size: float, scale: float) -> float:
    """A ``spcBef``/``spcAft`` value in points."""
    if not isinstance(value, dict):
        return 0.0
    if value.get("pts") is not None:
        return float(value["pts"]) * scale
    if value.get("pct") is not None:
        return float(value["pct"]) / 100.0 * size
    return 0.0


def _run_cells(
    run: Any,
    text: str,
    size: float,
    scale: float,
    resolve: Any,
    sideways: bool,
    stacked: bool = False,
) -> list[_Cell]:
    family = run.font_ea or run.font or "Tahoma"
    font = QFont(family)
    font.setFamilies(slide_font_families(family))
    font.setStyleHint(font_style_hint(family))
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    font.setPixelSize(max(1, int(round(size))))
    font.setBold(bool(run.bold))
    font.setItalic(bool(run.italic))
    font.setUnderline(bool(run.underline or run.link))
    font.setStrikeOut(bool(run.strike))
    color = resolve("hlink") if run.link else run_color(run, resolve)
    latin = QFont(font)
    if run.font and run.font != family:
        latin.setFamilies(slide_font_families(run.font))
        latin.setStyleHint(font_style_hint(run.font))
    spc = (run.spc or 0.0) * scale
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    upright_fm, latin_fm = QFontMetricsF(font), QFontMetricsF(latin)
    cells = []
    for ch in text:
        latin_ch = lies_sideways(ch)
        if sideways and ch in _CURLY_QUOTES:
            # East Asian faces give a quote a full character with the mark in one half of it.
            advance = min(latin_fm.horizontalAdvance(ch), size * _QUOTE_STEP)
            cells.append(_Cell(ch, latin, color, max(0.5, advance + spc), size, True))
        elif sideways and latin_ch:
            step = max(0.5, latin_fm.horizontalAdvance(ch) + spc)
            cells.append(_Cell(ch, latin, color, step, size, True, True))
        else:
            # Ideographs stand on the grid of the font size, as in PowerPoint, even in a
            # face that makes them a little wider (PingFang SC on macOS).
            solid = unicodedata.east_asian_width(ch) in ("W", "F")
            width = size if solid else max(size, upright_fm.horizontalAdvance(ch))
            step = size
            if stacked:
                step *= _STACKED_LATIN_STEP if latin_ch else _STACKED_STEP
            cells.append(_Cell(ch, font, color, max(1.0, step + spc), width, latin=latin_ch))
    return cells


def _numbered(cells: list[_Cell]) -> list[_Cell]:
    """``cells`` of a paragraph that know their place in it."""
    out, place = [], 0
    for cell in cells:
        out.append(replace(cell, index=place))
        place = out[-1].after
    return out


def _fill_columns(first: _Column, cells: list[_Cell], hang: float, limit: float) -> list[_Column]:
    """Break a paragraph's cells into columns no longer than ``limit``."""
    columns = [first]
    for cell in cells:
        col = columns[-1]
        forced = cell.text in "\n\v"
        if forced or (col.cells and col.start + col.length + cell.step > limit + 0.5):
            tail: list[_Cell] = []
            if not forced and cell.latin and cell.text != " ":
                # Keep a Latin word together, unless it fills the column by itself.
                k = len(col.cells)
                while k and col.cells[k - 1].latin and col.cells[k - 1].text != " ":
                    k -= 1
                if k:
                    tail = col.cells[k:]
                    col.cells = col.cells[:k]
            dropped = forced or cell.text == " "
            begin = tail[0].index if tail else cell.after if dropped else cell.index
            columns.append(replace(first, start=hang, gap=0.0, begin=begin, cells=tail))
            if dropped:
                continue
        columns[-1].cells.append(cell)
    return columns


def layout_columns(
    text_body: TextBody,
    height: float,
    resolve: Any,
    scale: float,
    slide_index: int = 0,
    presentation: Any = None,
) -> list[_Column]:
    """Columns of ``text_body`` in reading order, for a box ``height`` points tall."""
    from atboffice.modules.presentation.views.text_editor import (
        bullet_color,
        clamp_outline_level,
        drawn_paragraph_prefixes,
    )

    is_ph = bool(getattr(text_body, "_is_placeholder", False))
    sideways = text_body.vert in _SIDEWAYS_MODES
    limit = height if text_body.wrap else math.inf
    reduction = float(text_body.ln_spc_reduction or 0.0)
    paragraphs = text_body.paragraphs or [Paragraph(level=0)]
    columns: list[_Column] = []
    after = 0.0
    prefixes = drawn_paragraph_prefixes(paragraphs)
    for number, (para, (kind, bullet)) in enumerate(zip(paragraphs, prefixes)):
        if kind == "blip":
            bullet = "•"  # stands in for a picture, which these cells cannot hold
        level = clamp_outline_level(para.level)
        base = 18.0 if level == 0 and not is_ph else BODY_SIZES[level]
        first_size = ((para.runs[0].size if para.runs else None) or base) * scale

        cells: list[_Cell] = []
        for run in para.runs:
            size = max(1.0, (run.size if run.size is not None else base) * scale)
            text = evaluate_field_text(run, slide_index, presentation)
            cells += _run_cells(run, text, size, scale, resolve, sideways, not sideways)
        cells = _numbered(cells)

        hang = _number(para.props.get("marL"))
        if hang is None:
            hang = BODY_MARL[level] if bullet else 0.0
        start = hang
        if bullet and cells:
            indent = _number(para.props.get("indent"))
            start = max(0.0, hang + (BODY_INDENT[level] if indent is None else indent))
            own = bullet_color(para)
            bullet_look = {"color": own, "alpha": 1.0} if own else {}
            lead = _run_cells(
                replace(para.runs[0], link=None, **bullet_look),
                bullet,
                first_size,
                scale,
                resolve,
                False,
                not sideways,
            )
            used = sum(c.step for c in lead)
            # The bullet stands in the indent; the text starts at the margin.
            lead[-1] = replace(lead[-1], step=lead[-1].step + max(0.0, hang - start - used))
            cells = lead + cells

        spacing = para.props.get("lnSpc")
        pitch = _COLUMN_STEP if sideways else _STACKED_COLUMN_STEP
        if isinstance(spacing, dict) and spacing.get("pct") is not None:
            pitch *= max(0.3, float(spacing["pct"]) / 100.0)
        pitch = max(0.3, pitch * (1.0 - reduction))
        before = _spacing(para.props.get("spcBef"), first_size, scale) if columns else 0.0
        first = _Column(
            align=str(para.props.get("algn", "l")),
            start=start,
            pitch=pitch,
            min_width=first_size,
            gap=before + after,
            paragraph=number,
        )
        columns += _fill_columns(first, cells, hang, limit)
        after = _spacing(para.props.get("spcAft"), first_size, scale)
    return columns


def _total_width(columns: list[_Column]) -> float:
    return sum(c.width * c.pitch + c.gap for c in columns)


def _ink_overhang(cell: _Cell) -> tuple[float, float]:
    """How far the drawn character reaches above and below its cell; negative inside it.

    A cell is one em high and the character is centred by the line height of its face,
    which is taller for East Asian faces and not even about their characters.
    """
    if cell.sideways or not cell.text.strip():
        return 0.0, 0.0
    glyph, turn = vertical_glyph(cell.text, cell.font)
    if turn:
        return 0.0, 0.0
    layout = QTextLayout(glyph, cell.font)  # knows the face that has the character
    layout.beginLayout()
    line = layout.createLine()
    layout.endLayout()
    ink = QFontMetricsF(cell.font).tightBoundingRect(glyph)
    if not line.isValid() or ink.isEmpty():
        return 0.0, 0.0
    baseline = cell.step / 2.0 - (line.ascent() + line.descent()) / 2.0 + line.ascent()
    return -(baseline + ink.top()), baseline + ink.bottom() - cell.step


def _distribute(cells: list[_Cell], spare: float) -> tuple[float, float]:
    """Offset of the first cell and the space between cells for ``algn="dist"``.

    The first and last characters reach the ends of the column without being cut there.
    """
    above, below = _ink_overhang(cells[0])[0], _ink_overhang(cells[-1])[1]
    start = max(0.0, above)
    room = spare - start - max(0.0, below)
    if room < 0.0:  # a full column: use what is free above the first character
        return max(above, start + room), 0.0
    return start, room / (len(cells) - 1)


def _paint_cell(painter: QPainter, cell: _Cell, box: QRectF) -> None:
    painter.setFont(cell.font)
    painter.setPen(cell.color)
    glyph, turn = (cell.text, True) if cell.sideways else vertical_glyph(cell.text, cell.font)
    if not turn:
        # Faces taller than the em would be cut at the cell without TextDontClip.
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextDontClip, glyph)
        return
    painter.save()
    painter.translate(box.center())
    painter.rotate(90.0)
    lying = QRectF(-box.height() / 2.0, -box.width() / 2.0, box.height(), box.width())
    if cell.sideways and cell.text in _CURLY_QUOTES:
        fm = QFontMetricsF(cell.font)
        ink = fm.tightBoundingRect(glyph)
        lying.translate(fm.horizontalAdvance(glyph) / 2.0 - ink.center().x(), 0.0)
    flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextDontClip
    painter.drawText(lying, flags, glyph)
    painter.restore()


@dataclass
class PlacedColumn:
    """A column where it is painted: its band, and each character with its cell."""

    paragraph: int
    begin: int  # the place in the paragraph where the column begins
    x: float
    top: float
    width: float
    cells: list[tuple[_Cell, QRectF]] = field(default_factory=list)


def place_columns(
    text_body: TextBody,
    text_rect: QRectF,
    resolve: Any,
    slide_index: int = 0,
    presentation: Any = None,
) -> list[PlacedColumn]:
    """The columns of ``text_body`` inside ``text_rect``, in reading order."""
    rtl = COLUMN_MODES.get(str(text_body.vert), True)
    avail_w = max(10.0, text_rect.width())
    avail_h = max(10.0, text_rect.height())
    scale = text_body.font_scale or 1.0
    columns = layout_columns(text_body, avail_h, resolve, scale, slide_index, presentation)
    if text_body.autofit == "norm" and not text_body.has_explicit_font_scale:
        while _total_width(columns) > avail_w + 0.5 and scale > _MIN_SCALE:
            scale = max(_MIN_SCALE, scale * 0.95)
            columns = layout_columns(text_body, avail_h, resolve, scale, slide_index, presentation)

    total = _total_width(columns)
    if text_body.anchor == "ctr":
        left = text_rect.x() + (avail_w - total) / 2.0
    elif rtl == (text_body.anchor == "b"):
        left = text_rect.x()
    else:
        left = text_rect.x() + (avail_w - total)

    top = text_rect.y()
    if text_body.anchor_ctr and columns and not any(c.align == "dist" for c in columns):
        # The text is as long as its longest column, and centred along the columns (#1142).
        longest = max(c.start + c.length for c in columns)
        top += (avail_h - longest) / 2.0
        avail_h = longest

    placed = []
    offset = 0.0
    for col in columns:
        band = col.width * col.pitch
        offset += col.gap
        x = left + (total - offset - band if rtl else offset) + (band - col.width) / 2.0
        offset += band
        spare = avail_h - col.start - col.length
        y = top + col.start
        spread = 0.0
        if col.align == "ctr":
            y += spare / 2.0
        elif col.align == "r":
            y += spare
        elif col.align == "dist" and len(col.cells) > 1:
            lead, spread = _distribute(col.cells, spare)
            y += lead
        out = PlacedColumn(col.paragraph, col.begin, x, y, col.width)
        for cell in col.cells:
            out.cells.append((cell, QRectF(x, y, col.width, cell.step)))
            y += cell.step + spread
        placed.append(out)
    return placed


def paint_columns(
    painter: QPainter, columns: list[PlacedColumn], clip: QRectF | None = None
) -> None:
    """Paint what :func:`place_columns` placed, within ``clip``."""
    painter.save()
    if clip is not None:
        painter.setClipRect(clip)
    for column in columns:
        for cell, box in column.cells:
            _paint_cell(painter, cell, box)
    painter.restore()


def render_vertical_text(
    painter: QPainter,
    text_body: TextBody,
    text_rect: QRectF,
    resolve: Any,
    slide_index: int = 0,
    presentation: Any = None,
) -> None:
    """Paint ``text_body`` in vertical columns inside ``text_rect``."""
    from atboffice.modules.presentation.views.text_editor import overflow_clip

    columns = place_columns(text_body, text_rect, resolve, slide_index, presentation)
    paint_columns(painter, columns, overflow_clip(text_rect) if text_body.wrap else None)


__all__ = ["COLUMN_MODES", "PlacedColumn", "layout_columns", "lies_sideways", "paint_columns"]
__all__ += ["place_columns", "render_vertical_text"]
