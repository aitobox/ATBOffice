# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What the parts of a SmartArt diagram say, for every editor (no Qt).

Office stores a drawing of a diagram next to its data (``diagrams/drawing*.xml``). A file
saved without one is laid out here from the data model: process row, cycle, hierarchy or
list, like the original ``smartArtFromData``.
"""

from __future__ import annotations

import colorsys
import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from atboffice.drawing.diagram_layouts import (
    DiagramPart,
    block_list_parts,
    common_font_size,
    equation_parts,
    radial_parts,
    text_room,
    timeline_parts,
)
from atboffice.drawing.dml import COLOR_TAGS, child, local_name, resolve_color
from atboffice.vfs import etree as ET


def drawing_rel_id(data: ET.Element | None, drawing_rels: Iterable[str]) -> str | None:
    """The relationship of a diagram's stored drawing.

    The data part names it in ``dsp:dataModelExt/@relId``. Otherwise the only one of
    ``drawing_rels`` (relationships to diagram drawings) is used; of several, none is
    known to be the right one.
    """
    known = list(drawing_rels)
    for el in data.iter() if data is not None else ():
        if local_name(el.tag) == "dataModelExt" and el.get("relId"):
            if el.get("relId") in known:
                return el.get("relId")
            break
    return known[0] if len(known) == 1 else None


def _pick_list_color(lst: ET.Element, idx: int, count: int, theme: Mapping[str, str]) -> str | None:
    """Pick the color a ``dgm:*ClrLst`` gives the ``idx``-th of ``count`` shapes.

    ``repeat`` keeps the last color for later shapes, ``cycle`` wraps around and ``span``
    spreads the list over all shapes (the nearest stop is used, without blending).
    """
    colors = [
        res[0]
        for c in lst
        if local_name(c.tag) in COLOR_TAGS and (res := resolve_color(c, theme)) is not None
    ]
    if not colors:
        return None
    n = len(colors)
    meth = lst.get("meth", "repeat") or "repeat"
    if meth == "cycle":
        return colors[idx % n]
    if meth == "span" and n > 1 and count > 1:
        return colors[min(n - 1, round(idx * (n - 1) / (count - 1)))]
    return colors[min(max(idx, 0), n - 1)]


_HEX_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")


def _between(a: str, b: str, t: float) -> str:
    """The colour ``t`` of the way from ``a`` to ``b``, by hue, saturation and lightness."""
    one, other = (
        colorsys.rgb_to_hls(*(int(c[i : i + 2], 16) / 255.0 for i in (1, 3, 5))) for c in (a, b)
    )
    mixed = (p + (q - p) * t for p, q in zip(one, other, strict=True))
    return "#{:02X}{:02X}{:02X}".format(*(round(255 * v) for v in colorsys.hls_to_rgb(*mixed)))


def diagram_color(
    colors: ET.Element | None,
    label: str,
    part: str,
    index: int,
    count: int,
    theme: Mapping[str, str],
) -> tuple[str, float] | None:
    """Colour and opacity the colors part gives the ``index``-th of ``count`` shapes (#1273).

    ``label`` is the ``styleLbl`` of the shape and ``part`` one of ``fill``, ``lin``, ``effect``
    and ``txFill``. Colours spread over the shapes blend into each other, as in Office.
    """
    entry = next(
        (
            el
            for el in (colors if colors is not None else ())
            if local_name(el.tag) == "styleLbl" and el.get("name") == label
        ),
        None,
    )
    listed = child(entry, f"{part}ClrLst")
    found = [
        res
        for el in (listed if listed is not None else ())
        if local_name(el.tag) in COLOR_TAGS
        and (res := resolve_color(el, theme)) is not None
        and _HEX_COLOR.fullmatch(res[0])
    ]
    if not found or listed is None:
        return None
    method, last = listed.get("meth", "span"), len(found) - 1
    if method == "cycle":
        return found[index % len(found)]
    if method == "repeat" or not last or count < 2:
        return found[min(index, last)]
    place = min(1.0, index / (count - 1)) * last
    low = min(int(place), last - 1)
    (a, alpha_a), (b, alpha_b) = found[low], found[low + 1]
    t = place - low
    return _between(a, b, t), alpha_a + (alpha_b - alpha_a) * t


def smartart_text_colors(
    data: ET.Element | None, colors: ET.Element | None, theme: Mapping[str, str]
) -> dict[str, str]:
    """Map each presentation point's ``modelId`` to its text color from the colors part.

    The text fill of a diagram shape comes from the colors definition
    (``dgm:styleLbl/dgm:txFillClrLst``) for the point's ``presStyleLbl``. Word paints with
    it even when the cached drawing's ``fontRef`` names another color (tdf#54095, where the
    drawing says ``lt1`` on a white box and Word shows ``dk2`` text).
    """
    if data is None or colors is None:
        return {}
    tx_fill: dict[str, ET.Element] = {}
    for lbl in colors.iter():
        if local_name(lbl.tag) != "styleLbl":
            continue
        lst = child(lbl, "txFillClrLst")
        if lst is not None and len(lst):
            tx_fill[lbl.get("name", "")] = lst
    if not tx_fill:
        return {}
    out: dict[str, str] = {}
    for pt in data.iter():
        if local_name(pt.tag) != "pt" or pt.get("type") != "pres":
            continue
        pr_set = child(pt, "prSet")
        if pr_set is None:
            continue
        lst = tx_fill.get(pr_set.get("presStyleLbl", "") or "")
        if lst is None:
            continue
        try:
            idx = int(pr_set.get("presStyleIdx", "0") or "0")
            cnt = int(pr_set.get("presStyleCnt", "1") or "1")
        except ValueError:
            idx, cnt = 0, 1
        color = _pick_list_color(lst, idx, cnt, theme)
        if color:
            out[pt.get("modelId", "")] = color
    return out


#: What a ``dgm:spPr`` holds besides the look of its shape.
_PLACE_TAGS = frozenset({"xfrm", "prstGeom", "custGeom"})


class _Node:
    __slots__ = ("id", "type", "text", "kids", "point")

    def __init__(
        self, node_id: str, node_type: str, text: str, point: ET.Element | None = None
    ) -> None:
        self.id = node_id
        self.type = node_type
        self.text = text
        self.kids: list[_Node] = []
        self.point = point  # its ``dgm:pt``


def _data_nodes(data: ET.Element) -> list[_Node]:
    """Top-level nodes of a ``dgm:dataModel`` with their children, in source order."""
    pts: dict[str, _Node] = {}
    for pt in data.iter():
        if local_name(pt.tag) != "pt":
            continue
        typ = pt.get("type", "node") or "node"
        if typ not in ("node", "doc"):
            continue
        t_el = child(pt, "t")
        text = ""
        if t_el is not None:
            paras = [
                "".join(t.text or "" for t in ap.iter() if local_name(t.tag) == "t")
                for ap in t_el
                if local_name(ap.tag) == "p"
            ]
            text = " ".join(paras).strip()
        pts[pt.get("modelId", "")] = _Node(pt.get("modelId", ""), typ, text, pt)

    parent: dict[str, _Node] = {}
    links: dict[str, list[tuple[int, _Node]]] = {}
    for cxn in data.iter():
        if local_name(cxn.tag) != "cxn" or (cxn.get("type", "parOf") or "parOf") != "parOf":
            continue
        src, dst = pts.get(cxn.get("srcId", "")), pts.get(cxn.get("destId", ""))
        if src is None or dst is None:
            continue
        try:
            order = int(cxn.get("srcOrd", "0") or "0")
        except ValueError:
            order = 0
        links.setdefault(src.id, []).append((order, dst))
        parent[dst.id] = src
    for node in pts.values():
        node.kids = [n for _, n in sorted(links.get(node.id, []), key=lambda t: t[0])]
    root = next((n for n in pts.values() if n.type == "doc"), None)
    if root is not None:
        return root.kids
    return [n for n in pts.values() if n.id not in parent]


@dataclass
class DiagramBox:
    """A shape of a laid out diagram; sizes are points."""

    x: float
    y: float
    w: float
    h: float
    geometry: str
    lines: list[str]
    font_size: float = 0.0
    bullets: bool = False  # the lines from ``first_bullet`` on are bullets
    is_arrow: bool = False  # joins two shapes, without text
    first_bullet: int = 1
    rotation: float = 0.0  # degrees clockwise
    is_bare: bool = False  # only its text shows
    # What the colours and the quick style of the diagram call the shape (#1273), and the how
    # manieth of ``count`` it is; empty for a shape that stands in for one of Office's.
    style: str = ""
    index: int = 0
    count: int = 1
    # What someone has set for this very shape (#1381).
    own_look: ET.Element | None = None  # ``dgm:spPr``, before the colours and the quick style
    bold: bool = False  # the node's own lines
    anchor: str = "ctr"  # of the text: "t", "ctr" or "b"
    margin: float = 0.1  # beside the text, in font sizes


def _descendants(node: _Node) -> list[str]:
    """The texts below ``node``, from the top down."""
    out: list[str] = []
    for kid in node.kids:
        out += [kid.text] if kid.text else []
        out += _descendants(kid)
    return out


def _look_of(points: Iterable[ET.Element | None]) -> ET.Element | None:
    """The first ``dgm:spPr`` of ``points`` that says more than place and outline (#1385)."""
    for pt in points:
        look = child(pt, "spPr")
        if any(local_name(el.tag) not in _PLACE_TAGS for el in (look if look is not None else ())):
            return look
    return None


def _styled_boxes(
    parts: Sequence[DiagramPart], nodes: Sequence[_Node], data: ET.Element
) -> list[DiagramBox]:
    """Boxes for ``parts`` with the text of the ``nodes`` they show, all in one size."""
    shown: dict[tuple[str, str], list[ET.Element]] = {}  # by node and ``styleLbl``
    for (node_id, _name), pt in _presentation_points(data).items():
        pr_set = child(pt, "prSet")
        label = pr_set.get("presStyleLbl", "") if pr_set is not None else ""
        shown.setdefault((node_id, label), []).append(pt)
    lists_apart = {part.item for part in parts if part.kind == "list"}
    texts: list[tuple[list[str], int]] = []  # the lines, and how many are the node's own
    for i, node in enumerate(nodes):
        own = [node.text] if node.text else []
        texts.append((own if i in lists_apart else [*own, *_descendants(node)], len(own)))
    size = common_font_size(
        [(texts[p.item][0], *text_room(p)) for p in parts if p.kind == "node" and texts[p.item][0]]
    )
    list_size = common_font_size(
        [(_descendants(nodes[p.item]), p.h, p.w) for p in parts if p.kind == "list"]
    )
    out: list[DiagramBox] = []
    for p in parts:
        look: dict[str, Any] = {
            "rotation": p.rotation,
            "style": p.style,
            "index": p.index,
            "count": p.count,
        }
        place = (p.x, p.y, p.w, p.h, p.geometry)
        if p.kind == "node":
            lines, own = texts[p.item]
            node = nodes[p.item]
            # What is set for the shape goes before what is set for its item.
            look["own_look"] = _look_of([*shown.get((node.id, p.style), ()), node.point])
            out.append(DiagramBox(*place, lines, size, len(lines) > own, first_bullet=own, **look))
            continue
        out.append(DiagramBox(*place, [], is_arrow=p.kind == "arrow", **look))
        if p.kind == "list":  # its shape is turned, but the text stands upright on it
            middle_x, middle_y = p.x + p.w / 2.0, p.y + p.h / 2.0
            upright = (middle_x - p.h / 2.0, middle_y - p.w / 2.0, p.h, p.w, "rect")
            bare = {**look, "rotation": 0.0, "is_bare": True, "first_bullet": 0}
            out.append(DiagramBox(*upright, _descendants(nodes[p.item]), list_size, True, **bare))
    return out


def _presentation_points(data: ET.Element) -> dict[tuple[str, str], ET.Element]:
    """The ``dgm:pt`` of the shapes, by the node they show and their name in the layout."""
    out: dict[tuple[str, str], ET.Element] = {}
    for pt in data.iter():
        if local_name(pt.tag) == "pt" and pt.get("type") == "pres":
            shown = child(pt, "prSet")
            if shown is not None:
                out[shown.get("presAssocID", ""), shown.get("presName", "")] = pt
    return out


def _resized(pt: ET.Element | None) -> float:
    """How many times as wide as in the layout someone has made the shape of ``pt``."""
    shown = child(pt, "prSet")
    try:
        share = float(shown.get("custScaleX", "100000")) / 100000.0 if shown is not None else 1.0
    except ValueError:
        return 1.0
    return share if math.isfinite(share) and share > 0.0 else 1.0


def _own_text_look(node: _Node) -> tuple[float | None, bool]:
    """The size someone has chosen for the text of ``node``, if any, and whether it is bold."""
    body = child(node.point, "t")
    runs = (el for el in (body.iter() if body is not None else ()) if local_name(el.tag) == "r")
    look = child(next(runs, None), "rPr")
    if look is None:
        return None, False
    shown, size = child(node.point, "prSet"), None
    if shown is not None and shown.get("custT") in ("1", "true"):
        try:
            size = float(look.get("sz", "0")) / 100.0
        except ValueError:
            size = None
    return size or None, look.get("b") in ("1", "true")


def _timeline_boxes(
    data: ET.Element, nodes: Sequence[_Node], width: float, height: float
) -> list[DiagramBox]:
    """The boxes of ``hProcess11`` (#1381)."""
    margin = 0.56  # what Office leaves free where a layout names no margins
    points = _presentation_points(data)
    sides = ["B" if i % 2 else "A" for i in range(len(nodes))]
    shares = [_resized(points.get((n.id, f"text{s}"))) for n, s in zip(nodes, sides, strict=True)]
    reverse = any(
        local_name(el.tag) == "dir" and el.get("val") == "rev"
        for pt in points.values()
        for el in pt.iter()
    )
    parts = timeline_parts(shares, width, height, reverse)
    texts = [[t for t in (node.text, *_descendants(node)) if t] for node in nodes]
    looks = [_own_text_look(node) for node in nodes]
    size = common_font_size(
        [
            (texts[p.item], p.w, p.h)
            for p in parts
            if p.kind == "node" and texts[p.item] and looks[p.item][0] is None
        ],
        margin,
    )
    arrow = next((pt for (_node, name), pt in points.items() if name == "arrow"), None)
    out: list[DiagramBox] = []
    for p in parts:
        box = DiagramBox(p.x, p.y, p.w, p.h, p.geometry, [], rotation=p.rotation)
        box.style, box.index, box.count = p.style, p.index, p.count
        if p.kind == "node":
            chosen, box.bold = looks[p.item]
            box.lines, box.font_size = texts[p.item], chosen or size
            box.first_bullet = 1 if nodes[p.item].text else 0
            box.bullets = len(box.lines) > box.first_bullet
            box.is_bare, box.margin = True, margin
            box.anchor = "t" if p.item % 2 else "b"  # next to the arrow
        else:
            dot = points.get((nodes[p.item].id, f"circle{sides[p.item]}"))
            box.own_look = child(arrow if p.kind == "band" else dot, "spPr")
        out.append(box)
    return out


def _office_boxes(
    family: str, data: ET.Element, tops: list[_Node], width: float, height: float
) -> list[DiagramBox] | None:
    """The boxes of a layout Office's own measures are known for; None for any other."""
    if family == "equation1":
        return _styled_boxes(equation_parts(len(tops), width, height), tops, data)
    if family == "radial5":  # only the first item is shown, with those below it around it
        centre = _Node(tops[0].id, tops[0].type, tops[0].text, tops[0].point)
        around = tops[0].kids
        return _styled_boxes(radial_parts(len(around), width, height), [centre, *around], data)
    if family == "vlist5":
        held = [bool(_descendants(node)) for node in tops]
        return _styled_boxes(block_list_parts(held, width, height), tops, data)
    if family == "hprocess11":
        return _timeline_boxes(data, tops, width, height)
    return None


def layout_data_model(
    data: ET.Element, layout_id: str, width: float, height: float
) -> list[DiagramBox]:
    """Shapes for a ``dgm:dataModel`` in a frame of ``width`` x ``height`` points."""
    tops = _data_nodes(data)
    if not tops or width <= 0 or height <= 0:
        return []
    family = (layout_id or "").lower().rsplit("/", 1)[-1]
    known = _office_boxes(family, data, tops, width, height)
    if known is not None:
        return known
    boxes: list[DiagramBox] = []

    def box(
        x: float,
        y: float,
        bw: float,
        bh: float,
        node: _Node,
        sub: list[str] | None,
        geom: str = "roundRect",
    ) -> None:
        lines = [t for t in [node.text, *(sub or [])] if t]
        longest = max([4, *(len(t) for t in lines)])
        size = max(7.0, min(18.0, bh / (len(lines) * 1.6 + 0.6), bw / longest * 1.7))
        look = _look_of([node.point])
        boxes.append(DiagramBox(x, y, bw, bh, geom, lines, size, bool(sub), own_look=look))

    def arrow(x: float, y: float, aw: float, ah: float) -> None:
        boxes.append(DiagramBox(x, y, aw, ah, "rightArrow", [], is_arrow=True))

    kind = (layout_id or "").lower()
    n = len(tops)
    w, h = width, height
    if re.search(r"process|chevron|arrow", kind):
        gap = min(w / (n * 4), 30.0)
        bw = (w - gap * (n - 1)) / n
        bh = min(h, bw * 0.75)
        y = (h - bh) / 2
        for i, node in enumerate(tops):
            box(i * (bw + gap), y, bw, bh, node, [k.text for k in node.kids])
            if i < n - 1:
                arrow(i * (bw + gap) + bw + gap * 0.15, h / 2 - gap * 0.35, gap * 0.7, gap * 0.7)
    elif "cycle" in kind:
        r = min(w, h) / 2
        bw = min(r * 0.8, (2 * math.pi * r * 0.55) / n)
        bh = bw * 0.6
        for i, node in enumerate(tops):
            a = -math.pi / 2 + i * 2 * math.pi / n
            box(
                w / 2 + (r - bw / 2) * math.cos(a) - bw / 2,
                h / 2 + (r - bh / 2) * math.sin(a) - bh / 2,
                bw,
                bh,
                node,
                None,
                "ellipse",
            )
    elif re.search(r"hierarchy|orgchart", kind):
        levels: list[list[_Node]] = []

        def walk(node: _Node, depth: int) -> None:
            while len(levels) <= depth:
                levels.append([])
            levels[depth].append(node)
            for k in node.kids:
                walk(k, depth + 1)

        for t in tops:
            walk(t, 0)
        lh = h / len(levels)
        for depth, row in enumerate(levels):
            bw = min(w / len(row) * 0.85, w * 0.3)
            gap = (w - bw * len(row)) / (len(row) + 1)
            for i, node in enumerate(row):
                box(gap + i * (bw + gap), depth * lh + lh * 0.12, bw, lh * 0.7, node, None)
    else:
        gap = min(h / (n * 6), 8.0)
        bh = (h - gap * (n - 1)) / n
        for i, node in enumerate(tops):
            box(0.0, i * (bh + gap), w, bh, node, [k.text for k in node.kids])
    return boxes
