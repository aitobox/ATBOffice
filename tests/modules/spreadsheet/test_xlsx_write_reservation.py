# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A workbook's password to modify (``<fileSharing>``) on open and save (#782)."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from atboffice.control.commands import CommandBus, CommandRegistry
from atboffice.control.session import SessionManager
from atboffice.modules.spreadsheet.commands import ledger_commands
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.file_sharing import (
    has_write_password,
    reserved_by,
    verify_write_password,
)
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.protection_hash import hash_password, legacy_hash

PASSWORD = "password"


def _file_sharing_attrs(*, legacy: bool = False) -> str:
    if legacy:
        return f'userName="Tóth Tünde" reservationPassword="{legacy_hash(PASSWORD)}"'
    attrs = hash_password(PASSWORD, salt=b"0123456789abcdef", spin_count=10)
    return 'userName="Tóth Tünde" ' + " ".join(f'{k}="{v}"' for k, v in attrs.items())


def _reserved_xlsx(tmp_path: Path, *, legacy: bool = False) -> Path:
    """An Excel-shaped workbook saved with "Password to modify"."""
    plain = tmp_path / "plain.xlsx"
    write_xlsx(WorkbookModel(), plain)
    path = tmp_path / "reserved.xlsx"
    with zipfile.ZipFile(plain) as src, zipfile.ZipFile(path, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "xl/workbook.xml":
                text = data.decode("utf-8")
                text = re.sub(
                    r"(<fileVersion[^>]*/>)",
                    rf"\1<fileSharing {_file_sharing_attrs(legacy=legacy)}/>",
                    text,
                    count=1,
                )
                data = text.encode("utf-8")
            dst.writestr(item, data)
    return path


def _file_sharing_xml(path: Path) -> list[str]:
    text = zipfile.ZipFile(path).read("xl/workbook.xml").decode("utf-8")
    return re.findall(r"<fileSharing[^>]*>", text)


@pytest.mark.parametrize("legacy", [False, True])
def test_reader_keeps_the_reservation_and_checks_the_password(tmp_path: Path, legacy: bool) -> None:
    workbook = read_xlsx(_reserved_xlsx(tmp_path, legacy=legacy))
    assert has_write_password(workbook)
    assert reserved_by(workbook) == "Tóth Tünde"
    assert verify_write_password(workbook, PASSWORD)
    assert not verify_write_password(workbook, "Password")
    assert not has_write_password(WorkbookModel())


def test_saving_keeps_file_sharing_as_it_was(tmp_path: Path) -> None:
    source = _reserved_xlsx(tmp_path)
    workbook = read_xlsx(source)
    workbook.sheets[0].set_cell_value(0, 0, "edited")
    out = tmp_path / "saved.xlsx"
    write_xlsx(workbook, out)
    assert _file_sharing_xml(out) == _file_sharing_xml(source)
    assert verify_write_password(read_xlsx(out), PASSWORD)


def _session_for(workbook: WorkbookModel) -> tuple[Any, CommandBus]:
    manager = SessionManager()
    registry = CommandRegistry()
    registry.register_all(ledger_commands())
    bus = CommandBus(registry, manager)
    return manager.create(kind="spreadsheet", model=workbook), bus


def test_a_reserved_session_opens_read_only_until_the_password_is_given(tmp_path: Path) -> None:
    session, bus = _session_for(read_xlsx(_reserved_xlsx(tmp_path)))
    assert session.read_only
    wrong = bus.execute(
        session.session_id, "ledger.protect.write_access", {"password": "no"}, origin="agent"
    )
    assert not wrong.ok
    assert wrong.error is not None and wrong.error.code == "protected"
    assert session.read_only
    right = bus.execute(
        session.session_id, "ledger.protect.write_access", {"password": PASSWORD}, origin="agent"
    )
    assert right.ok, right.error
    assert not session.read_only
    assert not session.dirty


def test_an_unreserved_session_is_not_read_only() -> None:
    session, bus = _session_for(WorkbookModel())
    assert not session.read_only
    result = bus.execute(session.session_id, "ledger.protect.write_access", {}, origin="agent")
    assert result.ok
    assert result.data == {"read_only": False, "write_reserved": False}


# -- the window --------------------------------------------------------------------


@pytest.fixture
def win(qapp: Any) -> Iterator[Any]:
    from atboffice.ui.shell.ledger_window import LedgerWindow

    window = LedgerWindow()
    window.set_modified(False)
    yield window
    window.set_modified(False)
    window.close()
    window.deleteLater()


def _answers(monkeypatch: pytest.MonkeyPatch, answers: list[tuple[str, str]]) -> list[str]:
    """Click the dialog's buttons in turn: ("ok", password), ("read_only", ""), ("cancel", "")."""
    from PySide6.QtWidgets import QDialog

    from atboffice.modules.spreadsheet.dialogs.write_password_dialog import WritePasswordDialog

    shown: list[str] = []

    def fake_exec(dialog: WritePasswordDialog) -> int:
        shown.append(dialog.lbl_reserved.text())
        button, password = answers.pop(0)
        dialog.edit_password.setText(password)
        if button == "read_only":
            dialog.btn_read_only.click()
        elif button == "ok":
            dialog.accept()
        else:
            dialog.reject()
        return int(dialog.result() or QDialog.DialogCode.Rejected)

    monkeypatch.setattr(WritePasswordDialog, "exec", fake_exec)
    return shown


def test_window_asks_and_a_right_password_gives_write_access(
    win: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(win, "_show_warning_dialog", lambda _t, text: warnings.append(text))
    shown = _answers(monkeypatch, [("ok", "wrong"), ("ok", PASSWORD)])
    path = _reserved_xlsx(tmp_path)
    assert win.open_file(path)
    assert len(shown) == 2 and "Tóth Tünde" in shown[0]
    assert len(warnings) == 1  # the wrong password, then asked again
    assert not win.write_reserved_read_only
    assert win.session is not None and not win.session.read_only
    win.spreadsheet_view.workbook.sheets[0].set_cell_value(0, 0, "edited")
    assert win.save_file()
    assert _file_sharing_xml(path)  # still asks for the password next time


def test_window_read_only_refuses_to_overwrite_but_saves_a_copy(
    win: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    warnings: list[str] = []
    monkeypatch.setattr(win, "_show_warning_dialog", lambda _t, text: warnings.append(text))
    _answers(monkeypatch, [("read_only", "")])
    path = _reserved_xlsx(tmp_path)
    before = path.read_bytes()
    assert win.open_file(path)
    assert win.write_reserved_read_only
    assert win.session is not None and win.session.read_only
    assert not win.save_file()
    assert warnings and "只读" in warnings[0]
    assert path.read_bytes() == before
    copy = tmp_path / "copy.xlsx"
    assert win.save_file(copy, confirm_overwrite=False)
    assert not win.write_reserved_read_only
    assert _file_sharing_xml(copy) == _file_sharing_xml(path)


def test_window_cancel_leaves_the_previous_workbook(
    win: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answers(monkeypatch, [("cancel", "")])
    before = win.spreadsheet_view.workbook
    assert not win.open_file(_reserved_xlsx(tmp_path))
    assert win.spreadsheet_view.workbook is before
    assert not win.write_reserved_read_only


def test_agent_password_lifts_the_window_read_only(
    win: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _answers(monkeypatch, [("read_only", "")])
    assert win.open_file(_reserved_xlsx(tmp_path))
    session = win.session
    assert session is not None and session.read_only
    from atboffice.control.commands import get_command_bus

    result = get_command_bus().execute(
        session.session_id, "ledger.protect.write_access", {"password": PASSWORD}, origin="agent"
    )
    assert result.ok, result.error
    assert not win.write_reserved_read_only
    assert not win.session.read_only
