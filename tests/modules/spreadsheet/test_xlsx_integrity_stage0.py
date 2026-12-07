# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""XLSX protection hashing, showDropDown, anchors and sheet duplication (issue #504)."""

from __future__ import annotations

import io
import zipfile

from PySide6.QtWidgets import QDialog, QMessageBox

from atboffice.modules.spreadsheet.dialogs.protect_dialog import (
    ProtectSheetDialog,
    ProtectWorkbookDialog,
    UnprotectSheetDialog,
    UnprotectWorkbookDialog,
    workbook_is_protected,
)
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.protection_hash import (
    hash_password,
    legacy_hash,
    verify_password,
)
from atboffice.modules.spreadsheet.views.object_layer import AnchorType, FloatingObject


def _roundtrip(wb: WorkbookModel) -> WorkbookModel:
    buf = io.BytesIO()
    write_xlsx(wb, buf)
    return read_xlsx(buf.getvalue())


def _bytes(wb: WorkbookModel) -> bytes:
    buf = io.BytesIO()
    write_xlsx(wb, buf)
    return buf.getvalue()


def test_hash_matches_known_excel_vectors() -> None:
    # Excel's legacy hash of "password" is 83AF.
    assert legacy_hash("password") == "83AF"
    attrs = hash_password("s3cret", salt=b"0123456789abcdef", spin_count=1000)
    assert verify_password(attrs, "s3cret") and not verify_password(attrs, "nope")
    assert verify_password({"password": "83AF"}, "password")
    assert not verify_password({"password": "83AF"}, "other")


def test_sheet_password_survives_round_trip_and_is_required(qapp, monkeypatch) -> None:
    errors: list[str] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: errors.append(a[2]))
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    dlg = ProtectSheetDialog(sheet_model=sheet)
    dlg.edit_password.setText("pw")
    sheet.protection = dlg.get_protection_data()
    assert "hashValue" in sheet.protection["attrs"]

    again = _roundtrip(wb).sheets[0]
    assert again.protection and again.protection.get("enabled")
    un = UnprotectSheetDialog(sheet_model=again)
    un.edit_password.setText("wrong")
    un._on_ok()
    assert again.protection and errors
    un.edit_password.setText("pw")
    un._on_ok()
    assert again.protection is None


def test_workbook_password_round_trip_and_unprotect(qapp, monkeypatch) -> None:
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    wb = WorkbookModel()
    dlg = ProtectWorkbookDialog(workbook_model=wb)
    dlg.chk_structure.setChecked(True)
    dlg.edit_password.setText("wbpw")
    monkeypatch.setattr(
        "atboffice.modules.spreadsheet.dialogs.protect_dialog.ConfirmPasswordDialog.exec",
        lambda self: QDialog.DialogCode.Accepted,
    )
    dlg._on_ok()
    again = _roundtrip(wb)
    assert workbook_is_protected(again)
    assert "workbookHashValue" in again.extra["protection"]
    un = UnprotectWorkbookDialog(again)
    un.edit_password.setText("bad")
    un._on_ok()
    assert workbook_is_protected(again)
    un.edit_password.setText("wbpw")
    un._on_ok()
    assert not workbook_is_protected(again)


def test_show_dropdown_follows_ecma_semantics() -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    shown = DataValidation(type="list", formula1='"a,b"', ranges=[(0, 0, 0, 0)], sqref="A1")
    hidden = DataValidation(
        type="list", formula1='"a,b"', ranges=[(1, 0, 1, 0)], sqref="A2", show_dropdown=False
    )
    sheet.data_validations = [shown, hidden]
    xml = zipfile.ZipFile(io.BytesIO(_bytes(wb))).read("xl/worksheets/sheet1.xml").decode()
    assert xml.count('showDropDown="1"') == 1
    dvs = _roundtrip(wb).sheets[0].data_validations
    assert sorted(dv.show_dropdown for dv in dvs) == [False, True]


def test_absolute_and_one_cell_anchors_keep_position_and_size() -> None:
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    sheet.drawings = [
        FloatingObject(
            id=1, kind="rect", anchor_type=AnchorType.ABSOLUTE, abs_rect=(150, 90, 64, 32)
        ),
        FloatingObject(id=2, kind="oval", anchor_type=AnchorType.ONE_CELL, abs_rect=(0, 0, 50, 40)),
    ]
    sheet.drawings[1].from_point.col = 3
    sheet.drawings[1].from_point.row = 4
    drawings = _roundtrip(wb).sheets[0].drawings
    absolute = next(d for d in drawings if d.anchor_type == AnchorType.ABSOLUTE)
    one = next(d for d in drawings if d.anchor_type == AnchorType.ONE_CELL)
    assert absolute.abs_rect == (150, 90, 64, 32)
    assert one.abs_rect[2:] == (50, 40)
    assert (one.from_point.col, one.from_point.row) == (3, 4)


def test_duplicate_sheet_is_a_deep_copy(qtbot) -> None:
    from atboffice.ui.shell.ledger_window import LedgerWindow

    win = LedgerWindow()
    qtbot.addWidget(win)
    src = win.spreadsheet_view.model
    src.set_cell_value(0, 0, "orig")
    tab_bar = win.spreadsheet_view.sheet_tab_bar
    dup = tab_bar.duplicate_sheet(0)
    assert dup is not None and dup is not src
    dup.get_cell(0, 0).value = "changed"
    dup.set_cell_value(1, 1, "only in copy")
    assert src.get_cell_value(0, 0) == "orig"
    assert src.get_cell_value(1, 1) in (None, "")
    win.set_modified(False)
