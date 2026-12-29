# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Keep what a table cell's ``<a:tcPr>`` says beyond the model (#1041).

The model holds a cell's fill, four borders, margins and anchor. Diagonal borders, line caps
and ends, text overflow, gradients and the like have no place in it, and a colour such as
``tx1`` is read as ``dk1``. The reader notes the markup in ``cell["src"]`` with the look it was
read as; the writer starts from that markup and rewrites only what has changed since.
"""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable
from typing import Any

from atboffice.modules.presentation.io.xml_utils import NS_A, NS_P, NS_R
from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

_A = f"{{{NS_A}}}"
_R = f"{{{NS_R}}}"

BORDERS = {"l": "lnL", "r": "lnR", "t": "lnT", "b": "lnB"}
_FILLS = ("noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill")
#: Values of ``a:tcPr/@vert`` that turn or stack the text of a cell.
CELL_DIRECTIONS = frozenset(
    {"eaVert", "vert", "vert270", "wordArtVert", "wordArtVertRtl", "mongolianVert"}
)
_MARGINS = ("marL", "marT", "marR", "marB")
#: CT_TableCellProperties, in schema order.
_ORDER = (*BORDERS.values(), "lnTlToBr", "lnBlToTr", "cell3D", *_FILLS, "headers", "extLst")


def cell_direction(cell: dict[str, Any]) -> str | None:
    """The text direction of ``cell`` as ``a:tcPr`` names it; None for horizontal text."""
    vert = getattr(cell.get("tx"), "vert", None)
    return vert if vert in CELL_DIRECTIONS else None


def own_look(cell: dict[str, Any]) -> dict[str, Any]:
    """The properties ``cell`` sets itself, without those its table style gives it."""
    bd = cell.get("bd") or {}
    own = cell.get("own")
    if own is None:  # cells created in-app: every fill and border on them is their own
        own = {"fill": bool(cell.get("fill")), "bd": list(bd)}
    anchor = getattr(cell.get("tx"), "anchor", None)
    look: dict[str, Any] = {side: bd.get(side) for side in BORDERS if side in own.get("bd", ())}
    look["fill"] = cell.get("fill") if own.get("fill") else None
    look["mar"] = list(cell.get("mar") or ())
    look["anchor"] = anchor if anchor in ("ctr", "b") else None
    look["vert"] = cell_direction(cell)
    return look


def _uses_relationship(el: Any) -> bool:
    return any(str(key).startswith(_R) for node in el.iter() for key in node.attrib)


def note_cell(cell: dict[str, Any], tc_pr: Any | None) -> None:
    """Remember the ``<a:tcPr>`` that ``cell`` was loaded from."""
    if tc_pr is None:
        return
    root = copy.deepcopy(tc_pr)
    for child in list(root):
        # A copy on another slide would not have the part a picture fill names.
        if not isinstance(child.tag, str) or _uses_relationship(child):
            root.remove(child)
    xml = ET.tostring(root, encoding="unicode", with_tail=False)
    cell["src"] = {"xml": str(xml), "look": copy.deepcopy(own_look(cell))}


def kept_cell_properties(cell: dict[str, Any], write: Callable[[dict[str, Any]], str]) -> str:
    """The loaded ``<a:tcPr>`` of ``cell`` with what changed since; "" when it has none.

    ``write`` makes the element anew from the model; the changed parts are taken from it.
    """
    source = cell.get("src")
    if not source:
        return ""
    look, loaded = own_look(cell), source["look"]
    if look == loaded:
        return str(source["xml"])
    root = ET.fromstring(source["xml"])
    new = ET.fromstring(f'<x xmlns:a="{NS_A}">{write(cell)}</x>')[0]
    stale = [tag for side, tag in BORDERS.items() if look.get(side) != loaded.get(side)]
    if look["fill"] != loaded["fill"]:
        stale += _FILLS
    for tag in stale:
        for old in root.findall(_A + tag):
            root.remove(old)
        root.extend(new.findall(_A + tag))
    attrs = list(_MARGINS) if look["mar"] != loaded["mar"] else []
    if look["anchor"] != loaded["anchor"]:
        attrs.append("anchor")
    if look["vert"] != loaded.get("vert"):
        attrs.append("vert")
    for name in attrs:
        root.attrib.pop(name, None)
        if name in new.attrib:
            root.set(name, new.attrib[name])
    rank = {_A + tag: at for at, tag in enumerate(_ORDER)}
    root[:] = sorted(root, key=lambda el: rank.get(el.tag, len(_ORDER)))
    return str(ET.tostring(root, encoding="unicode"))


def table_property_extras(tbl_pr: Any | None) -> list[str]:
    """The markup in ``<a:tblPr>`` beside the table style: its fill, effects and extensions."""
    kept: list[str] = []
    for child in tbl_pr if tbl_pr is not None else ():
        if not isinstance(child.tag, str) or child.tag in (_A + "tableStyleId", _A + "tableStyle"):
            continue
        if _uses_relationship(child):
            # A copy on another slide would not have the part a picture fill names.
            logger.warning("The picture fill of a table is not kept")
            continue
        kept.append(str(ET.tostring(child, encoding="unicode", with_tail=False)))
    return kept


def frame_extensions(nv_pr: Any | None) -> str:
    """The ``<p:extLst>`` of a table frame's ``p:nvPr``, or "" when there is none to keep."""
    ext_lst = nv_pr.find(f"{{{NS_P}}}extLst") if nv_pr is not None else None
    if ext_lst is None or _uses_relationship(ext_lst):
        return ""
    return str(ET.tostring(ext_lst, encoding="unicode", with_tail=False))
