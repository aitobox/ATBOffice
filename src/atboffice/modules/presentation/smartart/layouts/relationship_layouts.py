# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Relationship category layouts for SmartArt (venn, target, linearVenn, funnel).

``equation1``, ``radial5`` and ``radial3`` are Office's Equation, Diverging Radial (#1273) and
Radial Venn (#1281), whose measures all editors share (:mod:`atboffice.drawing.diagram_layouts`).
"""

from __future__ import annotations

import math
from typing import Any

from atboffice.drawing.diagram_layouts import (
    DiagramPart,
    equation_parts,
    overlapping_radial_parts,
    radial_parts,
    text_room,
)
from atboffice.modules.presentation.smartart.item import SmartArtItem
from atboffice.modules.presentation.smartart.layouts.base import (
    lines_of,
    node_shape,
    poly_box,
    tb,
)


def make_venn(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Basic Venn."""
    n = max(1, len(items))
    s_dim = min(box["w"], box["h"])
    cx = box["x"] + box["w"] / 2.0
    cy = box["y"] + box["h"] / 2.0

    k = 0.0 if n == 1 else (0.35 if n == 2 else 0.375 / math.sin(math.pi / n))
    d = s_dim / (1.0 + 2.0 * k)
    r = k * d

    out: list[dict[str, Any]] = []
    for i, it in enumerate(items):
        t = (0.0 if i else math.pi) if n == 2 else -math.pi / 2.0 + (2.0 * math.pi * i) / n
        ex = cx + r * math.cos(t)
        ey = cy + r * math.sin(t)
        x = ex - d / 2.0
        y = ey - d / 2.0
        off = 0.0 if n == 1 else d * 0.18
        out.append(
            node_shape(
                it,
                i,
                n,
                "ellipse",
                x,
                y,
                d,
                d,
                {
                    "styleLbl": "vennNode1",
                    "alpha": 0.5,
                    "text": {
                        "lines": lines_of(it, False),
                        "box": tb(
                            ex + off * math.cos(t) - d * 0.3,
                            ey + off * math.sin(t) - d * 0.22,
                            d * 0.6,
                            d * 0.44,
                        ),
                        "anchor": "ctr",
                        "align": "ctr",
                    },
                },
            )
        )
    return out


def make_target(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Basic Target."""
    n = max(1, len(items))
    s_dim = min(box["w"], box["h"])
    cx = box["x"] + box["w"] / 2.0
    cy = box["y"] + box["h"] / 2.0

    out: list[dict[str, Any]] = []
    for i, it in enumerate(items):
        d = s_dim * (n - i) / n
        inner = s_dim * (n - i - 1) / n
        x = cx - d / 2.0
        y = cy - d / 2.0
        if i == n - 1:
            band = tb(cx - d * 0.35, cy - d * 0.25, d * 0.7, d * 0.5)
        else:
            band = tb(cx - d * 0.3, y + d * 0.02, d * 0.6, max(0.01, (d - inner) / 2.0 * 0.96))
        out.append(
            node_shape(
                it,
                i,
                n,
                "ellipse",
                x,
                y,
                d,
                d,
                {
                    "text": {
                        "lines": lines_of(it, False),
                        "box": band,
                        "anchor": "ctr",
                        "align": "ctr",
                    }
                },
            )
        )
    return out


def make_linear_venn(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Linear Venn."""
    n = max(1, len(items))
    ov = 0.75
    d = min(box["h"], box["w"] / (1.0 + (n - 1) * ov))
    x0 = box["x"] + (box["w"] - d * (1.0 + (n - 1) * ov)) / 2.0
    y = box["y"] + (box["h"] - d) / 2.0

    out: list[dict[str, Any]] = []
    for i, it in enumerate(items):
        x = x0 + i * d * ov
        mid = 0.1 if i == 0 else (0.3 if i == n - 1 else 0.2)
        out.append(
            node_shape(
                it,
                i,
                n,
                "ellipse",
                x,
                y,
                d,
                d,
                {
                    "styleLbl": "vennNode1",
                    "alpha": 0.5,
                    "text": {
                        "lines": lines_of(it, False),
                        "box": tb(x + d * mid, y + d * 0.3, d * 0.6, d * 0.4),
                        "anchor": "ctr",
                        "align": "ctr",
                    },
                },
            )
        )
    return out


def make_funnel(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Funnel."""
    if not items:
        return []
    n = len(items)
    layers = items[:-1] if n > 1 else []
    last = items[-1]

    big_w = min(box["w"], box["h"] * 1.15)
    x0 = box["x"] + (box["w"] - big_w) / 2.0
    d = big_w * 0.3
    fh = box["h"] - d * 1.05
    lh = fh / len(layers) if layers else 0.0
    spout = big_w * 0.22

    out: list[dict[str, Any]] = []
    for i, it in enumerate(layers):
        w_top = big_w - (big_w - spout) * i / len(layers)
        w_bot = big_w - (big_w - spout) * (i + 1) / len(layers)
        x = box["x"] + (box["w"] - w_top) / 2.0
        y = box["y"] + i * lh
        inset = (w_top - w_bot) / 2.0
        hh = lh * 0.94
        poly = [
            [x, y],
            [x + w_top, y],
            [x + w_top - inset, y + hh],
            [x + inset, y + hh],
        ]
        g = poly_box(poly)
        out.append(
            node_shape(
                it,
                i,
                n,
                "poly",
                g["x"],
                g["y"],
                g["w"],
                g["h"],
                {
                    "poly": g["poly"],
                    "text": {
                        "lines": lines_of(it, False),
                        "box": tb(x + inset * 0.5, y, max(0.01, w_bot + inset), hh),
                        "anchor": "ctr",
                        "align": "ctr",
                    },
                },
            )
        )

    cx = x0 + big_w / 2.0
    y_last = box["y"] + box["h"] - d
    out.append(
        node_shape(
            last,
            n - 1,
            n,
            "ellipse",
            cx - d / 2.0,
            y_last,
            d,
            d,
            {
                "text": {
                    "lines": lines_of(last, False),
                    "box": tb(cx - d * 0.354, y_last + d * 0.146, d * 0.708, d * 0.708),
                    "anchor": "ctr",
                    "align": "ctr",
                }
            },
        )
    )
    return out


def _placed(
    parts: list[DiagramPart], items: list[SmartArtItem], box: dict[str, float]
) -> list[dict[str, Any]]:
    """The shapes of ``parts``, which lie in a frame as large as ``box``."""
    out: list[dict[str, Any]] = []
    for part in parts:
        x, y = box["x"] + part.x, box["y"] + part.y
        look = {"styleLbl": part.style, "colorIdx": part.index, "colorCnt": part.count}
        if part.kind == "arrow":
            place = {"x": x, "y": y, "w": part.w, "h": part.h, "rot": part.rotation}
            arrow = {"role": "arrow", "geom": part.geometry, "itemId": items[part.item].id}
            if part.geometry == "rightArrow":
                arrow["adj"] = [60000, 50000]
            out.append({**arrow, **place, "level": 0, **look})
            continue
        room_w, room_h = text_room(part)
        text = {
            "lines": lines_of(items[part.item], True),
            "box": tb(x + (part.w - room_w) / 2, y + (part.h - room_h) / 2, room_w, room_h),
            "anchor": "ctr",
            "align": "ctr",
        }
        place = (x, y, part.w, part.h)
        out.append(
            node_shape(
                items[part.item],
                part.index,
                part.count,
                part.geometry,
                *place,
                {**look, "text": text},
            )
        )
    return out


def make_equation(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Equation: circles joined by plus signs, and an equals sign before the last one."""
    return _placed(equation_parts(len(items), box["w"], box["h"]), items, box)


def make_diverging_radial(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Diverging Radial: arrows from the first item to those below it, all around it.

    A flat list has no items below the first; there the others stand around it.
    """
    if not items:
        return []
    around = items[0].kids or items[1:]
    # The items around the middle are no bullets in it.
    centre = SmartArtItem(id=items[0].id, text=items[0].text)
    return _placed(radial_parts(len(around), box["w"], box["h"]), [centre, *around], box)


def make_radial_venn(items: list[SmartArtItem], box: dict[str, float]) -> list[dict[str, Any]]:
    """Radial Venn: see-through circles that overlap the one of the first item (#1281)."""
    if not items:
        return []
    around = items[0].kids or items[1:]
    centre = SmartArtItem(id=items[0].id, text=items[0].text)
    parts = overlapping_radial_parts(len(around), box["w"], box["h"])
    shapes = _placed(parts, [centre, *around], box)
    for shape in shapes:
        shape.update(alpha=0.5, edge=2.0)
        shape["text"]["margins"] = (0.1, 0.1)
    return shapes
