# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Keep the attributes of ``<a:outerShdw>`` through an edit of the slide (#1170).

The model has no skew (``kx``, ``ky``) and no ``rotWithShape``, and it gives an attribute the
file leaves out a value of its own. The reader notes the attributes in the shadow's ``src``
with the values they were read as; the writer uses them where the shadow still has those.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

#: The attributes with a value in the model, by its name there.
_MODELLED = {"blurRad": "blur", "dist": "dist", "dir": "angle", "sx": "sx", "sy": "sy"}
_MODELLED["algn"] = "algn"
#: In the order of the schema.
_ORDER = ("blurRad", "dist", "dir", "sx", "sy", "kx", "ky", "algn", "rotWithShape")
_WORDS = {
    "algn": re.compile(r"tl|t|tr|l|ctr|r|bl|b|br"),
    "rotWithShape": re.compile(r"0|1|true|false"),
}
_WHOLE_NUMBER = re.compile(r"-?\d+")


def _is_valid(name: Any, value: Any) -> bool:
    pattern = _WORDS.get(name, _WHOLE_NUMBER)
    return name in _ORDER and isinstance(value, str) and pattern.fullmatch(value) is not None


def shadow_source(attrib: Mapping[str, str], shadow: Any) -> dict[str, Any]:
    """The ``src`` of ``shadow``, which was just read from ``attrib``."""
    attrs = {}
    read = {attr: getattr(shadow, name) for attr, name in _MODELLED.items()}
    for name in _ORDER:
        value = attrib.get(name)
        if value is None:
            continue
        if _is_valid(name, value):
            attrs[name] = value
        else:
            read.pop(name, None)  # "50%" of a Strict file: written from the model instead
    return {"attrs": attrs, "read": read}


def kept_shadow_attrs(shadow: Any) -> dict[str, str] | None:
    """The attributes to write for a loaded shadow; None for one made here."""
    source = getattr(shadow, "src", None)
    attrs, read = (source.get(k) if isinstance(source, dict) else None for k in ("attrs", "read"))
    if not isinstance(attrs, dict) or not isinstance(read, dict):
        return None
    kept = {str(name): value for name, value in attrs.items() if _is_valid(name, value)}
    for attr, name in _MODELLED.items():
        value = getattr(shadow, name)
        if attr not in read or read[attr] != value:
            kept[attr] = _written(attr, value)
    return {name: kept[name] for name in _ORDER if name in kept}


def _written(attr: str, value: Any) -> str:
    if attr == "algn":
        return str(value or "b")
    if attr == "dir":
        return str(round(float(value) % 360.0 * 60000) % 21600000)
    return str(round(float(value) * (12700 if attr in ("blurRad", "dist") else 100000)))


__all__ = ["kept_shadow_attrs", "shadow_source"]
