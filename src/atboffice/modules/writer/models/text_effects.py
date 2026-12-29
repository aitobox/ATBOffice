# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Word 2010 text effects: the ``w14`` children of ``w:rPr`` (#929).

``RunProperties.w14`` keeps every one as the XML of the file, by local name, so those
Quire does not draw survive a save. :func:`text_effects` reads the ones it draws into the
dictionary the shared painter takes; sizes are in points.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from atboffice.drawing.dml import DmlFill, child, first_color, parse_fill_element
from atboffice.drawing.scene3d_xml import parse_scene3d
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

NS_W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
_W14 = f"{{{NS_W14}}}"
_EMU = 12700.0

#: The order of the w14 children of w:rPr, which come after all others ([MS-DOCX] 2.2.4).
W14_ORDER = (
    "glow",
    "shadow",
    "reflection",
    "textOutline",
    "textFill",
    "scene3d",
    "props3d",
    "ligatures",
    "numForm",
    "numSpacing",
    "stylisticSets",
    "cntxtAlts",
)
_DRAWN = frozenset(
    {"glow", "shadow", "reflection", "textOutline", "textFill", "scene3d", "props3d"}
)
#: Outline of letters that had none, in points.
OUTLINE_WIDTH = 0.75
#: The reflection the dialog sets: Word's "Half Reflection, touching".
REFLECTION = {"start": 0.55, "size": 0.455, "dist": 0.0}


def _num(el: Any, name: str, default: float = 0.0) -> float:
    try:
        return float(el.get(_W14 + name, default))
    except ValueError:
        return default


def _plain_names(el: Any) -> Any:
    """``el`` with the unprefixed attributes DrawingML has, for its colour and fill readers.

    The alpha of w14 colours counts transparency, that of DrawingML opacity.
    """
    out = ET.Element(el.tag)
    for name, value in el.attrib.items():
        out.set(name.replace(_W14, ""), value)
    if el.tag == f"{_W14}alpha":
        out.set("val", str(100000.0 - _num(el, "val")))
    out.extend(_plain_names(c) for c in el)
    return out


def _outline(raw: Any, el: Any, theme: Mapping[str, str]) -> dict[str, Any] | None:
    """A ``w14:textOutline`` that shows; ``cap``, ``cmpd``, ``dash`` and ``join`` when not plain.

    ``fill`` holds a gradient, of which ``color`` is the first stop.
    """
    fills = ("solidFill", "gradFill", "noFill")
    found = next((c for name in fills if (c := child(el, name)) is not None), None)
    fill = parse_fill_element(found, theme) if found is not None else None
    if fill is None and found is not None and found.tag == f"{_W14}solidFill":
        fill = DmlFill(kind="solid", color="#000000")
    if fill is None or fill.kind == "none" or _num(raw, "w") <= 0:
        return None
    line = {"width": _num(raw, "w") / _EMU, "color": fill.color, "alpha": fill.alpha}
    dash, miter = child(el, "prstDash"), child(el, "miter")
    join = "bevel" if child(el, "bevel") is not None else None
    if miter is not None and float(miter.get("lim") or 800000.0) >= 100000.0:
        join = "miter"  # with a lower limit no corner may be pointed
    looks = {
        "cap": (el.get("cap"), "flat"),
        "cmpd": (el.get("cmpd"), "sng"),
        "dash": (dash.get("val") if dash is not None else None, "solid"),
        "join": (join, "round"),
    }
    line.update(
        {name: value for name, (value, plain) in looks.items() if value not in (None, plain)}
    )
    if fill.kind == "gradient":
        line["fill"] = fill
    return line


def _solid(look: Any, scene: Any, theme: Mapping[str, str]) -> dict[str, Any] | None:
    """The contour and the bevel of ``w14:props3d`` under the light of ``w14:scene3d`` (#1274).

    Word shows letters from the front, so that no side of them is seen.
    """
    holder = ET.Element("spPr")
    for name, el in (("scene3d", scene), ("sp3d", look)):
        if el is not None:
            part = ET.SubElement(holder, name, dict(el.attrib))
            part.extend(el)

    def color_of(el: Any) -> str | None:
        found = first_color(el, theme)
        return found[0] if found is not None else None

    solid = parse_scene3d(holder, color_of, keep_contour=True)
    if solid is None or not solid.keys() & {"contour_w", "bevel_t"}:
        return None
    del solid["xml"]
    return solid


def _color(el: Any, theme: Mapping[str, str]) -> dict[str, Any]:
    found = first_color(el, theme) or ("#000000", 1.0)
    return {"color": found[0], "alpha": found[1]}


def _perspective(raw: Any) -> dict[str, Any]:
    """How a shadow is stretched and slanted, and the point that stays; {} when it is not."""
    out: dict[str, Any] = {
        "sx": _num(raw, "sx", 100000.0) / 100000.0,
        "sy": _num(raw, "sy", 100000.0) / 100000.0,
        "kx": _num(raw, "kx") / 60000.0,
        "ky": _num(raw, "ky") / 60000.0,
    }
    if out == {"sx": 1.0, "sy": 1.0, "kx": 0.0, "ky": 0.0}:
        return {}
    return {**out, "algn": raw.get(_W14 + "algn", "b")}


