"""Heavy, double and compound (thick-thin) underlines, which Qt cannot draw itself.

A run whose underline Qt would draw as one plain line is tagged with its DrawingML
style; the text is laid out without Qt's underline and the strokes are painted over
the laid-out lines afterwards.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (
    QFontMetricsF,
    QPainter,
    QPen,
    QTextCharFormat,
    QTextDocument,
    QTextFormat,
)

PROP_UNDERLINE_KIND = QTextFormat.Property.UserProperty + 41

# Each pattern: the bands top to bottom as (relative width, drawn?) and the whole
# group's width in multiples of the font's plain underline width.
_STROKES: dict[str, tuple[tuple[tuple[float, bool], ...], float]] = {
    "heavy": (((1.0, True),), 2.0),
    "dbl": (((1.0, True), (1.0, False), (1.0, True)), 3.0),
    "thickThin": (((2.0, True), (1.0, False), (1.0, True)), 3.0),
    "thinThick": (((1.0, True), (1.0, False), (2.0, True)), 3.0),
    "tri": (((1.0, True), (1.0, False), (2.0, True), (1.0, False), (1.0, True)), 4.0),
}


def underline_kind(run: Any) -> str:
    """The stroke pattern a run's underline needs, or "" when Qt's single line will do.

    The a:uLn compound type wins over the u style: a heavy line drawn thick-thin is
    two strokes.
    """
    if not getattr(run, "underline", False):
        return ""
    cmpd = str(getattr(run, "u_cmpd", "") or "")
    if cmpd in _STROKES:
        return cmpd
    style = str(getattr(run, "u_style", "") or "")
    return style if style in _STROKES else ""


def tag_underline(char_fmt: QTextCharFormat, run: Any) -> None:
    """Hand a heavy, double or compound underline from Qt to paint_custom_underlines."""
    kind = underline_kind(run)
    if kind:
        char_fmt.setFontUnderline(False)
        char_fmt.setProperty(PROP_UNDERLINE_KIND, kind)


def paint_custom_underlines(painter: QPainter, doc: QTextDocument) -> None:
    """Draw tagged underlines under their text, in document coordinates.

    Like PowerPoint, an underline below the last line is not cut off by the box.
    """
    painter.save()
    painter.setClipping(False)
    try:
        _paint_blocks(painter, doc)
    finally:
        painter.restore()


def _paint_blocks(painter: QPainter, doc: QTextDocument) -> None:
    block = doc.begin()
    while block.isValid():
        layout = block.layout()
        origin = layout.position()
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            it += 1
            if not frag.isValid():
                continue
            fmt = frag.charFormat()
            kind = fmt.property(PROP_UNDERLINE_KIND)
            pattern = _STROKES.get(str(kind)) if kind else None
            if not pattern:
                continue
            bands, group = pattern
            fm = QFontMetricsF(fmt.font())
            base_w = max(0.5, fm.lineWidth())
            unit = base_w * group / sum(w for w, _ in bands)
            color = fmt.foreground().color()
            start = frag.position() - block.position()
            end = start + frag.length()
            for i in range(layout.lineCount()):
                line = layout.lineAt(i)
                lo = max(start, line.textStart())
                hi = min(end, line.textStart() + line.textLength())
                if hi <= lo:
                    continue
                x1 = origin.x() + line.cursorToX(lo)[0]
                x2 = origin.x() + line.cursorToX(hi)[0]
                # The group starts where a plain underline would, just below the baseline.
                y = origin.y() + line.y() + line.ascent() + max(base_w, fm.underlinePos() - base_w)
                for rel_w, drawn in bands:
                    w = unit * rel_w
                    if drawn:
                        pen = QPen(color, w)
                        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                        painter.setPen(pen)
                        painter.drawLine(QPointF(x1, y + w / 2.0), QPointF(x2, y + w / 2.0))
                    y += w
        block = block.next()


__all__ = ["PROP_UNDERLINE_KIND", "paint_custom_underlines", "tag_underline", "underline_kind"]
