# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Put the names, visibility and stacking order of objects into a file's drawing part.

Hiding, renaming or reordering an object leaves everything else about the drawings alone,
so the original XML is edited in place. SmartArt, slicers and whatever else the model does
not hold stay as they were, which writing the part anew could not keep.
"""

from __future__ import annotations

from typing import Any

from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import (
    PANE_ATTRS,
    SHAPE_TAGS,
    drawings_signature,
)
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.vfs.xml_tree import find_local, local_name, parse_lxml, serialize_lxml

ANCHOR_TAGS = ("twoCellAnchor", "oneCellAnchor", "absoluteAnchor")
_EXTRA = "xlsx_drawings_as_read"


def _in_file_order(drawings: list[FloatingObject]) -> list[FloatingObject]:
    return sorted(drawings, key=lambda o: -1 if o.file_anchor is None else o.file_anchor)


def _rest(drawings: list[FloatingObject]) -> tuple:
    """Everything about the drawings but what this module can write."""
    return drawings_signature(_in_file_order(drawings), without=PANE_ATTRS)


def remember_drawings(sheet: Any) -> None:
    """Note the drawings as they were read, for :func:`patched_drawing`."""
    if sheet.drawings:
        labels = {o.file_anchor: (o.name, o.hidden) for o in sheet.drawings}
        sheet.extra[_EXTRA] = (_rest(sheet.drawings), labels)


def _own_props(anchor: Any) -> list[Any]:
    """The ``cNvPr`` of an anchor's object, one for each version of it in the file."""
    holders = [anchor]
    for el in anchor:
        if local_name(el) == "AlternateContent":
            holders.extend(el)
    found = []
    for holder in holders:
        for shape in holder:
            if local_name(shape) not in SHAPE_TAGS:
                continue
            for part in shape:
                if local_name(part).startswith("nv"):
                    found.append(find_local(part, "cNvPr"))
    return [el for el in found if el is not None]


def patched_drawing(xml: bytes, sheet: Any) -> bytes | None:
    """``xml`` with the objects' names, visibility and order, or None if more changed."""
    rest, labels = sheet.extra.get(_EXTRA, (None, {}))
    anchors_used = [o.file_anchor for o in sheet.drawings]
    if None in anchors_used or len(set(anchors_used)) != len(anchors_used):
        return None
    if rest is None or rest != _rest(sheet.drawings):
        return None
    root = parse_lxml(xml)
    anchors = [el for el in root if local_name(el) in ANCHOR_TAGS]
    for obj in sheet.drawings:
        name, hidden = labels[obj.file_anchor]
        for props in _own_props(anchors[obj.file_anchor]):
            if obj.name != name:
                props.set("name", obj.name)
            if obj.hidden and not hidden:
                props.set("hidden", "1")
            elif hidden and not obj.hidden:
                props.attrib.pop("hidden", None)
    stacked = [
        anchors[o.file_anchor]
        for o in sorted(sheet.drawings, key=lambda o: o.z_index)
        if o.file_anchor is not None
    ]
    places = sorted(root.index(el) for el in stacked)
    if places != [root.index(el) for el in stacked]:
        for el in stacked:
            root.remove(el)
        for place, el in zip(places, stacked, strict=True):
            root.insert(place, el)
    return serialize_lxml(root)


__all__ = ["ANCHOR_TAGS", "patched_drawing", "remember_drawings"]
