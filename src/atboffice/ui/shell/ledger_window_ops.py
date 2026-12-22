# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""View > Window: New Window and Save Workspace for Ledger (#768).

New Window opens a second window on the same workbook, as Excel does: both show
and edit one workbook with one undo history, and their titles read
``Book.xlsx:1`` and ``Book.xlsx:2``. Closing one of them does not ask to save
while another still shows the workbook.

Save Workspace writes the open workbooks and where their windows are to an
ATBOffice workspace file (``.atbw``, JSON); opening it reopens them.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect

if TYPE_CHECKING:
    from atboffice.ui.shell.ledger_window import LedgerWindow

logger = logging.getLogger(__name__)

#: Extension and format tag of a workspace file.
WORKSPACE_SUFFIX = ".atbw"
WORKSPACE_FORMAT = "atboffice-workspace"
WORKSPACE_VERSION = 1


def _ledger_windows() -> list[Any]:
    from atboffice.core.window_manager import WindowManager

    return [
        w
        for w in WindowManager.get_instance().active_windows
        if getattr(w, "app_type", "") == "ledger"
        and not getattr(w, "_is_closed", False)
        and getattr(w, "spreadsheet_view", None) is not None
    ]


def window_group(window: Any) -> list[Any]:
    """The open windows that show ``window``'s workbook, in the order they opened."""
    wb = window.spreadsheet_view.workbook
    group = [w for w in _ledger_windows() if w.spreadsheet_view.workbook is wb]
    if window not in group:
        group.append(window)
    return sorted(group, key=lambda w: getattr(w, "_window_serial", 0))


def window_number(window: Any) -> int | None:
    """``n`` of the ``:n`` title suffix, or None when one window shows the workbook."""
    group = window_group(window)
    if len(group) < 2:
        return None
    return group.index(window) + 1


def retitle_group(window: Any) -> None:
    for w in window_group(window):
        w.update_window_title()


def other_windows(window: Any) -> list[Any]:
    return [w for w in window_group(window) if w is not window]


_serial = 0


def _next_serial() -> int:
    global _serial
    _serial += 1
    return _serial


def new_window(window: LedgerWindow) -> LedgerWindow:
    """View > New Window: a second window on the same workbook."""
    from atboffice.core.window_manager import WindowManager
    from atboffice.ui.shell.ledger_window import LedgerWindow

    if not getattr(window, "_window_serial", 0):
        window._window_serial = _next_serial()
    other = LedgerWindow(file_path=None)
    other._window_serial = _next_serial()
    other.set_theme(window.current_theme, style=window.current_style)
    view = other.spreadsheet_view
    view.workbook = window.spreadsheet_view.workbook
    # One workbook, one undo history: Ctrl+Z in either window undoes the last edit.
    view.grid.history = window.spreadsheet_view.grid.history
    other.current_file_path = window.current_file_path
    other.is_read_only_import = getattr(window, "is_read_only_import", False)
    other._is_modified = window.is_modified
    other.setWindowModified(window.is_modified)
    WindowManager.get_instance().register_window(other)
    geo = window.geometry()
    other.setGeometry(QRect(geo.left() + 24, geo.top() + 24, geo.width(), geo.height()))
    other.show()
    other.raise_()
    other.activateWindow()
    retitle_group(window)
    for w in (window, other):
        w.window_closed.connect(lambda *_a, keep=(window, other): _retitle_after_close(keep))
    return other


def _retitle_after_close(windows: tuple[Any, ...]) -> None:
    """Renumber the windows left on a workbook once a closed one has gone."""
    from PySide6.QtCore import QTimer

    def run() -> None:
        for w in windows:
            if not getattr(w, "_is_closed", False):
                try:
                    retitle_group(w)
                except RuntimeError:
                    logger.debug("Window was deleted before it could be retitled", exc_info=True)

    QTimer.singleShot(0, run)


def repaint_others(window: Any) -> None:
    """Show an edit made in ``window`` in the other windows on the same workbook."""
    for w in other_windows(window):
        try:
            grid = w.spreadsheet_view.grid
            grid._update_scrollbars()
            grid.viewport().update()
            layer = getattr(w.spreadsheet_view, "object_layer", None)
            if layer is not None:
                layer.update()
            tabs = getattr(w.spreadsheet_view, "sheet_tab_bar", None)
            if tabs is not None:
                tabs.update()
        except RuntimeError:
            logger.debug("A window on the same workbook was already deleted", exc_info=True)


# -- Save Workspace ------------------------------------------------------------------


def workspace_data(windows: list[Any]) -> tuple[dict[str, Any], list[Any]]:
    """The workspace for ``windows``, and the windows left out because they have no file."""
    entries = []
    left_out = []
    for w in windows:
        path = w.current_file_path
        if path is None:
            left_out.append(w)
            continue
        geo = w.geometry()
        entries.append(
            {
                "path": str(Path(path).resolve()),
                "geometry": [geo.left(), geo.top(), geo.width(), geo.height()],
                "maximized": bool(w.isMaximized()),
                "active_sheet": w.spreadsheet_view.workbook.active_sheet_index,
            }
        )
    data = {"format": WORKSPACE_FORMAT, "version": WORKSPACE_VERSION, "workbooks": entries}
    return data, left_out


def write_workspace(path: str | Path, windows: list[Any]) -> list[Any]:
    """Write the workspace file; returns the windows left out (no file yet)."""
    data, left_out = workspace_data(windows)
    target = Path(path)
    if target.suffix.lower() != WORKSPACE_SUFFIX:
        target = target.with_suffix(WORKSPACE_SUFFIX)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    return left_out


def read_workspace(path: str | Path) -> list[dict[str, Any]]:
    """The workbooks a workspace file lists.

    Raises:
        ValueError: The file is not an ATBOffice workspace.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(str(exc)) from exc
    if not isinstance(data, dict) or data.get("format") != WORKSPACE_FORMAT:
        raise ValueError("not an ATBOffice workspace")
    out = []
    for entry in data.get("workbooks") or []:
        if isinstance(entry, dict) and isinstance(entry.get("path"), str):
            out.append(entry)
    return out


def open_workspace(path: str | Path) -> list[Any]:
    """Reopen the workbooks of a workspace file where their windows were.

    Returns the windows opened; a workbook that no longer opens is skipped and logged.
    """
    from atboffice.core.window_manager import WindowManager

    wm = WindowManager.get_instance()
    opened = []
    for entry in read_workspace(path):
        win = wm.open_ledger(entry["path"])
        if win is None:
            logger.warning("Workspace workbook could not be opened: %s", entry["path"])
            continue
        geo = entry.get("geometry")
        if isinstance(geo, list) and len(geo) == 4 and all(isinstance(v, int) for v in geo):
            win.setGeometry(QRect(*geo))
        if entry.get("maximized"):
            win.showMaximized()
        idx = entry.get("active_sheet")
        wb = win.spreadsheet_view.workbook
        if isinstance(idx, int) and 0 <= idx < len(wb.sheets):
            wb.set_active_sheet_index(idx)
        opened.append(win)
    return opened
