# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Gradient-filled text runs (``a:rPr/a:gradFill``) that say more than stops and an angle.

``TextRun.grad`` holds the stops and the angle of every gradient. One with see-through stops,
colour transforms, a path (circle, rectangle) or tiling also has, for painting, ``alphas``,
``path``, ``focus`` and ``tile``, and for saving its markup as ``xml`` (#1205). Whatever gives
the run another fill replaces ``grad`` and so drops the markup too, as with picture fills.
"""

from __future__ import annotations

import copy
import logging
import math
from typing import Any

from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
#: The kinds of ``a:path``.
PATHS = ("circle", "rect", "shape")
_SIDES = ("l", "t", "r", "b")
_ALPHA = ("alpha", "alphaMod", "alphaOff")


def _name(el: Any) -> str:
    return el.tag.rpartition("}")[2] if isinstance(el.tag, str) else ""


def _parts(rect: Any | None) -> list[float]:
    """The sides of an ``a:fillToRect`` or ``a:tileRect`` as parts of the box."""
    sides = []
    for side in _SIDES:
        raw = rect.get(side) if rect is not None else None
        try:
            value = float(raw) / 100000.0 if raw else 0.0
        except ValueError:
            logger.debug("Ignoring malformed gradient side %r", raw)
            value = 0.0
        sides.append(value if math.isfinite(value) else 0.0)
    return sides


def _is_plain(fill: Any) -> bool:
    """True when the stops' colours and the angle say everything ``fill`` does."""
    if fill.attrib or any(_name(el) not in ("gsLst", "lin") for el in fill):
        return False
    lin = fill.find(f"{{{NS_A}}}lin")
    if lin is None or lin.get("scaled") in ("1", "true"):
        return False
    for color in fill.iterfind(f"{{{NS_A}}}gsLst/{{{NS_A}}}gs/*"):
        kinds = [_name(el) for el in color]
        if any(kind in _ALPHA for kind in kinds) or (kinds and _name(color) != "schemeClr"):
            return False
    return True


def gradient_details(fill: Any, alphas: list[float]) -> dict[str, Any]:
    """What to add to the run gradient of ``fill``; ``alphas`` are those of its stops."""
    if _is_plain(fill):
        return {}
    kept = copy.deepcopy(fill)
    details: dict[str, Any] = {"xml": ET.tostring(kept, encoding="unicode", with_tail=False)}
    if any(alpha < 1.0 for alpha in alphas):
        details["alphas"] = list(alphas)
    path = fill.find(f"{{{NS_A}}}path")
    if path is not None:
        kind = path.get("path")
        details["path"] = kind if kind in PATHS else "shape"
        details["focus"] = _parts(path.find(f"{{{NS_A}}}fillToRect"))
        details["tile"] = _parts(fill.find(f"{{{NS_A}}}tileRect"))
    return details


def details_from_dict(data: dict[str, Any], count: int) -> dict[str, Any]:
    """The details in ``data``, a stored run gradient with ``count`` stops, that are sound.

    Text also comes from the clipboard, and bad markup would spoil the file.
    """
    details: dict[str, Any] = {}
    try:
        alphas = [max(0.0, min(1.0, float(a))) for a in data.get("alphas") or []]
        if len(alphas) == count:
            details["alphas"] = alphas
        if data.get("path") in PATHS:
            sides = {k: [float(v) for v in data.get(k) or (0.0,) * 4] for k in ("focus", "tile")}
            if all(len(s) == 4 and all(map(math.isfinite, s)) for s in sides.values()):
                details.update(path=data["path"], **sides)
    except (TypeError, ValueError):
        logger.debug("Ignoring malformed text gradient details", exc_info=True)
    xml = data.get("xml")
    if xml:
        try:
            if ET.fromstring(str(xml)).tag == f"{{{NS_A}}}gradFill":
                details["xml"] = str(xml)
        except (ET.ParseError, ValueError):
            logger.warning("The markup of a text gradient cannot be read and is left out")
    return details


__all__ = ["PATHS", "details_from_dict", "gradient_details"]
