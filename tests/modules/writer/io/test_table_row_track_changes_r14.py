# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table rows added or deleted with Track Changes keep their mark (#1174)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtGui import QColor

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout import revisions
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Story,
    Table,
    TextItem,
    plain_text,
)
from atboffice.modules.writer.models.position import DocPos, Selection
from atboffice.modules.writer.models.properties import RevisionStamp, ShadingProperties
from atboffice.modules.writer.models.revision import (
    accept_all_revisions,
    accept_revision,
    has_revisions,
    list_revisions,
    reject_all_revisions,
    reject_revision,
)
from atboffice.modules.writer.models.table import create_simple_table, insert_rows, split_cell_rows
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.vfs import etree as ET

SAMPLE = (
    Path(__file__).parents[3]
    / "docs/word/craft/libreoffice__1d3e034c89c6__testTrackChangesDeletedTableRow.docx"
)
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _saved_rows(doc: Document) -> list[Any]:
    data = write_docx(doc)
    assert isinstance(data, bytes)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return list(ET.fromstring(zf.read("word/document.xml")).iter(W + "tr"))


def _reopened(doc: Document) -> Document:
    data = write_docx(doc)
    assert isinstance(data, bytes)
    return read_docx(data)


def _table(doc: Document) -> Table:
    return next(b for b in doc.main.blocks if isinstance(b, Table))


def _texts(doc: Document) -> list[str]:
    return [
        "".join(plain_text(b) for c in row.cells for b in c.blocks if isinstance(b, Paragraph))
        for row in _table(doc).rows
    ]


def _with_row_mark(kind: str, rows: int = 3) -> Document:
    """A table whose second row has only the mark on the row, and no text."""
    doc = Document()
    table = create_simple_table(rows, 2)
    doc.main.blocks = [table, Paragraph()]
    doc._idx_dirty = True
    setattr(
        table.rows[min(1, rows - 1)].tr_pr, kind, RevisionStamp(author="Ann", date="2026-01-02")
    )
    return doc


def test_deleted_row_survives_the_round_trip() -> None:
    rows = _saved_rows(read_docx(SAMPLE))
    assert [row.find(W + "trPr") is not None for row in rows] == [False, True, False]
    mark = rows[1].find(f"{W}trPr/{W}del")
    assert mark is not None
    assert mark.get(W + "author") == "Author"
    assert mark.get(W + "id")
    assert mark.get(W + "date") is None


def test_revision_ids_stay_unique() -> None:
    rows = _saved_rows(read_docx(SAMPLE))
    ids = [el.get(W + "id") for el in rows[1].iter(W + "del")]
    assert len(ids) == len(set(ids)) == 3


@pytest.mark.parametrize("kind", ["ins", "del_rev"])
def test_mark_follows_the_other_row_properties(kind: str) -> None:
    doc = _with_row_mark(kind)
    props = _table(doc).rows[1].tr_pr
    props.h, props.h_rule, props.cant_split = 20.0, "atLeast", True
    rows = _saved_rows(doc)
    assert [el.tag for el in rows[1].find(W + "trPr")] == [
        W + "trHeight",
        W + "cantSplit",
        W + ("ins" if kind == "ins" else "del"),
    ]
    assert rows[0].find(W + "trPr") is None
    stamp = getattr(_table(_reopened(doc)).rows[1].tr_pr, kind)
    assert (stamp.author, stamp.date) == ("Ann", "2026-01-02")


def test_malformed_id_does_not_stop_the_file_from_opening() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(SAMPLE) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                assert b'<w:trPr><w:del w:id="1"' in data
                data = data.replace(b'<w:trPr><w:del w:id="1"', b'<w:trPr><w:del w:id="x"')
            dst.writestr(name, data)
    assert _table(read_docx(out.getvalue())).rows[1].tr_pr.del_rev is not None


def test_new_rows_are_not_marked() -> None:
    doc = _with_row_mark("del_rev")
    table = _table(doc)
    insert_rows(table, 1)
    split_cell_rows(table, table.rows[1].cells[0], 2)
    assert sum(row.tr_pr.del_rev is not None for row in table.rows) == 1


