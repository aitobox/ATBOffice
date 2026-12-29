# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text boxes with vertical text that grow to fit it grow wider (#1244)."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.shape_text import fits_text, layout_shape_text
from atboffice.modules.writer.models.document import Document, Paragraph
from atboffice.modules.writer.models.drawing import ShapeItem

NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"'
)
LINES = ["Resize.", "No wrap Expands across.", "", "", "Hidden text shown.", "Shape gets wider."]


def _docx(path: Path, vert: str = "vert", fit: str = "<a:spAutoFit/>", lines: Any = LINES) -> Path:
    body = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in lines)
    document = (
        f'<w:document {NS}><w:body><w:p><w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" '
        'distR="0" simplePos="0" relativeHeight="1" behindDoc="0" locked="0" layoutInCell="1" '
        'allowOverlap="1"><wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="column">'
        '<wp:posOffset>0</wp:posOffset></wp:positionH><wp:positionV relativeFrom="paragraph">'
        '<wp:posOffset>0</wp:posOffset></wp:positionV><wp:extent cx="1562100" cy="701040"/>'
        '<wp:wrapSquare wrapText="bothSides"/><wp:docPr id="3" name="Text Box 3"/><a:graphic>'
        '<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        '<wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/>'
        '<a:ext cx="1562100" cy="701040"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        '<a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill></wps:spPr><wps:txbx>'
        f"<w:txbxContent>{body}</w:txbxContent></wps:txbx>"
        f'<wps:bodyPr vert="{vert}" wrap="square" lIns="91440" tIns="45720" rIns="91440" '
        f'bIns="45720" anchor="t">{fit}</wps:bodyPr></wps:wsp></a:graphicData></a:graphic>'
        "</wp:anchor></w:drawing></w:r></w:p></w:body></w:document>"
    )
    plain = io.BytesIO()
    write_docx(Document(), plain)
    with zipfile.ZipFile(plain) as old, zipfile.ZipFile(path, "w") as new:
        for name in old.namelist():
            new.writestr(name, document if name == "word/document.xml" else old.read(name))
    return path


def _shape(doc: Document) -> ShapeItem:
    return next(
        run
        for block in doc.main.blocks
        if isinstance(block, Paragraph)
        for run in block.runs
        if isinstance(run, ShapeItem)
    )


@pytest.mark.parametrize("vert", ["vert", "vert270", "eaVert"])
def test_a_vertical_box_is_wide_enough_for_its_lines(qapp: Any, tmp_path: Path, vert: str) -> None:
    doc = read_docx(_docx(tmp_path / "a.docx", vert))
    shape = _shape(doc)
    assert shape.width > 150.0
    assert shape.height == pytest.approx(55.2)
    assert fits_text(shape)
    last = layout_shape_text(shape, doc)[-1]
    assert last.y + last.layout.height <= shape.width - shape.insets[3] + 0.1
    # It stays where it is and grows to the right.
    assert shape.float_pr is not None and shape.float_pr.pos_h.offset == 0


def test_the_file_keeps_its_width_until_a_person_changes_it(qapp: Any, tmp_path: Path) -> None:
    source = _docx(tmp_path / "a.docx")
    doc = read_docx(source)
    saved = tmp_path / "b.docx"

    def widths() -> set[str]:
        write_docx(doc, saved)
        with zipfile.ZipFile(saved) as package:
            return set(re.findall(r'cx="(\d+)"', package.read("word/document.xml").decode()))

    assert widths() == {"1562100"}
    _shape(doc).width = 200.0
    assert widths() == {str(200 * 12700)}


@pytest.mark.parametrize(
    ("vert", "fit", "lines"),
    [
        ("vert", "<a:noAutofit/>", LINES),  # does not grow
        ("vert", "<a:spAutoFit/>", ["Fits."]),  # has room
        ("horz", "<a:spAutoFit/>", LINES),  # grows higher, not wider
    ],
)
def test_other_boxes_keep_their_size(
    qapp: Any, tmp_path: Path, vert: str, fit: str, lines: list[str]
) -> None:
    shape = _shape(read_docx(_docx(tmp_path / "a.docx", vert, fit, lines)))
    assert (shape.width, shape.height) == (pytest.approx(123.0), pytest.approx(55.2))
