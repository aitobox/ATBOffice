"""Heavy, double and compound (thick-thin) underlines, which Qt cannot draw itself.

A run whose underline Qt would draw as one plain line is tagged with its DrawingML
style; the text is laid out without Qt's underline and the strokes are painted over
the laid-out lines afterwards.

The in-place editor keeps Qt's underline switched on, so toolbar state, toggling and
copying see underlined text, but makes it transparent and paints the same strokes.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtGui import (
    QColor,
    QFontMetricsF,
    QPainter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)

from atboffice.drawing.text_underline import STROKES, paint_underline_bands

PROP_UNDERLINE_KIND = QTextFormat.Property.UserProperty + 41
PROP_UNDERLINE_STYLE = QTextFormat.Property.UserProperty + 42
PROP_UNDERLINE_CMPD = QTextFormat.Property.UserProperty + 43


def underline_kind(run: Any) -> str:
    """The stroke pattern a run's underline needs, or "" when Qt's single line will do.

    The a:uLn compound type wins over the u style: a heavy line drawn thick-thin is
    two strokes.
    """
    if not getattr(run, "underline", False):
        return ""
    cmpd = str(getattr(run, "u_cmpd", "") or "")
    if cmpd in STROKES:
        return cmpd
    style = str(getattr(run, "u_style", "") or "")
    return style if style in STROKES else ""


def tag_underline(char_fmt: QTextCharFormat, run: Any) -> None:
    """Hand a heavy, double or compound underline from Qt to paint_custom_underlines."""
    kind = underline_kind(run)
    if kind:
        char_fmt.setFontUnderline(False)
        char_fmt.setProperty(PROP_UNDERLINE_KIND, kind)


def tag_editable_underline(char_fmt: QTextCharFormat, run: Any) -> None:
    """Store a run's underline style in the editor's document and hide Qt's own line
    where paint_custom_underlines draws the strokes."""
    if not getattr(run, "underline", False):
        return
    if run.u_style:
        char_fmt.setProperty(PROP_UNDERLINE_STYLE, str(run.u_style))
    if run.u_cmpd:
        char_fmt.setProperty(PROP_UNDERLINE_CMPD, str(run.u_cmpd))
    kind = underline_kind(run)
    if kind:
        char_fmt.setProperty(PROP_UNDERLINE_KIND, kind)
        char_fmt.setUnderlineColor(QColor(0, 0, 0, 0))


def clear_underline_style(char_fmt: QTextCharFormat) -> None:
    """Make merging ``char_fmt`` turn any underline style back into Qt's plain line."""
    for prop in (PROP_UNDERLINE_KIND, PROP_UNDERLINE_STYLE, PROP_UNDERLINE_CMPD):
        char_fmt.setProperty(prop, "")
    char_fmt.setUnderlineColor(QColor())  # an invalid colour means "as the text"


def underline_attrs(char_fmt: QTextCharFormat) -> tuple[str, str]:
    """The (u style, a:uLn compound type) stored by tag_editable_underline."""
    if not char_fmt.fontUnderline():
        return "", ""
    return (
        str(char_fmt.property(PROP_UNDERLINE_STYLE) or ""),
        str(char_fmt.property(PROP_UNDERLINE_CMPD) or ""),
    )


def reveal_untagged_underlines(doc: QTextDocument) -> None:
    """Show underlines that came through HTML: it keeps the transparent line colour
    but not the style, which would leave the text with no visible underline."""
    spans: list[tuple[int, int]] = []
    block = doc.begin()
    while block.isValid():
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            it += 1
            fmt = frag.charFormat()
            color = fmt.underlineColor()
            if color.isValid() and color.alpha() == 0 and not fmt.property(PROP_UNDERLINE_KIND):
                spans.append((frag.position(), frag.position() + frag.length()))
        block = block.next()
    if not spans:
        return
    plain = QTextCharFormat()
    plain.setUnderlineColor(QColor())
    cursor = QTextCursor(doc)
    cursor.joinPreviousEditBlock()  # one undo step with the paste or drop
    for lo, hi in spans:
        cursor.setPosition(lo)
        cursor.setPosition(hi, QTextCursor.MoveMode.KeepAnchor)
        cursor.mergeCharFormat(plain)
    cursor.endEditBlock()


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
            kind = str(fmt.property(PROP_UNDERLINE_KIND) or "")
            if kind not in STROKES:
                continue
            fm = QFontMetricsF(fmt.font())
            base_w = max(0.5, fm.lineWidth())
            color = fmt.foreground().color()
            start = frag.position() - block.position()
            end = start + frag.length()
            # Text an input method is composing sits in the layout but not in the document.
            composing = len(layout.preeditAreaText())
            if composing:
                at = layout.preeditAreaPosition()
                start += composing if start >= at else 0
                end += composing if end >= at else 0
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
                paint_underline_bands(painter, kind, x1, x2, y, base_w, color)
        block = block.next()


__all__ = [
    "PROP_UNDERLINE_KIND",
    "clear_underline_style",
    "paint_custom_underlines",
    "reveal_untagged_underlines",
    "tag_editable_underline",
    "tag_underline",
    "underline_attrs",
    "underline_kind",
]
