# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Glow and reflection of the letters of a slide's text (#1034).

A run's effects travel on its character format. They are painted under the text, line by
line, from the outlines of the glyphs Qt laid out.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QBrush,
    QPainter,
    QPainterPath,
    QTextCharFormat,
    QTextDocument,
    QTextFormat,
    QTextLine,
)

from atboffice.drawing.effect_painter import (
    glow_of,
    paint_glow,
    paint_reflection,
    reflection_of,
)

_PROP_PAINTED = QTextFormat.Property.UserProperty + 45
_PAINTED = ("glow", "reflection")


def tag_text_effects(char_fmt: QTextCharFormat, effects: dict[str, str] | None) -> None:
    """Remember the effects of a run that :func:`paint_text_effects` can paint."""
    painted = {name: xml for name, xml in (effects or {}).items() if name in _PAINTED}
    if painted:
        char_fmt.setProperty(_PROP_PAINTED, json.dumps(painted))


def _pieces(doc: QTextDocument) -> Iterator[tuple[QTextLine, QPointF, int, int, QTextCharFormat]]:
    """(line, origin of its layout, start in the block, length, format) of tagged text."""
    block = doc.begin()
    while block.isValid():
        layout = block.layout()
        walk = block.begin()
        while not walk.atEnd():
            fragment = walk.fragment()
            if fragment.isValid() and fragment.charFormat().hasProperty(_PROP_PAINTED):
                first = fragment.position() - block.position()
                last = first + fragment.length()
                for i in range(layout.lineCount()):
                    line = layout.lineAt(i)
                    start = max(first, line.textStart())
                    end = min(last, line.textStart() + line.textLength())
                    if start < end:
                        yield line, layout.position(), start, end - start, fragment.charFormat()
            walk += 1
        block = block.next()


def _outline(line: QTextLine, origin: QPointF, start: int, length: int) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.WindingFill)
    for run in line.glyphRuns(start, length):
        font = run.rawFont()
        for index, position in zip(run.glyphIndexes(), run.positions(), strict=True):
            path.addPath(font.pathForGlyph(index).translated(position + origin))
    return path


def _ascent(line: QTextLine, start: int, length: int) -> float:
    """How far the fonts of a piece of text reach above the baseline."""
    return max((run.rawFont().ascent() for run in line.glyphRuns(start, length)), default=0.0)


def has_text_effects(doc: QTextDocument) -> bool:
    """Whether ``doc`` has text to paint effects for; it need not be laid out yet."""
    return any(fmt.hasProperty(_PROP_PAINTED) for fmt in doc.allFormats())


def paint_text_effects(
    painter: QPainter, doc: QTextDocument, color_of: Any, limit: float = math.inf
) -> None:
    """Paint the glows and reflections of ``doc``, whose corner is at the painter's origin.

    Lines whose baseline lies below ``limit`` do not show and are left out.
    """
    doc.size()  # lay the document out so its lines exist
    for line, origin, start, length, fmt in _pieces(doc):
        base = origin.y() + line.y() + line.ascent()
        if base > limit:
            continue
        path = _outline(line, origin, start, length)
        if path.isEmpty():
            continue
        effects = json.loads(str(fmt.property(_PROP_PAINTED)))
        glow = glow_of(effects, color_of)
        if glow is not None:
            paint_glow(painter, path, *glow)
        reflection = reflection_of(effects)
        if reflection is not None:
            brush = QBrush(fmt.foreground())
            pen = fmt.textOutline()

            def draw(
                canvas: QPainter, path: QPainterPath = path, brush: QBrush = brush, pen: Any = pen
            ) -> None:
                canvas.fillPath(path, brush)
                if pen.style() != Qt.PenStyle.NoPen:
                    canvas.strokePath(path, pen)

            # It fades over the height of the font, not of the letters there are (#1393).
            bounds = path.boundingRect()
            bounds.setTop(min(bounds.top(), base - _ascent(line, start, length)))
            paint_reflection(painter, bounds, reflection, draw, base)


__all__ = ["has_text_effects", "paint_text_effects", "tag_text_effects"]
