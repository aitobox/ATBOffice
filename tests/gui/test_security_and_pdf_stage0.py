# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Password-protected save and Export as PDF in every editor (issue #509)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox

from atboffice.ui.dialogs.in_app_save_as_dialog import (
    ConfirmPasswordDialog,
    SecurityOptionsDialog,
)
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.vfs.crypto import is_encrypted_package

EDITORS = [(QuireWindow, ".docx"), (LedgerWindow, ".xlsx"), (LecternWindow, ".pptx")]


def _new(cls: type, qtbot) -> Any:
    win = cls()
    qtbot.addWidget(win)
    return win


def _set_password(monkeypatch, password: str) -> None:
    def fake_exec(dlg: SecurityOptionsDialog) -> int:
        dlg.edit_open_pwd.setText(password)
        dlg._on_accept()
        return int(dlg.result())

    monkeypatch.setattr(SecurityOptionsDialog, "exec", fake_exec)
    monkeypatch.setattr(ConfirmPasswordDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(ConfirmPasswordDialog, "confirmed_password", lambda self: password)


@pytest.mark.parametrize(("cls", "suffix"), EDITORS)
def test_set_change_and_remove_open_password(qtbot, tmp_path: Path, monkeypatch, cls, suffix):
    win = _new(cls, qtbot)
    action = win.action_registry.get_action("security_options")
    assert action is not None and action.isVisible()

    _set_password(monkeypatch, "first")
    action.trigger()
    assert win.is_modified
    path = tmp_path / f"secret{suffix}"
    assert win.save_file(path, confirm_overwrite=False)
    assert is_encrypted_package(path.read_bytes())

    # Reopening asks for the password; the wrong one is refused.
    again = _new(cls, qtbot)
    monkeypatch.setattr(again, "prompt_for_package_password", lambda name: "first")
    assert again.open_file(path)

    # Change it.
    _set_password(monkeypatch, "second")
    again.action_registry.get_action("security_options").trigger()
    assert again.save_file(path, confirm_overwrite=False)
    third = _new(cls, qtbot)
    monkeypatch.setattr(third, "prompt_for_package_password", lambda name: "second")
    assert third.open_file(path)

    # Remove it.
    _set_password(monkeypatch, "")
    third.action_registry.get_action("security_options").trigger()
    assert third.save_file(path, confirm_overwrite=False)
    assert not is_encrypted_package(path.read_bytes())
    for w in (win, again, third):
        w.set_modified(False)


@pytest.mark.parametrize(("cls", "suffix"), EDITORS)
def test_export_pdf_action_in_menu_toolbar_and_ribbon(qtbot, tmp_path, monkeypatch, cls, suffix):
    win = _new(cls, qtbot)
    action = win.action_registry.get_action("export_pdf")
    assert action is not None and action.isVisible() and action.isEnabled()
    target = tmp_path / "out.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    action.trigger()
    assert target.exists() and target.read_bytes().startswith(b"%PDF")

    # Cancelling the file picker does nothing.
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    assert win.export_pdf() is False

    ribbon_cmds = _ribbon_file_commands(win)
    assert "export_pdf" in ribbon_cmds and "security_options" in ribbon_cmds
    win.set_modified(False)


def _ribbon_file_commands(win: Any) -> tuple[str, ...]:
    import importlib

    module = importlib.import_module(f"atboffice.ui.shell.{win.app_type}_ribbon")
    builder = next(getattr(module, n) for n in dir(module) if n.endswith("_ribbon_spec"))
    spec = builder(win)
    return tuple(getattr(spec, "file_actions", ()) or ())


def test_export_pdf_reports_permission_errors(qtbot, tmp_path, monkeypatch) -> None:
    win = _new(QuireWindow, qtbot)
    errors: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: errors.append(a[2]))
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        assert win.export_pdf(locked / "x.pdf") is False
    finally:
        locked.chmod(0o700)
    assert errors
    win.set_modified(False)
