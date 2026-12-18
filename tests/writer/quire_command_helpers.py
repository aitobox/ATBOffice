# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A headless Quire document behind a command bus, for the command tests (#699)."""

from __future__ import annotations

from typing import Any

from atboffice.control.commands import CommandBus, CommandRegistry, CommandResult
from atboffice.control.session import SessionManager
from atboffice.modules.writer.commands import quire_commands
from atboffice.modules.writer.commands.session import QuireSession
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, plain_text


def make_document(*lines: str) -> Document:
    """A document with one plain paragraph per line."""
    doc = Document()
    doc.main.blocks = []
    for line in lines or ("",):
        paragraph = Paragraph()
        paragraph.runs.append(TextItem(text=line))
        doc.main.blocks.append(paragraph)
    return doc


class Quire:
    """A document, its session and a bus that knows every ``quire.*`` command."""

    def __init__(self, *lines: str, doc: Document | None = None) -> None:
        self.manager = SessionManager()
        registry = CommandRegistry()
        registry.register_all(quire_commands())
        self.bus = CommandBus(registry, self.manager)
        session = self.manager.create(kind="writer", model=doc or make_document(*lines))
        assert isinstance(session, QuireSession)
        self.session: QuireSession = session

    @property
    def doc(self) -> Document:
        return self.session.document

    def run(self, name: str, /, **params: Any) -> CommandResult:
        return self.bus.execute(self.session.session_id, name, params, origin="agent")

    def ok(self, name: str, /, **params: Any) -> Any:
        result = self.run(name, **params)
        assert result.ok, result.error.as_dict() if result.error else result
        return result.data

    def error(self, name: str, /, **params: Any) -> dict[str, Any]:
        result = self.run(name, **params)
        assert not result.ok, result.data
        assert result.error is not None
        return result.error.as_dict()

    def texts(self) -> list[str]:
        return [plain_text(b) for b in self.doc.main.blocks if isinstance(b, Paragraph)]

    def undo(self) -> None:
        assert self.session.history.undo()

    def redo(self) -> None:
        assert self.session.history.redo()
