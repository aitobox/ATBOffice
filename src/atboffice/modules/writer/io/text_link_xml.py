# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Linked text boxes in ``wps:wsp``: ``wps:txbx/@id`` and ``wps:linkedTxbx`` (#897)."""

from __future__ import annotations

from typing import Any

from atboffice.vfs import etree as ET

NS_WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_TXBX = f"{{{NS_WPS}}}txbx"
_LINKED = f"{{{NS_WPS}}}linkedTxbx"
_BODY_PR = f"{{{NS_WPS}}}bodyPr"


def _stated(wsp: Any) -> tuple[str, int] | None:
    linked, txbx = wsp.find(_LINKED), wsp.find(_TXBX)
    if linked is not None:
        return linked.get("id", ""), int(linked.get("seq", "0") or 0)
    if txbx is not None and txbx.get("id"):
        return txbx.get("id"), 0
    return None


def write_text_link(wsp: Any, link: tuple[str, int] | None) -> bool:
    """Make ``wsp`` state ``link`` (chain id, place); True when that changed it."""
    if _stated(wsp) == link:
        return False
    old = wsp.find(_LINKED)
    if old is None:
        old = wsp.find(_TXBX)
    if link is not None and link[1] > 0:
        new = ET.Element(_LINKED, id=link[0], seq=str(link[1]))
    elif old is not None and old.tag == _TXBX:
        new = old
        new.attrib.pop("id", None)
    else:
        new = ET.Element(_TXBX)
        content = ET.SubElement(new, f"{{{NS_W}}}txbxContent")
        ET.SubElement(content, f"{{{NS_W}}}p")
    if link is not None and link[1] == 0:
        new.set("id", link[0])
    if new is old:
        return True
    if old is not None:
        old.addprevious(new)
        wsp.remove(old)
    else:
        wsp.find(_BODY_PR).addprevious(new)
    return True


def patch_text_link(drawing: Any, link: tuple[str, int] | None) -> None:
    """Bring the stored XML of one text box up to date with its link.

    The VML copy for older versions of Word would show the text the box had before, so
    it is dropped when the link changes.
    """
    wsp = next(drawing.iter(f"{{{NS_WPS}}}wsp"), None)
    if wsp is None or not write_text_link(wsp, link):
        return
    for fallback in list(drawing.iter(f"{{{NS_MC}}}Fallback")):
        fallback.getparent().remove(fallback)
