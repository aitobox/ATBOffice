# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The colour of formula text, and formulas in line with a space (#1227)."""

from __future__ import annotations

import copy
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.math_layout import RenderText, layout_math_item, paint_math
from atboffice.modules.writer.layout.portions import layout_paragraph
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.omml import OfficeMathItem, parse_omml

FIXTURE = (
    Path(__file__).parents[3] / "docs/word/craft/libreoffice__1f145c103745__math-bold-italic.docx"
)


def _run(color: str) -> str:
    return f'<m:r><w:rPr><w:color w:val="{color}"/></w:rPr><m:t>x</m:t></m:r>'


def _colors(item: OfficeMathItem) -> list[tuple[str, str]]:
    box = layout_math_item(item, 12.0)
    return [(op.text, op.color) for op in box.render_ops if isinstance(op, RenderText)]


def _math(doc: Document) -> list[OfficeMathItem]:
    return [r for b in doc.main.blocks for r in b.runs if isinstance(r, OfficeMathItem)]


def test_only_the_base_of_the_square_is_red(qapp) -> None:
    colored = [c for item in _math(read_docx(FIXTURE)) for c in _colors(item) if c[1] == "EE0000"]
    assert colored == [("x", "EE0000")]


def _has_red(item: OfficeMathItem, color: QColor | None = None) -> bool:
    image = QImage(80, 80, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    paint_math(painter, item, 10.0, 50.0, 3.0, 1.0, color)
    painter.end()
    pixels = (image.pixelColor(x, y) for x in range(80) for y in range(80))
    return any(p.red() > 180 and p.green() < 80 for p in pixels)


def test_the_colour_is_painted_in_nested_parts(qapp) -> None:
    item = parse_omml(
        f"<m:oMath><m:f><m:num>{_run('ee0000')}</m:num><m:den>{_run('auto')}</m:den></m:f></m:oMath>"
    )
    assert _colors(item) == [("x", "EE0000"), ("x", "")]
    assert _has_red(item)
    assert _has_red(item, QColor("blue"))
    assert not _has_red(parse_omml(f"<m:oMath>{_run('auto')}</m:oMath>"))


def test_the_colour_is_written_for_a_formula_without_its_xml(qapp) -> None:
    item = parse_omml(f"<m:oMath>{_run('00B050')}</m:oMath>")
    item.raw_xml = None
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("a"), item])]
    (again,) = _math(read_docx(write_docx(doc)))
    assert again.nodes[0].color == "00B050"


def _indents(doc: Document) -> list[tuple[Any, float, float]]:
    """Formula, indent of its line and the indent that would centre it, per math paragraph."""
    out = []
    for block in doc.main.blocks:
        items = [r for r in block.runs if isinstance(r, OfficeMathItem)]
        if items and not any(isinstance(r, TextItem) and r.text.strip() for r in block.runs):
            line = layout_paragraph(block, container_width=468.0, doc=doc).lines[0]
            width = sum(p.width for p in line.portions)
            out.append((items[0], line.indent_left, (468.0 - width) / 2.0))
    return out


def test_a_formula_with_a_space_stays_at_the_left(qapp) -> None:
    first, *display = _indents(read_docx(FIXTURE))
    assert not first[0].display and first[1] == pytest.approx(0.0)
    assert len(display) >= 3
    for item, indent, centred in display:
        assert item.display and indent == pytest.approx(centred, abs=3.0)


@pytest.mark.parametrize(
    ("before", "display", "after", "centred"),
    [
        ("", False, "", True),
        ("", False, " ", False),
        (" ", False, "", False),
        ("", True, " ", True),
    ],
)
def test_when_a_formula_is_centred(
    qapp, before: str, display: bool, after: str, centred: bool
) -> None:
    item = copy.deepcopy(parse_omml(f"<m:oMath>{_run('auto')}</m:oMath>"))
    item.display = display
    para = Paragraph(runs=[TextItem(before), item, TextItem(after)])
    line = layout_paragraph(para, container_width=300.0).lines[0]
    assert (line.indent_left > 100.0) is centred


def test_two_display_formulas_with_a_space_between_stay_centred(qapp) -> None:
    items = [parse_omml(f"<m:oMath>{_run('auto')}</m:oMath>") for _ in range(2)]
    for item in items:
        item.display = True
    para = Paragraph(runs=[items[0], TextItem(" "), items[1]])
    assert layout_paragraph(para, container_width=300.0).lines[0].indent_left > 100.0


def test_the_formulas_are_saved_as_they_were(tmp_path: Path) -> None:
    out = tmp_path / "saved.docx"
    write_docx(read_docx(FIXTURE), str(out))
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(out) as b:
        assert set(a.namelist()) <= set(b.namelist())
        assert b'w:val="EE0000"' in b.read("word/document.xml")
