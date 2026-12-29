# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shapes a person drew on a chart: text boxes, arrows and the like (``c:userShapes``, #1236).

They are in a part of their own. A chart keeps them as ``{"xml": the part, "shapes": [...],
"plot": [x, y, w, h]}``. ``shapes`` is what is painted, ``xml`` goes back into the file, and
``plot`` is where the file puts a pie or doughnut, at which the shapes point. Positions are
shares of the chart's width and height.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QPainter,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextOption,
    QTransform,
)

from atboffice.drawing.dml import DmlFill, child, children, first_color, local_name
from atboffice.drawing.dml_painter import (
    build_dml_pen,
    dml_color,
    paint_dml_arrow_heads,
    paint_dml_fill,
)
from atboffice.drawing.preset_geometries import create_preset_path
from atboffice.drawing.shape_style import (
    EMU_PER_PT,
    font_ref_color,
    parse_shape_geometry,
    resolve_shape_fill,
    resolve_shape_line,
)
from atboffice.modules.presentation.chart.renderers.common import PX_PER_PT, chart_font
from atboffice.modules.presentation.io.xml_utils import NS_R
from atboffice.vfs import etree as ET
from atboffice.vfs.strict_ooxml import STRICT_PREFIX, part_to_transitional

logger = logging.getLogger(__name__)

#: The bytes of the part a relationship id of the chart names.
PartOf = Callable[[str], "bytes | None"]

REL_USER_SHAPES = (
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/chartUserShapes"
)
CT_USER_SHAPES = "application/vnd.openxmlformats-officedocument.drawingml.chartshapes+xml"

_DEFAULT_SIZE = 11.0  # points, of text that states no size
_SIDES = (("lIns", 91440), ("tIns", 45720), ("rIns", 91440), ("bIns", 45720))
_LINES = ("line", "straightConnector1")


@dataclass(frozen=True)
class _Box:
    """A rectangle in shares of the anchor it is in."""

    x: float = 0.0
    y: float = 0.0
    w: float = 1.0
    h: float = 1.0


def _number(el: ET.Element | None, name: str, default: float = 0.0) -> float:
    try:
        return float(el.get(name, default)) if el is not None else default
    except ValueError:
        logger.debug("Ignoring a malformed %s of a chart shape", name, exc_info=True)
        return default


def _is_on(value: str | None) -> bool:
    return value in ("1", "true")


def _point(el: ET.Element | None) -> list[float] | None:
    """``cdr:from`` or ``cdr:to``."""
    x, y = child(el, "x"), child(el, "y")
    if x is None or y is None:
        return None
    try:
        return [float(x.text or ""), float(y.text or "")]
    except ValueError:
        logger.debug("Ignoring a malformed anchor of a chart shape", exc_info=True)
        return None


def _members(el: ET.Element, box: _Box) -> Iterator[tuple[ET.Element, _Box]]:
    """The shapes in ``el``, those of groups included, and where they are in the anchor."""
    kind = local_name(el.tag)
    if kind in ("sp", "cxnSp"):
        yield el, box
        return
    if kind != "grpSp":
        return  # pictures and frames are not shown
    xfrm = child(child(el, "grpSpPr"), "xfrm")
    origin, extent = child(xfrm, "chOff"), child(xfrm, "chExt")
    left, top = _number(origin, "x"), _number(origin, "y")
    width, height = _number(extent, "cx"), _number(extent, "cy")
    for member in el:
        props = child(member, "grpSpPr" if local_name(member.tag) == "grpSp" else "spPr")
        own = child(props, "xfrm")
        if own is None:
            continue
        off, ext = child(own, "off"), child(own, "ext")
        # A group of one upright line has no width.
        sx, sy = box.w / width if width else 0.0, box.h / height if height else 0.0
        yield from _members(
            member,
            _Box(
                box.x + (_number(off, "x") - left) * sx,
                box.y + (_number(off, "y") - top) * sy,
                _number(ext, "cx") * sx,
                _number(ext, "cy") * sy,
            ),
        )


