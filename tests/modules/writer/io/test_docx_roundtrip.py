# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Files the editor builds must open in Word: the ``edit_actions_docx`` sequence (#788)."""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtWidgets import QMessageBox

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    Document,
    NoteRefItem,
    Paragraph,
    Story,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.views import doc_actions
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.vfs import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


def _part(data: bytes, name: str) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return ET.fromstring(z.read(name))


def _field_balance(root: ET.Element) -> list[int]:
    """Open field count after each ``fldChar``; never negative and 0 at the end when sound."""
    depth, out = 0, [0]
    for fc in root.iter(f"{W}fldChar"):
        depth += {"begin": 1, "end": -1}.get(fc.get(f"{W}fldCharType"), 0)
        out.append(depth)
    return out


def _headings(n: int) -> list[Paragraph]:
    out = []
    for i in range(n):
        p = Paragraph(runs=[TextItem(f"Heading {i}")])
        p.p_pr.style = "Heading1"
        out.append(p)
    return out


def test_note_inside_a_note_is_refused_in_the_editor(quire, monkeypatch) -> None:
    canvas = quire.writer_view.canvas_view
    canvas.controller.insert_text("Body")
    doc_actions.insert_footnote(canvas, {"type": "footnote"})
    assert canvas.controller.note_story() is not None
    told: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: told.append(a[2]))
    assert quire.open_footnote_dialog() is None
    assert told
    doc_actions.insert_footnote(canvas, {"type": "endnote"})
    assert not canvas.doc.en


def test_writer_leaves_note_references_out_of_notes() -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Body"), NoteRefItem(kind="fn", note_id="1")])]
    note = Paragraph(runs=[TextItem("Note"), NoteRefItem(kind="en", note_id="1")])
    doc.fn["1"] = Story(kind="footnote", blocks=[note])
    doc.en["1"] = Story(kind="endnote", blocks=[Paragraph(runs=[TextItem("End")])])
    data = write_docx(doc)
    assert not list(_part(data, "word/footnotes.xml").iter(f"{W}endnoteReference"))
    assert len(list(_part(data, "word/document.xml").iter(f"{W}footnoteReference"))) == 1


def test_updating_a_toc_twice_replaces_its_entries_and_keeps_fields_balanced(quire) -> None:
    canvas = quire.writer_view.canvas_view
    doc = Document()
    tail = Paragraph(runs=[TextItem("After the table of contents")])
    doc.main.blocks = [Paragraph(runs=[TextItem("Start")]), tail, *_headings(3)]
    canvas.set_document(doc)
    canvas.controller.set_pos(DocPos(doc.main.blocks[0].id, 0))
    doc_actions.insert_table_of_contents(canvas, {"toc_levels": 3})
    for _ in range(2):
        assert doc_actions.update_table_of_contents(canvas)
    entries = [b for b in doc.main.blocks if (b.p_pr.style or "") == "TOC1"]
    assert len(entries) == 3
    assert any(plain_text(b) == "After the table of contents" for b in doc.main.blocks)
    balance = _field_balance(_part(write_docx(doc), "word/document.xml"))
    assert min(balance) == 0 and balance[-1] == 0


def test_updating_an_unclosed_toc_keeps_the_text_after_it(quire) -> None:
    canvas = quire.writer_view.canvas_view
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("Start")]), *_headings(2)]
    canvas.set_document(doc)
    canvas.controller.set_pos(DocPos(doc.main.blocks[0].id, 0))
    doc_actions.insert_table_of_contents(canvas, {"toc_levels": 3})
    last = [b for b in doc.main.blocks if (b.p_pr.style or "") == "TOC1"][-1]
    last.runs.pop()  # the TOC's own field end
    assert doc_actions.update_table_of_contents(canvas)
    assert [plain_text(b) for b in doc.main.blocks][-2:] == ["Heading 0", "Heading 1"]
    assert sum((b.p_pr.style or "") == "TOC1" for b in doc.main.blocks) == 2


def test_new_document_parts_hold_only_valid_numbers() -> None:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem("x")])]
    data = write_docx(doc)
    for num in _part(data, "word/styles.xml").iter(f"{W}numId"):
        assert num.get(f"{W}val", "").lstrip("-").isdigit()
    assert next(_part(data, "word/document.xml").iter(f"{W}pgMar")).get(f"{W}gutter") == "0"
    assert read_docx(io.BytesIO(data)).main.blocks