@lru_cache(maxsize=512)
def _parse(items: tuple[tuple[str, str], ...], theme: tuple[tuple[str, str], ...]) -> dict:
    colors = dict(theme)
    out: dict[str, Any] = {}
    scene = look = None
    for name, xml in items:
        if name not in _DRAWN:
            continue
        try:
            raw = ET.fromstring(xml)
        except ET.ParseError:
            logger.debug("Ignoring malformed w14:%s", name, exc_info=True)
            continue
        el = _plain_names(raw)
        if name == "glow" and _num(raw, "rad") > 0:
            out["glow"] = {"rad": _num(raw, "rad") / _EMU, **_color(el, colors)}
        elif name == "shadow":
            out["shadow"] = {
                "blur": _num(raw, "blurRad") / _EMU,
                "dist": _num(raw, "dist") / _EMU,
                "angle": _num(raw, "dir") / 60000.0,
                **_color(el, colors),
                **_perspective(raw),
            }
        elif name == "reflection" and _num(raw, "stA", 100000.0) > 0:
            out["reflection"] = {
                "start": _num(raw, "stA", 100000.0) / 100000.0,
                "size": _num(raw, "endPos", 100000.0) / 100000.0,
                "dist": _num(raw, "dist") / _EMU,
                "end": _num(raw, "endA") / 100000.0,
                "begin": _num(raw, "stPos") / 100000.0,
                "blur": _num(raw, "blurRad") / _EMU,
                "scale": -_num(raw, "sy", -100000.0) / 100000.0,
            }
        elif name == "textOutline":
            line = _outline(raw, el, colors)
            if line is not None:
                out["line"] = line
        elif name == "scene3d":
            scene = el
        elif name == "props3d":
            look = el
        elif name == "textFill" and len(el):
            fill = parse_fill_element(el[0], colors)
            if fill is not None:
                out["fill"] = fill
    solid = _solid(look, scene, colors) if look is not None else None
    if solid is not None:
        out["solid"] = solid
    fill = out.get("fill")
    if len(out) == 1 and fill is not None and fill.kind == "solid" and fill.alpha >= 1.0:
        return {}  # the plain text colour, which w:color gives too
    return out


def text_effects(w14: dict[str, str] | None, theme: Mapping[str, str] | None = None) -> dict:
    """The effects Quire draws: ``fill``, ``line``, ``shadow``, ``glow``, ``reflection`` and
    ``solid``, the 3-D look as :func:`parse_scene3d` gives it.

    The result is cached: do not change it.
    """
    if not w14:
        return {}
    return _parse(tuple(sorted(w14.items())), tuple(sorted((theme or {}).items())))


def _element(name: str, body: str = "", **attrs: Any) -> str:
    text = "".join(f' w14:{k}="{v}"' for k, v in attrs.items())
    return f'<w14:{name} xmlns:w14="{NS_W14}"{text}>{body}</w14:{name}>'


def _srgb(color: str, alpha: float = 1.0) -> str:
    see_through = round((1.0 - alpha) * 100000)
    start = f'<w14:srgbClr w14:val="{color.lstrip("#").upper()}"'
    if not see_through:
        return f"{start}/>"
    return f'{start}><w14:alpha w14:val="{see_through}"/></w14:srgbClr>'


def _emu(points: float) -> int:
    return round(points * _EMU)


def outline_xml(color: str, width: float) -> str:
    return _element(
        "textOutline",
        f'<w14:solidFill>{_srgb(color)}</w14:solidFill><w14:prstDash w14:val="solid"/><w14:round/>',
        w=_emu(width),
        cap="flat",
        cmpd="sng",
        algn="ctr",
    )


def shadow_xml(shadow: Mapping[str, Any]) -> str:
    return _element(
        "shadow",
        _srgb(str(shadow["color"]), float(shadow["alpha"])),
        blurRad=_emu(shadow["blur"]),
        dist=_emu(shadow["dist"]),
        dir=round(float(shadow["angle"]) * 60000),
        sx=100000,
        sy=100000,
        kx=0,
        ky=0,
        algn="ctr" if not shadow["dist"] else "tl",
    )


def glow_xml(glow: Mapping[str, Any]) -> str:
    return _element("glow", _srgb(str(glow["color"]), float(glow["alpha"])), rad=_emu(glow["rad"]))


def reflection_xml(reflection: Mapping[str, float] = REFLECTION) -> str:
    return _element(
        "reflection",
        blurRad=6350,
        stA=round(reflection["start"] * 100000),
        stPos=0,
        endA=300,
        endPos=round(reflection["size"] * 100000),
        dist=_emu(reflection["dist"]),
        dir=5400000,
        fadeDir=5400000,
        sx=100000,
        sy=-100000,
        kx=0,
        ky=0,
        algn="bl",
    )


__all__ = [
    "NS_W14",
    "OUTLINE_WIDTH",
    "REFLECTION",
    "W14_ORDER",
    "glow_xml",
    "outline_xml",
    "reflection_xml",
    "shadow_xml",
    "text_effects",
]
