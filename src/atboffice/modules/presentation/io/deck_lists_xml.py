# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Sections and custom shows in ``ppt/presentation.xml`` (``p14:sectionLst``, ``p:custShowLst``)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from atboffice.modules.presentation.io.xml_utils import NS_P, NS_R
from atboffice.modules.presentation.models.deck_lists import (
    CustomShow,
    Section,
    new_guid,
    normalize_sections,
)
from atboffice.vfs import etree as ET

if TYPE_CHECKING:
    from atboffice.modules.presentation.models.presentation import Presentation

logger = logging.getLogger(__name__)

NS_P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
SECTION_EXT_URI = "{521415D9-36F7-43E2-AB2F-B90AF26B5E84}"

_P = f"{{{NS_P}}}"
_P14 = f"{{{NS_P14}}}"
_RID = f"{{{NS_R}}}id"


def read_deck_lists(pres_xml: Any, pres: Presentation, by_rid: dict[str, str]) -> None:
    """Load sections and custom shows; ``by_rid`` maps relationship ids to slide ids."""
    by_number = {str(s.pres_slide_id): s.id for s in pres.slides if s.pres_slide_id is not None}
    for sec in pres_xml.iter(f"{_P14}section"):
        ids = [by_number.get(e.get("id", "")) for e in sec.iter(f"{_P14}sldId")]
        pres.sections.append(
            Section(
                name=sec.get("name", ""),
                id=sec.get("id") or new_guid(),
                slides=[sid for sid in ids if sid],
            )
        )
    lst = pres_xml.find(f"{_P}custShowLst")
    for el in lst.findall(f"{_P}custShow") if lst is not None else []:
        rids = [e.get(_RID, "") for e in el.iter(f"{_P}sld")]
        try:
            number = int(el.get("id", "0"))
        except ValueError:
            logger.debug("Ignoring malformed custom show id %r", el.get("id"))
            number = len(pres.custom_shows)
        pres.custom_shows.append(
            CustomShow(
                name=el.get("name", ""), id=number, slides=[by_rid[r] for r in rids if r in by_rid]
            )
        )


def write_deck_lists(pres_xml: Any, pres: Presentation, entries: list[tuple[int, str]]) -> None:
    """Replace both lists; ``entries`` holds each slide's ``(sldId id, relationship id)``."""
    _write_sections(pres_xml, pres, entries)
    old = pres_xml.find(f"{_P}custShowLst")
    if old is not None:
        pres_xml.remove(old)
    if not pres.custom_shows:
        return
    rid_of = {s.id: rid for s, (_n, rid) in zip(pres.slides, entries)}
    lst = ET.SubElement(pres_xml, f"{_P}custShowLst")
    for show in pres.custom_shows:
        el = ET.SubElement(lst, f"{_P}custShow", name=show.name, id=str(show.id))
        slides = ET.SubElement(el, f"{_P}sldLst")
        for sid in show.slides:
            if sid in rid_of:  # a deleted slide leaves the show
                ET.SubElement(slides, f"{_P}sld", **{_RID: rid_of[sid]})


def _write_sections(pres_xml: Any, pres: Presentation, entries: list[tuple[int, str]]) -> None:
    ext_lst = pres_xml.find(f"{_P}extLst")
    if ext_lst is not None:
        for ext in list(ext_lst):
            if ext.get("uri") == SECTION_EXT_URI:
                ext_lst.remove(ext)
    if pres.sections:
        normalize_sections(pres)
        if ext_lst is None:
            ext_lst = ET.SubElement(pres_xml, f"{_P}extLst")
        number_of = {s.id: str(num) for s, (num, _rid) in zip(pres.slides, entries)}
        ext = ET.Element(f"{_P}ext", uri=SECTION_EXT_URI)
        ext_lst.insert(0, ext)
        lst = ET.SubElement(ext, f"{_P14}sectionLst")
        for sec in pres.sections:
            el = ET.SubElement(lst, f"{_P14}section", name=sec.name, id=sec.id)
            ids = ET.SubElement(el, f"{_P14}sldIdLst")
            for sid in sec.slides:
                ET.SubElement(ids, f"{_P14}sldId", id=number_of[sid])
    if ext_lst is not None and len(ext_lst) == 0:
        pres_xml.remove(ext_lst)


__all__ = ["read_deck_lists", "write_deck_lists"]
