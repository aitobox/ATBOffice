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
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.fault_guard import is_alive, safe_single_shot
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.tools.picture_effects import ARTISTIC_EFFECTS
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

#: Quick styles for shapes: (Chinese name, fill, outline, text)
SHAPE_STYLES = (
    ("彩色轮廓 - 蓝色", "#FFFFFF", "#4F81BD", "#000000"),
    ("彩色填充 - 蓝色", "#4F81BD", "#385D8A", "#FFFFFF"),
    ("彩色填充 - 红色", "#C0504D", "#8C3836", "#FFFFFF"),
    ("彩色填充 - 绿色", "#9BBB59", "#71893F", "#FFFFFF"),
    ("彩色填充 - 紫色", "#8064A2", "#5C4776", "#FFFFFF"),
    ("彩色填充 - 橙色", "#F79646", "#B66D31", "#FFFFFF"),
    ("浅色 1 轮廓", "#F2F2F2", "#7F7F7F", "#000000"),
)

_NO_LINE = {"type": "none", "color": ""}
_SOFT = {"blur": 8.0, "dist": 4.0, "alpha": 0.4, "color": "#000000", "angle": 45.0}

#: Quick styles for pictures: (Chinese name, ``lectern.shape.format`` values)
PICTURE_STYLES: tuple[tuple[str, dict[str, Any]], ...] = (
    ("无样式", {"geom": "rect", "line": _NO_LINE, "shadow": {}, "glow": {}}),
    (
        "简单框架，白色",
        {"geom": "rect", "line": {"color": "#FFFFFF", "width": 7.0}, "shadow": _SOFT},
    ),
    ("简单框架，黑色", {"geom": "rect", "line": {"color": "#000000", "width": 6.0}, "shadow": {}}),
    ("矩形投影", {"geom": "rect", "line": _NO_LINE, "shadow": _SOFT}),
    ("圆角矩形", {"geom": "roundRect", "line": _NO_LINE, "shadow": _SOFT}),
    ("柔化椭圆", {"geom": "ellipse", "line": _NO_LINE, "shadow": {}}),
    (
        "椭圆，黑色边框",
        {"geom": "ellipse", "line": {"color": "#000000", "width": 4.0}, "shadow": {}},
    ),
)

#: Shadow and glow choices: (Chinese name, ``lectern.shape.format`` values)
EFFECTS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("无效果", {"shadow": {}, "glow": {}}),
    ("右下斜偏移投影", {"shadow": _SOFT}),
    ("居中投影", {"shadow": {**_SOFT, "dist": 0.0, "blur": 10.0}}),
    ("向下偏移投影", {"shadow": {**_SOFT, "angle": 90.0}}),
    ("蓝色发光", {"glow": {"rad": 8.0, "color": "#4F81BD", "alpha": 0.6}}),
    ("橙色发光", {"glow": {"rad": 8.0, "color": "#F79646", "alpha": 0.6}}),
)

LINE_WEIGHTS = (0.5, 1.0, 1.5, 2.25, 3.0, 4.5, 6.0)

_THEME_COLORS = (
    ("白色", "#FFFFFF"),
    ("黑色", "#000000"),
    ("红色", "#C00000"),
    ("橙色", "#F79646"),
    ("黄色", "#FFC000"),
    ("绿色", "#00B050"),
    ("蓝色", "#0070C0"),
    ("紫色", "#7030A0"),
)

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


def pick_color(window: LecternWindow, start: str = "#000000") -> str | None:
    color = QColorDialog.getColor(QColor(start), window, safe_tr("颜色"))
    return color.name().upper() if color.isValid() else None


def _color_menu(menu: QMenu, window: LecternWindow, apply: Callable[[str], Any]) -> None:
    """Colours to pick from, and More Colors."""
    from PySide6.QtGui import QIcon, QPixmap

    for name, code in _THEME_COLORS:
        act = add_item(menu, name, lambda c=code: apply(c))
        swatch = QPixmap(14, 14)
        swatch.fill(QColor(code))
        act.setIcon(QIcon(swatch))

    def more() -> None:
        color = pick_color(window)
        if color:
            apply(color)

    menu.addSeparator()
    add_item(menu, "其他颜色(&M)...", more)


# -- Picture Tools ---------------------------------------------------------------------