def _read_run(
    run: ET.Element, defaults: ET.Element | None, theme: Mapping[str, str]
) -> dict[str, Any]:
    own = child(run, "rPr")
    out: dict[str, Any] = {"t": "".join(t.text or "" for t in children(run, "t"))}
    for props in (own, defaults):
        if props is None:
            continue
        if "sz" not in out and (size := _number(props, "sz")) > 0:
            out["sz"] = size / 100.0
        for key in ("b", "i"):
            if key not in out and props.get(key) is not None:
                out[key] = _is_on(props.get(key))
        if "u" not in out and props.get("u") is not None:
            out["u"] = props.get("u") != "none"
        color = first_color(child(props, "solidFill"), theme)
        if "c" not in out and color is not None:
            out["c"] = color[0]
    return out


def _read_text(sp: ET.Element, theme: Mapping[str, str]) -> dict[str, Any] | None:
    """The text of a shape; None when there is none to show."""
    body = child(sp, "txBody")
    level = child(child(child(body, "lstStyle"), "lvl1pPr"), "defRPr")
    paragraphs = []
    for p in children(body, "p"):
        props = child(p, "pPr")
        own = child(props, "defRPr")
        runs = []
        for run in p:
            if local_name(run.tag) in ("r", "fld"):
                runs.append(_read_run(run, own if own is not None else level, theme))
            elif local_name(run.tag) == "br":
                runs.append({"t": "\u2028"})
        paragraphs.append({"algn": (props.get("algn") if props is not None else None), "r": runs})
    if not any(run["t"].strip() for p in paragraphs for run in p["r"]):
        return None
    frame = child(body, "bodyPr")
    return {
        "p": paragraphs,
        "ins": [_number(frame, name, default) / EMU_PER_PT for name, default in _SIDES],
        "anchor": (frame.get("anchor") if frame is not None else None) or "t",
        "wrap": frame is None or frame.get("wrap") != "none",
        "c": font_ref_color(child(sp, "style"), theme) or "#000000",
    }


def _read_shape(sp: ET.Element, box: _Box, theme: Mapping[str, str]) -> dict[str, Any] | None:
    """What is painted of a shape; None when that is nothing."""
    sp_pr, style = child(sp, "spPr"), child(sp, "style")
    geom, adjust, custom = parse_shape_geometry(sp_pr)
    if custom:
        geom = "rect"
    if local_name(sp.tag) == "cxnSp" and child(sp_pr, "prstGeom") is None:
        geom = "line"
    fill = resolve_shape_fill(sp_pr, style, theme)
    line = resolve_shape_line(sp_pr, style, theme)
    text = _read_text(sp, theme)
    filled = fill.kind not in ("none", "blip") and geom not in _LINES
    if not (filled or line.visible or text):
        return None
    xfrm = child(sp_pr, "xfrm")
    out: dict[str, Any] = {"box": [box.x, box.y, box.w, box.h], "geom": geom}
    if adjust:
        out["adj"] = adjust
    for key, name in (("fh", "flipH"), ("fv", "flipV")):
        if xfrm is not None and _is_on(xfrm.get(name)):
            out[key] = True
    if turn := _number(xfrm, "rot") / 60000.0:
        out["rot"] = turn
    if filled:
        look = asdict(fill)
        del look["image_bytes"]
        out["fill"] = look
    if line.visible:
        out["line"] = asdict(line)
    if text:
        out["text"] = text
    return out


def _read_shapes(root: ET.Element, theme: Mapping[str, str]) -> list[dict[str, Any]]:
    shapes = []
    for anchor in root:
        start = _point(child(anchor, "from"))
        end, size = _point(child(anchor, "to")), child(anchor, "ext")
        place: dict[str, Any]
        if start is None:
            continue
        if end is not None:
            place = {"from": start, "to": end}
        elif size is not None:  # cdr:absSizeAnchor
            place = {
                "from": start,
                "size": [_number(size, "cx") / EMU_PER_PT, _number(size, "cy") / EMU_PER_PT],
            }
        else:
            continue
        for el in anchor:
            for sp, box in _members(el, _Box()):
                shape = _read_shape(sp, box, theme)
                if shape is not None:
                    shapes.append({**place, **shape})
    return shapes


