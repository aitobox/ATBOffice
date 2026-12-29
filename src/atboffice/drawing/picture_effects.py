# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The recolouring of a picture (children of ``a:blip``), read and kept (#1249).

A picture fill keeps the markup itself, so effects that are not painted, such as a duotone,
and extensions survive a save. :func:`picture_effects` says what the painters can show.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from atboffice.drawing.picture_tile import percentage
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


@dataclass(frozen=True)
class PictureEffects:
    """What the painters need, under the names a picture ``Shape`` has for them."""

    color_mode: str = "auto"  # "auto", "gray", "bw", "washout"
    brightness: float = 0.0  # -1 to 1
    contrast: float = 0.0  # -1 to 1
    # The lightness (0 to 1) from which "bw" turns a pixel white.
    bilevel_thresh: float = 0.5
    clr_change: str | None = None  # the colour that is made transparent


def _local(el: Any) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""  # comments have no tag


def _child(parent: Any | None, name: str) -> Any | None:
    if parent is None:
        return None
    return next((el for el in parent if _local(el) == name), None)


def _fraction(value: str | None, default: float) -> float:
    return percentage(default if value is None else value, default) / 100000.0


def picture_effects(blip: Any | None) -> PictureEffects:
    """The effects of an ``a:blip`` element that can be painted."""
    if blip is None:
        return PictureEffects()
    mode, thresh = "auto", 0.5
    bilevel = _child(blip, "biLevel")
    if _child(blip, "grayscl") is not None:
        mode = "gray"
    elif bilevel is not None:
        mode = "bw"
        thresh = max(0.0, min(1.0, _fraction(bilevel.get("thresh"), 50000.0)))
    bright = contrast = 0.0
    lum = _child(blip, "lum")
    if lum is not None:
        bright = max(-1.0, min(1.0, _fraction(lum.get("bright"), 0.0)))
        contrast = max(-1.0, min(1.0, _fraction(lum.get("contrast"), 0.0)))
        if mode == "auto" and abs(bright - 0.7) < 0.05 and abs(contrast + 0.7) < 0.05:
            mode, bright, contrast = "washout", 0.0, 0.0
    source = _child(_child(_child(blip, "clrChange"), "clrFrom"), "srgbClr")
    color = source.get("val") if source is not None else None
    return PictureEffects(
        mode, bright, contrast, thresh, "#" + str(color).upper() if color else None
    )


def kept_effects(blip: Any | None) -> str:
    """The markup inside ``blip`` apart from its opacity, which is modelled; "" for none.

    An extension that names another part, such as the SVG the picture was made from, is left
    out: its relationship belongs to the part the picture was read from.
    """
    kept: list[str] = []
    for el in blip if blip is not None else ():
        name = _local(el)
        if not name or name == "alphaModFix":
            continue
        if name == "extLst":
            el = ET.fromstring(ET.tostring(el, encoding="unicode", with_tail=False))
            for ext in list(el):
                if _uses_relationship(ext):
                    el.remove(ext)
            if len(el) == 0:
                continue
        elif _uses_relationship(el):
            logger.warning("Picture effect %s names another part and is not kept", name)
            continue
        kept.append(ET.tostring(el, encoding="unicode", with_tail=False))
    return "".join(kept)


def _uses_relationship(el: Any) -> bool:
    return any(key.startswith(f"{{{_NS_R}}}") for node in el.iter() for key in node.attrib)


def _parsed(markup: str) -> Any | None:
    try:
        return ET.fromstring(f'<a:blip xmlns:a="{NS_A}">{markup}</a:blip>')
    except ET.ParseError:
        logger.warning("Unreadable picture effects are ignored", exc_info=True)
        return None


def clean_effects(markup: Any) -> str:
    """``markup`` from outside, such as the clipboard, or "" when it is not well-formed."""
    return kept_effects(_parsed(markup)) if isinstance(markup, str) and markup else ""


@lru_cache(maxsize=64)
def effects_of(markup: str) -> PictureEffects:
    """What to paint for the markup :func:`kept_effects` kept."""
    return picture_effects(_parsed(markup)) if markup else PictureEffects()


@lru_cache(maxsize=64)
def has_effects(markup: str) -> bool:
    """True when ``markup`` holds more than extensions."""
    root = _parsed(markup) if markup else None
    return root is not None and any(_local(el) not in ("", "extLst") for el in root)


def split_effects(markup: str) -> tuple[str, str]:
    """``markup`` as its effects and its ``a:extLst``, which has to come last in ``a:blip``."""
    root = _parsed(markup) if markup else None
    effects, extensions = "", ""
    for el in root if root is not None else ():
        text = ET.tostring(el, encoding="unicode", with_tail=False)
        if _local(el) == "extLst":
            extensions = text
        else:
            effects += text
    return effects, extensions


__all__ = [
    "PictureEffects",
    "clean_effects",
    "effects_of",
    "has_effects",
    "kept_effects",
    "picture_effects",
    "split_effects",
]
