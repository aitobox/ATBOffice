# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What a VML shape gets from the ``v:shapetype`` it names (#1134).

A type states attributes its shapes leave out and an outline that depends on adjustment
values: ``@2`` in a path is the result of the third ``v:f`` formula, ``#0`` the first
adjustment. Lines and Bézier curves are understood; an outline with arcs is not read.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from typing import Any

from atboffice.drawing.dml import local_name
from atboffice.vfs import etree as ET

Attr = Callable[[ET.Element, str], str | None]

#: Attributes a shape takes from its type when it does not state them itself.
INHERITED = frozenset({"filled", "stroked", "spt", "oned", "coordsize", "adj", "path"})
#: o:spt of connectors -> DrawingML preset, for files that leave the type out.
CONNECTOR_PRESETS: dict[int, str] = {
    32: "line",
    33: "bentConnector2",
    34: "bentConnector3",
    35: "bentConnector4",
    36: "bentConnector5",
    37: "curvedConnector2",
    38: "curvedConnector3",
    39: "curvedConnector4",
    40: "curvedConnector5",
}

_COMMAND = re.compile(r"(n[fs]|q[xyb]|a[elrt]|w[ar]|h[a-i]|[a-zA-Z])([^a-zA-Z]*)")
_VALUE = re.compile(r"[@#]?-?\d+(?:\.\d+)?|,")


def shape_type(
    shape: ET.Element, shapetypes: Mapping[str, ET.Element] | None, attr: Attr
) -> ET.Element | None:
    """The ``v:shapetype`` ``shape`` names, if it has been read."""
    return (shapetypes or {}).get((attr(shape, "type") or "").lstrip("#"))


def with_type(shapetype: ET.Element | None, attr: Attr) -> Attr:
    """``attr``, falling back on ``shapetype`` for the attributes shapes inherit."""

    def get(elem: ET.Element, name: str) -> str | None:
        own = attr(elem, name)
        if own is None and shapetype is not None and name in INHERITED:
            return attr(shapetype, name)
        return own

    return get


def is_never_filled(shape: ET.Element, shapetype: ET.Element | None, attr: Attr) -> bool:
    """Whether the ``v:path`` of the shape or its type says ``fillok="f"``."""
    for elem in (shape, shapetype):
        path = _child(elem, "path")
        value = attr(path, "fillok") if path is not None else None
        if value is not None:
            return value.lower() in ("f", "false")
    return False


def _child(elem: ET.Element | None, name: str) -> ET.Element | None:
    if elem is None:
        return None
    return next((c for c in elem if local_name(c.tag) == name), None)


def adjustments(shape: ET.Element, shapetype: ET.Element | None, attr: Attr) -> list[float]:
    """The ``adj`` values; one a shape leaves empty is that of its type."""
    own, base = (
        ((attr(e, "adj") if e is not None else None) or "").split(",") for e in (shape, shapetype)
    )
    out: list[float] = []
    if not any((*own, *base)):
        return out
    for i in range(max(len(own), len(base))):
        values = (part[i] for part in (own, base) if i < len(part))
        out.append(next((v for raw in values if (v := _number(raw)) is not None), 0.0))
    return out


def _number(raw: str) -> float | None:
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def formula_values(
    shape: ET.Element,
    shapetype: ET.Element | None,
    adj: list[float],
    size: tuple[float, float],
    attr: Attr,
) -> list[float] | None:
    """The results of the ``v:formulas``, or None when one cannot be worked out."""
    holder = _child(shape, "formulas")
    if holder is None:
        holder = _child(shapetype, "formulas")
    names = {
        "width": size[0],
        "height": size[1],
        "xcenter": size[0] / 2.0,
        "ycenter": size[1] / 2.0,
    }
    out: list[float] = []
    for f in holder if holder is not None else ():
        if local_name(f.tag) != "f":
            continue
        operator, *raw = (attr(f, "eqn") or "").split() or [""]
        try:
            args = [names[a] if a in names else _operand(a, out, adj) for a in raw]
            result = _calculate(operator.lower(), [*args, 0.0, 0.0, 0.0][:3])
        except (IndexError, ValueError, OverflowError, ZeroDivisionError):
            return None
        if not math.isfinite(result):
            return None
        out.append(result)
    return out


def _operand(token: str, results: list[float], adj: list[float]) -> float:
    if token[0] == "@":
        return results[int(token[1:])]
    if token[0] == "#":
        return adj[int(token[1:])]
    return float(token)


def _calculate(operator: str, args: list[float]) -> float:
    a, b, c = args
    angle = math.radians(b / 65536.0)  # angles are in 65536ths of a degree
    if operator == "val":
        return a
    if operator == "sum":
        return a + b - c
    if operator in ("prod", "product"):
        return a * b / c
    if operator == "mid":
        return (a + b) / 2.0
    if operator == "abs":
        return abs(a)
    if operator == "min":
        return min(a, b)
    if operator == "max":
        return max(a, b)
    if operator == "if":
        return b if a > 0 else c
    if operator == "sqrt":
        return math.sqrt(a)
    if operator == "mod":
        return math.sqrt(a * a + b * b + c * c)
    if operator == "sin":
        return a * math.sin(angle)
    if operator == "cos":
        return a * math.cos(angle)
    if operator == "tan":
        return a * math.tan(angle)
    raise ValueError(f"unknown VML formula {operator!r}")


def _arguments(text: str, results: list[float], adj: list[float]) -> list[float]:
    """The numbers after a path command, where nothing between two commas means 0."""
    out: list[float] = []
    waiting = True
    tokens = _VALUE.findall(text)
    for token in tokens:
        if token != ",":
            out.append(_operand(token, results, adj))
            waiting = False
        else:
            if waiting:
                out.append(0.0)
            waiting = True
    if tokens and waiting:
        out.append(0.0)
    return out


def parse_path(
    path: str, size: tuple[float, float], results: list[float], adj: list[float]
) -> dict[str, Any] | None:
    """A VML path as DrawingML ``custom_path``, or None for one with other commands."""
    cmds: list[list[Any]] = []
    x = y = 0.0
    for match in _COMMAND.finditer(path):
        name = match[1].lower()
        try:
            args = _arguments(match[2], results, adj)
        except (IndexError, ValueError):
            return None
        if name in ("m", "t"):
            if len(args) < 2:
                return None
            x, y = (args[0], args[1]) if name == "m" else (x + args[0], y + args[1])
            cmds.append(["M", x, y])
        elif name in ("l", "r"):
            for i in range(0, len(args) - 1, 2):
                x, y = args[i : i + 2] if name == "l" else (x + args[i], y + args[i + 1])
                cmds.append(["L", x, y])
        elif name in ("c", "v"):
            for i in range(0, len(args) - 5, 6):
                dx, dy = (0.0, 0.0) if name == "c" else (x, y)
                points = [v + (dy if k % 2 else dx) for k, v in enumerate(args[i : i + 6])]
                x, y = points[4:]
                cmds.append(["C", *points])
        elif name == "x":
            cmds.append(["Z"])
        elif name != "e":
            return None
    if not any(c[0] in "LC" for c in cmds) or cmds[0][0] != "M":
        return None
    return {"paths": [{"w": max(1.0, size[0]), "h": max(1.0, size[1]), "cmds": cmds}]}


__all__ = [
    "CONNECTOR_PRESETS",
    "INHERITED",
    "adjustments",
    "formula_values",
    "is_never_filled",
    "parse_path",
    "shape_type",
    "with_type",
]
