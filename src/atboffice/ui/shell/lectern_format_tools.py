# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture Tools, Drawing Tools, Slide Master and Animations controls of Lectern (#812).

Every edit runs a ``lectern.*`` command on the selected shapes, so it is one undo step
and an agent can make the same change.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.fault_guard import is_alive, safe_single_shot
from atboffice.core.i18n import safe_tr
from atboffice.drawing.object_styles import (
    EFFECTS,
    PICTURE_STYLES,
    PictureStyle,
    ShapeStyle,
    effect_of,
)
from atboffice.modules.presentation.tools.picture_effects import effects_of
from atboffice.ui.components import object_menus
from atboffice.ui.components.object_menus import (
    NONE,
    ROTATE_ITEMS,
    CompressPicturesDialog,
    ObjectLook,
)
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.lectern_deck_tools import (
    add_item,
    current_slide,
    register,
    register_menu,
    workspace,
)
from atboffice.ui.styles.luna_2003 import ui_font_style

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow

logger = logging.getLogger(__name__)

PT_PER_CM = 72.0 / 2.54

#: Theme fonts: heading and body face.
THEME_FONTS = (
    ("Office", "Calibri", "Calibri"),
    ("Arial", "Arial", "Arial"),
    ("Cambria - Calibri", "Cambria", "Calibri"),
    ("Georgia - Verdana", "Georgia", "Verdana"),
    ("Times New Roman - Arial", "Times New Roman", "Arial"),
    ("微软雅黑", "微软雅黑", "微软雅黑"),
    ("宋体 - 黑体", "黑体", "宋体"),
)


# -- the selection ---------------------------------------------------------------------


def is_picture(shape: Any) -> bool:
    item = shape.media_item
    return shape.type in ("image", "picture") and not (
        item is not None and (item.is_audio or item.is_video)
    )


def selected(window: LecternWindow, pictures: bool = False) -> list[str]:
    """Ids of the selected shapes, or only of the pictures among them; says so when none."""
    shapes = window.lectern_commands.selected_shapes()
    ids = [s.id for s in shapes if not pictures or is_picture(s)]
    if not ids:
        window.show_status_message(
            safe_tr("请先选择一张图片" if pictures else "请先选择要设置格式的对象")
        )
    return ids


def reselect(window: LecternWindow, ids: list[str]) -> None:
    scene = workspace(window).scene
    for sid in ids:
        item = scene.get_shape_item(sid)
        if item is not None and item.isVisible():
            item.setSelected(True)


def run_on(window: LecternWindow, command: str, pictures: bool = False, **values: Any) -> Any:
    """Run ``command`` on the selected shapes and keep them selected."""
    ids = selected(window, pictures)
    if not ids:
        return None
    params = {"slide": current_slide(window), "shape_ids": ids, **values}
    result = window.run_command(command, params)
    reselect(window, ids)
    return result


def look_of(window: LecternWindow) -> ObjectLook:
    """What the first selected shape looks like, for the checks in the Format menus."""
    shape = next(iter(window.lectern_commands.selected_shapes()), None)
    if shape is None:
        return ObjectLook()
    picture = is_picture(shape)
    fill, line = shape.fill, shape.line
    return ObjectLook(
        fill=None if fill is None else fill.color if fill.type == "solid" else _none(fill.type),
        line=None if line is None else NONE if line.type == "none" else line.color,
        line_width=getattr(line, "width", None),
        line_dash=getattr(line, "dash", None),
        effect=effect_of(shape.shadow, shape.glow),
        brightness=shape.brightness if picture else None,
        contrast=shape.contrast if picture else None,
        artistic=(effects_of(window.presentation, shape)["effect"] or NONE) if picture else None,
    )


def _none(fill_type: str) -> str | None:
    return NONE if fill_type == "none" else None


def _color_menu(menu: QMenu, window: LecternWindow, apply: Callable[[str], Any]) -> None:
    """Colours to pick from, and More Colors."""
    object_menus.add_colors(menu, window, apply)


# -- Picture Tools ---------------------------------------------------------------------


def build_corrections_menu(window: LecternWindow) -> QMenu:
    """Brightness and contrast presets."""

    def apply(brightness: float, contrast: float) -> Any:
        values = {"brightness": brightness, "contrast": contrast}
        return run_on(window, "lectern.picture.correct", True, **values)

    return object_menus.corrections_menu(
        window, look_of(window), apply, window.lectern_commands.format_object
    )


