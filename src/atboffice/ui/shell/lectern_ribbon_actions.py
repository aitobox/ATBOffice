# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""PowerPoint 2010 Ribbon commands Lectern lacked (issue #727).

Registers the actions and binds their handlers. Edits to the deck go through
``LecternWindow.run_command`` (the ``lectern.*`` Control commands), so the
Ribbon and an agent share one implementation and one undo step. Window
commands (Arrange All, Cascade, Switch Windows) act on the open editors.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from atboffice.core.action_registry import ActionSpec
from atboffice.core.i18n import safe_tr
from atboffice.ui.components.object_menus import ROTATE_ITEMS, add_choice

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow

logger = logging.getLogger(__name__)

#: (id, Chinese label, Chinese tooltip, checkable, drop menu)
_ACTIONS: tuple[tuple[str, str, str, bool, bool], ...] = (
    ("actionSettings", "动作", "为所选对象添加单击或鼠标移过时执行的动作", False, False),
    ("alignObjects", "对齐", "将所选对象的边缘对齐，或均匀分布它们", False, True),
    ("arrangeMenu", "排列", "排列、组合、对齐和分布对象", False, True),
    ("textColumnsMenu", "分栏", "将文本拆分为两栏或更多栏", False, True),
    ("alignTextMenu", "对齐文本", "更改文本在文本框中的垂直对齐方式", False, True),
    ("alignDistributed", "分散对齐", "将文本均匀分布在左右边距之间", False, False),
    ("convertToSmartArt", "转换为 SmartArt", "将所选文本转换为 SmartArt 图形", False, False),
    ("formatBackground", "设置背景格式", "设置幻灯片背景的填充", False, False),
    ("slideshow_use_timings", "使用计时", "放映时使用排练的幻灯片计时", True, False),
    ("slideshow_presenter_view", "使用演示者视图", "放映时同时打开演示者视图", True, False),
    ("window_arrange_all", "全部重排", "并排显示所有打开的窗口", False, False),
    ("window_cascade", "层叠", "层叠排列所有打开的窗口", False, False),
    ("window_switch", "切换窗口", "切换到另一个打开的窗口", False, True),
)

#: Align Text: (Chinese label, bodyPr anchor)
TEXT_ANCHORS: tuple[tuple[str, str], ...] = (
    ("顶端对齐", "t"),
    ("中部对齐", "ctr"),
    ("底端对齐", "b"),
)

#: Columns: (Chinese label, column count)
TEXT_COLUMNS: tuple[tuple[str, int], ...] = (("一栏", 1), ("两栏", 2), ("三栏", 3))


def register_lectern_ribbon_actions(window: LecternWindow) -> None:
    """Register the #727 actions on ``window`` and bind their handlers."""
    reg = window.action_registry
    for aid, label, tip, checkable, drop in _ACTIONS:
        if not reg.has_action(aid):
            reg.register_action(
                ActionSpec(id=aid, label=label, tip=tip, checkable=checkable, is_drop=drop),
                parent=window,
            )
    handlers: dict[str, Callable[[], Any]] = {
        "actionSettings": window.open_action_settings_dialog,
        "alignDistributed": lambda: _format_selected_paragraphs(window, align="dist"),
        "convertToSmartArt": lambda: _convert_selected_to_smartart(window),
        "formatBackground": window.open_background_dialog,
        "slideshow_use_timings": lambda: _toggle_show_option(window, "use_timings"),
        "slideshow_presenter_view": lambda: _toggle_show_option(window, "presenter_view"),
        "window_arrange_all": lambda: arrange_windows(window, cascade=False),
        "window_cascade": lambda: arrange_windows(window, cascade=True),
        "alignObjects": lambda: _popup(window, build_align_menu(window)),
        "arrangeMenu": lambda: _popup(window, build_arrange_menu(window)),
        "textColumnsMenu": lambda: _popup(window, build_columns_menu(window)),
        "alignTextMenu": lambda: _popup(window, build_align_text_menu(window)),
        "window_switch": lambda: _popup(window, build_switch_windows_menu(window)),
    }
    for aid, handler in handlers.items():
        reg.set_handler(aid, handler)
    sync_show_option_checks(window)


def sync_show_option_checks(window: LecternWindow) -> None:
    """Show the deck's Use Timings / Use Presenter View state on their checkboxes."""
    pres = getattr(window.presentation_view, "presentation", None)
    show = getattr(pres, "show", None)
    if show is None:
        return
    reg = window.action_registry
    reg.set_checked("slideshow_use_timings", bool(show.use_timings))
    reg.set_checked("slideshow_presenter_view", bool(getattr(show, "presenter_view", False)))


