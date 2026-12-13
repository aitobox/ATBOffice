# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tools > Options for Ledger: read, save and apply every option (issue 603, L38).

View options that Excel keeps per sheet (formulas, zero values, headers, gridlines)
are read from and written to the active sheet; the rest are application options,
saved in the settings and applied to every Ledger window when it opens.
"""

from __future__ import annotations

import getpass
import json
import logging
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QDialog, QToolBar

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

logger = logging.getLogger(__name__)

SETTINGS_KEY = "ledger/options"
# Options Excel stores with the sheet (<sheetView> attributes).
SHEET_VIEW_OPTIONS = {
    "show_formulas": "show_formulas",
    "show_zeros": "show_zeros",
    "show_headers": "show_headers",
    "show_gridlines": "show_grid_lines",
}


class _TooltipBlocker(QObject):
    """Swallows tooltip events while Options > General "ScreenTips" is off."""

    enabled = False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        return self.enabled and event.type() == QEvent.Type.ToolTip


def saved_ledger_options() -> dict[str, Any]:
    from atboffice.core.settings import get_app_settings

    try:
        data = json.loads(get_app_settings().get_value(SETTINGS_KEY, "") or "{}")
    except (TypeError, ValueError):
        logger.exception("Unreadable Ledger options; using defaults")
        return {}
    return data if isinstance(data, dict) else {}


class LedgerOptionsMixin:
    """Mixed into ``LedgerWindow``."""

    def open_options_dialog(self) -> None:
        """Open Excel 2003 classic Ledger Options dialog."""
        from atboffice.core.settings import get_app_settings
        from atboffice.modules.spreadsheet.dialogs.options_dialog import LedgerOptionsDialog

        dlg = LedgerOptionsDialog(initial_options=self.ledger_options(), parent=self)  # type: ignore[arg-type]
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        opts = dlg.get_options()
        get_app_settings().set_value(SETTINGS_KEY, json.dumps(opts))
        self.apply_ledger_options(opts)

    def ledger_options(self) -> dict[str, Any]:
        """Tools > Options as last saved, with the window's and sheet's current view state."""
        saved = saved_ledger_options()
        view = self.spreadsheet_view  # type: ignore[attr-defined]
        vs = getattr(view.model, "view_state", None)
        saved.update(
            {
                "show_formula_bar": view.formula_bar.isVisibleTo(self) or not self.isVisible(),  # type: ignore[attr-defined]
                "show_status_bar": self.statusBar().isVisibleTo(self) or not self.isVisible(),  # type: ignore[attr-defined]
                "show_tabs": not view.sheet_tab_bar.isHidden(),
                "show_page_breaks": bool(view.grid.show_page_breaks),
            }
        )
        for key, attr in SHEET_VIEW_OPTIONS.items():
            if vs is not None:
                saved[key] = bool(getattr(vs, attr))
        wb = view.workbook
        enabled, count, delta = wb.iteration_settings()
        saved.update(
            {
                "calc_mode": "manual" if wb.manual_calc else "auto",
                "iteration": enabled,
                "max_iterations": count,
                "max_change": delta,
            }
        )
        return saved

    def apply_ledger_options(self, opts: dict[str, Any], *, startup: bool = False) -> None:
        """Apply Tools > Options to this window (at startup: the application options only)."""
        from atboffice.modules.spreadsheet.views import autofill

        view = self.spreadsheet_view  # type: ignore[attr-defined]
        grid = view.grid
        view.formula_bar.setVisible(bool(opts.get("show_formula_bar", True)))
        self.statusBar().setVisible(bool(opts.get("show_status_bar", True)))  # type: ignore[attr-defined]
        view.sheet_tab_bar.setVisible(bool(opts.get("show_tabs", True)))
        grid.show_page_breaks = bool(opts.get("show_page_breaks", False))
        grid.allow_drag_drop = bool(opts.get("drag_and_drop", True))
        grid.error_checking = bool(opts.get("bg_error_checking", True)) and bool(
            opts.get("rule_number_text", True)
        )
        grid.enter_moves = bool(opts.get("move_on_enter", True))
        grid.enter_direction = str(opts.get("enter_direction", "down"))
        view.editor_controller.edit_in_cell = bool(opts.get("edit_in_cell", True))
        autofill.set_custom_lists(list(opts.get("custom_lists", [])))
        self._set_screentips(bool(opts.get("show_screentips", True)))
        self._manual_calc_option = opts.get("calc_mode") == "manual"
        view.workbook.manual_calc = self._manual_calc_option
        if not getattr(self, "_calc_mode_follows_workbook", False):
            # Calculation mode is an application option: it applies to opened files too.
            view.workbook_changed.connect(
                lambda wb: setattr(wb, "manual_calc", getattr(self, "_manual_calc_option", False))
            )
            self._calc_mode_follows_workbook = True
        if not startup:
            self._apply_sheet_view_options(opts)
            self._apply_iteration(view.workbook, opts)
            if not view.workbook.manual_calc:
                view.workbook.recalculate()
        grid.update_header_dimensions()
        grid.viewport().update()

    def _apply_sheet_view_options(self, opts: dict[str, Any]) -> None:
        view = self.spreadsheet_view  # type: ignore[attr-defined]
        vs = getattr(view.model, "view_state", None)
        if vs is None:
            return
        changed = False
        for key, attr in SHEET_VIEW_OPTIONS.items():
            if key in opts and bool(getattr(vs, attr)) != bool(opts[key]):
                setattr(vs, attr, bool(opts[key]))
                changed = True
        if changed:
            view.model.dirty = True
            self.set_modified(True)  # type: ignore[attr-defined]

    def _apply_iteration(self, wb: WorkbookModel, opts: dict[str, Any]) -> None:
        """Iteration settings belong to the workbook (<calcPr>), so they are saved with it."""
        if "iteration" not in opts:
            return
        if (
            bool(opts["iteration"]),
            int(opts.get("max_iterations", 100)),
            float(opts.get("max_change", 0.001)),
        ) == wb.iteration_settings():
            return
        calc = dict(wb.extra.get("calc_pr") or {"calcId": "191029"})
        calc["iterate"] = "1" if opts["iteration"] else "0"
        calc["iterateCount"] = str(int(opts.get("max_iterations", 100)))
        calc["iterateDelta"] = str(float(opts.get("max_change", 0.001)))
        wb.extra["calc_pr"] = calc
        self.set_modified(True)  # type: ignore[attr-defined]

    def apply_new_workbook_options(self, wb: WorkbookModel, opts: dict[str, Any]) -> None:
        """General: sheets in a new workbook, and its standard font and size."""
        try:
            count = max(1, min(255, int(opts.get("sheets_count", 0) or 0)))
        except (TypeError, ValueError):
            count = 0
        if count:
            while len(wb.sheets) < count:
                wb.add_sheet()
            while len(wb.sheets) > count and not wb.sheets[-1].cells:
                wb.remove_sheet(len(wb.sheets) - 1)
        family = str(opts.get("default_font") or "").strip()
        try:
            size = float(opts.get("default_size") or 0)
        except (TypeError, ValueError):
            size = 0
        for sheet in wb.sheets:
            if family:
                sheet.default_font_family = family
            if size > 0:
                sheet.default_font_size = int(size) if size.is_integer() else size

    def recalc_before_save(self) -> None:
        """Calculation > "Recalculate before save" in manual mode."""
        wb = self.spreadsheet_view.workbook  # type: ignore[attr-defined]
        if wb.manual_calc and saved_ledger_options().get("recalc_before_save", True):
            wb.recalculate(force=True)

    def ledger_user_name(self) -> str:
        """General > User name (the comment author), else the account name."""
        name = str(saved_ledger_options().get("username") or "").strip()
        if name:
            return name
        try:
            return getpass.getuser()
        except (OSError, KeyError):
            return ""

    def _set_screentips(self, show: bool) -> None:
        blocker = getattr(self, "_tooltip_blocker", None)
        if blocker is None:
            blocker = self._tooltip_blocker = _TooltipBlocker(self)  # type: ignore[arg-type]
            for bar in self.findChildren(QToolBar):  # type: ignore[attr-defined]
                bar.installEventFilter(blocker)
                for child in bar.findChildren(QObject):
                    child.installEventFilter(blocker)
        blocker.enabled = not show