def build_artistic_menu(window: LecternWindow) -> QMenu:
    return object_menus.artistic_menu(
        window,
        look_of(window),
        lambda key: run_on(window, "lectern.picture.apply_effect", True, effect=key),
    )


def change_picture(window: LecternWindow, path: str | None = None) -> Any:
    ids = selected(window, True)
    if not ids:
        return None
    if path is None:
        path, _ = QFileDialog.getOpenFileName(
            window,
            safe_tr("更改图片"),
            "",
            safe_tr("图片文件") + " (*.png *.jpg *.jpeg *.gif *.bmp *.svg *.webp *.tif *.tiff)",
        )
    if not path:
        return None
    params = {"slide": current_slide(window), "shape_id": ids[0], "path": path}
    result = window.run_command("lectern.picture.change", params)
    reselect(window, ids[:1])
    return result


def compress_pictures(window: LecternWindow) -> Any:
    ids = selected(window, True)
    if not ids:
        return None
    dialog = CompressPicturesDialog(window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    params = {
        "slide": current_slide(window),
        "shape_ids": ids if dialog.only_selected.isChecked() else [],
        "ppi": dialog.group.checkedId(),
        "delete_cropped": dialog.delete_cropped.isChecked(),
    }
    result = window.run_command("lectern.picture.compress", params)
    reselect(window, ids)
    if result is not None and result.ok:
        saved = int(result.data["saved_bytes"])
        window.show_status_message(
            safe_tr("图片已压缩，节省 {0} KB").format(saved // 1024)
            if saved
            else safe_tr("图片已经足够小，没有更改")
        )
    return result


def _effect_values(key: str) -> dict[str, Any]:
    _label, shadow, glow = EFFECTS[key]
    return {"shadow": dict(shadow or {}), "glow": dict(glow or {})}


def build_picture_styles_menu(window: LecternWindow) -> QMenu:
    def apply(style: PictureStyle) -> Any:
        values: dict[str, Any] = {"geom": style.geom, "line_color": style.line}
        if style.line != NONE:
            values |= {"line_width": style.width, "line_dash": "solid"}
        values |= _effect_values(style.effect)
        return run_on(window, "lectern.shape.format", True, **values)

    geometries = {style.geom for style in PICTURE_STYLES}
    return object_menus.picture_styles_menu(window, apply, geometries)


def build_fill_menu(window: LecternWindow) -> QMenu:
    """Shape Fill."""

    def apply(color: str) -> Any:
        fill = {"type": "none"} if color == NONE else {"type": "solid", "color": color}
        return run_on(window, "lectern.shape.set_fill", fill=fill)

    return object_menus.fill_menu(window, look_of(window), apply)


def build_border_menu(window: LecternWindow) -> QMenu:
    """Shape Outline and Picture Border: colour, weight and dashes."""

    def apply(line: str | None = None, **values: Any) -> Any:
        if line is not None:
            values["line_color"] = line
        return run_on(window, "lectern.shape.format", **values)

    return object_menus.outline_menu(window, look_of(window), apply)


def build_effects_menu(window: LecternWindow) -> QMenu:
    """Shape Effects and Picture Effects: shadow and glow."""
    return object_menus.effects_menu(
        window,
        look_of(window),
        lambda key: run_on(window, "lectern.shape.format", **_effect_values(key)),
    )


def turn(window: LecternWindow, how: int | str) -> Any:
    """Turn the selected shapes ``how`` degrees, or flip them ("h" / "v")."""
    change: dict[str, Any] = (
        {"by": how}
        if isinstance(how, int)
        else {"flip": "horizontal" if how == "h" else "vertical"}
    )
    return run_on(window, "lectern.shape.turn", **change)


def build_rotate_menu(window: LecternWindow) -> QMenu:
    """Arrange > Rotate."""
    ids = (*(item[0] for item in ROTATE_ITEMS), None, "sizeAndPosition")
    return object_menus.action_menu(window, window.action_registry, ids)


def build_picture_layout_menu(window: LecternWindow) -> QMenu:
    """Picture Layout: the picture with a caption."""
    menu = QMenu(window)
    for name, layout in (
        ("图片下方标题", "below"),
        ("图片上叠加标题", "overlay"),
        ("图片右侧文字", "right"),
    ):
        add_item(
            menu, name, lambda k=layout: run_on(window, "lectern.picture.caption", True, layout=k)
        )
    return menu


# -- Drawing Tools ---------------------------------------------------------------------


def build_shape_styles_menu(window: LecternWindow) -> QMenu:
    def apply(style: ShapeStyle) -> Any:
        values = {"fill": style.fill, "line": style.line, "text": style.text}
        return run_on(window, "lectern.shape.quick_style", **values)

    return object_menus.shape_styles_menu(window, look_of(window), apply)


def _text(window: LecternWindow, **values: Any) -> Any:
    return run_on(window, "lectern.text.set_effects", **values)


def build_text_fill_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    _color_menu(menu, window, lambda c: _text(window, fill=c))
    return menu


def build_text_outline_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    add_item(menu, "无轮廓(&N)", lambda: _text(window, outline={}))
    menu.addSeparator()
    _color_menu(menu, window, lambda c: _text(window, outline={"w": 1.0, "color": c}))
    return menu


def build_text_effects_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    add_item(menu, "无阴影", lambda: _text(window, shadow=False))
    add_item(menu, "阴影", lambda: _text(window, shadow=True))
    return menu


def size_and_position(window: LecternWindow) -> None:
    """Format Shape, opened on its Size page."""
    from atboffice.modules.presentation.dialogs.format_shape import FormatShapeDialog

    if not selected(window):
        return
    shapes = window.lectern_commands.selected_shapes()
    dialog = FormatShapeDialog(shapes, parent=window, presentation=window.presentation)
    dialog.tab_widget.setCurrentWidget(dialog.size_tab)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        window.lectern_commands.refresh([s.id for s in shapes])


def size_box(window: LecternWindow, which: str) -> Callable[[QWidget], QWidget]:
    """A Shape Height / Shape Width box in centimetres that follows the selection."""

    def build(parent: QWidget) -> QWidget:
        spin = QDoubleSpinBox(parent)
        spin.setObjectName(f"Lectern_Shape{'Height' if which == 'h' else 'Width'}Spin")
        spin.setRange(0.0, 142.24)
        spin.setDecimals(2)
        spin.setSingleStep(0.1)
        spin.setKeyboardTracking(False)
        spin.setFont(ui_font_style("subheadline"))
        spin.setFixedHeight(26)
        label = safe_tr("高度" if which == "h" else "宽度")
        spin.setPrefix(label + " ")
        spin.setSuffix(" " + safe_tr("厘米"))
        spin.setAccessibleName(label)
        spin.setToolTip(safe_tr("形状高度" if which == "h" else "形状宽度"))

        def sync() -> None:
            if not is_alive(spin) or not is_alive(window) or not is_alive(workspace(window).scene):
                return
            shapes = window.lectern_commands.selected_shapes()
            spin.blockSignals(True)
            spin.setEnabled(bool(shapes))
            if shapes:
                spin.setValue(getattr(shapes[0], which) / PT_PER_CM)
            spin.blockSignals(False)

        def apply(cm: float) -> None:
            shapes = window.lectern_commands.selected_shapes()
            points = round(cm * PT_PER_CM, 2)
            if points <= 0:
                sync()
                return
            for shape in shapes:
                values = {which: points}
                old = getattr(shape, which)
                if shape.lock_aspect or (shape.lock_aspect is None and is_picture(shape)):
                    other = "w" if which == "h" else "h"
                    values[other] = (
                        round(getattr(shape, other) * points / old, 2) if old else points
                    )
                window.run_command(
                    "lectern.shape.resize",
                    {"slide": current_slide(window), "shape_id": shape.id, **values},
                )
            reselect(window, [s.id for s in shapes])

        spin.valueChanged.connect(apply)
        scene = workspace(window).scene
        scene.selectionChanged.connect(sync)
        scene.contentEdited.connect(sync)
        sync()
        return spin

    return build


class SelectionPane(QDialog):
    """The slide's objects, topmost first: select, show or hide, rename and reorder them."""

    def __init__(self, window: LecternWindow) -> None:
        super().__init__(window, Qt.WindowType.Tool)
        self.window_ = window
        self.list = QListWidget(self)
        self.list.setEditTriggers(QListWidget.EditTrigger.NoEditTriggers)
        self.btn_up, self.btn_down = QPushButton(self), QPushButton(self)
        self.btn_show, self.btn_hide = QPushButton(self), QPushButton(self)
        self.btn_rename = QPushButton(self)
        rows = (
            (self.btn_show, self.btn_hide),
            (self.btn_up, self.btn_down, self.btn_rename),
        )
        root = QVBoxLayout(self)
        root.addWidget(self.list)
        for buttons in rows:
            box = QHBoxLayout()
            for button in buttons:
                box.addWidget(button)
            root.addLayout(box)
        self.btn_up.clicked.connect(lambda: self.reorder("forward"))
        self.btn_down.clicked.connect(lambda: self.reorder("backward"))
        self.btn_show.clicked.connect(lambda: self.set_all_visible(True))
        self.btn_hide.clicked.connect(lambda: self.set_all_visible(False))
        self.btn_rename.clicked.connect(self.rename)
        self.list.currentItemChanged.connect(lambda now, _old: self._select(now))
        self.list.itemChanged.connect(self._on_checked)
        self.list.itemDoubleClicked.connect(lambda _i: self.rename())
        ws = workspace(window)
        ws.slide_changed.connect(lambda _i: self.refresh())
        ws.content_edited.connect(lambda _k: self.refresh())
        window.presentation_view.presentation_loaded.connect(lambda _p: self.refresh())
        ws.scene.selectionChanged.connect(self._follow_selection)
        self.resize(260, 340)
        self.retranslate_ui()
        self.refresh()

    def shapes(self) -> list[Any]:
        slides = self.window_.presentation.slides
        index = current_slide(self.window_)
        return list(reversed(slides[index].shapes)) if index < len(slides) else []

    def current_id(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    def refresh(self, keep: str | None = None) -> None:
        if not is_alive(self):
            return
        keep = keep or self.current_id()
        self.list.blockSignals(True)
        self.list.clear()
        for shape in self.shapes():
            item = QListWidgetItem(shape.name or shape.id, self.list)
            item.setData(Qt.ItemDataRole.UserRole, shape.id)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            state = Qt.CheckState.Unchecked if shape.hidden else Qt.CheckState.Checked
            item.setCheckState(state)
            if shape.id == keep:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)

    def _follow_selection(self) -> None:
        if not is_alive(self) or not is_alive(workspace(self.window_).scene):
            return
        ids = [s.id for s in self.window_.lectern_commands.selected_shapes()]
        for row in range(self.list.count()):
            if ids and self.list.item(row).data(Qt.ItemDataRole.UserRole) == ids[0]:
                self.list.blockSignals(True)
                self.list.setCurrentRow(row)
                self.list.blockSignals(False)
                return

    def _select(self, item: QListWidgetItem | None) -> None:
        if item is not None:
            workspace(self.window_).scene.clearSelection()
            reselect(self.window_, [item.data(Qt.ItemDataRole.UserRole)])

    def _format(self, ids: list[str], **values: Any) -> None:
        if ids:
            params = {"slide": current_slide(self.window_), "shape_ids": ids, **values}
            self.window_.run_command("lectern.shape.format", params)
            self.refresh()

    def _on_checked(self, item: QListWidgetItem) -> None:
        hidden = item.checkState() == Qt.CheckState.Unchecked
        self._format([item.data(Qt.ItemDataRole.UserRole)], hidden=hidden)

    def set_all_visible(self, visible: bool) -> None:
        self._format([s.id for s in self.shapes()], hidden=not visible)

    def reorder(self, where: str) -> None:
        sid = self.current_id()
        if sid:
            params = {"slide": current_slide(self.window_), "shape_ids": [sid], "where": where}
            self.window_.run_command("lectern.shape.set_z_order", params)
            self.refresh(sid)

    def rename(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        name, ok = QInputDialog.getText(
            self, safe_tr("重命名"), safe_tr("名称(&N):"), text=item.text()
        )
        if ok and name.strip() and name.strip() != item.text():
            self._format([item.data(Qt.ItemDataRole.UserRole)], name=name.strip())

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("选择和可见性"))
        self.btn_up.setText(safe_tr("上移"))
        self.btn_down.setText(safe_tr("下移"))
        self.btn_show.setText(safe_tr("全部显示"))
        self.btn_hide.setText(safe_tr("全部隐藏"))
        self.btn_rename.setText(safe_tr("重命名"))


def show_selection_pane(window: LecternWindow) -> SelectionPane:
    pane = getattr(window, "_selection_pane", None)
    if pane is None or not is_alive(pane):
        pane = SelectionPane(window)
        window._selection_pane = pane
    pane.refresh()
    pane.show()
    pane.raise_()
    return pane


# -- Slide Master ----------------------------------------------------------------------


def build_theme_fonts_menu(window: LecternWindow) -> QMenu:
    """The heading and body face of the current design."""
    menu = QMenu(window)
    pres = window.presentation
    index = current_slide(window)
    design = pres.get_design_for_slide(pres.slides[index] if pres.slides else None)
    used = (design.fonts.get("major"), design.fonts.get("minor"))
    for name, major, minor in THEME_FONTS:
        add_item(
            menu,
            name,
            lambda a=major, b=minor: window.run_command(
                "lectern.design.set_fonts", {"major": a, "minor": b, "slide": index}
            ),
            checked=used == (major, minor),
        )
    return menu


def _run_on_layouts(window: LecternWindow, name: str, params: dict[str, Any]) -> Any:
    """Run a ``lectern.layout`` command with what is on the master canvas saved first."""
    workspace(window).master_view.commit()
    return window.run_command(name, params)


def _show_master(window: LecternWindow, design_id: str, kind: str) -> None:
    ws = workspace(window)
    ws.master_view.show_master(design_id, kind)


def insert_layout(window: LecternWindow) -> Any:
    """Insert Layout: a new layout with a title, shown for editing."""
    ws = workspace(window)
    if ws.view_mode != "master":
        window.set_view_mode("master")
    design_id = ws.master_view.active_design_id
    result = _run_on_layouts(window, "lectern.layout.add", {"design_id": design_id})
    if result is not None and result.ok:
        _show_master(window, design_id, result.data["layout"])
        window.show_status_message(safe_tr("已插入版式"))
    return result


#: Insert Placeholder: (Chinese name, placeholder type, vertical text)
_PLACEHOLDERS = (
    ("内容对象", "obj", False),
    ("内容对象(竖排)", "obj", True),
    ("文本", "body", False),
    ("文本(竖排)", "body", True),
    ("图片", "pic", False),
    ("图表", "chart", False),
    ("表格", "tbl", False),
)


def insert_placeholder(window: LecternWindow, ph_type: str, vertical: bool = False) -> Any:
    """Add a placeholder to the layout being edited and select it."""
    ws = workspace(window)
    layout = ws.master_view.selected_layout() if ws.view_mode == "master" else None
    if layout is None:
        window.show_status_message(safe_tr("请先选择或插入一个自定义版式"))
        return None
    params = {"layout": layout.key, "type": ph_type, "vertical": vertical}
    result = _run_on_layouts(window, "lectern.layout.add_placeholder", params)
    if result is not None and result.ok:
        reselect(window, [f"mph-{ph_type}-{result.data['placeholder']['idx']}"])
    return result


def build_placeholder_menu(window: LecternWindow) -> QMenu:
    """Content, text, picture, chart and table placeholders for the current layout."""
    menu = QMenu(window)
    ws = workspace(window)
    enabled = ws.view_mode == "master" and ws.master_view.selected_layout() is not None
    for name, ph_type, vertical in _PLACEHOLDERS:
        add_item(
            menu,
            name,
            lambda t=ph_type, v=vertical: insert_placeholder(window, t, v),
            enabled=enabled,
        )
    return menu


def rename_layout(window: LecternWindow) -> Any:
    layout = workspace(window).master_view.selected_layout()
    if layout is None:
        return None
    name, ok = QInputDialog.getText(
        window, safe_tr("重命名版式"), safe_tr("版式名称(&L):"), text=layout.name
    )
    if not ok or not name.strip() or name.strip() == layout.name:
        return None
    params = {"layout": layout.key, "name": name.strip()}
    return _run_on_layouts(window, "lectern.layout.rename", params)


def delete_layout(window: LecternWindow) -> Any:
    layout = workspace(window).master_view.selected_layout()
    if layout is None:
        return None
    result = _run_on_layouts(window, "lectern.layout.delete", {"layout": layout.key})
    if result is not None and result.ok:
        window.show_status_message(safe_tr("已删除版式"))
    return result


# -- Animations ------------------------------------------------------------------------

_CLASSES = (("进入", "entr"), ("强调", "emph"), ("退出", "exit"), ("动作路径", "path"))
_PER_MENU = 14


def active_animation(window: LecternWindow) -> Any | None:
    """The selected shape's last effect, else the slide's last one."""
    slides = window.presentation.slides
    index = current_slide(window)
    if index >= len(slides):
        return None
    ids = {s.id for s in window.lectern_commands.selected_shapes()}
    effects = slides[index].animations
    return next((a for a in reversed(effects) if a.sid in ids), None)


def add_animation(window: LecternWindow, cls: str, eff: str) -> None:
    from atboffice.modules.presentation.slideshow.animations import default_dir

    ids = selected(window)
    for sid in ids:
        params = {
            "slide": current_slide(window),
            "shape_id": sid,
            "cls": cls,
            "eff": eff,
            "dir": default_dir(cls, eff),
        }
        window.run_command("lectern.animation.add", params)
    reselect(window, ids)


def build_add_animation_menu(window: LecternWindow) -> QMenu:
    from atboffice.modules.presentation.slideshow.animations import list_effects

    menu = QMenu(window)
    enabled = bool(window.lectern_commands.selected_shapes())
    for name, cls in _CLASSES:
        sub = menu.addMenu(safe_tr(name))
        sub.setEnabled(enabled)
        for effect in list_effects(cls)[:_PER_MENU]:
            add_item(sub, effect.name, lambda c=cls, e=effect.key: add_animation(window, c, e))
    return menu


def _update(window: LecternWindow, values: dict[str, Any], index: int | None = None) -> Any:
    anim = active_animation(window)
    if anim is None:
        window.show_status_message(safe_tr("请先选择带有动画的对象"))
        return None
    params: dict[str, Any] = {
        "slide": current_slide(window),
        "animation_id": anim.id,
        "values": values,
    }
    if index is not None:
        params["index"] = index
    sid = anim.sid
    result = window.run_command("lectern.animation.update", params)
    reselect(window, [sid])
    return result


def move_animation(window: LecternWindow, delta: int) -> Any:
    """Reorder Animation: move the selected object's effect earlier or later."""
    anim = active_animation(window)
    if anim is None:
        return _update(window, {})
    order = window.presentation.slides[current_slide(window)].animations
    at = order.index(anim) + delta
    return _update(window, {}, at) if 0 <= at < len(order) else None


def build_trigger_menu(window: LecternWindow) -> QMenu:
    """Trigger: start the effect by clicking a shape instead of in turn."""
    menu = QMenu(window)
    anim = active_animation(window)
    used = anim.trigger_sid if anim is not None else None
    add_item(
        menu,
        "无(按顺序播放)",
        lambda: _update(window, {"trigger_sid": None}),
        checked=used is None,
        enabled=anim is not None,
    )
    sub = menu.addMenu(safe_tr("单击以下对象时"))
    sub.setEnabled(anim is not None)
    slides = window.presentation.slides
    for shape in slides[current_slide(window)].shapes if slides else []:
        act = sub.addAction((shape.name or shape.id).replace("&", "&&"))
        act.setCheckable(True)
        act.setChecked(shape.id == used)
        act.triggered.connect(lambda _c=False, s=shape.id: _update(window, {"trigger_sid": s}))
    return menu


_COPIED = ("cls", "eff", "dir", "start", "dur", "delay", "by", "repeat", "amount")


class AnimationPainter:
    """Copies the effects of the selected object to the next one selected."""

    def __init__(self, window: LecternWindow) -> None:
        self.window = window
        self.effects: list[dict[str, Any]] = []
        self.source = ""
        workspace(window).scene.selectionChanged.connect(self._on_selection)

    def toggle(self) -> None:
        if self.effects:
            self.stop()
            return
        shapes = self.window.lectern_commands.selected_shapes()
        slides = self.window.presentation.slides
        effects = slides[current_slide(self.window)].animations if slides else []
        if shapes:
            self.source = shapes[0].id
            self.effects = [
                {k: getattr(a, k) for k in _COPIED} for a in effects if a.sid == self.source
            ]
        if not self.effects:
            self.window.show_status_message(safe_tr("请先选择带有动画的对象"))
        self._show()

    def stop(self) -> None:
        self.effects = []
        self._show()

    def _show(self) -> None:
        self.window.action_registry.set_checked("animationPainter", bool(self.effects))

    def _on_selection(self) -> None:
        if not self.effects or not is_alive(self.window):
            return
        shapes = self.window.lectern_commands.selected_shapes()
        if not shapes or shapes[0].id == self.source:
            return
        effects, target = self.effects, shapes[0].id
        self.stop()
        slide = current_slide(self.window)
        # Commands redraw the slide, which must wait until Qt has finished selecting.
        safe_single_shot(0, self.window, lambda: self._paste(slide, target, effects))

    def _paste(self, slide: int, target: str, effects: list[dict[str, Any]]) -> None:
        for values in effects:
            basic = {k: values[k] for k in ("cls", "eff", "dir", "start", "dur", "delay")}
            result = self.window.run_command(
                "lectern.animation.add", {"slide": slide, "shape_id": target, **basic}
            )
            if result is not None and result.ok:
                rest = {k: values[k] for k in ("by", "repeat", "amount")}
                self.window.run_command(
                    "lectern.animation.update",
                    {"slide": slide, "animation_id": result.data["animation_id"], "values": rest},
                )
        reselect(self.window, [target])


# -- registration ----------------------------------------------------------------------


def install_format_tools(window: LecternWindow) -> None:
    """Register the commands above on ``window``."""
    register(
        window,
        "picRemoveBackground",
        "删除背景",
        lambda: run_on(window, "lectern.picture.apply_effect", True, effect="remove_background"),
        tip="自动删除图片中不需要的背景部分",
    )
    register(
        window,
        "picCompress",
        "压缩图片",
        lambda: compress_pictures(window),
        tip="压缩文档中的图片以减小其尺寸",
    )
    register(
        window,
        "picChange",
        "更改图片",
        lambda: change_picture(window),
        tip="更改为其他图片，但保留当前图片的格式和大小",
    )
    for aid, label, build in (
        ("picCorrections", "更正", build_corrections_menu),
        ("picArtistic", "艺术效果", build_artistic_menu),
        ("picQuickStyles", "快速样式", build_picture_styles_menu),
        ("picBorder", "图片边框", build_border_menu),
        ("shapeFill", "形状填充", build_fill_menu),
        ("shapeOutline", "形状轮廓", build_border_menu),
        ("shapeEffects", "形状效果", build_effects_menu),
        ("objectRotate", "旋转", build_rotate_menu),
        ("picEffects", "图片效果", build_effects_menu),
        ("picLayout", "图片版式", build_picture_layout_menu),
        ("shapeQuickStyles", "快速样式", build_shape_styles_menu),
        ("textFill", "文本填充", build_text_fill_menu),
        ("textOutline", "文本轮廓", build_text_outline_menu),
        ("textEffects", "文本效果", build_text_effects_menu),
        ("themeFonts", "字体", build_theme_fonts_menu),
        ("insertPlaceholder", "插入占位符", build_placeholder_menu),
        ("animAdd", "添加动画", build_add_animation_menu),
        ("animTrigger", "触发", build_trigger_menu),
    ):
        register_menu(window, aid, label, build)
    register(
        window,
        "selectionPane",
        "选择窗格...",
        lambda: show_selection_pane(window),
        tip="显示选择窗格，帮助选择单个对象并更改其顺序和可见性",
    )
    register(
        window,
        "sizeAndPosition",
        "大小和位置...",
        lambda: size_and_position(window),
        tip="设置所选对象的大小、旋转和位置",
    )
    register(
        window,
        "slideColorSchemes",
        "颜色",
        window.open_color_schemes_pane,
        tip="更改当前主题的颜色",
    )
    register(
        window,
        "insertLayout",
        "插入版式",
        lambda: insert_layout(window),
        tip="在幻灯片母版中添加自定义版式",
    )
    for aid, label, icon, how in ROTATE_ITEMS:
        register(window, aid, label, lambda h=how: turn(window, h), icon=get_office_icon(icon))
    painter = AnimationPainter(window)
    window.animation_painter = painter
    register(
        window,
        "animationPainter",
        "动画刷",
        painter.toggle,
        tip="复制一个对象的动画，并将其应用到另一个对象",
        checkable=True,
        icon=get_office_icon("painter"),
    )
    register(
        window,
        "animMoveEarlier",
        "向前移动",
        lambda: move_animation(window, -1),
        tip="提前播放此动画",
    )
    register(
        window, "animMoveLater", "向后移动", lambda: move_animation(window, 1), tip="推迟播放此动画"
    )