def _read_plot_place(chart_el: ET.Element | None) -> list[float] | None:
    """The inner plot area where the file lays it out by hand; else None."""
    layout = child(child(child(chart_el, "plotArea"), "layout"), "manualLayout")
    target = child(layout, "layoutTarget")
    if target is None or target.get("val") != "inner":
        return None
    modes = [child(layout, name) for name in ("xMode", "yMode")]
    if any(mode is None or mode.get("val") != "edge" for mode in modes):
        return None
    if any(
        (m := child(layout, n)) is not None and m.get("val") == "edge" for n in ("wMode", "hMode")
    ):
        return None
    place = [_number(child(layout, name), "val", -1.0) for name in "xywh"]
    x, y, w, h = place
    inside = x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= 1.001 and y + h <= 1.001
    return place if inside else None


def read_user_shapes(
    root: ET.Element, theme: Mapping[str, str], part_of: PartOf
) -> dict[str, Any] | None:
    """The shapes drawn on the chart ``root``; None without any, or when their part is missing."""
    ref = child(root, "userShapes")
    data = part_of(ref.get(f"{{{NS_R}}}id") or "") if ref is not None else None
    if not data:
        return None
    if STRICT_PREFIX.encode() in data:
        data = part_to_transitional(data)
    try:
        shapes_root = ET.fromstring(data)
        shapes = _read_shapes(shapes_root, theme)
    except (ET.ParseError, ValueError):  # the chart itself can still be shown
        logger.warning("The shapes drawn on a chart could not be read", exc_info=True)
        return None
    out: dict[str, Any] = {"xml": _own_xml(shapes_root), "shapes": shapes}
    if plot := _read_plot_place(child(root, "chart")):
        out["plot"] = plot
    return out


def _own_xml(root: ET.Element) -> str:
    """The part without what needs other parts, such as pictures, which do not go along."""
    for anchor in list(root):
        if any(name.startswith(f"{{{NS_R}}}") for el in anchor.iter() for name in el.attrib):
            root.remove(anchor)
    return ET.tostring(root, encoding="unicode")


def user_shapes_part(shapes: Mapping[str, Any] | None) -> bytes | None:
    """The part to write for a chart's shapes; None when there is nothing to write."""
    xml = str((shapes or {}).get("xml") or "")
    if not xml:
        return None
    return b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + xml.encode("utf-8")


def plot_place(shapes: Mapping[str, Any] | None, bounds: QRectF) -> QRectF | None:
    """Where in ``bounds`` the pie or doughnut is that the shapes point at, if that is known."""
    place = (shapes or {}).get("plot")
    if not place:
        return None
    x, y, w, h = (float(v) for v in place)
    return QRectF(
        bounds.left() + x * bounds.width(),
        bounds.top() + y * bounds.height(),
        w * bounds.width(),
        h * bounds.height(),
    )


def _rect_of(shape: Mapping[str, Any], bounds: QRectF) -> QRectF:
    left = bounds.left() + shape["from"][0] * bounds.width()
    top = bounds.top() + shape["from"][1] * bounds.height()
    if "size" in shape:
        width, height = (v * PX_PER_PT for v in shape["size"])
    else:
        width = (shape["to"][0] - shape["from"][0]) * bounds.width()
        height = (shape["to"][1] - shape["from"][1]) * bounds.height()
    x, y, w, h = shape["box"]
    return QRectF(left + x * width, top + y * height, w * width, h * height)


def paint_user_shapes(painter: QPainter, shapes: Mapping[str, Any] | None, bounds: QRectF) -> None:
    """Paint the shapes over a chart in ``bounds``, where a unit is a chart pixel."""
    for shape in (shapes or {}).get("shapes") or ():
        painter.save()
        try:
            painter.setClipRect(bounds, Qt.ClipOperation.IntersectClip)
            _paint_shape(painter, shape, _rect_of(shape, bounds))
        finally:
            painter.restore()


