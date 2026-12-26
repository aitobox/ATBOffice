# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Attributes of a tiled picture fill (``a:blipFill/a:tile``), read and written."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

#: ``a:tile`` as PowerPoint writes it for a new picture fill.
DEFAULT_TILE: dict[str, str] = {
    "tx": "0",
    "ty": "0",
    "sx": "100000",
    "sy": "100000",
    "flip": "none",
    "algn": "tl",
}
_NUMBERS = ("tx", "ty", "sx", "sy")
_CHOICES = {
    "flip": frozenset({"none", "x", "y", "xy"}),
    "algn": frozenset({"tl", "t", "tr", "l", "ctr", "r", "bl", "b", "br"}),
}


def _whole(value: Any) -> int | None:
    try:
        number = float(str(value).strip())
    except ValueError:
        return None
    return round(number) if math.isfinite(number) else None


def clean_tile(attrs: Mapping[str, Any] | None) -> dict[str, str]:
    """The valid ``a:tile`` attributes of ``attrs``; one left out keeps its default."""
    out: dict[str, str] = {}
    for name in DEFAULT_TILE:
        raw = (attrs or {}).get(name)
        if raw is None:
            continue
        if name in _NUMBERS:
            number = _whole(raw)
            if number is not None:
                out[name] = str(number)
        elif str(raw) in _CHOICES[name]:
            out[name] = str(raw)
    return out


def tile_to_xml(attrs: Mapping[str, Any] | None) -> str:
    """``<a:tile>``; ``None`` stands for a new fill and writes PowerPoint's defaults."""
    clean = dict(DEFAULT_TILE) if attrs is None else clean_tile(attrs)
    return "<a:tile" + "".join(f' {k}="{v}"' for k, v in clean.items()) + "/>"


__all__ = ["DEFAULT_TILE", "clean_tile", "tile_to_xml"]
