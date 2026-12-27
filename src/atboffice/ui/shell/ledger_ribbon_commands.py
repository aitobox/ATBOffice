# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 2010 Ribbon commands that had no Ledger control (#742, #768).

Home > Alignment > Orientation and Home > Styles > Cell Styles, Insert > Tables >
Table, Page Layout > Print Titles and Background, Formulas > Recently Used, View >
Custom Views and Ruler, the View > Window group (New Window, Arrange All, View Side
by Side, Synchronous Scrolling, Reset Window Position, Save Workspace, Switch
Windows) and File > Save & Send. Each is a registered action, so the classic UI and
an agent see the same command.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox

from atboffice.core.action_registry import ActionSpec
from atboffice.core.i18n import safe_tr
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.window_arrange import SideBySide, arrange_all

if TYPE_CHECKING:
    from atboffice.ui.shell.ledger_window import LedgerWindow

logger = logging.getLogger(__name__)

#: Orientation menu: action id, label, Excel ``textRotation``.
ROTATIONS: tuple[tuple[str, str, int], ...] = (
    ("orientCounterclockwise", "逆时针角度", 45),
    ("orientClockwise", "顺时针角度", 135),
    ("orientVertical", "竖排文字", 255),
    ("orientRotateUp", "向上旋转文字", 90),
    ("orientRotateDown", "向下旋转文字", 180),
)

#: Cell Styles gallery: action id, label, CellData changes (Excel 2010's built-in styles).
CELL_STYLES: tuple[tuple[str, str, dict[str, Any]], ...] = (
    (
        "cellStyleNormal",
        "常规",
        {"bold": False, "bg_color": None, "fg_color": None, "font_size": 11},
    ),
    ("cellStyleGood", "好", {"bg_color": "#C6EFCE", "fg_color": "#006100"}),
    ("cellStyleBad", "差", {"bg_color": "#FFC7CE", "fg_color": "#9C0006"}),
    ("cellStyleNeutral", "适中", {"bg_color": "#FFEB9C", "fg_color": "#9C6500"}),
    ("cellStyleHeading1", "标题 1", {"bold": True, "font_size": 15, "fg_color": "#1F497D"}),
    ("cellStyleTotal", "汇总", {"bold": True}),
)

#: Excel's Recently Used list before any function is used.
DEFAULT_RECENT_FUNCTIONS = (
    "SUM",
    "AVERAGE",
    "IF",
    "HYPERLINK",
    "COUNT",
    "MAX",
    "SIN",
    "SUMIF",
    "PMT",
    "STDEV",
)
_RECENT_MAX = 10
_recent_functions: list[str] = list(DEFAULT_RECENT_FUNCTIONS)


def note_function_used(name: str) -> None:
    """Move ``name`` to the top of the Recently Used list."""
    name = name.upper()
    if name in _recent_functions:
        _recent_functions.remove(name)
    _recent_functions.insert(0, name)
    del _recent_functions[_RECENT_MAX:]


def recent_functions() -> list[str]:
    return list(_recent_functions)


def _register(
    window: LedgerWindow, aid: str, label: str, handler: Callable[[], Any], **kw: Any
) -> None:
    reg = window.action_registry
    if reg.get_spec(aid) is None:
        reg.register_action(ActionSpec(id=aid, label=label, **kw), parent=window)
    reg.set_handler(aid, handler)


# -- menus ---------------------------------------------------------------------------


def _actions_menu(window: LedgerWindow, ids: tuple[str, ...]) -> Callable[[], QMenu]:
    def _build() -> QMenu:
        menu = QMenu(window)
        for aid in ids:
            if aid == "-":
                menu.addSeparator()
                continue
            act = window.action_registry.get_action(aid)
            if act is not None:
                menu.addAction(act)
        return menu

    return _build


def orientation_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    return _actions_menu(window, (*(r[0] for r in ROTATIONS), "-", "formatCellAlignment"))


def cell_styles_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    return _actions_menu(window, tuple(s[0] for s in CELL_STYLES))


def recent_functions_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def _build() -> QMenu:
        from atboffice.modules.spreadsheet.calc.fn_info import ALL_FUNCTIONS_CATALOG

        menu = QMenu(window)
        for name in recent_functions():
            act = menu.addAction(name)
            info = ALL_FUNCTIONS_CATALOG.get(name)
            desc = getattr(info, "description", "") if info is not None else ""
            if desc:
                act.setToolTip(desc)
            act.triggered.connect(lambda _c=False, n=name: open_function(window, n))
        return menu

    return _build


def open_function(window: LedgerWindow, name: str) -> None:
    """Open the function wizard on ``name`` and put it first in Recently Used."""
    note_function_used(name)
    window.open_function_wizard(default_fn=name)


#: File > Save & Send: save as PDF or another file type.
SAVE_AND_SEND_ITEMS: tuple[str, ...] = ("export_pdf", "save_as")