def _popup(window: LecternWindow, menu: QMenu) -> None:
    from PySide6.QtGui import QCursor

    menu.exec(QCursor.pos())


def _selected_text_shape(window: LecternWindow) -> Any | None:
    for shape in window.lectern_commands.selected_shapes():
        if getattr(shape, "text", None) is not None or getattr(shape, "type", "") == "text":
            return shape
    window.show_status_message(safe_tr("请先选择一个文本框"))
    return None


def _current_slide(window: LecternWindow) -> int:
    return int(getattr(window.presentation_view.workspace, "current_slide_index", 0) or 0)


def _reselect(window: LecternWindow, shape_id: str) -> None:
    """Select ``shape_id`` again after a command redrew the slide."""
    scene = getattr(window.presentation_view.workspace, "scene", None)
    item = scene.get_shape_item(shape_id) if scene is not None else None
    if item is not None:
        item.setSelected(True)


def set_selected_text_body(window: LecternWindow, **values: Any) -> Any:
    """Run ``lectern.text.set_body`` on the selected text box (anchor / columns)."""
    shape = _selected_text_shape(window)
    if shape is None:
        return None
    params = {"slide": _current_slide(window), "shape_id": shape.id, **values}
    result = window.run_command("lectern.text.set_body", params)
    _reselect(window, shape.id)
    return result


def _format_selected_paragraphs(window: LecternWindow, **values: Any) -> Any:
    shape = _selected_text_shape(window)
    if shape is None:
        return None
    params = {"slide": _current_slide(window), "shape_id": shape.id, **values}
    result = window.run_command("lectern.text.format_paragraph", params)
    _reselect(window, shape.id)
    return result


def _convert_selected_to_smartart(window: LecternWindow, layout: str = "blockList") -> Any:
    shape = _selected_text_shape(window)
    if shape is None:
        return None
    params = {"slide": _current_slide(window), "shape_id": shape.id, "layout": layout}
    return window.run_command("lectern.smartart.convert_text", params)


def _toggle_show_option(window: LecternWindow, name: str) -> Any:
    pres = window.presentation_view.presentation
    current = bool(getattr(pres.show, name, False))
    result = window.run_command("lectern.show.set_options", {name: not current}, refresh=False)
    sync_show_option_checks(window)
    return result


def _add(
    menu: QMenu, label: str, callback: Callable[[], Any], checked: bool | None = None
) -> QAction:
    act = menu.addAction(safe_tr(label))
    if checked is not None:
        act.setCheckable(True)
        act.setChecked(checked)
    act.triggered.connect(lambda _checked=False: callback())
    return act


def _registry_action(menu: QMenu, window: LecternWindow, aid: str) -> None:
    action = window.action_registry.get_action(aid)
    if action is not None and window.action_registry.has_command(aid):
        menu.addAction(action)


def build_align_text_menu(window: LecternWindow) -> QMenu:
    """Home > Paragraph > Align Text: top, middle or bottom of the text box."""
    menu = QMenu(window)
    shape = next(iter(window.lectern_commands.selected_shapes()), None)
    current = getattr(getattr(shape, "text", None), "anchor", None)
    for label, anchor in TEXT_ANCHORS:
        _add(
            menu,
            label,
            lambda a=anchor: set_selected_text_body(window, anchor=a),
            checked=current == anchor,
        )
    return menu


def build_columns_menu(window: LecternWindow) -> QMenu:
    """Home > Paragraph > Columns: one, two or three columns."""
    menu = QMenu(window)
    shape = next(iter(window.lectern_commands.selected_shapes()), None)
    current = getattr(getattr(shape, "text", None), "cols", None)
    for label, count in TEXT_COLUMNS:
        _add(
            menu,
            label,
            lambda n=count: set_selected_text_body(window, columns=n),
            checked=current == count,
        )
    return menu


#: Home > Drawing > Arrange, as PowerPoint 2010 groups it: order, group, then the
#: Align or Distribute submenu. ``None`` is a separator. The commands are the Draw
#: menu's, registered by the classic Drawing toolbar in both toolbar and ribbon mode.
_ARRANGE_ORDER: tuple[str | None, ...] = (
    "bringFront",
    "sendBack",
    "bringForward",
    "sendBackward",
    None,
    "group",
    "ungroup",
    "regroup",
)
_ARRANGE_ALIGN: tuple[str | None, ...] = (
    "draw_align_left",
    "draw_align_center",
    "draw_align_right",
    None,
    "alignTop",
    "alignMiddle",
    "alignBottom",
    None,
    "distributeH",
    "distributeV",
)


