# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#610: Lectern Options never stores open/modify passwords in plaintext."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QDialog

from atboffice.core.settings import AppSettings
from atboffice.modules.presentation.dialogs import LecternOptionsDialog
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def clean_options():
    settings = AppSettings.get_instance()
    settings.set_value("lectern/options", {})
    yield settings
    settings.set_value("lectern/options", {})


def test_dialog_has_no_password_fields(qapp):
    dlg = LecternOptionsDialog(options={"pw_open": "secret", "pw_modify": "other"})
    opts = dlg.get_options()
    assert "pw_open" not in opts and "pw_modify" not in opts
    assert not hasattr(dlg, "edit_pw_open")
    assert dlg.btn_security_options is not None


def test_security_button_routes_to_save_with_password_flow(qapp, monkeypatch, clean_options):
    win = LecternWindow()
    calls: list[str] = []
    monkeypatch.setattr(win, "show_security_options", lambda: calls.append("security") or True)

    def fake_exec(dlg):
        dlg.btn_security_options.click()
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(LecternOptionsDialog, "exec", fake_exec)
    win.open_options_dialog()
    assert calls == ["security"]
    win.set_modified(False)
    win.close()


def test_accepting_options_persists_no_password(qapp, monkeypatch, clean_options):
    win = LecternWindow()
    monkeypatch.setattr(LecternOptionsDialog, "exec", lambda dlg: QDialog.DialogCode.Accepted)
    win.open_options_dialog()
    saved = clean_options.get_value("lectern/options", None)
    assert isinstance(saved, dict) and saved
    assert "pw_open" not in saved and "pw_modify" not in saved
    deck_opts = win.presentation_view.presentation.props["options"]
    assert "pw_open" not in deck_opts and "pw_modify" not in deck_opts
    win.set_modified(False)
    win.close()


def test_startup_purges_plaintext_passwords(qapp, clean_options):
    clean_options.set_value(
        "lectern/options", {"user_name": "Ann", "pw_open": "secret", "pw_modify": "x"}
    )
    win = LecternWindow()
    saved = clean_options.get_value("lectern/options", None)
    assert saved == {"user_name": "Ann"}
    win.set_modified(False)
    win.close()
