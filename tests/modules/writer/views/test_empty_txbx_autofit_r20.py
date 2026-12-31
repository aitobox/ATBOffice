# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A text box that fits its text and has none hides nothing (#1322)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QColor

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import Document, Paragraph, Story, TextItem
from tests.modules.writer._word_r18 import (
    docx,
    page_image,
    paragraph,
    saved_part,
    shape_xml,
    shapes,
)

FILL = '<a:solidFill><a:srgbClr val="00FF00"/></a:solidFill>'
SHADOW = (
    '<a:effectLst><a:outerShdw dist="0" dir="0"><a:srgbClr val="0000FF"/></a:outerShdw>'
    "</a:effectLst>"
)
FIT = "<wps:bodyPr><a:spAutoFit/></wps:bodyPr>"
BOX = '<wps:cNvSpPr txBox="1"/>'


def _doc(tmp_path: Path, *, kind: str = BOX, line: str = "", extra: str = "", **kw: Any) -> Any:
    kw.setdefault("body_pr", FIT)
    line = line or "<a:ln><a:noFill/></a:ln>"
    behind = shape_xml(props='<a:solidFill><a:srgbClr val="FF0000"/></a:solidFill>')
    box = shape_xml(size=(200.0, 100.0), props=FILL + line + SHADOW, ident=2, **kw)
    box = box.replace("<wps:cNvSpPr/>", kind).replace("<wps:bodyPr>", extra + "<wps:bodyPr>")
    return read_docx(
        docx(tmp_path / "box.docx", behind.replace("</w:p>", "") + box[len("<w:p>") :])
    )


def _color(doc: Document, x: float = 100.0, y: float = 50.0) -> str:
    image, scale = page_image(doc)
    at = (round((doc.sect.ml + x) * scale), round((doc.sect.mt + y) * scale))
    return QColor(image.pixel(*at)).name()


def test_an_empty_box_lets_what_is_behind_it_show(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    assert _color(doc) == "#ff0000"
    box = shapes(doc)[1]
    assert (box.width, box.height, box.fill.color) == (200.0, 100.0, "#00FF00")
    saved = saved_part(doc, "word/document.xml")
    assert b'txBox="1"' in saved and b"spAutoFit" in saved and b"txbxContent" not in saved


def test_its_outline_still_shows(qapp: Any, tmp_path: Path) -> None:
    line = f'<a:ln w="50800">{FILL}</a:ln>'
    doc = _doc(tmp_path, line=line)
    assert (_color(doc), _color(doc, y=100.0)) == ("#ff0000", "#00ff00")


def test_text_makes_it_an_ordinary_box(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path)
    shapes(doc)[1].story = Story(kind="textbox", blocks=[Paragraph(runs=[TextItem("x")])])
    assert _color(doc) == "#00ff00"


@pytest.mark.parametrize(
    "changes",
    [
        {"kind": "<wps:cNvSpPr/>"},
        {"body_pr": "<wps:bodyPr></wps:bodyPr>"},
        {"extra": '<wps:linkedTxbx id="1" seq="1"/>'},
    ],
    ids=["no text box", "fixed size", "linked"],
)
def test_other_boxes_without_text_keep_their_fill(
    qapp: Any, tmp_path: Path, changes: dict[str, str]
) -> None:
    assert _color(_doc(tmp_path, **changes)) == "#00ff00"


def test_a_box_with_an_empty_paragraph_keeps_its_fill(qapp: Any, tmp_path: Path) -> None:
    assert _color(_doc(tmp_path, text=paragraph("")), y=5.0) == "#00ff00"