def _paint_shape(painter: QPainter, shape: Mapping[str, Any], rect: QRectF) -> None:
    if turn := shape.get("rot"):
        painter.translate(rect.center())
        painter.rotate(float(turn))
        painter.translate(-rect.center())
    # A flip mirrors the outline and leaves the text readable.
    across, down = (-1.0 if shape.get(key) else 1.0 for key in ("fh", "fv"))
    if shape["geom"] in _LINES:  # upright and level lines have no width or no height
        path = create_preset_path("line", 100.0, 100.0)
        scale = (rect.width() / 100.0, rect.height() / 100.0)
    else:
        path = create_preset_path(
            shape["geom"], rect.width(), rect.height(), dict(shape.get("adj") or {})
        )
        scale = (1.0, 1.0)
    path = path * QTransform.fromScale(*scale)
    path.translate(-rect.width() / 2.0, -rect.height() / 2.0)
    path = path * QTransform.fromScale(across, down)
    path.translate(rect.center())
    if fill := shape.get("fill"):
        paint_dml_fill(painter, path, rect, DmlFill(**fill))
    if line := shape.get("line"):
        pen = build_dml_pen(
            dml_color(line["color"], line["alpha"]),
            line["width"] * PX_PER_PT,
            dash=line["dash"],
            custom_dash=line["custom_dash"],
            cap=line["cap"],
            join=line["join"],
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        paint_dml_arrow_heads(painter, path, pen, line["head"], line["tail"])
    if text := shape.get("text"):
        _paint_text(painter, text, rect)


_ALIGN = {
    "ctr": Qt.AlignmentFlag.AlignHCenter,
    "r": Qt.AlignmentFlag.AlignRight,
    "just": Qt.AlignmentFlag.AlignJustify,
}


def _document(text: Mapping[str, Any]) -> QTextDocument:
    doc = QTextDocument()
    doc.setDocumentMargin(0.0)
    cursor = QTextCursor(doc)
    for i, paragraph in enumerate(text["p"]):
        block = QTextBlockFormat()
        block.setAlignment(_ALIGN.get(paragraph.get("algn") or "", Qt.AlignmentFlag.AlignLeft))
        runs = paragraph["r"]
        look = _run_format(runs[0] if runs else {}, text["c"])
        if i:
            cursor.insertBlock(block, look)
        else:
            cursor.setBlockFormat(block)
            cursor.setBlockCharFormat(look)
        for run in runs:
            cursor.insertText(run["t"], _run_format(run, text["c"]))
    return doc


def _run_format(run: Mapping[str, Any], color: str) -> QTextCharFormat:
    font = chart_font()
    font.setPixelSize(max(1, round(float(run.get("sz") or _DEFAULT_SIZE) * PX_PER_PT)))
    font.setBold(bool(run.get("b")))
    font.setItalic(bool(run.get("i")))
    font.setUnderline(bool(run.get("u")))
    look = QTextCharFormat()
    look.setFont(font)
    look.setForeground(QBrush(QColor(run.get("c") or color)))
    return look


def _paint_text(painter: QPainter, text: Mapping[str, Any], rect: QRectF) -> None:
    left, top, right, bottom = (float(v) * PX_PER_PT for v in text["ins"])
    inner = rect.adjusted(left, top, -right, -bottom)
    doc = _document(text)
    if text["wrap"] and inner.width() > 1.0:
        doc.setTextWidth(inner.width())
    else:
        option = QTextOption(doc.defaultTextOption())
        option.setWrapMode(QTextOption.WrapMode.NoWrap)
        doc.setDefaultTextOption(option)
        doc.setTextWidth(doc.idealWidth())
    size = doc.size()
    first = text["p"][0].get("algn")
    spare = inner.width() - size.width()
    x = inner.left() + spare * {"ctr": 0.5, "r": 1.0}.get(first or "", 0.0)
    y = inner.top() + (inner.height() - size.height()) * {"ctr": 0.5, "b": 1.0}.get(
        text["anchor"], 0.0
    )
    painter.translate(QPointF(x, y))
    doc.drawContents(painter)


__all__ = [
    "CT_USER_SHAPES",
    "REL_USER_SHAPES",
    "PartOf",
    "paint_user_shapes",
    "plot_place",
    "read_user_shapes",
    "user_shapes_part",
]