def save_and_send_menu(window: LedgerWindow) -> QMenu:
    """File > Save & Send: export as PDF and change the file type."""
    return _actions_menu(window, SAVE_AND_SEND_ITEMS)()


# -- Page Layout > Background ----------------------------------------------------------


def has_background(window: LedgerWindow) -> bool:
    from atboffice.modules.spreadsheet.models.sheet_background import background_of

    return background_of(window.spreadsheet_view.model) is not None


def sync_background_action(window: LedgerWindow) -> None:
    """The button reads Delete Background while the sheet has one, as in Excel."""
    act = window.action_registry.get_action("sheetBackground")
    if act is not None:
        act.setText(safe_tr("删除背景" if has_background(window) else "背景..."))


def sheet_background(window: LedgerWindow, path: str | None = None) -> None:
    """Page Layout > Background: tile a picture behind the sheet, or delete it."""
    if has_background(window) and path is None:
        window.run_ledger_command("ledger.sheet.background", {"image_path": ""})
    else:
        if path is None:
            path, _ = QFileDialog.getOpenFileName(
                window,
                safe_tr("工作表背景"),
                "",
                safe_tr("图片文件 (*.png *.jpg *.jpeg *.bmp *.gif);;所有文件 (*.*)"),
            )
        if not path:
            return
        window.run_ledger_command("ledger.sheet.background", {"image_path": path})
    sync_background_action(window)


# -- View > Custom Views ---------------------------------------------------------------


def store_view_state(window: LedgerWindow) -> None:
    """Write the active sheet's first visible cell into its saved view state.

    The selection is kept there already (the view syncs it on every change).
    """
    from atboffice.modules.spreadsheet.calc.references import cell_name

    view = window.spreadsheet_view
    grid = view.grid
    sheet = view.model
    geo = grid.geometry_mapper
    # The scroll offset counts from the first unfrozen row and column.
    fz_h = geo.row_pos(sheet.freeze_rows) if sheet.freeze_rows else 0
    fz_w = geo.col_pos(sheet.freeze_cols) if sheet.freeze_cols else 0
    r = geo.find_row_at(max(0, grid.verticalScrollBar().value()) + fz_h)
    c = geo.find_col_at(max(0, grid.horizontalScrollBar().value()) + fz_w)
    sheet.view_state.top_left_cell = cell_name(r, c)


def show_custom_view(window: LedgerWindow, name: str) -> bool:
    """Show the custom view ``name`` in this window."""
    if window.run_ledger_command("ledger.view.show_custom", {"name": name}) is None:
        return False
    view = window.spreadsheet_view
    grid = view.grid
    # Re-read the sheet's saved view: zoom, frozen panes, scroll origin, selection.
    grid._view_state_applied.clear()
    sheet = view.model
    grid.set_model_and_selection(sheet, view.selection)
    active = sheet.view_state.active_cell_rc()
    if active is not None:
        view.selection.select_cell(*active)
    grid.viewport().update()
    return True


def custom_views(window: LedgerWindow) -> None:
    """View > Custom Views: the list of views with Show, Add and Delete."""
    from atboffice.modules.spreadsheet.dialogs.custom_views_dialog import CustomViewsDialog
    from atboffice.modules.spreadsheet.models import custom_views as cv

    wb = window.spreadsheet_view.workbook
    if cv.blocked_by_tables(wb):
        QMessageBox.information(
            window,
            safe_tr("自定义视图"),
            safe_tr("无法在包含表格的工作簿中使用自定义视图。"),
        )
        return
    dialog = CustomViewsDialog(wb, window)

    def add(name: str) -> bool:
        store_view_state(window)
        return window.run_ledger_command("ledger.view.add_custom", {"name": name}) is not None

    def delete(name: str) -> bool:
        return window.run_ledger_command("ledger.view.delete_custom", {"name": name}) is not None

    dialog.add_requested = add
    dialog.delete_requested = delete
    if dialog.exec() and dialog.chosen_view:
        show_custom_view(window, dialog.chosen_view)


# -- View > Ruler, New Window, Save Workspace -----------------------------------------


def sync_ruler_action(window: LedgerWindow) -> None:
    """Ruler is offered in Page Layout view, checked while the ruler shows."""
    act = window.action_registry.get_action("viewRuler")
    if act is None:
        return
    view = window.spreadsheet_view
    act.setEnabled(view.grid.view_mode == "page_layout")
    act.setChecked(view.show_ruler)


def toggle_ruler(window: LedgerWindow) -> None:
    view = window.spreadsheet_view
    view.set_show_ruler(not view.show_ruler)
    sync_ruler_action(window)


