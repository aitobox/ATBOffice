# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Five-step closed-loop GUI regression harness for Quire, Ledger and Lectern.

Each case drives a real editor window through:

1. interaction (``loop.edit``),
2. model / render assertions (the ``check`` callables),
3. undo / redo (``loop.undo_redo``),
4. dirty-state assertions (built into every step),
5. OOXML save and reopen (``loop.save_and_reopen``).

See ``docs/testing/closed-loop-gui-harness.md`` for how to add a case.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QApplication

Check = Callable[[Any], None]

_SUFFIX = {"QuireWindow": ".docx", "LedgerWindow": ".xlsx", "LecternWindow": ".pptx"}


class ClosedLoop:
    """Drive one editor window through edit -> undo/redo -> save -> reopen."""

    def __init__(self, window_cls: type, tmp_path: Path, qtbot: Any = None) -> None:
        self.window_cls = window_cls
        self.tmp_path = tmp_path
        self.qtbot = qtbot
        self.suffix = _SUFFIX[window_cls.__name__]
        self.win = self._new_window()
        self.reopened: Any = None

    # -- helpers ---------------------------------------------------------------

    def _new_window(self) -> Any:
        win = self.window_cls()
        if self.qtbot is not None:
            self.qtbot.addWidget(win)
        win.resize(1100, 800)
        win.show()
        self.process()
        return win

    @staticmethod
    def process() -> None:
        app = QApplication.instance()
        if app is not None:
            app.processEvents()

    def undo_index(self) -> int:
        svc = self.win.undo_service()
        assert svc is not None, f"{self.window_cls.__name__} has no undo service"
        return int(svc.stack.index())

    # -- the five steps --------------------------------------------------------

    def edit(self, action: Callable[[Any], Any], check: Check, *, steps: int = 1) -> None:
        """Run one interaction, which must add ``steps`` undo steps and dirty the window."""
        before = self.undo_index()
        action(self.win)
        self.win.flush_pending_edits()
        self.process()
        check(self.win)
        assert self.undo_index() == before + steps, (
            f"expected {steps} new undo step(s), history moved {self.undo_index() - before}"
        )
        assert self.win.is_modified, "edit did not mark the document modified"

    def undo_redo(self, before: Check, after: Check, *, steps: int = 1) -> None:
        """Undo ``steps`` steps (state must match ``before``), then redo them (``after``)."""
        start = self.undo_index()
        for _ in range(steps):
            self.win.undo()
        self.process()
        assert self.undo_index() == start - steps
        before(self.win)
        assert self.win.is_modified, "undo must leave the document modified"
        for _ in range(steps):
            self.win.redo()
        self.process()
        assert self.undo_index() == start
        after(self.win)
        assert self.win.is_modified, "redo must leave the document modified"

    def save_and_reopen(self, check: Check, name: str = "closed_loop") -> Path:
        """Save to OOXML, assert the clean state, reopen in a new window and run ``check``."""
        target = self.tmp_path / f"{name}{self.suffix}"
        assert self.win.save_file(target, confirm_overwrite=False) is True
        assert target.exists() and target.stat().st_size > 0
        assert not self.win.is_modified, "save must clear the modified flag"
        svc = self.win.undo_service()
        assert svc is not None and svc.is_clean()
        self.reopened = self._new_window()
        assert self.reopened.open_file(target) is True
        self.process()
        assert not self.reopened.is_modified, "a freshly opened file must be clean"
        check(self.reopened)
        return target

    def close(self) -> None:
        for win in (self.win, self.reopened):
            if win is not None:
                win.set_modified(False)
                win.close()
        self.process()
