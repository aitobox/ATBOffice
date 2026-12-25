# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Several VML shapes in one ``w:pict`` / ``w:object``.

Quire holds one run item per top-level shape, and each item is saved from its own
``raw_xml``. So a container with several shapes is split when it is read: every item gets
a container with only its shape, the ``v:shapetype`` definitions that shape uses, and what
belongs to it (an ``o:OLEObject`` names its shape). An item can then be deleted, moved,
copied or edited on its own. On save, siblings that are still next to each other are joined
again, so an untouched file keeps its single container and its single definitions.
"""

from __future__ import annotations

import copy
import uuid
from typing import Any

from atboffice.vfs import etree as ET

VML_SHAPE_TAGS = frozenset(
    {"shape", "rect", "roundrect", "oval", "line", "polyline", "group", "image", "arc", "curve"}
)
# raw_data key: (id of the container the item was split from, its place in there).
SIBLING_KEY = "_vml_sibling"

_O_SPID = "{urn:schemas-microsoft-com:office:office}spid"


def _local(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1]


def top_vml_shapes(elem: Any) -> list[Any]:
    """The VML shapes in ``elem``, without those inside another shape (members, text)."""
    found: list[Any] = []
    todo = [elem]
    while todo:
        node = todo.pop()
        if _local(node.tag) in VML_SHAPE_TAGS:
            found.append(node)
        else:
            todo.extend(reversed(node))
    return found


def split_vml_container(elem: Any, shapes: list[Any]) -> list[Any]:
    """One container per shape of ``shapes`` (:func:`top_vml_shapes` of ``elem``).

    Together they hold everything in ``elem``. Only a ``v:shapetype`` used by several
    shapes is in more than one of them.
    """
    types_used = [
        {str(el.get("type"))[1:] for el in s.iter() if str(el.get("type", "")).startswith("#")}
        for s in shapes
    ]
    ids = [{v for el in s.iter() for v in (el.get("id"), el.get(_O_SPID)) if v} for s in shapes]
    pieces = [ET.Element(elem.tag, elem.attrib, nsmap=elem.nsmap) for _ in shapes]
    for piece in pieces[1:]:
        for name in [n for n in piece.attrib if _local(n) == "anchorId"]:
            del piece.attrib[name]  # unique in the document

    seen = 0
    for child in elem:
        inside = len(top_vml_shapes(child))
        if inside:
            for i in range(seen, seen + inside):
                own = copy.deepcopy(child)
                if inside > 1:
                    for k, other in enumerate(top_vml_shapes(own)):
                        if k != i - seen:
                            other.getparent().remove(other)
                pieces[i].append(own)
            seen += inside
            continue
        owners: list[int] = []
        if _local(child.tag) == "shapetype":
            owners = [i for i, used in enumerate(types_used) if child.get("id") in used]
        else:
            named = next((v for n, v in child.attrib.items() if _local(n).lower() == "shapeid"), "")
            owners = [i for i, own_ids in enumerate(ids) if named in own_ids][:1]
        for i in owners or [max(0, seen - 1)]:
            pieces[i].append(copy.deepcopy(child))
    return pieces


def mark_siblings(items: list[Any]) -> None:
    """Record that ``items``, in this order, were read from one container."""
    key = uuid.uuid4().hex
    for i, item in enumerate(items):
        item.raw_data = {**(item.raw_data or {}), SIBLING_KEY: (key, i)}


def _sibling(item: Any) -> tuple[str, int] | None:
    raw = getattr(item, "raw_data", None)
    return raw.get(SIBLING_KEY) if isinstance(raw, dict) else None


def join_vml_siblings(parent: Any, previous: Any, item: Any, elem: Any) -> bool:
    """Put the shapes of ``elem`` in the container ``previous`` was just written to.

    ``elem`` is what ``item`` is saved as, ``parent`` ends with the run of ``previous``.
    Returns False, with nothing changed, unless both came from one container, are in their
    original order and have the same formatting.
    """
    before, own = _sibling(previous), _sibling(item)
    if before is None or own is None or before[0] != own[0] or before[1] >= own[1]:
        return False
    if previous.r_pr != item.r_pr or not len(parent) or not len(parent[-1]):
        return False
    container = parent[-1][-1]
    if container.tag != elem.tag or _local(elem.tag) not in ("pict", "object"):
        return False
    defined = {c.get("id") for c in container if _local(c.tag) == "shapetype"}
    for child in list(elem):
        if _local(child.tag) == "shapetype" and child.get("id") in defined:
            continue
        container.append(child)
    return True
