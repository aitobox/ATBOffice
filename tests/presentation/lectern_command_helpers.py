# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A headless Lectern deck behind a command bus, for the command tests (#709)."""

from __future__ import annotations

from typing import Any

from atboffice.control.commands import CommandBus, CommandRegistry, CommandResult
from atboffice.control.session import SessionManager
from atboffice.modules.presentation.commands import lectern_commands
from atboffice.modules.presentation.commands.session import LecternSession
from atboffice.modules.presentation.models.presentation import Presentation


class Lectern:
    """A deck, its session and a bus that knows every ``lectern.*`` command."""

    def __init__(self, pres: Presentation | None = None, *, slides: int = 1) -> None:
        self.manager = SessionManager()
        registry = CommandRegistry()
        registry.register_all(lectern_commands())
        self.bus = CommandBus(registry, self.manager)
        if pres is None:
            pres = Presentation.create_new(title="Deck")
            for _ in range(slides - 1):
                pres.add_slide("text")
        session = self.manager.create(kind="presentation", model=pres)
        assert isinstance(session, LecternSession)
        self.session: LecternSession = session

    @property
    def pres(self) -> Presentation:
        return self.session.presentation

    def run(self, name: str, /, **params: Any) -> CommandResult:
        return self.bus.execute(self.session.session_id, name, params, origin="agent")

    def ok(self, name: str, /, **params: Any) -> Any:
        result = self.run(name, **params)
        assert result.ok, result.error.as_dict() if result.error else result
        return result.data

    def error(self, name: str, /, **params: Any) -> str:
        result = self.run(name, **params)
        assert not result.ok and result.error is not None, result
        return result.error.code

    def undo(self) -> None:
        self.session.history.undo()

    def redo(self) -> None:
        self.session.history.redo()

    @property
    def steps(self) -> int:
        return int(self.session.history.stack.count())
