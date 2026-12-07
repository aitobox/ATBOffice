# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Patch an imported drawing's cached DrawingML with the model's current geometry.

Imported shapes, pictures, groups and charts keep their original XML (``raw_xml``) so
markup we do not model survives a save. Moving, resizing, rotating or re-stacking them
only changes the model, so before that XML is written back its size, rotation, position
and z-order are rewritten from the model. Values that did not change (within rounding)
are left untouched, so an unedited drawing is written back byte-for-byte.
"""

from __future__ import annotations

from typing import Any

from atboffice.vfs import etree as ET

NS_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
NS_WP14 = "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"

_EMU_PER_PT = 12700
_TOL_EMU = 635  # 0.05 pt: below this a difference is EMU -> pt -> EMU rounding


def pt_to_emu(pt: float) -> int:
    return int(round(float(pt) * _EMU_PER_PT))


def _differs(raw: str | None, value: int, tol: int = _TOL_EMU) -> bool:
    try:
        return abs(int(raw or "0") - value) > tol
    except ValueError:
        return True


def _local(tag: Any) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _patch_axis(container: Any, axis: str, pos: Any) -> None:
    """Rewrite ``wp:positionH``/``wp:positionV`` when the model position changed."""
    el = container.find(f"{{{NS_WP}}}position{axis}")
    if el is None or pos is None:
        return
    align = el.find(f"{{{NS_WP}}}align")
    off = el.find(f"{{{NS_WP}}}posOffset")
    pct = el.find(f"{{{NS_WP14}}}pctPos{axis}Offset")
    if pos.align:
        same_rel = not pos.rel or el.get("relativeFrom") == pos.rel
        if align is not None and (align.text or "") == pos.align and same_rel:
            return
        new_kind, new_text = "align", pos.align
    elif pos.percent is not None:
        val = int(round(float(pos.percent) * 1000))
        if pct is not None and not _differs(pct.text, val, tol=0):
            return
        new_kind, new_text = "pct", str(val)
    else:
        emu = pt_to_emu(pos.offset)
        if off is not None and not _differs(off.text, emu):
            if not pos.rel or el.get("relativeFrom") == pos.rel:
                return
        new_kind, new_text = "offset", str(emu)
    for child in list(el):
        el.remove(child)
    if pos.rel:
        el.set("relativeFrom", pos.rel)
    if new_kind == "align":
        ET.SubElement(el, f"{{{NS_WP}}}align").text = new_text
    elif new_kind == "pct":
        tag = f"{{{NS_WP14}}}pctPos{axis}Offset"
        ET.SubElement(el, tag, nsmap={"wp14": NS_WP14}).text = new_text
    else:
        ET.SubElement(el, f"{{{NS_WP}}}posOffset").text = new_text


def _patch_container(container: Any, item: Any) -> None:
    cx, cy = pt_to_emu(item.width), pt_to_emu(item.height)
    extent = container.find(f"{{{NS_WP}}}extent")
    size_changed = extent is not None and (
        _differs(extent.get("cx"), cx) or _differs(extent.get("cy"), cy)
    )
    if size_changed:
        extent.set("cx", str(cx))
        extent.set("cy", str(cy))

    fp = getattr(item, "float_pr", None)
    if _local(container.tag) == "anchor" and fp is not None:
        z = str(max(0, int(getattr(fp, "z_index", 0) or 0)))
        if container.get("relativeHeight") != z:
            container.set("relativeHeight", z)
        behind = "1" if getattr(fp, "behind", False) else "0"
        if container.get("behindDoc", "0") not in (behind, "true" if behind == "1" else "false"):
            container.set("behindDoc", behind)
        _patch_axis(container, "H", getattr(fp, "pos_h", None))
        _patch_axis(container, "V", getattr(fp, "pos_v", None))

    # Top-level shape transform inside a:graphic (pic:spPr / wps:spPr / wpg:grpSpPr).
    graphic = container.find(f"{{{NS_A}}}graphic")
    xfrm = None
    if graphic is not None:
        xfrm = next((e for e in graphic.iter(f"{{{NS_A}}}xfrm")), None)
    if xfrm is not None:
        rot = int(round(float(getattr(item, "rotation", 0.0) or 0.0) * 60000)) % 21600000
        if _differs(xfrm.get("rot"), rot, tol=60):
            if rot:
                xfrm.set("rot", str(rot))
            else:
                xfrm.attrib.pop("rot", None)
        ext = xfrm.find(f"{{{NS_A}}}ext")
        if size_changed and ext is not None:
            ext.set("cx", str(cx))
            ext.set("cy", str(cy))


def patch_drawing_geometry(elem: Any, item: Any) -> None:
    """Patch every ``wp:inline``/``wp:anchor`` in ``elem`` (incl. mc:AlternateContent)."""
    for container in list(elem.iter()):
        if _local(container.tag) in ("inline", "anchor") and str(container.tag).startswith(
            f"{{{NS_WP}}}"
        ):
            _patch_container(container, item)
