# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 2010 Ribbon commands that had no Ledger control (#742).

Home > Alignment > Orientation and Home > Styles > Cell Styles, Insert > Tables >
Table, Page Layout > Print Titles, Formulas > Recently Used, and the View > Window
group (Arrange All, View Side by Side, Synchronous Scrolling, Reset Window Position,
Switch Windows). Each is a registered action, so the classic UI and an agent see the
same command.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMenu, QWidget

from atboffice.core.action_registry import ActionSpec
from atboffice.ui.icons import get_office_icon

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


# -- windows -------------------------------------------------------------------------


def _office_windows(window: QWidget) -> list[QWidget]:
    """Open document windows, ``window`` first."""
    from atboffice.core.window_manager import WindowManager

    others = [
        w
        for w in WindowManager.get_instance().active_windows
        if w is not window and w.isVisible() and w is not WindowManager.get_instance().start_center
    ]
    return [window, *sorted(others, key=lambda w: w.windowTitle())]


def _work_area(window: QWidget) -> QRect:
    screen = window.screen() or QGuiApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)


def _tile(windows: list[QWidget], area: QRect, vertical: bool) -> None:
    """Lay ``windows`` out in equal strips (stacked when ``vertical``)."""
    n = len(windows)
    if not n:
        return
    for i, w in enumerate(windows):
        if w.isMaximized() or w.isFullScreen():
            w.showNormal()
        if vertical:
            h = area.height() // n
            w.setGeometry(area.left(), area.top() + i * h, area.width(), h)
        else:
            wd = area.width() // n
            w.setGeometry(area.left() + i * wd, area.top(), wd, area.height())


def arrange_all(window: LedgerWindow) -> None:
    """View > Window > Arrange All: tile the open windows side by side."""
    _tile(_office_windows(window), _work_area(window), vertical=False)


class SideBySide:
    """View Side by Side with Synchronous Scrolling, as in Excel."""

    def __init__(self, window: LedgerWindow) -> None:
        self.window = window
        self.partner: Any = None
        self.sync = True
        self._links: list[tuple[Any, Any]] = []

    def toggle(self) -> None:
        if self.partner is not None:
            self.stop()
            return
        others = [w for w in _office_windows(self.window)[1:] if hasattr(w, "spreadsheet_view")]
        if not others:
            self._set_checked(False)
            return
        self.partner = others[0]
        self.reset_position()
        self._set_checked(True)
        if self.sync:
            self._link()

    def stop(self) -> None:
        self._unlink()
        self.partner = None
        self._set_checked(False)

    def reset_position(self) -> None:
        if self.partner is not None:
            _tile([self.window, self.partner], _work_area(self.window), vertical=True)

    def toggle_sync(self) -> None:
        self.sync = not self.sync
        if self.partner is not None:
            self._unlink()
            if self.sync:
                self._link()
        act = self.window.action_registry.get_action("synchronousScrolling")
        if act is not None:
            act.setChecked(self.sync)

    def _bars(self, win: Any) -> list[Any]:
        grid = win.spreadsheet_view.grid
        return [grid.verticalScrollBar(), grid.horizontalScrollBar()]

    def _link(self) -> None:
        for a, b in zip(self._bars(self.window), self._bars(self.partner), strict=True):
            a.valueChanged.connect(b.setValue)
            b.valueChanged.connect(a.setValue)
            self._links.append((a, b))

    def _unlink(self) -> None:
        for a, b in self._links:
            for src, dst in ((a, b), (b, a)):
                try:
                    src.valueChanged.disconnect(dst.setValue)
                except (RuntimeError, TypeError):
                    # Already gone with its window
                    logger.debug("Side by side link already disconnected", exc_info=True)
        self._links.clear()

    def _set_checked(self, on: bool) -> None:
        act = self.window.action_registry.get_action("viewSideBySide")
        if act is not None:
            act.setChecked(on)
        for aid in ("synchronousScrolling", "resetWindowPosition"):
            dep = self.window.action_registry.get_action(aid)
            if dep is not None:
                dep.setEnabled(on)


def switch_windows_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    """View > Window > Switch Windows: the open windows, the current one checked."""

    def _build() -> QMenu:
        menu = QMenu(window)
        for i, w in enumerate(_office_windows(window), start=1):
            act = menu.addAction(f"&{i} {w.windowTitle().replace('[*]', '').strip()}")
            act.setCheckable(True)
            act.setChecked(w is window)
            act.triggered.connect(lambda _c=False, t=w: (t.raise_(), t.activateWindow()))
        return menu

    return _build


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
    side = SideBySide(window)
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
    return side
