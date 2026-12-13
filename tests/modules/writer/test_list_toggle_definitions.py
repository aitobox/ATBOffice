# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Bullets and Numbering buttons create real list definitions (#577, audit Q28)."""

from __future__ import annotations

from pathlib import Path

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.portions import num_def
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.models.properties import NumberingRef
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.modules.writer.views.doc_actions import _add_numbering, list_kind


def _canvas(qtbot, doc: Document) -> WriterCanvasView:
    canvas = WriterCanvasView(doc=doc)
    qtbot.addWidget(canvas)
    return canvas


def _level0_fmt(doc: Document, num_id: str) -> str:
    d = num_def(doc, num_id)
    assert d is not None, f"num {num_id} has no definition"
    return d["abs"]["levels"][0]["fmt"]


def test_blank_document_bullets_get_a_definition(qtbot) -> None:
    doc = Document()
    canvas = _canvas(qtbot, doc)
    p = doc.main.paras[0]
    canvas.toggle_list_style("bullet")
    assert p.p_pr.num is not None
    assert _level0_fmt(doc, p.p_pr.num.id) == "bullet"
    assert list_kind(doc, p.p_pr.num) == "bullet"


def test_blank_document_numbering_gets_a_definition(qtbot) -> None:
    doc = Document()
    canvas = _canvas(qtbot, doc)
    p = doc.main.paras[0]
    canvas.toggle_list_style("number")
    assert p.p_pr.num is not None
    assert _level0_fmt(doc, p.p_pr.num.id) == "decimal"
    assert list_kind(doc, p.p_pr.num) == "number"


def test_imported_lists_are_not_repointed(qtbot) -> None:
    """An imported list 1 (numbered) must not be what the Bullets button applies."""
    doc = Document()
    nid = _add_numbering(doc, [("decimal", "%1.", "")])
    assert nid == "1"
    doc.main.blocks = [Paragraph(runs=[TextItem("plain")])]
    canvas = _canvas(qtbot, doc)
    p = doc.main.paras[0]
    canvas.toggle_list_style("bullet")
    assert p.p_pr.num.id != "1"
    assert list_kind(doc, p.p_pr.num) == "bullet"


def test_toggle_detects_kind_from_definition(qtbot) -> None:
    """A bullet list with any id toggles off; switching kind replaces it."""
    doc = Document()
    _add_numbering(doc, [("decimal", "%1.", "")])
    bullet_id = _add_numbering(doc, [("bullet", "•", "")])
    p = Paragraph(runs=[TextItem("item")])
    p.p_pr.num = NumberingRef(id=bullet_id, lvl=0)
    doc.main.blocks = [p]
    canvas = _canvas(qtbot, doc)
    canvas.toggle_list_style("bullet")
    assert p.p_pr.num is None

    p.p_pr.num = NumberingRef(id=bullet_id, lvl=0)
    canvas.toggle_list_style("number")
    assert list_kind(doc, p.p_pr.num) == "number"


def test_adjacent_list_continues(qtbot) -> None:
    """Applying bullets right after a bullet list continues that list."""
    doc = Document()
    bullet_id = _add_numbering(doc, [("bullet", "•", "")])
    p1 = Paragraph(runs=[TextItem("one")])
    p1.p_pr.num = NumberingRef(id=bullet_id, lvl=0)
    p2 = Paragraph(runs=[TextItem("two")])
    doc.main.blocks = [p1, p2]
    canvas = _canvas(qtbot, doc)
    canvas.controller.pos = DocPos(p2.id, 0)
    canvas.controller.selection = Selection(DocPos(p2.id, 0), DocPos(p2.id, 0))
    canvas.toggle_list_style("bullet")
    assert p2.p_pr.num.id == bullet_id
    assert len(doc.numbering["nums"]) == 1


def test_toggle_is_undoable(qtbot) -> None:
    doc = Document()
    canvas = _canvas(qtbot, doc)
    p = doc.main.paras[0]
    canvas.toggle_list_style("number")
    assert p.p_pr.num is not None
    canvas.undo()
    assert doc.main.paras[0].p_pr.num is None


def test_list_roundtrips_through_docx(qtbot, tmp_path: Path) -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("a")]), Paragraph(runs=[TextItem("b")])]
    canvas = _canvas(qtbot, doc)
    a, b = doc.main.paras
    canvas.controller.pos = DocPos(a.id, 0)
    canvas.controller.selection = Selection(DocPos(a.id, 0), DocPos(a.id, 0))
    canvas.toggle_list_style("bullet")
    canvas.controller.pos = DocPos(b.id, 0)
    canvas.controller.selection = Selection(DocPos(b.id, 0), DocPos(b.id, 0))
    canvas.toggle_list_style("number")

    out = tmp_path / "lists.docx"
    write_docx(doc, out)
    doc2 = read_docx(out)
    a2, b2 = [p for p in doc2.main.blocks if isinstance(p, Paragraph) and p.p_pr.num is not None]
    assert list_kind(doc2, a2.p_pr.num) == "bullet"
    assert list_kind(doc2, b2.p_pr.num) == "number"
