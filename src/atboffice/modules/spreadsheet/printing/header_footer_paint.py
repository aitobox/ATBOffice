# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Paint a header or footer section in its colours and fonts, on screen and on paper
(#1131, #1154)."""

from __future__ import annotations

import math
from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter

from atboffice.modules.spreadsheet.printing.header_footer import RunFont, TextRun
from atboffice.utils.font_registry import with_glyph_fallbacks, worksheet_family

_SCRIPT_SIZE = 0.65  # of the text around it
_SCRIPT_SHIFT = {"super": -0.35, "sub": 0.15}  # of the ascent of that text


def _font(base: QFont, look: RunFont) -> QFont:
    """``base`` with what the codes of the section change about it."""
    font = QFont(base)
    if look.family:
        font.setFamilies([worksheet_family(look.family)])
        with_glyph_fallbacks(font)
    size = float(look.size or base.pointSizeF())
    font.setPointSizeF(size * _SCRIPT_SIZE if look.script else size)
    font.setBold(look.bold or base.bold())
    font.setItalic(look.italic or base.italic())
    font.setUnderline(look.underline == "single")
    font.setStrikeOut(look.strike)
    return font


def _lines(runs: Sequence[TextRun]) -> list[list[TextRun]]:
    lines: list[list[TextRun]] = [[]]
    for run in runs:
        for i, part in enumerate(run.text.split("\n")):
            if i:
                lines.append([])
            lines[-1].append(run._replace(text=part))
    return lines


def draw_section(
    painter: QPainter,
    rect: QRect | QRectF,
    align: Qt.AlignmentFlag,
    runs: Sequence[TextRun | tuple[str, str | None]],
    default: QColor,
    *,
    footer: bool = False,
) -> None:
    """Draw ``runs`` in ``rect``, centred vertically; text without a colour takes ``default``.

    Text in a larger font than the painter's may need more than ``rect``: a header then
    reaches further down and a ``footer`` further up, so both keep to their margin.
    """
    pieces = [TextRun(*run) for run in runs]
    painter.save()
    if len({(run.color, run.font) for run in pieces}) <= 1 and (
        not pieces or pieces[0].font == RunFont()
    ):
        color = pieces[0].color if pieces else None
        painter.setPen(QColor(color) if color else default)
        text = "".join(run.text for run in pieces)
        painter.drawText(rect, int(align | Qt.AlignmentFlag.AlignVCenter), text)
        painter.restore()
        return
    base_font, device = painter.font(), painter.device()
    fonts = {run.font: _font(base_font, run.font) for run in pieces}
    metrics = {look: QFontMetricsF(font, device) for look, font in fonts.items()}
    lines = _lines(pieces)
    # A line is as high as its largest text; an empty one is as high as the header's font.
    plain = QFontMetricsF(base_font, device)
    ascents, steps = [], []
    for line in lines:
        used = [metrics[run.font] for run in line if run.text] or [plain]
        ascents.append(max(fm.ascent() for fm in used))
        steps.append(max(fm.lineSpacing() for fm in used))
    box = QRectF(rect)
    height = sum(steps)
    top = box.center().y() - height / 2.0
    if height > box.height():
        top = box.bottom() - height if footer else box.top()
    for line, ascent, step in zip(lines, ascents, steps, strict=True):
        width = sum(metrics[run.font].horizontalAdvance(run.text) for run in line)
        x = box.left()
        if align == Qt.AlignmentFlag.AlignRight:
            x = box.right() - width
        elif align == Qt.AlignmentFlag.AlignHCenter:
            x = box.center().x() - width / 2.0
        for run in line:
            fm = metrics[run.font]
            advance = fm.horizontalAdvance(run.text)
            color = QColor(run.color) if run.color else default
            base = top + ascent
            if run.font.script:
                base += _SCRIPT_SHIFT[run.font.script] * fm.ascent() / _SCRIPT_SIZE
            painter.setFont(fonts[run.font])
            painter.setPen(color)
            painter.drawText(QPointF(x, base), run.text)
            if run.font.underline == "double":  # which a QFont does not have
                # The first line where Qt draws a single underline, the second one below
                # it, each at least a pixel thick so that it shows whatever the font says.
                thick = max(1.0, fm.lineWidth())
                top = base + math.ceil(fm.underlinePos()) + 0.5 - thick / 2.0
                for below in (0.0, thick * 2.0):
                    painter.fillRect(QRectF(x, top + below, advance, thick), color)
            x += advance
        top += step
    painter.restore()
