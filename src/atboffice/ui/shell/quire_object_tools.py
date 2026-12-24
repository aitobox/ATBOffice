# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture Tools and Drawing Tools > Format: styles, size and pictures (#872)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QLineEdit, QMenu, QWidget

from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.tools.picture_effects import ARTISTIC_EFFECTS
from atboffice.modules.writer.commands.object_format import DASHES, OBJECT_EFFECTS, is_picture
from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.dialogs.table_options import PT_PER_CM
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.picture_style import picture_effects
from atboffice.modules.writer.models.text_links import chain_of, is_empty
from atboffice.modules.writer.views.canvas_object_commands import selected_float_or_hint
from atboffice.ui.shell.quire_layout_tools import (
    add_item,
    choose_color,
    popup,
    register,
    select_objects,
    selected_objects,
)
from atboffice.ui.shell.quire_table_tools import add_ribbon_sync, size_spin

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

_COLORS: tuple[tuple[str, str], ...] = (
    ("白色", "#FFFFFF"),
    ("黑色", "#000000"),
    ("红色", "#C00000"),
    ("橙色", "#F79646"),
    ("黄色", "#FFC000"),
    ("绿色", "#00B050"),
    ("蓝色", "#0070C0"),
    ("紫色", "#7030A0"),
)
_WEIGHTS = (0.25, 0.5, 0.75, 1.0, 1.5, 2.25, 3.0, 4.5, 6.0)
_DASH_NAMES = {
    "solid": "实线",
    "dot": "圆点",
    "sysDot": "方点",
    "dash": "短划线",
    "dashDot": "划线-点",
    "lgDash": "长划线",
    "lgDashDot": "长划线-点",
    "lgDashDotDot": "长划线-点-点",
}
#: Arrange > Align: objects a row needs, its commands.
_ALIGN_ROWS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (1, ("draw_align_left", "draw_align_center", "draw_align_right")),
    (1, ("draw_align_top", "draw_align_middle", "draw_align_bottom")),
    (3, ("draw_distribute_h", "draw_distribute_v")),
)
_PICTURE_FILTER = "*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tif *.tiff *.emf *.wmf *.svg"


def _selected(window: QuireWindow) -> Any | None:
    """The selected object; says that one must be selected when there is none."""
    canvas = window.writer_view.canvas_view
    return selected_float_or_hint(canvas, status_cb=window.show_status_message)


def style(window: QuireWindow, **values: Any) -> Any:
    """Restyle every selected object."""
    if _selected(window) is None:
        return None
    return window.run_command("quire.object.style", {"objects": selected_objects(window), **values})


def _color_of(window: QuireWindow, what: str) -> str | None:
    """The fill or outline colour of the selected object, "none" when it has none."""
    part = getattr(window.writer_view.canvas_view.selected_float(), what, None)
    if part is None:
        return None
    shown = part.visible if what == "line" else part.kind != "none"
    return str(part.color).upper() if shown else "none"


def _add_colors(menu: QMenu, window: QuireWindow, what: str, none: str, more: str) -> None:
    now = _color_of(window, what)
    for label, color in _COLORS:
        add_item(
            menu,
            label,
            lambda c=color: style(window, **{what: c}),
            checked=now == color,
            color=color,
        )
    menu.addSeparator()
    add_item(menu, none, lambda: style(window, **{what: "none"}), checked=now == "none")

    def pick() -> None:
        start = now if now and now != "none" else "#FFFFFF"
        color = choose_color(window, start, "形状填充" if what == "fill" else "形状轮廓")
        if color is not None:
            style(window, **{what: color})

    add_item(menu, more, pick)


