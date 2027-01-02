# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Keep the ``p:txBody`` of WordArt nobody edited as it was in the file (#1367).

PowerPoint spaces the letters of warped text anew when it reads attributes the file did not
have, even ones that say what holds without them. The reader notes the markup with the values
it was read as; the writer uses it while the text still has those.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from atboffice.modules.presentation.io.xml_utils import NS_P, NS_R
from atboffice.vfs import etree as ET


def note_source_text(text_body: Any, elem: ET.Element | None) -> None:
    """Keep ``elem``, which ``text_body`` was just read from, if it is warped text."""
    if text_body is None or elem is None or not getattr(text_body, "warp", None):
        return
    if elem.tag != f"{{{NS_P}}}txBody":
        return
    markup = ET.tostring(elem, encoding="unicode", with_tail=False)
    # Relationships have other ids in the saved slide, and a formula needs markup round it.
    if any(name.startswith(f"{{{NS_R}}}") for node in elem.iter() for name in node.attrib):
        return
    if "AlternateContent" in markup or "}m" in {str(node.tag)[-2:] for node in elem.iter()}:
        return
    text_body.source = (markup, text_body.to_dict())


def settle_source_texts(shapes: Iterable[Any]) -> None:
    """Note the values again once the slide is read: theme fonts get their names last."""
    for shape in shapes:
        text_body = getattr(shape, "text", None)
        if text_body is not None and text_body.source is not None:
            text_body.source = (text_body.source[0], text_body.to_dict())
        settle_source_texts(getattr(shape, "kids", None) or ())


def kept_source_text(text_body: Any, tag: str) -> str | None:
    """The markup noted for ``text_body``; None once it was edited, or for another ``tag``."""
    source = getattr(text_body, "source", None)
    if source is None or tag != "p:txBody":
        return None
    markup, read = source
    return markup if text_body.to_dict() == read else None


__all__ = ["kept_source_text", "note_source_text", "settle_source_texts"]
