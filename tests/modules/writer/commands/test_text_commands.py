# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``quire.text.insert`` with ``at_end`` (#794) and ``quire.table.style_options`` (#796)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.control.commands import get_command_bus
from atboffice.control.session import get_session_manager
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.models.document import (
    Document,
    Paragraph,
    Table,
    TextItem,
    plain_text,
    reindex,
)
from atboffice.modules.writer.models.position import DocPos
from atboffice.modules.writer.models.table import create_simple_table

CRAFT = Path(__file__).parents[3] / "docs" / "word" / "craft"
WITH_STYLE = CRAFT / "openxml-sdk__0d69f135d93c__Table with style.docx"


@pytest.fixture
def open_doc(qapp):
    opened: list[Any] = []

    def open_(doc: Document) -> Any:
        reindex(doc)
        session = get_session_manager().create(kind="writer", model=doc)
        opened.append(session)
        return session

    yield open_
    for session in opened:
        get_session_manager().close(session.session_id)


def _run(session: Any, name: str, **params: Any) -> Any:
    return get_command_bus().execute(session.session_id, name, params, origin="agent")


def _paragraphs(*texts: str) -> Document:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(t)]) for t in texts]
    return doc


def test_at_end_types_into_the_last_paragraph(open_doc) -> None:
    session = open_doc(_paragraphs("one", "two"))
    result = _run(session, "quire.text.insert", text="!", at_end=True)
    assert result.ok and result.data["caret"] == [1, 4]
    assert [plain_text(b) for b in session.document.main.blocks] == ["one", "two!"]
    session.history.undo()
    assert plain_text(session.document.main.blocks[-1]) == "two"


def test_the_caret_is_still_the_default(open_doc) -> None:
    session = open_doc(_paragraphs("one", "two"))
    assert _run(session, "quire.text.insert", text="A").ok
    assert plain_text(session.document.main.blocks[0]) == "Aone"


def test_at_end_adds_a_paragraph_below_a_final_table(open_doc) -> None:
    doc = _paragraphs("one")
    doc.main.blocks.append(create_simple_table(2, 2))
    session = open_doc(doc)
    assert _run(session, "quire.text.insert", text="below", at_end=True).ok
    assert plain_text(session.document.main.blocks[-1]) == "below"
    assert _run(session, "quire.text.insert", text=" more", at_end=True).ok
    assert plain_text(session.document.main.blocks[-1]) == "below more"
    assert len(session.document.main.blocks) == 3
    while session.history.undo():
        pass
    assert isinstance(session.document.main.blocks[-1], Table)


def test_at_end_places_text_below_the_styled_table(open_doc) -> None:
    session = open_doc(read_docx(WITH_STYLE))
    before = [plain_text(c.blocks[0]) for r in _table(session).rows for c in r.cells]
    assert _run(session, "quire.text.insert", text="after", at_end=True).ok
    blocks = session.document.main.blocks
    assert plain_text(blocks[-1]).endswith("after")
    assert next(i for i, b in enumerate(blocks) if isinstance(b, Table)) < len(blocks) - 1
    assert [plain_text(c.blocks[0]) for r in _table(session).rows for c in r.cells] == before


def test_at_end_refuses_a_range_as_well(open_doc) -> None:
    session = open_doc(_paragraphs("one"))
    result = _run(session, "quire.text.insert", text="x", at_end=True, range={"start": [0, 0]})
    assert not result.ok and result.error.code == "invalid_params"


def _table(session: Any) -> Table:
    return next(b for b in session.document.main.blocks if isinstance(b, Table))


def test_table_style_options_change_the_look_undoably(open_doc) -> None:
    session = open_doc(read_docx(WITH_STYLE))
    result = _run(
        session, "quire.table.style_options", table=0, header_row=False, banded_columns=True
    )
    assert result.ok
    assert result.data == {
        "header_row": False,
        "total_row": False,
        "banded_rows": True,
        "first_column": True,
        "last_column": False,
        "banded_columns": True,
    }
    assert _table(session).tbl_pr.look["noVBand"] is False
    session.history.undo()
    assert _table(session).tbl_pr.look["firstRow"] is True


def test_table_style_options_default_to_the_carets_table(open_doc) -> None:
    doc = _paragraphs("one")
    doc.main.blocks.append(create_simple_table(1, 1))
    session = open_doc(doc)
    refused = _run(session, "quire.table.style_options", total_row=True)
    assert not refused.ok and refused.error.code == "invalid_params"
    cell = _table(session).rows[0].cells[0].blocks[0]
    session.set_selection(DocPos(cell.id, 0))
    result = _run(session, "quire.table.style_options", total_row=True)
    # A table without w:tblLook starts from what Word shows for it.
    assert result.data["header_row"] and result.data["banded_rows"] and result.data["total_row"]
    assert not result.data["banded_columns"]
