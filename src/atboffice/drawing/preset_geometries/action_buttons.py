"""Icons drawn on the ECMA-376 ``actionButton*`` presets.

Every action button is a rectangle (the outline comes from the rect fallback in
:func:`create_preset_path`) with an icon on top. The icon's parts are filled with
a shade of the button's own fill — ``darken``, ``darkenLess``, ``lighten`` or
``lightenLess`` as presetShapeDefinitions.xml names them — and stroked with the
button's line.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPainterPath

ACTION_BUTTON_GEOMETRIES: frozenset[str] = frozenset(
    {
        "actionButtonBlank",
        "actionButtonHome",
        "actionButtonHelp",
        "actionButtonInformation",
        "actionButtonForwardNext",
        "actionButtonBackPrevious",
        "actionButtonEnd",
        "actionButtonBeginning",
        "actionButtonReturn",
        "actionButtonDocument",
        "actionButtonSound",
        "actionButtonMovie",
    }
)

# Path fill modes, as presetShapeDefinitions.xml uses them.
DARKEN = "darken"
DARKEN_LESS = "darkenLess"
LIGHTEN = "lighten"
LIGHTEN_LESS = "lightenLess"


def shade_color(color: QColor, mode: str) -> QColor:
    """Apply a DrawingML path fill mode to the button's fill colour."""
    factor = {DARKEN: 0.6, DARKEN_LESS: 0.8}.get(mode)
    if factor is not None:
        return QColor.fromRgbF(
            color.redF() * factor, color.greenF() * factor, color.blueF() * factor, color.alphaF()
        )
    toward_white = {LIGHTEN: 0.6, LIGHTEN_LESS: 0.4}.get(mode)
    if toward_white is not None:

        def mix(c: float) -> float:
            return c + (1.0 - c) * toward_white

        return QColor.fromRgbF(
            mix(color.redF()), mix(color.greenF()), mix(color.blueF()), color.alphaF()
        )
    return QColor(color)


def _information_icon(w: float, h: float) -> list[tuple[QPainterPath, str]]:
    hc, vc = w / 2.0, h / 2.0
    size = min(w, h) * 3.0 / 4.0  # g13: the icon's square
    top = vc - size / 2.0  # g9

    circle = QPainterPath()
    circle.addEllipse(hc - size / 2.0, top, size, size)

    letter = QPainterPath()
    dot_r = size * 3.0 / 32.0
    dot_cy = top + size * 7.0 / 32.0
    letter.addEllipse(hc - dot_r, dot_cy - dot_r, dot_r * 2.0, dot_r * 2.0)
    x_out_l, x_stem_l = hc - size * 3.0 / 16.0, hc - size * 3.0 / 32.0
    x_stem_r, x_out_r = hc + size * 3.0 / 32.0, hc + size * 3.0 / 16.0
    y_top = top + size * 3.0 / 8.0
    y_serif = y_top + size / 16.0
    y_foot = top + size * 13.0 / 16.0
    y_bottom = top + size * 7.0 / 8.0
    pts = [
        (x_out_l, y_top),
        (x_stem_r, y_top),
        (x_stem_r, y_foot),
        (x_out_r, y_foot),
        (x_out_r, y_bottom),
        (x_out_l, y_bottom),
        (x_out_l, y_foot),
        (x_stem_l, y_foot),
        (x_stem_l, y_serif),
        (x_out_l, y_serif),
    ]
    letter.moveTo(*pts[0])
    for x, y in pts[1:]:
        letter.lineTo(x, y)
    letter.closeSubpath()
    return [(circle, DARKEN), (letter, LIGHTEN_LESS)]


def action_button_icon(geom: str, w: float, h: float) -> list[tuple[QPainterPath, str]]:
    """The icon parts of an action button and the fill mode of each, in paint order.

    A blank button, and the buttons whose icons are not drawn yet, return no parts
    and show only their rectangle.
    """
    if w <= 0 or h <= 0:
        return []
    if geom == "actionButtonInformation":
        return _information_icon(w, h)
    return []


__all__ = [
    "ACTION_BUTTON_GEOMETRIES",
    "DARKEN",
    "DARKEN_LESS",
    "LIGHTEN",
    "LIGHTEN_LESS",
    "action_button_icon",
    "shade_color",
]
