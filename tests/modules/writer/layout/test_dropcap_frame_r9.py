# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Drop caps are as wide as their letters and stand beside the text (#1048)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.vfs import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
DROP_CAPS = (
    Path(__file__).parents[3] / "docs/word/craft/libreoffice__4d3ac4082446__tdf109316_dropCaps.docx"
)


def _text(p: Paragraph) -> str:
    return "".join(getattr(run, "text", "") for run in p.runs)


def _document(frame: dict[str, str], *, jc: str = "left", bidi: bool = False) -> Document:
    doc = Document()
    cap = Paragraph(runs=[TextItem("W", RunProperties(sz=36.0))])
    cap.p_pr.frame_pr = {"wrap": "around", "vAnchor": "text", **frame}
    cap.p_pr.sp.line_rule, cap.p_pr.sp.line = "exact", 40.0
    cap.p_pr.sp.line_explicit = True
    cap.p_pr.jc, cap.p_pr.jc_explicit = jc, True
    cap.p_pr.bidi = bidi
    body = Paragraph(runs=[TextItem("words that fill the lines of the paragraph " * 12)])
    doc.main.blocks[:] = [cap, body]
    return doc


def _page(doc: Document) -> tuple[Any, Any]:
    page = WriterCanvasView(doc).pagination.pages[0]
    return page, page.regions[0].columns[0]


def test_drop_caps_of_the_file_stand_beside_their_paragraphs(qapp: Any) -> None:
    page, column = _page(read_docx(DROP_CAPS))
    left = page.body_left
    first, margin, word = page.float_boxes
    assert [_text(box.item) for box in page.float_boxes] == ["L", "I", "Lliquam"]
    assert first.x == word.x == pytest.approx(left)
    assert 15.0 < first.w < 30.0 and 200.0 < word.w < 300.0
    # The letter in the margin ends w:hSpace (14.4 pt) before the text.
    assert margin.x + margin.w + 14.4 == pytest.approx(left)
    assert margin.x > 0.0

    tops = [f.top for f in column.fragments]
    for box, top in zip(page.float_boxes, tops):
        assert box.y == pytest.approx(page.body_top + top, abs=0.05)
    indents = [[round(line.indent_left, 1) for line in f.lines] for f in column.fragments]
    beside_l = round(first.w + 36.0, 1)  # w:hSpace="720"
    assert indents[0] == [beside_l] * 2 + [0.0] * (len(indents[0]) - 2)
    assert set(indents[1]) == {0.0}
    assert indents[2] == [round(word.w, 1)] * 4 + [0.0] * (len(indents[2]) - 4)


def test_letters_stay_within_their_lines_when_painted(qapp: Any) -> None:
    canvas = WriterCanvasView(read_docx(DROP_CAPS))
    page = canvas.pagination.pages[0]
    rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(page.height))
    image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
    for box in page.float_boxes:
        image.fill(QColor("white"))
        painter = QPainter(image)
        canvas._paint_float_box(painter, rect, page, box)
        painter.end()
        inked = [
            y
            for y in range(image.height())
            if any(image.pixelColor(x, y).lightness() < 128 for x in range(image.width()))
        ]
        top, bottom = canvas.pt_to_px(box.y), canvas.pt_to_px(box.y + box.h)
        assert inked and top - 1 <= inked[0] and inked[-1] <= bottom + 1
        # The baseline is in the lowest part of the frame, not below it.
        line = box.lines[0]
        baseline = line.baseline - line.portions[0].baseline_shift
        assert box.h * 0.8 < baseline < box.h


@pytest.mark.parametrize("jc", ["left", "center", "both", "right"])
def test_width_of_a_drop_cap_does_not_depend_on_its_alignment(qapp: Any, jc: str) -> None:
    page, column = _page(_document({"dropCap": "drop", "lines": "3", "hAnchor": "text"}, jc=jc))
    box = page.float_boxes[0]
    assert 30.0 < box.w < 40.0
    assert box.lines[0].indent_left < 0.1
    assert column.fragments[0].lines[0].indent_left == pytest.approx(box.w, abs=0.1)


def test_given_width_and_position_are_kept(qapp: Any) -> None:
    wide = {"dropCap": "drop", "lines": "3", "hAnchor": "text", "w": "2000"}
    assert _page(_document(wide))[0].float_boxes[0].w == 100.0
    placed = {"dropCap": "margin", "lines": "3", "hAnchor": "page", "x": "400"}
    assert _page(_document(placed))[0].float_boxes[0].x == 20.0


def test_frames_that_are_no_drop_caps_keep_the_width_of_the_column(qapp: Any) -> None:
    page, column = _page(_document({"hAnchor": "text"}))
    assert page.float_boxes[0].w == pytest.approx(column.width)
    assert not page.float_boxes[0].clip_lines


@pytest.mark.parametrize("anchor", ["page", "margin"])
def test_letter_in_the_margin_leaves_the_text_its_full_width(qapp: Any, anchor: str) -> None:
    frame = {"dropCap": "margin", "lines": "3", "hAnchor": anchor, "hSpace": "100"}
    page, column = _page(_document(frame))
    box = page.float_boxes[0]
    assert box.x + box.w + 5.0 == pytest.approx(page.body_left)
    assert all(line.indent_left == 0.0 for line in column.fragments[0].lines)


def test_right_to_left_drop_cap_is_at_the_right(qapp: Any) -> None:
    frame = {"dropCap": "drop", "lines": "3", "hAnchor": "text"}
    page, column = _page(_document(frame, bidi=True))
    box = page.float_boxes[0]
    assert box.x + box.w == pytest.approx(page.body_left + column.width)


def _saved_positions(path: Path) -> list[tuple[str, str | None]]:
    """(text, w:position) of the runs of the third drop cap."""
    with zipfile.ZipFile(path) as package:
        body = ET.fromstring(package.read("word/document.xml"))
    para = next(p for p in body.iter(f"{W}p") if "".join(p.itertext()).strip() == "Lliquam")
    out = []
    for run in para.iter(f"{W}r"):
        position = run.find(f"{W}rPr/{W}position")
        value = None if position is None else position.get(f"{W}val")
        out.append(("".join(run.itertext()), value))
    return out


def test_position_survives_a_save(qapp: Any, tmp_path: Path) -> None:
    write_docx(read_docx(DROP_CAPS), tmp_path / "out.docx")
    saved = _saved_positions(tmp_path / "out.docx")
    assert "".join(text for text, _position in saved) == "Lliquam"
    assert {position for _text_, position in saved} == {"-17"}


@pytest.mark.parametrize("value", ["-4", "0", None])
def test_runs_with_another_position_are_not_joined(
    qapp: Any, tmp_path: Path, value: str | None
) -> None:
    path = tmp_path / "in.docx"
    other = "" if value is None else f'<w:position w:val="{value}"/>'
    with zipfile.ZipFile(DROP_CAPS) as old, zipfile.ZipFile(path, "w") as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "word/document.xml":
                head, tail = data.decode().rsplit('<w:position w:val="-17"/>', 1)
                data = (head + other + tail).encode()
            new.writestr(name, data)
    write_docx(read_docx(path), tmp_path / "out.docx")
    assert _saved_positions(tmp_path / "out.docx") == [("L", "-17"), ("liquam", value)]