def build_corrections_menu(window: LecternWindow) -> QMenu:
    """Brightness and contrast presets."""
    menu = QMenu(window)

    def correct(brightness: float, contrast: float) -> None:
        shapes = [s for s in window.lectern_commands.selected_shapes() if is_picture(s)]
        if not selected(window, True):
            return
        for shape in shapes:
            shape.brightness, shape.contrast = brightness, contrast
        window.lectern_commands.refresh([s.id for s in shapes])

    for brightness, contrast in (
        (0.0, 0.0),
        (0.2, 0.0),
        (0.4, 0.0),
        (-0.2, 0.0),
        (-0.4, 0.0),
        (0.0, 0.2),
        (0.0, 0.4),
        (0.0, -0.2),
        (0.2, 0.2),
        (-0.2, 0.2),
    ):
        label = safe_tr("亮度: {0}  对比度: {1}").format(f"{brightness:+.0%}", f"{contrast:+.0%}")
        act = menu.addAction(label)
        act.triggered.connect(lambda _c=False, b=brightness, c=contrast: correct(b, c))
    menu.addSeparator()
    add_item(
        menu, "柔化", lambda: run_on(window, "lectern.picture.apply_effect", True, effect="soften")
    )
    return menu


def build_artistic_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    for key, (name, _fn) in ARTISTIC_EFFECTS.items():
        add_item(
            menu,
            name,
            lambda k=key: run_on(window, "lectern.picture.apply_effect", True, effect=k),
        )
    return menu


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


class CompressPicturesDialog(QDialog):
    """Which pictures to compress, and to what resolution."""

    TARGETS = ((220, "打印(220 ppi)(&P)"), (150, "屏幕(150 ppi)(&S)"), (96, "电子邮件(96 ppi)(&E)"))

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.only_selected = QCheckBox(self)
        self.only_selected.setChecked(True)
        self.delete_cropped = QCheckBox(self)
        self.delete_cropped.setChecked(True)
        self.group = QButtonGroup(self)
        root = QVBoxLayout(self)
        root.addWidget(self.only_selected)
        root.addWidget(self.delete_cropped)
        for ppi, _label in self.TARGETS:
            radio = QRadioButton(self)
            self.group.addButton(radio, ppi)
            root.addWidget(radio)
        self.group.button(150).setChecked(True)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("压缩图片"))
        self.only_selected.setText(safe_tr("仅应用于此图片(&A)"))
        self.delete_cropped.setText(safe_tr("删除图片的剪裁区域(&D)"))
        for ppi, label in self.TARGETS:
            self.group.button(ppi).setText(safe_tr(label))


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


def build_picture_styles_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    for name, values in PICTURE_STYLES:
        add_item(menu, name, lambda v=values: run_on(window, "lectern.shape.format", True, **v))
    return menu


def build_border_menu(window: LecternWindow) -> QMenu:
    """Picture Border: colour, none, weight."""
    menu = QMenu(window)

    def line(**change: Any) -> None:
        shape = next(iter(window.lectern_commands.selected_shapes()), None)
        old = shape.line if shape is not None and shape.line.type != "none" else None
        values = {
            "color": old.color if old else "#000000",
            "width": old.width if old else 1.0,
            "dash": old.dash if old and old.dash != "custom" else "solid",
            **change,
        }
        run_on(window, "lectern.shape.format", line=values)

    add_item(menu, "无轮廓(&N)", lambda: run_on(window, "lectern.shape.format", line=_NO_LINE))
    menu.addSeparator()
    _color_menu(menu, window, lambda c: line(color=c))
    weights = menu.addMenu(safe_tr("粗细(&W)"))
    for points in LINE_WEIGHTS:
        act = weights.addAction(safe_tr("{0} 磅").format(f"{points:g}"))
        act.triggered.connect(lambda _c=False, w=points: line(width=w))
    return menu


def build_effects_menu(window: LecternWindow) -> QMenu:
    """Picture Effects: shadow and glow."""
    menu = QMenu(window)
    for name, values in EFFECTS:
        add_item(menu, name, lambda v=values: run_on(window, "lectern.shape.format", **v))
    return menu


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
    menu = QMenu(window)
    for name, fill, line, text in SHAPE_STYLES:
        add_item(
            menu,
            name,
            lambda f=fill, ln=line, t=text: run_on(
                window, "lectern.shape.quick_style", fill=f, line=ln, text=t
            ),
        )
    return menu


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
