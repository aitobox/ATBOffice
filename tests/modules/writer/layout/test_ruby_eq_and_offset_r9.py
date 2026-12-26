# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Phonetic guides stored as EQ fields, and the offset of a guide above its text (#1049)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.portions import decompose_paragraph_to_portions
from atboffice.modules.writer.models.asian_layout import EqItem, format_item, parse_eq
from atboffice.modules.writer.models.document import Document, Paragraph, RubyItem, plain_text
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.vfs import etree as ET

GUIDES = Path(__file__).parents[3] / "docs/word/craft/libreoffice__23c43b1c667e__tdf138779.docx"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CODE = 'EQ \\* jc0 \\* "Font:Kozuka Mincho Pro R" \\* hps16 \\o(\\s\\up 19(にがつ),二月)'
SENTENCE = "今日は二月一日だ。"


def _guided(doc: Document) -> list[Paragraph]:
    return [p for p in doc.main.blocks if isinstance(p, Paragraph) and SENTENCE in plain_text(p)]


def _portions(doc: Document, para: Paragraph) -> list[Any]:
    return [po for po in decompose_paragraph_to_portions(para, doc) if po.ruby_text]


def test_every_line_shows_its_three_guides_with_growing_offsets(qapp: Any) -> None:
    doc = read_docx(GUIDES)
    paras = _guided(doc)
    assert len(paras) >= 2
    rows = []
    for para in paras:
        found = _portions(doc, para)
        texts = [(po.text, po.ruby_text) for po in found]
        assert texts == [("今日", "きょう"), ("二月", "にがつ"), ("一日", "ついたちひ")] * (
            len(found) // 3
        )
        rows += [found[i : i + 3] for i in range(0, len(found), 3)]
    assert len(rows) == 10
    for five in (rows[:5], rows[5:]):
        raises = [{po.ruby_raise_pt for po in row} for row in five]
        assert [len(r) for r in raises] == [1] * 5, "guides of one line are level"
        steps = [r.pop() for r in raises]
        assert [b - a for a, b in zip(steps, steps[1:])] == [1.0] * 4
        assert {po.ruby_font_size for row in five for po in row} == {8.0}
        ascents = [max(po.ascent for po in row) for row in five]
        assert ascents == sorted(ascents) and ascents[-1] - ascents[0] == pytest.approx(4.0)


def test_field_code_is_written_back_piece_by_piece(qapp: Any, tmp_path: Path) -> None:
    def codes(path: Path) -> list[tuple[str, str | None]]:
        with zipfile.ZipFile(path) as package:
            body = ET.fromstring(package.read("word/document.xml"))
        out = []
        for run in body.iter(f"{W}r"):
            size = run.find(f"{W}rPr/{W}sz")
            for code in run.iter(f"{W}instrText"):
                out.append((code.text, None if size is None else size.get(f"{W}val")))
        return out

    write_docx(read_docx(GUIDES), tmp_path / "out.docx")
    old, new = codes(GUIDES), codes(tmp_path / "out.docx")
    assert "".join(text for text, _size in old).count("にがつ") >= 9
    assert new == old


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (CODE, ("二月", "にがつ", 19.0, 8.0, "center")),
        (
            "eq \\* jc2 \\* hps10 \\o\\ad(\\s\\up 9(han),汉)",
            ("汉", "han", 9.0, 5.0, "distributeSpace"),
        ),
        ("EQ \\o(\\s\\up 5.5(a b),base)", ("base", "a b", 5.5, None, "center")),
        (
            "EQ \\*jc3 \\*hps12 \\o\\al(\\s\\up 9(x);字) \\* MERGEFORMAT",
            ("字", "x", 9.0, 6.0, "left"),
        ),
        ("EQ \\* jc9 \\* hps0 \\o(\\s\\up 9(x),字)", ("字", "x", 9.0, None, "center")),
    ],
)
def test_phonetic_field_codes(code: str, expected: tuple[Any, ...]) -> None:
    eq = parse_eq(code)
    assert eq is not None and eq.kind == "phonetic"
    assert (eq.second.text, eq.first.text, eq.first.rise, eq.size, eq.align) == expected
    assert code[eq.first.at :].startswith(eq.first.text)
    assert code[eq.second.at :].startswith(eq.second.text)


@pytest.mark.parametrize(
    "code",
    [
        "EQ \\o(\\s\\up 9(x),)",
        "EQ \\o(\\s\\up 9(x),a,b)",
        "EQ \\o(\\s\\up 9(x),\\f(1,2))",
        "EQ \\f(1,2)",
        "EQ \\* jc0 \\* hps16",
        "EQ " + "\\* x " * 5000,
    ],
)
def test_other_field_codes_are_left_alone(code: str) -> None:
    assert parse_eq(code) is None


def test_enclosed_and_combined_characters_are_still_recognised() -> None:
    assert parse_eq("eq \\o\\ac(○,字)").kind == "enclose"  # type: ignore[union-attr]
    assert parse_eq("eq \\o(\\s\\up 5(上),\\s\\do 2(下))").kind == "combine"  # type: ignore[union-attr]


def test_size_of_the_text_scales_the_whole_field() -> None:
    small, big = RunProperties(sz=8.0), RunProperties(sz=20.0)
    cut, end = CODE.index("にがつ"), CODE.index("),二月")
    item = EqItem([(CODE[:cut], big), ("にがつ", small), (CODE[end:], big)], big)

    def double(r_pr: RunProperties) -> None:
        r_pr.sz *= 2.0

    assert format_item(item, double)
    eq = item.layout()
    assert eq is not None and (eq.first.rise, eq.size) == (38.0, 16.0)
    assert item.shown() == "二月"


@pytest.mark.parametrize("value", [None, "0", "bad"])
def test_guide_without_an_offset_is_right_above_the_text(qapp: Any, value: str | None) -> None:
    pr = {"hps": "10"} | ({} if value is None else {"hpsRaise": value})
    ruby = RubyItem(base="字", rt="zi", pr=pr, r_pr=RunProperties())
    doc = Document()
    doc.main.blocks[:] = [Paragraph(runs=[ruby])]
    (portion,) = _portions(doc, doc.main.blocks[0])
    assert portion.ruby_raise_pt is None
    assert portion.ascent > portion.font_size


def test_painted_guides_move_up_with_the_offset(qapp: Any) -> None:
    """The blank rows between a guide and its text grow by the offset."""

    def gap(raise_half_points: int) -> int:
        ruby = RubyItem(
            base="一",
            rt="一",
            base_r_pr=RunProperties(sz=20.0, sz_explicit=True),
            pr={"hps": "16", "hpsRaise": str(raise_half_points)},
            r_pr=RunProperties(),
        )
        doc = Document()
        doc.main.blocks[:] = [Paragraph(runs=[ruby])]
        canvas = WriterCanvasView(doc)
        canvas.set_zoom(2.0)
        page = canvas.pagination.pages[0]
        rect = QRectF(0, 0, canvas.pt_to_px(page.width), canvas.pt_to_px(200))
        image = QImage(int(rect.width()), int(rect.height()), QImage.Format.Format_RGB32)
        image.fill(QColor("white"))
        painter = QPainter(image)
        canvas._paint_page_content(painter, rect, page)
        painter.end()
        rows = [
            y
            for y in range(image.height())
            if any(image.pixelColor(x, y).lightness() < 140 for x in range(image.width()))
        ]
        return max(b - a for a, b in zip(rows, rows[1:]))

    low, high = gap(40), gap(60)
    assert high - low == pytest.approx(10 * 2.0 * 96 / 72, abs=2)