def _add_actions(menu: QMenu, window: LecternWindow, ids: tuple[str | None, ...]) -> None:
    reg = window.action_registry
    for aid in ids:
        if aid is None:
            if menu.actions() and not menu.actions()[-1].isSeparator():
                menu.addSeparator()
            continue
        act = reg.get_action(aid)
        if act is not None:
            menu.addAction(act)


#: Line Spacing, as in Quire.
LINE_SPACINGS = (1.0, 1.5, 2.0, 2.5, 3.0)


def build_line_spacing_menu(window: LecternWindow) -> QMenu:
    """Home > Paragraph > Line Spacing: the presets, and the Paragraph dialog."""
    shape = next(iter(window.lectern_commands.selected_shapes()), None)
    paragraphs = shape.text.paragraphs if shape is not None and shape.text is not None else []
    now = (paragraphs[0].props.get("lnSpc") or {}).get("pct", 100.0) if paragraphs else None
    menu = QMenu(window)
    for factor in LINE_SPACINGS:
        checked = now is not None and abs(now - factor * 100) < 0.05
        run = partial(window.set_line_spacing, factor)
        add_choice(menu, f"{factor:.1f}", run, checked=checked)
    menu.addSeparator()
    add_choice(menu, safe_tr("更多(&M)..."), window.lectern_commands.format_paragraph)
    return menu


def build_align_menu(window: LecternWindow) -> QMenu:
    """Drawing Tools > Arrange > Align: align or distribute the selected objects."""
    menu = QMenu(window)
    _add_actions(menu, window, _ARRANGE_ALIGN)
    return menu


def build_arrange_menu(window: LecternWindow) -> QMenu:
    """Home > Drawing > Arrange: order, group, and align or distribute objects."""
    menu = QMenu(window)
    _add_actions(menu, window, _ARRANGE_ORDER)
    menu.addSeparator()
    align = menu.addMenu(safe_tr("对齐或分布(&A)"))
    _add_actions(align, window, _ARRANGE_ALIGN)
    rotate = menu.addMenu(safe_tr("旋转"))
    _add_actions(rotate, window, tuple(item[0] for item in ROTATE_ITEMS))
    return menu


def _open_windows(window: QWidget) -> list[QWidget]:
    from atboffice.core.window_manager import WindowManager
    from atboffice.ui.shell.base_window import BaseOfficeWindow

    # The manager owns windows the app opened; editors built directly
    # (embedding, scripts) are only top-level widgets, so take both.
    candidates = list(WindowManager.get_instance().active_windows)
    app = QApplication.instance()
    if isinstance(app, QApplication):
        candidates += [w for w in app.topLevelWidgets() if isinstance(w, BaseOfficeWindow)]
    candidates.append(window)
    wins: list[QWidget] = []
    for w in candidates:
        if w.isVisible() and w not in wins:
            wins.append(w)
    return sorted(wins, key=lambda w: w.windowTitle().casefold())


def build_switch_windows_menu(window: QWidget) -> QMenu:
    """View > Window > Switch Windows: every open editor, the current one checked."""
    menu = QMenu(window)
    for idx, win in enumerate(_open_windows(window), start=1):
        title = win.windowTitle().replace("[*]", "").strip() or safe_tr("窗口")
        act = menu.addAction(f"&{idx} {title}" if idx < 10 else title)
        act.setCheckable(True)
        act.setChecked(win is window)
        act.triggered.connect(lambda _c=False, w=win: _activate(w))
    return menu


def _activate(win: QWidget) -> None:
    if win.isMinimized():
        win.showNormal()
    win.raise_()
    win.activateWindow()


def arrange_windows(window: QWidget, *, cascade: bool) -> list[QWidget]:
    """View > Window > Arrange All (side by side) or Cascade; returns the windows moved."""
    wins = _open_windows(window)
    screen = window.screen() or QGuiApplication.primaryScreen()
    if screen is None or not wins:
        return []
    area = screen.availableGeometry()
    for win in wins:
        if win.isMaximized() or win.isFullScreen():
            win.showNormal()
    if cascade:
        step = 28
        w = max(320, int(area.width() * 0.7))
        h = max(240, int(area.height() * 0.7))
        for i, win in enumerate(wins):
            offset = (i * step) % max(step, min(area.width() - w, area.height() - h) or step)
            win.setGeometry(area.x() + offset, area.y() + offset, w, h)
    else:
        count = len(wins)
        width = max(1, area.width() // count)
        for i, win in enumerate(wins):
            win.setGeometry(area.x() + i * width, area.y(), width, area.height())
    _activate(window)
    return wins
