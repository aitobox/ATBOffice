# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire end to end with no window: open, read, edit, undo, save, reopen (#703, Q8).

Everything goes through the command bus as an agent or a script would, and the
test checks that no widget was created on the way.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication

from atboffice.control.commands import CommandBus, CommandRegistry
from atboffice.control.runtime import open_headless_session, save_session
from atboffice.control.session import DocumentSession, SessionManager
from atboffice.modules.writer.commands import quire_commands
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import (
    BookmarkStartItem,
    Document,
    FieldBeginItem,
    Paragraph,
    Table,
    TextItem,
    plain_text,
)

CUSTOM_PART = "customXml/item1.xml"
CUSTOM_BYTES = b'<?xml version="1.0" encoding="UTF-8"?><keep-me xmlns="urn:atb:test"/>'


class Agent:
    """A command bus over its own sessions, calling ``quire.*`` commands by name."""

    def __init__(self) -> None:
        self.sessions = SessionManager()
        registry = CommandRegistry()
        registry.register_all(quire_commands())
        self.bus = CommandBus(registry, self.sessions)
        self.session: DocumentSession | None = None

    def open(self, path: Path) -> DocumentSession:
        self.session = open_headless_session(path, sessions=self.sessions)
        return self.session

    def __call__(self, name: str, /, **params: Any) -> Any:
        assert self.session is not None
        result = self.bus.execute(self.session.session_id, name, params, origin="agent")
        assert result.ok, result.error.as_dict() if result.error else result
        return result.data

    @property
    def doc(self) -> Document:
        assert self.session is not None
        model = self.session.model
        assert isinstance(model, Document)
        return model

    def texts(self) -> list[str]:
        return [plain_text(b) for b in self.doc.main.blocks if isinstance(b, Paragraph)]

    def undo(self) -> None:
        assert self.session is not None
        assert self.bus.undo(self.session.session_id).ok

    def redo(self) -> None:
        assert self.session is not None
        assert self.bus.redo(self.session.session_id).ok


def _paragraph(text: str, style: str | None = None) -> Paragraph:
    paragraph = Paragraph()
    paragraph.runs.append(TextItem(text=text))
    if style:
        paragraph.p_pr.style = style
    return paragraph


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """A .docx written by Quire's own writer, plus a package part Quire does not model."""
    doc = Document()
    doc.main.blocks = [
        _paragraph("Quarterly report", "Heading1"),
        _paragraph("Sales were flat. TODO add the figures."),
        _paragraph("Next steps", "Heading2"),
        _paragraph("Ship the TODO list by Friday."),
    ]
    plain = tmp_path / "plain.docx"
    write_docx(doc, plain)

    path = tmp_path / "source.docx"
    with zipfile.ZipFile(plain) as old, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as new:
        for item in old.infolist():
            new.writestr(item, old.read(item.filename))
        new.writestr(CUSTOM_PART, CUSTOM_BYTES)
    return path


def _widget_count() -> int:
    app = QApplication.instance()
    return len(app.allWidgets()) if isinstance(app, QApplication) else 0


def test_open_edit_undo_save_and_reopen_without_a_window(source: Path, tmp_path: Path) -> None:
    widgets_before = _widget_count()
    agent = Agent()
    agent.open(source)
    assert agent.session is not None and agent.session.kind == "writer"

    # Inspect.
    outline = agent("quire.read.outline")
    assert [(h["level"], h["text"]) for h in outline["headings"]] == [
        (1, "Quarterly report"),
        (2, "Next steps"),
    ]
    found = agent("quire.read.find", query="TODO", match_case=True)
    assert found["count"] == 2
    first, second = found["matches"]

    # Replace both matches, the later one first so the earlier range holds.
    agent("quire.insert.text", text="figures attached", range=second["range"])
    agent("quire.insert.text", text="Revenue grew 4%.", range=first["range"])
    assert agent.texts()[1] == "Sales were flat. Revenue grew 4%. add the figures."

    # New paragraphs, run and paragraph formatting.
    agent(
        "quire.insert.paragraphs", texts=["Appendix", "Raw numbers below."], range={"start": [3, 0]}
    )
    agent("quire.format.style", style="Heading2", range={"start": [4, 0]})
    agent("quire.format.run", bold=True, range={"start": [0, 0], "end": [0, 9]})
    agent("quire.format.paragraph", alignment="center", range={"start": [0, 0]})

    # A table, a bookmark and a field.
    agent(
        "quire.table.insert",
        rows=2,
        cols=2,
        data=[["Q", "Revenue"], ["Q4", "104"]],
        range={"start": [5, 0]},
    )
    agent("quire.insert.bookmark", name="appendix", range={"start": [4, 0], "end": [4, 8]})
    agent("quire.insert.field", code="PAGE", result="1", range={"start": [3, 0]})

    outline = agent("quire.read.outline")
    assert [h["text"] for h in outline["headings"]] == [
        "Quarterly report",
        "Next steps",
        "Appendix",
    ]
    assert outline["tables"] == [{"table": 0, "rows": 2, "cols": 2, "after_paragraph": 5}]
    assert [b["name"] for b in outline["bookmarks"]] == ["appendix"]

    # Undo the field, bookmark and table, then bring them back.
    agent.undo()
    agent.undo()
    agent.undo()
    assert not any(isinstance(b, Table) for b in agent.doc.main.blocks)
    assert agent("quire.read.outline")["bookmarks"] == []
    agent.redo()
    agent.redo()
    agent.redo()
    assert agent("quire.read.outline")["tables"][0]["rows"] == 2

    # Save and reopen in a fresh registry.
    out = save_session(agent.session, tmp_path / "out.docx")
    reopened = Agent()
    reopened.open(out)
    doc = reopened.doc
    paragraphs = [b for b in doc.main.blocks if isinstance(b, Paragraph)]
    texts = [plain_text(p) for p in paragraphs]
    assert texts[0] == "Quarterly report"
    assert texts[1] == "Sales were flat. Revenue grew 4%. add the figures."
    assert texts[2] == "Next steps"
    assert texts[3].endswith("Ship the figures attached list by Friday.")
    assert texts[4:6] == ["Appendix", "Raw numbers below."]

    title = paragraphs[0]
    assert title.p_pr.jc == "center"
    bold = "".join(r.text for r in title.runs if isinstance(r, TextItem) and r.r_pr.b)
    assert bold == "Quarterly"
    assert paragraphs[4].p_pr.style == "Heading2"
    assert any(isinstance(r, FieldBeginItem) for r in paragraphs[3].runs)
    assert any(
        isinstance(r, BookmarkStartItem) and r.name == "appendix" for r in paragraphs[4].runs
    )

    table = next(b for b in doc.main.blocks if isinstance(b, Table))
    cells = [[plain_text(c.blocks[0]) for c in row.cells] for row in table.rows]
    assert cells == [["Q", "Revenue"], ["Q4", "104"]]

    reread = reopened("quire.read.outline")
    assert [h["text"] for h in reread["headings"]] == ["Quarterly report", "Next steps", "Appendix"]
    assert reopened("quire.read.find", query="TODO")["count"] == 0

    with zipfile.ZipFile(out) as package:
        assert package.read(CUSTOM_PART) == CUSTOM_BYTES

    assert _widget_count() == widgets_before