def test_accept_all_removes_the_row_and_reject_all_keeps_it() -> None:
    doc = read_docx(SAMPLE)
    accept_all_revisions(doc)
    assert _texts(doc) == ["First row", "Last row"]
    assert not has_revisions(doc)

    doc = read_docx(SAMPLE)
    reject_all_revisions(doc)
    assert _texts(doc) == ["First row", "Deleted row", "Last row"]
    assert not has_revisions(doc)
    assert all(row.find(W + "trPr") is None for row in _saved_rows(doc))


@pytest.mark.parametrize(
    ("kind", "accept", "rows"),
    [("ins", True, 3), ("ins", False, 2), ("del_rev", True, 2), ("del_rev", False, 3)],
)
def test_a_row_without_text_is_a_change_of_its_own(kind: str, accept: bool, rows: int) -> None:
    doc = _with_row_mark(kind)
    assert has_revisions(doc)
    (rev,) = list_revisions(doc)
    assert rev.type == ("rins" if kind == "ins" else "rdel")
    (accept_revision if accept else reject_revision)(doc, rev)
    assert len(_table(doc).rows) == rows
    assert not has_revisions(doc)


def test_the_table_goes_with_its_last_row() -> None:
    doc = _with_row_mark("del_rev", rows=1)
    accept_all_revisions(doc)
    assert [type(b) for b in doc.main.blocks] == [Paragraph]


def test_canvas_accepts_with_the_caret_in_the_row_and_undoes_it(qtbot: Any) -> None:
    view = WriterCanvasView(read_docx(SAMPLE))
    qtbot.addWidget(view)
    first = _table(view.doc).rows[1].cells[0].blocks[0]
    view.controller.pos = DocPos(first.id, 3)
    view.accept_current_revision(all_revisions=True)
    assert _texts(view.doc) == ["First row", "Last row"]
    assert view.controller._paragraph_by_id(view.controller.pos.para_id) is not None
    view.undo()
    assert _texts(view.doc) == ["First row", "Deleted row", "Last row"]
    assert _table(view.doc).rows[1].tr_pr.del_rev is not None


def test_tint_follows_the_view_and_leaves_shading_alone(qtbot: Any) -> None:
    doc = read_docx(SAMPLE)
    row = _table(doc).rows[1]
    assert revisions.row_tint(doc, row) == revisions.DELETED_ROW_TINT
    assert revisions.row_tint(doc, _table(doc).rows[0]) is None
    for view_mode in ("final", "original", "original_markup"):
        doc.settings["revisionView"] = view_mode
        assert revisions.row_tint(doc, row) is None
    del doc.settings["revisionView"]

    def shown() -> set[str]:
        view = WriterCanvasView(doc)
        qtbot.addWidget(view)
        view.resize(900, 600)
        view.show()
        image = view.viewport().grab().toImage()
        return {
            image.pixelColor(x, y).name()
            for y in range(0, image.height(), 2)
            for x in range(0, image.width(), 5)
        }

    tint = QColor(revisions.DELETED_ROW_TINT).name()
    assert tint in shown()
    row.cells[0].tc_pr.shd = ShadingProperties(fill="#00FF00")
    assert tint not in shown()


def test_caret_stays_in_the_header_when_its_row_goes(qtbot: Any) -> None:
    doc = _with_row_mark("del_rev")
    table, last = doc.main.blocks
    doc.hf["h"] = Story(kind="header", blocks=[table, last])
    doc.sect.refs["hdr"]["default"] = "h"
    doc.main.blocks = [Paragraph(runs=[TextItem("body")])]
    doc._idx_dirty = True
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    at = DocPos(table.rows[1].cells[0].blocks[0].id, 0)
    view.controller.pos, view.controller.selection = at, Selection(at, at)
    view.accept_current_revision()
    assert len(table.rows) == 2
    para = view.controller._paragraph_by_id(view.controller.pos.para_id)
    assert any(para is p for p in doc.hf["h"].paras)