def save_workspace(window: LedgerWindow, path: str | None = None) -> bool:
    """View > Save Workspace: write the open workbooks and their windows to a file."""
    from atboffice.ui.shell.ledger_window_ops import _ledger_windows, write_workspace

    windows = _ledger_windows() or [window]
    if path is None:
        path, _ = QFileDialog.getSaveFileName(
            window,
            safe_tr("保存工作区"),
            "resume.atbw",
            safe_tr("ATBOffice 工作区 (*.atbw)"),
        )
    if not path:
        return False
    try:
        left_out = write_workspace(path, windows)
    except OSError as exc:
        logger.exception("Could not save the workspace to %s", path)
        QMessageBox.warning(
            window, safe_tr("保存工作区"), safe_tr("无法保存工作区：{0}").format(str(exc))
        )
        return False
    if left_out:
        QMessageBox.information(
            window,
            safe_tr("保存工作区"),
            safe_tr("尚未保存的工作簿未包含在工作区中。"),
        )
    return True


def install_ledger_ribbon_commands(window: LedgerWindow) -> SideBySide:
    """Register the commands above on ``window``; returns its side-by-side state."""
    for aid, label, rotation in ROTATIONS:
        _register(window, aid, label, lambda r=rotation: window._apply_text_rotation(r))
    _register(window, "formatCellAlignment", "设置单元格对齐方式", window.format_cells)
    _register(
        window,
        "orientationMenu",
        "方向",
        lambda: None,
        icon=get_office_icon("orientation"),
    )
    for aid, label, changes in CELL_STYLES:
        _register(window, aid, label, lambda c=changes: window._apply_cell_style(dict(c)))
    _register(window, "cellStylesMenu", "单元格样式", lambda: None, icon=get_office_icon("themes"))
    _register(
        window,
        "insertTable",
        "表格",
        window.spreadsheet_view.grid.create_list,
        icon=get_office_icon("table"),
    )
    _register(
        window,
        "printTitles",
        "打印标题",
        lambda: window.open_page_setup(tab=3),
        icon=get_office_icon("pageSetup"),
    )
    _register(window, "recentFunctions", "最近使用的函数", lambda: None, icon=get_office_icon("fx"))
    side = SideBySide(
        window,
        scroll_bars=lambda w: [
            w.spreadsheet_view.grid.verticalScrollBar(),
            w.spreadsheet_view.grid.horizontalScrollBar(),
        ],
        compatible=lambda w: hasattr(w, "spreadsheet_view"),
    )
    _register(
        window,
        "arrangeAll",
        "全部重排",
        lambda: arrange_all(window),
        icon=get_office_icon("arrangeAll"),
    )
    _register(
        window,
        "viewSideBySide",
        "并排查看",
        side.toggle,
        checkable=True,
        icon=get_office_icon("compare"),
    )
    _register(
        window,
        "synchronousScrolling",
        "同步滚动",
        side.toggle_sync,
        checkable=True,
        checked=True,
        enabled=False,
        icon=get_office_icon("split"),
    )
    _register(
        window,
        "resetWindowPosition",
        "重设窗口位置",
        side.reset_position,
        enabled=False,
        icon=get_office_icon("arrangeAll"),
    )
    _register(window, "switchWindows", "切换窗口", lambda: None, icon=get_office_icon("arrangeAll"))
    _register(
        window,
        "sheetBackground",
        "背景...",
        lambda: sheet_background(window),
        icon=get_office_icon("insertPicture"),
    )
    _register(
        window,
        "customViews",
        "自定义视图...",
        lambda: custom_views(window),
        icon=get_office_icon("printView"),
    )
    _register(
        window,
        "viewRuler",
        "标尺",
        lambda: toggle_ruler(window),
        checkable=True,
        checked=True,
        enabled=False,
        icon=get_office_icon("ruler"),
    )
    _register(
        window,
        "newWindow",
        "新建窗口",
        lambda: _new_window(window),
        icon=get_office_icon("arrangeAll"),
    )
    _register(
        window,
        "saveWorkspace",
        "保存工作区...",
        lambda: save_workspace(window),
        icon=get_office_icon("save"),
    )
    _register(
        window,
        "saveAndSend",
        "保存并发送",
        lambda: None,
        icon=get_office_icon("export_pdf"),
    )
    act = window.action_registry.get_action("saveAndSend")
    if act is not None and act.menu() is None:
        act.setMenu(save_and_send_menu(window))
    view = window.spreadsheet_view
    view.grid.view_mode_changed.connect(lambda *_: sync_ruler_action(window))
    view.selection_changed.connect(lambda: sync_ruler_action(window))  # also on another sheet
    view.workbook_changed.connect(lambda *_: sync_background_action(window))
    view.workbook.active_sheet_changed.connect(lambda *_: sync_background_action(window))
    sync_ruler_action(window)
    return side


def _new_window(window: LedgerWindow) -> None:
    from atboffice.ui.shell.ledger_window_ops import new_window

    new_window(window)
