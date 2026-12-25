# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Cover pages (#961).

A cover page is a content control at the start of the body, marked as Word marks its own
(``w:docPartGallery`` "Cover Pages"), so Word can also change or remove it. It is ordinary
text: the person types over the title, and it ends with a page break.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from atboffice.modules.writer.models.document import (
    BreakItem,
    Document,
    Paragraph,
    TextItem,
    reindex,
)
from atboffice.modules.writer.models.properties import (
    BorderProperties,
    ParagraphProperties,
    RunProperties,
    ShadingProperties,
    SpacingProperties,
)

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_GALLERY = '<w:docPartGallery w:val="Cover Pages"/>'
_SHELL = (
    f'<w:sdt xmlns:w="{_W}"><w:sdtPr><w:id w:val="{{id}}"/><w:docPartObj>{_GALLERY}'
    "<w:docPartUnique/></w:docPartObj></w:sdtPr><w:sdtContent/></w:sdt>"
)
#: The texts of a cover page, from top to bottom.
PARTS = ("company", "title", "subtitle", "author", "date")


@dataclass(frozen=True)
class CoverDesign:
    """How a cover page looks. Sizes and spaces are in points, by part."""

    jc: str
    color: str
    sizes: tuple[float, ...]
    before: tuple[float, ...]
    rule: str = ""  # border side of the title: "bottom", "left" or none
    band: bool = False  # the title stands white on the colour


DESIGNS: dict[str, CoverDesign] = {
    "classic": CoverDesign(
        "center",
        "1F3864",
        (14.0, 36.0, 18.0, 14.0, 12.0),
        (60.0, 140.0, 12.0, 200.0, 6.0),
        "bottom",
    ),
    "sideline": CoverDesign(
        "left", "2E74B5", (13.0, 40.0, 16.0, 13.0, 12.0), (100.0, 120.0, 10.0, 180.0, 6.0), "left"
    ),
    "banded": CoverDesign(
        "left", "C55A11", (13.0, 38.0, 16.0, 13.0, 12.0), (40.0, 80.0, 14.0, 260.0, 6.0), band=True
    ),
}


def _paragraph(design: CoverDesign, index: int, text: str) -> Paragraph:
    title = PARTS[index] == "title"
    r_pr = RunProperties(
        b=title, color="FFFFFF" if title and design.band else design.color if index < 3 else "auto"
    )
    r_pr.sz = design.sizes[index]
    p_pr = ParagraphProperties(jc=design.jc, sp=SpacingProperties(before=design.before[index]))
    p_pr.jc_explicit = True
    if title and design.rule:
        thick = 3.0 if design.rule == "left" else 1.0
        p_pr.borders = {design.rule: BorderProperties("single", thick, design.color, space=6.0)}
    if title and design.band:
        p_pr.shd = ShadingProperties(fill=f"#{design.color}")
    return Paragraph(runs=[TextItem(text, r_pr)] if text else [], p_pr=p_pr, r_pr=r_pr)


def _range(doc: Document) -> tuple[int, int] | None:
    """``[start, end)`` of the blocks of the cover page, or None without one."""
    for start, block in enumerate(doc.main.blocks):
        props = block.p_pr if isinstance(block, Paragraph) else block.tbl_pr
        for control in props.sdts:
            if _GALLERY not in str(control.get("shell_xml", "")):
                continue
            for end, last in enumerate(doc.main.blocks[start:], start + 1):
                closing = last.p_pr if isinstance(last, Paragraph) else last.tbl_pr
                if control.get("key") in closing.sdte:
                    return start, end
    return None


def has_cover_page(doc: Document) -> bool:
    return _range(doc) is not None


def remove_cover_page(doc: Document) -> bool:
    found = _range(doc)
    if found is None:
        return False
    del doc.main.blocks[found[0] : found[1]]
    if not doc.main.blocks:
        doc.main.blocks.append(Paragraph())
    reindex(doc)
    return True


def insert_cover_page(doc: Document, name: str, texts: Mapping[str, str]) -> Paragraph:
    """Put design ``name`` before the body, in place of a cover page that is there.

    Returns the paragraph with the title.
    """
    design = DESIGNS[name]
    remove_cover_page(doc)
    paras = [_paragraph(design, i, texts.get(part, "")) for i, part in enumerate(PARTS)]
    paras.append(Paragraph(runs=[BreakItem("page")]))
    key = f"cover-{uuid4().hex}"
    control: dict[str, Any] = {
        "key": key,
        "type": "docPartObj",
        "shell_xml": _SHELL.format(id=uuid4().int % 2_000_000_000 + 1),
    }
    paras[0].p_pr.sdts.append(control)
    paras[-1].p_pr.sdte.append(key)
    doc.main.blocks[:0] = paras
    reindex(doc)
    return paras[PARTS.index("title")]