def fill_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Shape Fill."""

    def build() -> QMenu:
        menu = QMenu(window)
        _add_colors(menu, window, "fill", "无填充", "其他填充颜色...")
        return menu

    return build


def outline_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Shape Outline and Picture Border: colour, weight and dashes."""

    def build() -> QMenu:
        menu = QMenu(window)
        _add_colors(menu, window, "line", "无轮廓", "其他轮廓颜色...")
        menu.addSeparator()
        line = getattr(window.writer_view.canvas_view.selected_float(), "line", None)
        weights = menu.addMenu(safe_tr("粗细"))
        for width in _WEIGHTS:
            act = weights.addAction(safe_tr("{0} 磅", f"{width:g}"))
            act.setCheckable(True)
            act.setChecked(line is not None and line.visible and line.width == width)
            act.triggered.connect(lambda _c=False, w=width: style(window, line_width=w))
        dashes = menu.addMenu(safe_tr("虚线线型"))
        for dash in DASHES:
            add_item(
                dashes,
                _DASH_NAMES[dash],
                lambda d=dash: style(window, line_dash=d),
                checked=line is not None and line.visible and (line.dash or "solid") == dash,
            )
        return menu

    return build


def effects_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Shape Effects and Picture Effects: shadows and glows."""

    def build() -> QMenu:
        menu = QMenu(window)
        for key, (label, _shadow, _glow) in OBJECT_EFFECTS.items():
            add_item(menu, label, lambda k=key: style(window, effect=k))
        return menu

    return build


def align_text_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Align Text: top, middle or bottom of the shape."""

    def build() -> QMenu:
        menu = QMenu(window)
        item = window.writer_view.canvas_view.selected_float()
        now = getattr(item, "v_anchor", None)
        for label, vertical, anchor in (
            ("顶端对齐", "top", "t"),
            ("中部对齐", "center", "ctr"),
            ("底端对齐", "bottom", "b"),
        ):

            def run(v: str = vertical) -> None:
                if _selected(window) is not None:
                    params = {"objects": selected_objects(window), "vertical": v}
                    window.run_command("quire.object.align_text", params)

            add_item(menu, label, run, checked=now == anchor)
        return menu

    return build


def align_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Arrange > Align: the commands for the objects selected on the page."""

    def build() -> QMenu:
        menu = QMenu(window)
        chosen = window.writer_view.canvas_view.selected_floats()
        floating = sum(1 for item in chosen if item.float_pr is not None)
        for needed, aids in _ALIGN_ROWS:
            if menu.actions():
                menu.addSeparator()
            for aid in aids:
                source = window.action_registry.get_action(aid)
                if source is None:
                    continue
                act = menu.addAction(source.icon(), source.text())
                act.setToolTip(source.toolTip())
                act.setEnabled(floating >= needed)
                act.triggered.connect(source.trigger)
        return menu

    return build


def object_size_box(window: QuireWindow, which: str) -> Callable[[QWidget | None], QWidget]:
    """A Shape Height / Shape Width box in centimetres that follows the selection."""
    is_height = which == "height"
    canvas = window.writer_view.canvas_view

    def build(parent: QWidget | None) -> QWidget:
        spin = size_spin(
            parent,
            f"Quire_Object{'Height' if is_height else 'Width'}Spin",
            "高度" if is_height else "宽度",
            "形状高度" if is_height else "形状宽度",
        )

        def sync() -> None:
            item = canvas.selected_float()
            spin.blockSignals(True)
            spin.setEnabled(item is not None)
            if item is not None:
                spin.setValue(float(getattr(item, which)) / PT_PER_CM)
            spin.blockSignals(False)

        def apply(cm: float) -> None:
            numbers = selected_objects(window)
            if cm > 0 and numbers:
                params = {"objects": numbers, which: round(cm * PT_PER_CM, 2)}
                window.run_command("quire.object.set_size", params)
            sync()

        spin.valueChanged.connect(apply)
        add_ribbon_sync(window, sync, spin)
        sync()
        return spin

    return build


# -- pictures ------------------------------------------------------------------------------


def _selected_pictures(window: QuireWindow) -> list[int]:
    canvas = window.writer_view.canvas_view
    if _selected(window) is None:
        return []
    if not any(is_picture(i) for i in canvas.selected_floats()):
        window.show_status_message(safe_tr("请先选择一张图片"))
        return []
    return selected_objects(window)


def change_picture(window: QuireWindow) -> Any:
    numbers = _selected_pictures(window)
    if not numbers:
        return None
    path, _filter = QFileDialog.getOpenFileName(
        window, safe_tr("更改图片"), "", f"{safe_tr('图片')} ({_PICTURE_FILTER})"
    )
    if not path:
        return None
    return window.run_command("quire.picture.change", {"object": numbers[0], "path": path})


def compress_pictures(window: QuireWindow) -> Any:
    from atboffice.ui.shell.lectern_format_tools import CompressPicturesDialog

    numbers = _selected_pictures(window)
    if not numbers:
        return None
    dialog = CompressPicturesDialog(window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    params = {
        "objects": numbers if dialog.only_selected.isChecked() else None,
        "ppi": dialog.group.checkedId(),
        "delete_cropped": dialog.delete_cropped.isChecked(),
    }
    result = window.run_command("quire.picture.compress", params)
    if result is not None and result.ok:
        saved = int(result.data["saved_bytes"])
        window.show_status_message(
            safe_tr("图片已压缩，节省 {0} KB", saved // 1024)
            if saved
            else safe_tr("图片已经足够小，没有更改")
        )
    return result


#: Corrections presets: brightness, contrast.
_CORRECTIONS = (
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
)
_CAPTION_LAYOUTS = (
    ("图片下方标题", "below"),
    ("图片上叠加标题", "overlay"),
    ("图片右侧文字", "right"),
)


def _on_pictures(window: QuireWindow, command: str, **values: Any) -> Any:
    numbers = _selected_pictures(window)
    return window.run_command(command, {"objects": numbers, **values}) if numbers else None


def corrections_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Corrections: brightness and contrast."""

    def build() -> QMenu:
        menu = QMenu(window)
        item = window.writer_view.canvas_view.selected_float()
        now = (getattr(item, "brightness", None), getattr(item, "contrast", None))
        for brightness, contrast in _CORRECTIONS:
            label = safe_tr("亮度: {0}  对比度: {1}", f"{brightness:+.0%}", f"{contrast:+.0%}")
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(now == (brightness, contrast))
            act.triggered.connect(
                lambda _c=False, b=brightness, c=contrast: _on_pictures(
                    window, "quire.picture.correct", brightness=b, contrast=c
                )
            )
        menu.addSeparator()
        add_item(menu, "图片更正选项...", window.open_format_object_dialog)
        return menu

    return build


