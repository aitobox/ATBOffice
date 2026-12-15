# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 2010 slicers: caption, buttons and selection read from the slicer parts.

A slicer sits in the drawing as an ``mc:Choice`` graphic frame that names it; its
caption, button height and column count are in the sheet's ``xl/slicers`` part, and
its buttons come from the slicer cache, whose item indexes point into the shared items
of the pivot cache field the slicer filters.
"""

from __future__ import annotations

import logging
import zipfile
from dataclasses import dataclass, field

from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

SLICER_2010_URI = "http://schemas.microsoft.com/office/drawing/2010/slicer"

_EMU_PER_PX = 9525


@dataclass
class SlicerInfo:
    """What a slicer shows: its caption and buttons (label, selected) in order."""

    caption: str = ""
    items: list[tuple[str, bool]] = field(default_factory=list)
    row_height: int = 25  # button height, px
    columns: int = 1
    show_caption: bool = True


def _local(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _children(el: ET.Element | None, name: str) -> list[ET.Element]:
    return [c for c in el if _local(c.tag) == name] if el is not None else []


def _child(el: ET.Element | None, name: str) -> ET.Element | None:
    found = _children(el, name)
    return found[0] if found else None


def _attr(el: ET.Element | None, name: str) -> str:
    if el is None:
        return ""
    for k, v in el.attrib.items():
        if _local(k) == name:
            return str(v)
    return ""


def _xml(zip_file: zipfile.ZipFile, part: str) -> ET.Element | None:
    try:
        return ET.fromstring(zip_file.read(part))
    except (KeyError, ET.ParseError):
        logger.debug("Unreadable slicer part %s", part, exc_info=True)
        return None


def slicer_name(graphic_frame: ET.Element) -> str | None:
    """The slicer name a drawing graphic frame shows, or None for any other frame."""
    gdata = _child(_child(graphic_frame, "graphic"), "graphicData")
    if gdata is None or (gdata.get("uri") or "") != SLICER_2010_URI:
        return None
    slicer = _child(gdata, "slicer")
    return _attr(slicer, "name") or None


def _item_label(item: ET.Element) -> str:
    if _local(item.tag) == "m":
        return "(blank)"
    return _attr(item, "v")


def _shared_items(zip_file: zipfile.ZipFile, cache_part: str, source_name: str) -> list[str] | None:
    root = _xml(zip_file, cache_part)
    fields = _child(root, "cacheFields")
    for fld in _children(fields, "cacheField"):
        if _attr(fld, "name") == source_name:
            shared = _child(fld, "sharedItems")
            return [_item_label(i) for i in shared] if shared is not None else []
    return None


def _pivot_cache_parts(zip_file: zipfile.ZipFile, rels: dict[str, str]) -> dict[str, str]:
    """``cacheId`` -> pivot cache definition part, from workbook.xml (extLst included)."""
    root = _xml(zip_file, "xl/workbook.xml")
    out: dict[str, str] = {}
    if root is None:
        return out
    for el in root.iter():
        if _local(el.tag) != "pivotCache":
            continue
        cache_id, rid = _attr(el, "cacheId"), _attr(el, "id")
        if cache_id and rid in rels:
            out[cache_id] = rels[rid]
    return out


def _cache_items(
    zip_file: zipfile.ZipFile, cache_el: ET.Element, pivot_parts: dict[str, str]
) -> list[tuple[str, bool]]:
    tabular = _child(_child(cache_el, "data"), "tabular")
    if tabular is None:
        return []
    source = _attr(cache_el, "sourceName")
    part = pivot_parts.get(_attr(tabular, "pivotCacheId"))
    labels = _shared_items(zip_file, part, source) if part else None
    if labels is None:
        return []
    items: list[tuple[str, bool]] = []
    for i in _children(_child(tabular, "items"), "i"):
        try:
            x = int(_attr(i, "x") or "0")
        except ValueError:
            continue
        if 0 <= x < len(labels):
            items.append((labels[x], _attr(i, "s") in ("1", "true")))
    return items


def _int_attr(el: ET.Element | None, name: str) -> int | None:
    """Return an integer attribute, or None when it is missing or not a whole number."""
    raw = _attr(el, name).strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        logger.debug("Ignoring non-integer slicer attribute %s=%r", name, raw)
        return None


def read_slicers(
    zip_file: zipfile.ZipFile,
    slicer_parts: list[str],
    workbook_rels: dict[str, str],
) -> dict[str, SlicerInfo]:
    """Slicers of one sheet by name, from its ``xl/slicers`` parts.

    ``workbook_rels`` maps the workbook's relationship ids to their parts.
    """
    names = zip_file.namelist()
    caches: dict[str, ET.Element] = {}
    for part in names:
        if part.startswith("xl/slicerCaches/") and part.endswith(".xml"):
            root = _xml(zip_file, part)
            if root is not None and _attr(root, "name"):
                caches[_attr(root, "name")] = root
    pivot_parts = _pivot_cache_parts(zip_file, workbook_rels)
    out: dict[str, SlicerInfo] = {}
    for part in slicer_parts:
        root = _xml(zip_file, part)
        for sl in _children(root, "slicer"):
            name = _attr(sl, "name")
            if not name:
                continue
            info = SlicerInfo(caption=_attr(sl, "caption") or name)
            info.show_caption = _attr(sl, "showCaption") not in ("0", "false")
            row_height = _int_attr(sl, "rowHeight")
            if row_height is not None:
                info.row_height = max(8, round(row_height / _EMU_PER_PX))
            columns = _int_attr(sl, "columnCount")
            if columns is not None:
                info.columns = max(1, columns)
            cache = caches.get(_attr(sl, "cache"))
            if cache is not None:
                info.items = _cache_items(zip_file, cache, pivot_parts)
            out[name] = info
    return out
