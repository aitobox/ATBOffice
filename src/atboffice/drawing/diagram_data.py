# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What the parts of a SmartArt diagram say, for every editor (no Qt).

Office stores a drawing of a diagram next to its data (``diagrams/drawing*.xml``). A file
saved without one is laid out here from the data model: process row, cycle, hierarchy or
list, like the original ``smartArtFromData``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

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


class _Node:
    __slots__ = ("id", "type", "text", "kids")

    def __init__(self, node_id: str, node_type: str, text: str) -> None:
        self.id = node_id
        self.type = node_type
        self.text = text
        self.kids: list[_Node] = []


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
        pts[pt.get("modelId", "")] = _Node(pt.get("modelId", ""), typ, text)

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
    bullets: bool = False  # the lines after the first are bullets
    is_arrow: bool = False  # joins two shapes, without text


def layout_data_model(
    data: ET.Element, layout_id: str, width: float, height: float
) -> list[DiagramBox]:
    """Shapes for a ``dgm:dataModel`` in a frame of ``width`` x ``height`` points."""
    tops = _data_nodes(data)
    if not tops or width <= 0 or height <= 0:
        return []
    boxes: list[DiagramBox] = []

    def box(
        x: float,
        y: float,
        bw: float,
        bh: float,
        text: str,
        sub: list[str] | None,
        geom: str = "roundRect",
    ) -> None:
        lines = [t for t in [text, *(sub or [])] if t]
        longest = max([4, *(len(t) for t in lines)])
        size = max(7.0, min(18.0, bh / (len(lines) * 1.6 + 0.6), bw / longest * 1.7))
        boxes.append(DiagramBox(x, y, bw, bh, geom, lines, size, bool(sub)))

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
            box(i * (bw + gap), y, bw, bh, node.text, [k.text for k in node.kids])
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
                node.text,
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
                box(gap + i * (bw + gap), depth * lh + lh * 0.12, bw, lh * 0.7, node.text, None)
    else:
        gap = min(h / (n * 6), 8.0)
        bh = (h - gap * (n - 1)) / n
        for i, node in enumerate(tops):
            box(0.0, i * (bh + gap), w, bh, node.text, [k.text for k in node.kids])
    return boxes