def artistic_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Artistic Effects; the one in use is checked."""

    def build() -> QMenu:
        menu = QMenu(window)
        now = picture_effects(window.writer_view.canvas_view.selected_float())["effect"]
        for key, label in (("", "无效果"), *((k, v[0]) for k, v in ARTISTIC_EFFECTS.items())):
            add_item(
                menu,
                label,
                lambda k=key: _on_pictures(
                    window, "quire.picture.apply_effects", effect=k or "none"
                ),
                checked=now == key,
            )
        return menu

    return build


def toggle_background(window: QuireWindow) -> Any:
    """Remove the background, or bring it back when it was removed."""
    item = window.writer_view.canvas_view.selected_float()
    removed = picture_effects(item)["background"]
    return _on_pictures(window, "quire.picture.apply_effects", remove_background=not removed)


def add_caption(window: QuireWindow, layout: str) -> Any:
    numbers = _selected_pictures(window)
    if not numbers:
        return None
    item = window.writer_view.canvas_view.selected_float()
    text, ok = QInputDialog.getText(
        window,
        safe_tr("图片版式"),
        safe_tr("标题文字:"),
        QLineEdit.EchoMode.Normal,
        getattr(item, "alt_text", "") or getattr(item, "name", ""),
    )
    if not ok:
        return None
    params = {"object": numbers[0], "layout": layout, "text": text}
    result = window.run_command("quire.picture.caption", params)
    if result is not None and result.ok:
        select_objects(window, [result.data["object"]])
    return result


def picture_layout_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Picture Layout: the picture with a caption."""

    def build() -> QMenu:
        menu = QMenu(window)
        for label, layout in _CAPTION_LAYOUTS:
            add_item(menu, label, lambda k=layout: add_caption(window, k))
        return menu

    return build


# -- linked text boxes -----------------------------------------------------------------


