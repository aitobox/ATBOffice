# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The effects of an ``a:effectLst`` that the editors do not model (#974).

A reflection, inner shadow or soft edge is kept as the markup it was read as, by the name
of its element, and put back beside the effects that are modelled.
"""

from __future__ import annotations

import logging
from collections.abc import Container, Mapping
from typing import Any

from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
#: The children of ``CT_EffectList`` in the order the schema asks for.
EFFECT_ORDER = (
    "blur",
    "fillOverlay",
    "glow",
    "innerShdw",
    "outerShdw",
    "prstShdw",
    "reflection",
    "softEdge",
)


def _effect_name(el: Any) -> str:
    """The name of the effect ``el`` is, or "" when it is something else."""
    tag = el.tag if isinstance(el.tag, str) else ""  # comments have no name
    name = tag.removeprefix(f"{{{NS_A}}}")
    return name if name != tag and name in EFFECT_ORDER else ""


def read_effects(properties: Any | None, modeled: Container[str] = ()) -> dict[str, str] | None:
    """The markup of the effects in ``properties`` (``a:rPr``, ``p:spPr``) by name.

    Those named in ``modeled`` are left out. None when there are no others.
    """
    effect_list = properties.find(f"{{{NS_A}}}effectLst") if properties is not None else None
    if effect_list is None:
        return None
    found: dict[str, str] = {}
    for el in effect_list:
        name = _effect_name(el)
        if not name or name in modeled:
            continue
        if any(key.startswith(f"{{{_NS_R}}}") for node in el.iter() for key in node.attrib):
            # Its picture belongs to the part it was read from, not to the shape.
            logger.warning("Effect %s uses a picture and is not kept", name)
            continue
        found[name] = ET.tostring(el, encoding="unicode", with_tail=False)
    return found or None


def effects_from_dict(data: Any) -> dict[str, str] | None:
    """``data`` as :func:`read_effects` gives it, without anything that is not an effect.

    Shapes and text also come from the clipboard, and bad markup would spoil the file.
    """
    if not isinstance(data, Mapping):
        return None
    found: dict[str, str] = {}
    for name, xml in data.items():
        try:
            el = ET.fromstring(xml)
        except (ET.ParseError, TypeError, ValueError):
            logger.warning("Unreadable effect %r is left out", name)
            continue
        if name and _effect_name(el) == name:
            found[name] = xml
    return found or None


def merged_effects_xml(modeled: Mapping[str, str], kept: Mapping[str, str] | None) -> str:
    """``<a:effectLst>`` with both kinds of effect in schema order; "" without any.

    ``modeled`` holds new markup by name and wins over what was kept.
    """
    effects = {**(kept or {}), **modeled}
    body = "".join(effects[name] for name in EFFECT_ORDER if effects.get(name))
    return f"<a:effectLst>{body}</a:effectLst>" if body else ""
