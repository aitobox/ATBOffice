# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``ledger.protect.*`` commands and the shared guard (#690)."""

from __future__ import annotations

from atboffice.modules.spreadsheet.commands.protection import protection_error
from tests.spreadsheet.ledger_command_helpers import Book


def test_protect_and_unprotect_a_sheet_with_a_password() -> None:
    book = Book()
    book.ok(
        "ledger.protect.sheet", sheet="Sheet1", password="pw", permissions={"format_cells": True}
    )
    sheet = book.sheet()
    assert sheet.protection
    assert book.error("ledger.protect.sheet", sheet="Sheet1")["code"] == "protected"
    assert (
        book.error("ledger.protect.unprotect_sheet", sheet="Sheet1", password="no")["code"]
        == "protected"
    )
    book.ok("ledger.format.font", range="A1", bold=True)
    assert book.error("ledger.cell.set_values", range="A1", values=[[1]])["code"] == "protected"
    book.ok("ledger.protect.unprotect_sheet", sheet="Sheet1", password="pw")
    book.ok("ledger.cell.set_values", range="A1", values=[[1]])


def test_unknown_permissions_are_refused() -> None:
    book = Book()
    error = book.error("ledger.protect.sheet", sheet="Sheet1", permissions={"fly": True})
    assert error["code"] == "invalid_params"
    assert not book.sheet().protection


def test_protecting_undoes_in_one_step() -> None:
    book = Book()
    book.ok("ledger.protect.sheet", sheet="Sheet1")
    book.undo()
    assert book.run("ledger.cell.set_values", range="A1", values=[[1]]).ok
    book.ok("ledger.protect.workbook", structure=True, password="x")
    assert book.error("ledger.protect.workbook", structure=True)["code"] == "protected"
    assert book.error("ledger.protect.unprotect_workbook", password="y")["code"] == "protected"
    book.undo()
    book.ok("ledger.sheet.add", name="Free")


def test_guard_reports_the_reason() -> None:
    book = Book()
    sheet = book.sheet()
    assert protection_error(sheet, None, [(0, 0, 0, 0)]) is None
    book.ok("ledger.protect.sheet", sheet="Sheet1")
    locked = protection_error(sheet, None, [(0, 0, 0, 0)])
    assert locked is not None
    assert locked.detail["reason"] == "locked"
    blocked = protection_error(sheet, "insertRows", [])
    assert blocked is not None
    assert blocked.detail["permission"] == "insertRows"
    sheet.protected = True
    legacy = protection_error(sheet, None, [])
    assert legacy is not None
    assert legacy.detail["reason"] == "sheet"
