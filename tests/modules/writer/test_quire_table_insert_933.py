# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A table is inserted where the caret is and keeps a paragraph after it (#933)."""

from __future__ import annotations

import zipfile

import pytest
from lxml import etree
from PySide6.QtCore import QPoint, QPointF, Qt

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    SectionProperties,
    Table,
    TextItem,
    ptext,
    reindex,
)
from atboffice.modules.writer.models.editing import delete_span
from atboffice.modules.writer.models.position import DocPos, Selection
from atboffice.modules.writer.models.table import create_simple_table, insert_table_at
from atboffice.modules.writer.views.canvas_table_tool import set_table_tool

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _para(text: str = "") -> Paragraph:
    return Paragraph(runs=[TextItem(text)] if text else [])


def _doc(*blocks) -> Document:
    doc = Document()
    doc.main.blocks = list(blocks)
    reindex(doc)
    return doc


def _shape(blocks) -> list[str]:
    return ["T" if isinstance(b, Table) else ptext(b) for b in blocks]


@pytest.fixture
def view_of(qtbot):
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    def make(doc: Document):
        view = WriterCanvasView()
        qtbot.addWidget(view)
        view.resize(1000, 1000)
        view.set_document(doc)
        view.show()
        return view

    return make


def test_a_table_at_the_end_is_followed_by_a_paragraph(view_of) -> None:
    para = _para("text")
    view = view_of(_doc(para))
    view.controller.set_pos(DocPos(para.id, 4))
    view.insert_table(2, 2)
    assert _shape(view.doc.main.blocks) == ["text", "T", ""]
    view.undo()
    assert _shape(view.doc.main.blocks) == ["text"]


def test_a_table_before_another_table_is_kept_apart(view_of) -> None:
    para = _para("text")
    view = view_of(_doc(para, create_simple_table(1, 1), _para("end")))
    view.controller.set_pos(DocPos(para.id, 4))
    view.insert_table(2, 2)
    assert _shape(view.doc.main.blocks) == ["text", "T", "", "T", "end"]


def test_a_table_inside_text_splits_the_paragraph(view_of) -> None:
    para = _para("beforeafter")
    view = view_of(_doc(para, _para("end")))
    view.controller.set_pos(DocPos(para.id, 6))
    view.insert_table(2, 2)
    assert _shape(view.doc.main.blocks) == ["before", "T", "after", "end"]
    table = view.doc.main.blocks[1]
    assert view.controller.pos.para_id == table.rows[0].cells[0].blocks[0].id


def test_the_split_leaves_section_and_content_control_ends_after_the_table() -> None:
    para = _para("beforeafter")
    para.sect = sect = SectionProperties()
    para.p_pr.sdts = [{"key": "k"}]
    para.p_pr.sdte = ["k"]
    doc = _doc(para, _para("next section"))
    assert insert_table_at(doc, para, 6, create_simple_table(1, 1))
    first, _table, rest, _next = doc.main.blocks
    assert (first.sect, rest.sect) == (None, sect)
    assert (len(first.p_pr.sdts), first.p_pr.sdte) == (1, [])
    assert (rest.p_pr.sdts, rest.p_pr.sdte) == ([], ["k"])


@pytest.mark.parametrize(
    ("fit", "w_type"), [("fixed", "dxa"), ("window", "pct"), ("contents", "auto")]
)
def test_a_table_in_a_cell_is_nested_and_fits_it(view_of, fit, w_type) -> None:
    outer = create_simple_table(1, 2, width=300.0)
    view = view_of(_doc(outer, _para("end")))
    cell = outer.rows[0].cells[1]
    view.controller.set_pos(DocPos(cell.blocks[0].id, 0))
    view.insert_table(2, 2, fit=fit)
    assert _shape(view.doc.main.blocks) == ["T", "end"]
    outer = view.doc.main.blocks[0]
    assert _shape(outer.rows[0].cells[1].blocks) == ["", "T", ""]
    inner = outer.rows[0].cells[1].blocks[1]
    assert sum(inner.grid) == pytest.approx(150.0 - 10.8, abs=0.1)
    assert inner.tbl_pr.w_type == w_type


def test_a_drawn_table_splits_the_text_and_keeps_a_paragraph(view_of, qtbot) -> None:
    text = _para("Lorem ipsum dolor sit amet")
    view = view_of(_doc(text))
    page, pt, height = view.controller.pos_to_canvas(DocPos(text.id, 11))
    assert page == 0
    set_table_tool(view, "draw")
    origin = view.page_rect_canvas(0).topLeft()
    at = QPointF(view.pt_to_px(pt.x()), view.pt_to_px(pt.y() + height / 2))
    start = view.canvas_to_viewport(origin + at).toPoint()
    qtbot.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=start)
    end = start + QPoint(150, 80)
    qtbot.mouseMove(view.viewport(), end)
    qtbot.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert _shape(view.doc.main.blocks) == ["Lorem ipsum", "T", " dolor sit amet"]


def test_the_paragraph_after_a_table_survives_backspace_and_delete(view_of) -> None:
    before, after = _para("before"), _para()
    table = create_simple_table(1, 1)
    view = view_of(_doc(before, table, after))
    ctl = view.controller
    ctl.set_pos(DocPos(after.id, 0))
    ctl.delete_backspace()
    ctl.delete_forward()
    ctl.set_pos(DocPos(before.id, 6))
    ctl.delete_forward()
    ctl.set_pos(DocPos(table.rows[0].cells[0].blocks[0].id, 0))
    ctl.delete_forward()
    assert _shape(view.doc.main.blocks) == ["before", "T", ""]


def test_a_selection_over_two_tables_leaves_a_paragraph_between_them(view_of) -> None:
    one, two = create_simple_table(1, 1), create_simple_table(1, 1)
    doc = _doc(one, _para("a"), _para("b"), two, _para("end"))
    first, last = (t.rows[0].cells[0].blocks[0] for t in (one, two))
    view = view_of(doc)
    view.controller.selection = Selection(DocPos(first.id, 0), DocPos(last.id, 0))
    view.controller.delete_selection()
    assert _shape(view.doc.main.blocks) == ["T", "", "T", "end"]


def test_a_selection_out_of_a_table_keeps_only_the_paragraph_it_ends_in() -> None:
    table, end = create_simple_table(1, 1), _para("end")
    doc = _doc(table, _para("a"), _para("b"), end)
    delete_span(doc, DocPos(table.rows[0].cells[0].blocks[0].id, 0), DocPos(end.id, 1))
    assert _shape(doc.main.blocks) == ["T", "nd"]


def _body_tags(path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        body = etree.fromstring(z.read("word/document.xml")).find(f"{W}body")
    return [etree.QName(e).localname for e in body]


def test_docx_never_ends_on_a_bare_table(tmp_path) -> None:
    path = tmp_path / "t.docx"
    write_docx(_doc(_para("x"), create_simple_table(1, 1)), path)
    assert _body_tags(path) == ["p", "tbl", "p", "sectPr"]

    # Another program may leave the paragraph out.
    bare = tmp_path / "bare.docx"
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(bare, "w") as out:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                root = etree.fromstring(data)
                body = root.find(f"{W}body")
                body.remove(body[2])
                data = etree.tostring(root)
            out.writestr(name, data)
    doc = read_docx(bare)
    assert _shape(doc.main.blocks) == ["x", "T", ""]
    again = tmp_path / "again.docx"
    write_docx(doc, again)
    assert _body_tags(again) == ["p", "tbl", "p", "sectPr"]
