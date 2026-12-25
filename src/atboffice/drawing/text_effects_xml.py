# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""DrawingML of letter and shape effects: outline, glow, shadow and reflection.

Shared by the shapes of a worksheet and the titles of charts.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

EMU_PER_PT = 12700
#: The reflection the Format Text Effects dialog sets: "Half Reflection, touching".
HALF_REFLECTION = {"start": 0.55, "size": 0.455, "dist": 0.0}


def _hex(color: Any, default: str) -> str:
    text = str(color or "").lstrip("#").upper()
    return text[-6:] if len(text) >= 6 else default


def _color_xml(spec: Mapping[str, Any], color: str, alpha: float) -> str:
    own = float(spec.get("alpha", alpha))
    child = f'<a:alpha val="{round(max(0.0, own) * 100000)}"/>' if own < 1.0 else ""
    return f'<a:srgbClr val="{_hex(spec.get("color"), color)}">{child}</a:srgbClr>'


def _emu(spec: Mapping[str, Any], name: str, default: float = 0.0) -> int:
    return round(float(spec.get(name, default)) * EMU_PER_PT)


def effect_list_xml(effects: Mapping[str, Any]) -> str:
    """``a:effectLst`` for the ``glow``, ``shadow`` and ``reflection`` of ``effects``."""
    glow, shadow, reflection = (effects.get(k) for k in ("glow", "shadow", "reflection"))
    parts = []
    if isinstance(glow, Mapping):
        rad = _emu(glow, "rad", 4.0)
        parts.append(f'<a:glow rad="{rad}">{_color_xml(glow, "FFC000", 0.6)}</a:glow>')
    if isinstance(shadow, Mapping):
        angle = round((float(shadow.get("angle", 45.0)) % 360) * 60000)
        parts.append(
            f'<a:outerShdw blurRad="{_emu(shadow, "blur")}" dist="{_emu(shadow, "dist")}" '
            f'dir="{angle}" algn="tl" rotWithShape="0">'
            f"{_color_xml(shadow, '000000', 0.35)}</a:outerShdw>"
        )
    if isinstance(reflection, Mapping):
        parts.append(
            f'<a:reflection blurRad="6350" stA="{round(float(reflection["start"]) * 100000)}" '
            f'endA="300" endPos="{round(float(reflection["size"]) * 100000)}" '
            f'dist="{_emu(reflection, "dist")}" dir="5400000" sy="-100000" algn="bl" '
            'rotWithShape="0"/>'
        )
    return f"<a:effectLst>{''.join(parts)}</a:effectLst>" if parts else ""


def parse_reflection(effect_lst: Any) -> dict[str, float] | None:
    """The ``a:reflection`` of an ``a:effectLst`` element, if it has a visible one."""
    found = next(
        (el for el in (effect_lst if effect_lst is not None else ()) if _local(el) == "reflection"),
        None,
    )
    if found is None:
        return None
    try:
        start = int(found.get("stA", "100000")) / 100000.0
        size = int(found.get("endPos", "100000")) / 100000.0
        dist = int(found.get("dist", "0")) / EMU_PER_PT
    except ValueError:
        return None
    return {"start": start, "size": size, "dist": dist} if start > 0 else None


def _local(el: Any) -> str:
    return str(el.tag).rsplit("}", 1)[-1]


__all__ = ["HALF_REFLECTION", "effect_list_xml", "parse_reflection"]
