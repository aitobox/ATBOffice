# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Grey out the Ledger commands a protected sheet does not allow, as Excel does (#1025)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QWidget

if TYPE_CHECKING:
    from atboffice.ui.shell.ledger_window import LedgerWindow

_FORMAT_CELLS = (
    "formatPainter format_cells format_font format_borders formatCellAlignment condFormat "
    "cellStylesMenu clearFormats "
    "bold italic underline increaseFont decreaseFont "
    "alignLeft alignCenter alignRight alignTop alignMiddle alignBottom wrapText "
    "decIndent incIndent orientationMenu "
    "currencyStyle percentStyle commaStyle incDecimal decDecimal "
    "bordersApply bordersPalette drawBorder eraseBorder"
).split()

#: Command -> the Protect Sheet permissions that allow it (any of them); a command
#: without one is never available on a protected sheet.
COMMAND_PERMISSIONS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(_FORMAT_CELLS, ("formatCells",)),
    **dict.fromkeys(("cut", "mergeCenter", "formatAsTable", "autoFormat", "insertTable"), ()),
    "insertCellsMenu": ("insertRows", "insertColumns"),
    "deleteCellsMenu": ("deleteRows", "deleteColumns"),
    **dict.fromkeys(("insertRows", "insertRowsMenu"), ("insertRows",)),
    **dict.fromkeys(("insertCols", "insertColsMenu"), ("insertColumns",)),
    **dict.fromkeys(("rowHeight", "rowAutoFit", "rowHide", "rowUnhide"), ("formatRows",)),
    **dict.fromkeys(
        ("colWidth", "colAutoFit", "colHide", "colUnhide", "colStandardWidth"),
        ("formatColumns",),
    ),
}

#: Toolbar boxes that format cells; the Ribbon adds its own with :func:`track_format_widget`.
_TOOLBAR_WIDGETS = (
    "font_combo",
    "size_combo",
    "num_format_combo",
    "btn_font_color",
    "btn_fill_color",
)


def _allowed(sheet: Any, permissions: tuple[str, ...]) -> bool:
    from atboffice.modules.spreadsheet.commands.protection import permission_allowed

    return any(permission_allowed(sheet, key) for key in permissions or (None,))


def track_format_widget(window: LedgerWindow, widget: QWidget) -> QWidget:
    """Enable or disable ``widget`` with the other cell formatting controls; returns it."""
    from atboffice.core.fault_guard import is_alive

    widgets = [w for w in getattr(window, "_format_widgets", []) if is_alive(w)]
    window._format_widgets = [*widgets, widget]  # type: ignore[attr-defined]
    if not _allowed(window.spreadsheet_view.model, ("formatCells",)):
        widget.setEnabled(False)
    return widget


def sync_protected_commands(window: LedgerWindow) -> None:
    """Match every command and formatting box to the shown sheet's protection."""
    from atboffice.core.fault_guard import is_alive

    sheet = window.spreadsheet_view.model
    registry = window.action_registry
    verdicts = {perms: _allowed(sheet, perms) for perms in set(COMMAND_PERMISSIONS.values())}
    # Only commands disabled here are enabled again: others have reasons of their own.
    disabled: set[str] = getattr(window, "_protection_disabled", set())
    for aid, perms in COMMAND_PERMISSIONS.items():
        if verdicts[perms]:
            if aid in disabled:
                disabled.discard(aid)
                registry.set_enabled(aid, True)
        elif aid not in disabled and registry.is_enabled(aid):
            disabled.add(aid)
            registry.set_enabled(aid, False)
    window._protection_disabled = disabled  # type: ignore[attr-defined]

    formats = _allowed(sheet, ("formatCells",))
    boxes = [getattr(window, name, None) for name in _TOOLBAR_WIDGETS]
    for widget in (*boxes, *getattr(window, "_format_widgets", [])):
        if (
            widget is not None
            and is_alive(widget)
            and widget.isEnabledTo(widget.parentWidget()) != formats
        ):
            widget.setEnabled(formats)


def bind_protected_commands(window: LedgerWindow) -> None:
    """Keep the commands matched to protection as sheets, workbooks and protection change."""
    view = window.spreadsheet_view

    def refresh(*_: Any) -> None:
        sync_protected_commands(window)

    view.selection_changed.connect(refresh)  # also when another sheet is shown
    view.workbook_changed.connect(refresh)
    view.grid.history.changed.connect(refresh)  # protecting, unprotecting and undoing either
    refresh()