def _selected_text_boxes(window: QuireWindow) -> list[Any]:
    canvas = window.writer_view.canvas_view
    in_body = {id(item) for _p, item in anchored_objects(canvas.doc)}
    return [
        i
        for i in canvas.selected_floats()
        if id(i) in in_body and isinstance(i, ShapeItem) and not i.children and (i.story or i.chain)
    ]


def _number(window: QuireWindow, item: Any) -> int:
    doc = window.writer_view.canvas_view.doc
    return next(n for n, (_p, found) in enumerate(anchored_objects(doc)) if found is item)


def create_link(window: QuireWindow) -> Any:
    """Let text run on from the first selected text box into the second."""
    boxes = _selected_text_boxes(window)
    if len(boxes) != 2:
        window.show_status_message(safe_tr("请选择两个文本框"))
        return None
    # The box with text comes first, whichever was clicked first.
    first, second = sorted(boxes, key=lambda b: b.chain is None and is_empty(b))
    params = {"source": _number(window, first), "target": _number(window, second)}
    return window.run_command("quire.text_box.link", params)


def break_link(window: QuireWindow) -> Any:
    """Stop the text of the selected box from running on into the next one."""
    boxes = _selected_text_boxes(window)
    if not boxes:
        window.show_status_message(safe_tr("请先选择一个文本框"))
        return None
    return window.run_command("quire.text_box.unlink", {"object": _number(window, boxes[0])})


def text_link_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        boxes = _selected_text_boxes(window)
        chain = chain_of(window.writer_view.canvas_view.doc, boxes[0]) if boxes else []
        add_item(menu, "创建链接", lambda: create_link(window), enabled=len(boxes) == 2)
        add_item(
            menu,
            "断开链接",
            lambda: break_link(window),
            enabled=bool(chain) and chain[-1] is not boxes[0],
        )
        return menu

    return build


# -- registration ------------------------------------------------------------------------------


def install_object_tools(window: QuireWindow) -> None:
    """Register the commands above on ``window``."""
    for aid, label, menu, icon, tip in (
        ("shapeFill", "形状填充", fill_menu, "fillColor", "选择形状的填充颜色"),
        ("shapeOutline", "形状轮廓", outline_menu, "lineColor", "选择形状轮廓的颜色、宽度和线型"),
        ("shapeEffects", "形状效果", effects_menu, "shadowStyle", "对形状应用阴影或发光"),
        ("alignObjectText", "对齐文本", align_text_menu, "alignTop", "更改形状中文本的垂直位置"),
        ("alignObjects", "对齐", align_menu, "alignL", "将所选对象的边缘对齐，或均匀分布它们"),
        ("picCorrections", "更正", corrections_menu, "picMoreBright", "提高图片的亮度或对比度"),
        ("picArtistic", "艺术效果", artistic_menu, "picture", "将艺术效果添加到图片"),
        ("picLayout", "图片版式", picture_layout_menu, "picture", "为图片添加标题并组合在一起"),
        ("pictureBorder", "图片边框", outline_menu, "lineColor", "选择图片边框的颜色、宽度和线型"),
        ("pictureEffects", "图片效果", effects_menu, "shadowStyle", "对图片应用阴影或发光"),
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
    for aid, label, handler, icon, tip in (
        (
            "changePicture",
            "更改图片...",
            change_picture,
            "insertPicture",
            "更改为另一张图片，保留格式",
        ),
        ("compressPictures", "压缩图片...", compress_pictures, "picCrop", "减小文档中图片的大小"),
        (
            "picRemoveBackground",
            "删除背景",
            toggle_background,
            "eraser",
            "自动删除图片中不需要的部分",
        ),
        (
            "createLink",
            "创建链接",
            create_link,
            "hyperlink",
            "链接两个文本框，使文字从一个排入另一个",
        ),
    ):
        register(window, aid, label, lambda h=handler: h(window), icon, tip=tip)
    register(
        window,
        "objectSizePosition",
        "大小和位置...",
        window.open_format_object_dialog,
        "formatObject",
        tip="设置对象的大小、位置和文字环绕",
    )


__all__ = [
    "align_menu",
    "align_text_menu",
    "effects_menu",
    "fill_menu",
    "install_object_tools",
    "object_size_box",
    "outline_menu",
]
