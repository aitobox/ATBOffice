# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Page Color, theme Effects, the Selection Pane, Group and Insert > Object (#871)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QDialog, QMenu

from atboffice.core.action_registry import ActionSpec
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.models.theme_effects import THEME_EFFECTS
from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.io.object_parts import THEME_EFFECTS_KEY
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.ui.icons import get_office_icon
from atboffice.ui.panes.quire_selection_pane import show_selection_pane

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

#: Page Color menu: label, colour.
PAGE_COLORS: tuple[tuple[str, str], ...] = (
    ("白色", "#FFFFFF"),
    ("浅灰色", "#D9D9D9"),
    ("浅黄色", "#FFFFCC"),
    ("浅绿色", "#CCFFCC"),
    ("浅蓝色", "#DEEAF6"),
    ("玫瑰红", "#FF99CC"),
)


def add_item(
    menu: QMenu,
    label: str,
    run: Callable[[], Any],
    *,
    checked: bool | None = None,
    enabled: bool = True,
    color: str | None = None,
) -> None:
    """Add an entry; ``label`` is Chinese source text, ``color`` a swatch before it."""
    act = menu.addAction(safe_tr(label))
    if color is not None:
        act.setIcon(get_office_icon("fillColor", swatch_color=color))
    if checked is not None:
        act.setCheckable(True)
        act.setChecked(checked)
    act.setEnabled(enabled)
    act.triggered.connect(lambda _c=False: run())


def choose_color(window: QuireWindow, start: str, title: str) -> str | None:
    """Ask for a colour; ``#RRGGBB`` or None when cancelled."""
    chosen = QColorDialog.getColor(QColor(start), window, safe_tr(title))
    return chosen.name().upper() if chosen.isValid() else None


# -- page background and theme effects -------------------------------------------------


def set_page_color(window: QuireWindow, color: str) -> Any:
    return window.run_command("quire.page.set_color", {"color": color})


def _page_color(window: QuireWindow) -> str | None:
    fill = window.writer_view.canvas_view.doc.background
    return str(fill.color).upper() if getattr(fill, "kind", "") == "solid" else None


def pick_page_color(window: QuireWindow) -> Any:
    color = choose_color(window, _page_color(window) or "#FFFFFF", "页面颜色")
    return set_page_color(window, color) if color is not None else None


def page_color_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        now = _page_color(window)
        for label, color in PAGE_COLORS:
            add_item(
                menu,
                label,
                lambda c=color: set_page_color(window, c),
                checked=now == color,
                color=color,
            )
        menu.addSeparator()
        none = window.writer_view.canvas_view.doc.background is None
        add_item(menu, "无颜色", lambda: set_page_color(window, "none"), checked=none)
        add_item(menu, "其他颜色...", lambda: pick_page_color(window))
        return menu

    return build


def theme_effects_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        now = window.writer_view.canvas_view.doc.settings.get(THEME_EFFECTS_KEY)
        for key, (label, _styles) in THEME_EFFECTS.items():
            add_item(
                menu,
                label,
                lambda k=key: window.run_command("quire.theme.set_effects", {"effects": k}),
                checked=now == key,
            )
        return menu

    return build


# -- grouping ----------------------------------------------------------------------------


def selected_objects(window: QuireWindow) -> list[int]:
    """The selected drawing objects, by the numbers ``quire.object`` commands use."""
    canvas = window.writer_view.canvas_view
    chosen = {id(item) for item in canvas.selected_floats()}
    return [i for i, (_p, item) in enumerate(anchored_objects(canvas.doc)) if id(item) in chosen]


def select_objects(window: QuireWindow, numbers: list[int]) -> None:
    canvas = window.writer_view.canvas_view
    found = [item for _p, item in anchored_objects(canvas.doc)]
    boxes = [(canvas._object_box(found[n]), found[n]) for n in numbers if n < len(found)]
    canvas._select_many([(box[0], item) for box, item in boxes if box is not None])


def _regroup(window: QuireWindow, command: str) -> Any:
    numbers = selected_objects(window)
    if not numbers:
        window.show_status_message(safe_tr("请先在文档中选择图片或图形对象"))
        return None
    result = window.run_command(command, {"objects": numbers})
    if result is not None and result.ok:
        data = result.data
        select_objects(window, data.get("objects") or [data["object"]])
    return result


def group_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        chosen = window.writer_view.canvas_view.selected_floats()
        groups = [i for i in chosen if isinstance(i, ShapeItem) and i.children]
        menu = QMenu(window)
        for aid, enabled in (("groupObjects", len(chosen) > 1), ("ungroupObjects", bool(groups))):
            action = window.action_registry.get_action(aid)
            if action is not None:
                action.setEnabled(enabled)
                menu.addAction(action)
        # A disabled entry must not keep the command from running once objects are selected.
        menu.aboutToHide.connect(
            lambda: [
                window.action_registry.set_enabled(a, True)
                for a in ("groupObjects", "ungroupObjects")
            ]
        )
        return menu

    return build


# -- objects -----------------------------------------------------------------------------


def insert_object(window: QuireWindow) -> Any:
    """Ask for an Office file and put it at the caret, embedded or linked."""
    from atboffice.modules.writer.dialogs.insert_object import DocumentObjectDialog

    dialog = DocumentObjectDialog(window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return window.run_command("quire.object.insert", {"path": dialog.path(), "link": dialog.link()})


# -- registration --------------------------------------------------------------------------


def register(
    window: QuireWindow, aid: str, label: str, handler: Callable[[], Any], icon: str, **spec: Any
) -> None:
    reg = window.action_registry
    if reg.get_spec(aid) is None:
        reg.register_action(
            ActionSpec(id=aid, label=label, icon=get_office_icon(icon), **spec), parent=window
        )
    reg.set_handler(aid, handler)


def popup(window: QuireWindow, build: Callable[[], QMenu]) -> None:
    from PySide6.QtGui import QCursor

    build().exec(QCursor.pos())


def install_layout_tools(window: QuireWindow) -> None:
    """Register the commands above on ``window``."""
    for aid, label, menu, icon, tip in (
        ("pageColor", "页面颜色", page_color_menu, "fillColor", "选择页面的背景颜色"),
        ("themeEffects", "效果", theme_effects_menu, "shadowStyle", "更改当前主题的效果"),
        ("objectGroup", "组合", group_menu, "group", "将对象组合到一起，以便将其作为单个对象处理"),
    ):
        register(
            window,
            aid,
            label,
            lambda m=menu: popup(window, m(window)),
            icon,
            tip=tip,
            is_drop=True,
        )
    register(
        window, "groupObjects", "组合", lambda: _regroup(window, "quire.object.group"), "group"
    )
    register(
        window,
        "ungroupObjects",
        "取消组合",
        lambda: _regroup(window, "quire.object.ungroup"),
        "ungroup",
    )
    register(
        window,
        "selectionPane",
        "选择窗格...",
        lambda: show_selection_pane(window),
        "taskpane",
        tip="显示选择窗格，以便选择、显示或隐藏各个对象",
    )
    register(
        window,
        "insertObject",
        "对象...",
        lambda: insert_object(window),
        "object",
        tip="在文档中嵌入或链接 Office 文档",
    )
