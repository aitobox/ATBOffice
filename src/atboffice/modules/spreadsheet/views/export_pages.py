# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A Ledger workbook's printed pages, for PDF and picture export."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtGui import QPainter
from PySide6.QtPrintSupport import QPrinter

from atboffice.modules.spreadsheet.printing.layout import paginate
from atboffice.modules.spreadsheet.printing.render import render_sheet
from atboffice.modules.spreadsheet.printing.setup import SheetPrintSetup, get_print_setup


@dataclass
class _Page:
    """One printed page: which sheet it is from, and its place within that sheet."""

    sheet_index: int
    setup: SheetPrintSetup
    local: int


class _OnePage:
    """Stands in for a printer that was asked for a single page."""

    def __init__(self, number: int) -> None:
        self._number = number

    def printRange(self) -> QPrinter.PrintRange:  # noqa: N802 - Qt's name
        return QPrinter.PrintRange.PageRange

    def fromPage(self) -> int:  # noqa: N802
        return self._number

    toPage = fromPage  # noqa: N815


class LedgerPages:
    """Paints sheets as File > Print does, by each sheet's own page setup.

    A workbook on screen is painted by its window's grid, as printing from that
    window is, and the sheet the person is on is put back afterwards.
    """

    def __init__(
        self,
        session: Any,
        *,
        sheet: str | None = None,
        all_sheets: bool = False,
        **_options: Any,
    ) -> None:
        self._workbook = session.model
        self._path = session.path
        self._active = self._workbook.active_sheet_index
        self._own_view: Any = None
        window = session.window
        view = getattr(window, "spreadsheet_view", None)
        if view is None:
            from atboffice.modules.spreadsheet.view import SpreadsheetView

            view = self._own_view = SpreadsheetView(workbook=self._workbook)
        self._grid = view.grid

        self._pages: list[_Page] = []
        for index, model in enumerate(self._workbook.sheets):
            if sheet is not None:
                wanted = model.name.casefold() == sheet.casefold()
            elif all_sheets:
                wanted = model.extra.get("sheet_state") not in ("hidden", "veryHidden")
            else:
                wanted = index == self._active
            if wanted:
                setup = get_print_setup(model)
                count = len(paginate(model, setup).pages)
                self._pages += [_Page(index, setup, local + 1) for local in range(count)]

    def numbers(self) -> list[int]:
        return list(range(1, len(self._pages) + 1))

    def size(self, number: int) -> tuple[float, float]:
        width, height = self._pages[number - 1].setup.paper_size()
        return float(width), float(height)

    def paint(self, painter: QPainter, number: int) -> None:
        page = self._pages[number - 1]
        if self._workbook.active_sheet_index != page.sheet_index:
            self._workbook.set_active_sheet_index(page.sheet_index)  # the grid paints that one
        render_sheet(
            _OnePage(page.local),  # type: ignore[arg-type]
            self._grid,
            self._workbook.sheets[page.sheet_index],
            page.setup,
            file_name=self._path.name if self._path is not None else "",
            file_path=str(self._path) if self._path is not None else "",
            painter=painter,
            first_on_new_page=False,
        )

    def close(self) -> None:
        if self._workbook.active_sheet_index != self._active:
            self._workbook.set_active_sheet_index(self._active)
        if self._own_view is not None:
            self._own_view.deleteLater()
