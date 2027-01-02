# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""An inline equation that is wider than the line goes on in the next one (#1387)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.math_layout import layout_math_item
from atboffice.modules.writer.layout.portions import (
    LayoutLine,
    Portion,
    PortionType,
    layout_paragraph,
)
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.omml import MathFraction, MathRun, OfficeMathItem
from atboffice.modules.writer.models.properties import RunProperties
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos
from tests.modules.writer._word_r18 import docx, saved_part

WIDTH = 200.0
LONG = "a+b=c+d+e+f+g+h+i+j+k+l+m+n+o+p+q+r+s+t+u+v+w"


def _run(text: str, color: str = "") -> MathRun:
    return MathRun(text=text, color=color)


def _lines(
    *runs: Any, width: float = WIDTH, before: str = "", after: str = "", **kw: Any
) -> list[LayoutLine]:
    item = OfficeMathItem(list(runs), font_size=12.0, **kw)
    texts = [TextItem(t, RunProperties(sz=12.0)) if t else None for t in (before, after)]
    paragraph = Paragraph(runs=[r for r in (texts[0], item, texts[1]) if r is not None])
    return layout_paragraph(paragraph, width, doc=Document()).lines


def _parts(lines: list[LayoutLine]) -> list[Portion]:
    return [
        po
        for line in lines
        for po in line.portions
        if po.type is PortionType.GRAPHIC and isinstance(po.data, OfficeMathItem)
    ]


def _texts(lines: list[LayoutLine]) -> list[str]:
    return [po.data.plain_text() for po in _parts(lines)]


def test_a_long_equation_stays_in_the_column(qapp: Any) -> None:
    lines = _lines(_run(LONG))
    assert len(lines) > 1
    assert all(line.indent_left + line.width <= WIDTH + 0.01 for line in lines)
    assert "".join(_texts(lines)) == LONG
    assert all(text[-1] in "+=" for text in _texts(lines)[:-1])
    assert all(a.bottom <= b.top for a, b in zip(lines, lines[1:], strict=False))


def test_an_equation_that_fits_is_left_whole(qapp: Any) -> None:
    item = OfficeMathItem([_run("a+b=c")], font_size=12.0)
    width = layout_math_item(item, 12.0).width
    (part,) = _parts(_lines(_run("a+b=c"), width=width + 1.0))
    assert part.length == 1
    # It does not fit behind the text, but in a line of its own.
    lines = _lines(_run("a+b=c"), before="some text ", width=width + 30.0)
    assert _texts(lines) == ["a+b=c"]
    assert len(lines) == 2


def test_it_begins_behind_the_text_if_an_operator_fits(qapp: Any) -> None:
    lines = _lines(_run(LONG), before="text ", after=" end")
    assert lines[0].portions[0].text == "text"
    assert _parts(lines[:1])
    assert "".join(_texts(lines)) == LONG
    assert "".join(po.text for po in lines[-1].portions).strip() == "end"


def test_without_an_operator_it_breaks_in_a_line_of_its_own(qapp: Any) -> None:
    lines = _lines(_run("x" * 30, "FF0000"), _run("y" * 30, "0000FF"), before="5 ")
    assert not _parts(lines[:1])
    assert "".join(_texts(lines)) == "x" * 30 + "y" * 30
    assert all(line.width <= WIDTH + 0.01 for line in lines)
    runs = [run for part in _parts(lines) for run in part.data.nodes]
    assert {run.color for run in runs if "x" in run.text} == {"FF0000"}
    assert {run.color for run in runs if "y" in run.text} == {"0000FF"}


def test_style_and_script_go_with_the_parts(qapp: Any) -> None:
    run = MathRun(text="b" * 60, style="bi", script="script", color="7030A0")
    for part in _parts(_lines(run)):
        (piece,) = part.data.nodes
        assert (piece.style, piece.script, piece.color) == ("bi", "script", "7030A0")


def test_a_sign_is_not_left_behind(qapp: Any) -> None:
    for width in range(60, 200, 7):
        for text in _texts(_lines(_run("aaaa=-bbbb+(-cccc)+dddd,-eeee<ffff"), width=float(width))):
            assert not text.endswith(("=-", "(-", ",-"))


def test_structures_are_kept_whole(qapp: Any) -> None:
    def fraction() -> MathFraction:
        return MathFraction(num=[_run("aaaaaaaa")], den=[_run("b")])

    lines = _lines(*(fraction() for _ in range(8)))
    nodes = [node for part in _parts(lines) for node in part.data.nodes]
    assert len(lines) > 1
    assert len(nodes) == 8
    assert all(isinstance(node, MathFraction) for node in nodes)
    # One that is too wide on its own cannot be helped.
    wide = MathFraction(num=[_run("a" * 90)], den=[_run("b")])
    assert len(_parts(_lines(wide))) == 1


def test_combining_marks_stay_with_their_letter(qapp: Any) -> None:
    for text in _texts(_lines(_run("a\u0301" * 60), width=50.0)):
        assert not text.startswith("\u0301")


@pytest.mark.parametrize("text", ["", "   ", "x" * 40, "= " * 40, "+" * 60])
def test_odd_equations_and_narrow_columns_end(qapp: Any, text: str) -> None:
    for width in (1.0, 12.0, 60.0):
        joined = "".join(_texts(_lines(_run(text), width=width)))
        assert joined.replace(" ", "") == text.replace(" ", "")


def test_display_equations_are_as_before(qapp: Any) -> None:
    assert _texts(_lines(_run(LONG), display=True)) == [LONG]


def test_the_lines_cover_one_character(qapp: Any) -> None:
    parts = _parts(_lines(_run(LONG), before="ab ", after=" c"))
    assert {part.char_offset for part in parts} == {3}
    assert [part.length for part in parts] == [0] * (len(parts) - 1) + [1]


def _word_file(path: Path) -> Path:
    runs = "".join(
        f"<m:r><w:rPr><w:sz w:val='160'/></w:rPr><m:t>{t}</m:t></m:r>" for t in "αβγδεζηθικλμνξοπρ"
    )
    return docx(
        path,
        f'<w:p xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        f"<m:oMath>{runs}</m:oMath></w:p>",
        {},
        {},
    )


def test_the_document_keeps_one_equation(qapp: Any, tmp_path: Path) -> None:
    doc = read_docx(_word_file(tmp_path / "a.docx"))
    (paragraph,) = [b for b in doc.main.blocks if isinstance(b, Paragraph)]
    assert len(_parts(layout_paragraph(paragraph, 300.0, doc=doc).lines)) > 1
    assert len([r for r in paragraph.runs if isinstance(r, OfficeMathItem)]) == 1
    write_docx(doc, tmp_path / "b.docx")
    assert saved_part(doc, "word/document.xml").count(b"<m:oMath>") == 1


def test_the_caret_goes_around_it(qapp: Any, tmp_path: Path) -> None:
    doc = read_docx(_word_file(tmp_path / "a.docx"))
    canvas = WriterCanvasView()
    canvas.set_document(doc)
    (paragraph,) = [b for b in doc.main.blocks if isinstance(b, Paragraph)]
    _page, start, _h = canvas.controller.pos_to_canvas(DocPos(paragraph.id, 0))
    _page, end, _h = canvas.controller.pos_to_canvas(DocPos(paragraph.id, 1))
    assert end.y() > start.y() + 20.0
    lines = canvas.pagination.pages[0].regions[0].columns[0].fragments[0].lines
    assert canvas.controller.line_geometry(lines[0]).offset_to_pt(0) == 0.0
    assert len(lines) > 1
