# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger's workbook view inside a host application."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtWidgets import QWidget

from atboffice.core.i18n import safe_tr
from atboffice.core.search import SearchMatch, SearchOptions, SpreadsheetSearchAdapter
from atboffice.core.undo import UndoService
from atboffice.embed.base import Alignment, EmbedConfig, OfficeEmbedWidget, _retry_password
from atboffice.model.crypto import DecryptedSource, PasswordProvider, PasswordRequiredError
from atboffice.model.formats import ReadOptions, ReadResult, WriteOptions
from atboffice.modules.spreadsheet.io.adapters import read_workbook, write_workbook
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.modules.spreadsheet.views.sheet_tab_ops import is_hidden
from atboffice.vfs.crypto import InvalidPasswordError

_ALIGNMENTS = {
    "center": "center",
    "centercontinuous": "center",
    "right": "right",
    "justify": "justify",
    "distributed": "justify",
}


class SpreadsheetEmbedWidget(OfficeEmbedWidget):
    """Shows and edits one workbook."""

    KIND = "spreadsheet"

    def __init__(self, config: EmbedConfig | None = None, parent: QWidget | None = None) -> None:
        super().__init__(config, parent)
        self._view = SpreadsheetView(parent=self)
        self._layout.addWidget(self._view)
        self._view.formula_bar.setVisible(self.config.show_formula_bar)
        self._view.set_read_only(self.is_read_only())
        self._view.grid.zoom_changed.connect(self.zoom_changed)
        self._view.selection_changed.connect(self._on_selection_changed)
        self.setFocusProxy(self._view.grid)
        self._handle_shortcuts_of(self._view.grid)
        self._search = SpreadsheetSearchAdapter(self._view.model, spreadsheet_view=self._view)
        self._connect_history()

    def undo_service(self) -> UndoService:
        history: UndoService = self._view.grid.history
        return history

    def _on_selection_changed(self) -> None:
        self._emit_place()
        self._note_selection()

    # -- file ------------------------------------------------------------------------------

    def _read(
        self, source: DecryptedSource, password: str | None, provider: PasswordProvider | None
    ) -> ReadResult:
        def read(secret: str | None, ask: PasswordProvider | None) -> ReadResult:
            options = ReadOptions(
                path=source.path,
                password=secret,
                read_only=self.is_read_only(),
                extras={"password_provider": ask},
            )
            try:
                return read_workbook(source.path, options, source=source.data)
            except PermissionError as error:  # a protected binary .xls
                if secret is None and ask is None:
                    raise PasswordRequiredError(str(error)) from error
                raise InvalidPasswordError() from error

        if password is not None and not source.is_encrypted:
            try:
                return read(password, None)
            except InvalidPasswordError:
                if provider is None:
                    raise
        result: ReadResult = _retry_password(lambda ask: read(None, ask), provider)
        return result

    def _show(self, model: Any) -> None:
        self._view.object_layer.finish_text_editing(commit=False)
        self._view.workbook = model
        # Zoom is kept per sheet, and the grid's own selection signals are new.
        self._search.model = self._view.model

    def _write(self, target: Path) -> None:
        options = WriteOptions(extras={"source_opc": self._original_package()})
        write_workbook(self._view.workbook, target, options)

    def _finish_input(self) -> None:
        self._view.object_layer.finish_text_editing(commit=True)
        if not self._view.editor_controller.commit():
            raise ValueError(safe_tr("您输入的值不在所允许的有效性范围内。"))

    def _has_pending_input(self) -> bool:
        editor = self._view.editor_controller
        if editor.is_active and editor.in_cell_editor.text() != editor.original_text:
            return True
        return self._view.object_layer.has_unfinished_text()

    def _release(self) -> None:
        self._view.stop_preparing()
        self._view.set_read_only(True)  # also ends a drag and its scrolling timer

    # -- viewing ---------------------------------------------------------------------------

    def _place(self) -> str:
        return str(self._view.model.name)

    def set_zoom(self, factor: float) -> None:
        self._view.grid.set_zoom(float(factor))

    def zoom_in(self) -> None:
        self._view.zoom_in()

    def zoom_out(self) -> None:
        self._view.zoom_out()

    def _matches(self, options: SearchOptions) -> list[SearchMatch]:
        options.look_in, options.within = "values", "workbook"  # what the cells show
        sheets = self._view.workbook.sheets
        found = self._search.find_all(options)
        return [match for match in found if not is_hidden(sheets[match.target_id[0]])]

    def _focus_match(self, match: SearchMatch) -> None:
        self._search.focus_match(match)

    def copy_selection(self) -> None:
        self._view.copy()

    # -- editing ---------------------------------------------------------------------------

    def _cut(self) -> None:
        self._view.cut()

    def _paste(self) -> None:
        self._view.paste()

    def _format(self) -> dict[str, Any]:
        cell = self._view.model.get_cell(*self._view.selection.active_cell) or CellData()
        side = cell.get_effective_align_h().lower()
        return {
            "bold": bool(cell.bold),
            "italic": bool(cell.italic),
            "underline": bool(cell.underline),
            "font_family": cell.font_family or "",
            "font_size": float(cell.font_size or 0.0),
            "alignment": _ALIGNMENTS.get(side, "left"),
        }

    def _set_run_format(self, name: str, value: Any) -> None:
        changes = {name: value}
        if name == "underline":
            changes["underline_style"] = "single" if value else "none"
        self._format_cells(changes)

    def _set_alignment(self, alignment: Alignment) -> None:
        self._format_cells({"align_h": alignment})

    def _format_cells(self, changes: dict[str, Any]) -> None:
        """Set attributes of every selected cell as one undo step."""
        grid = self._view.grid
        if grid.guard_protect("formatCells"):
            return

        def apply(cell: CellData, _r: int, _c: int) -> None:
            for name, value in changes.items():
                setattr(cell, name, value)

        with grid.undoable_edit("format", scope="selection"):
            for rg in self._view.selection.ranges:
                self._view.model.format_range(rg.min_r, rg.min_c, rg.max_r, rg.max_c, apply)
        grid.viewport().update()
