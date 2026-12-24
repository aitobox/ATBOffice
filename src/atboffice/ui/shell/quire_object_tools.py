# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture Tools and Drawing Tools > Format: styles, size and pictures (#872)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QLineEdit, QMenu, QWidget

from atboffice.core.i18n import safe_tr
from atboffice.drawing.object_styles import PictureStyle, ShapeStyle, arrows_of, effect_of
from atboffice.modules.writer.commands.object_format import is_line, is_picture
from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.dialogs.table_options import PT_PER_CM
from atboffice.modules.writer.models.drawing import ShapeItem
from atboffice.modules.writer.models.picture_style import picture_effects, shadow_spec
from atboffice.modules.writer.models.text_links import chain_of, is_empty
from atboffice.modules.writer.views.canvas_object_commands import selected_float_or_hint
from atboffice.ui.components import object_menus
from atboffice.ui.components.object_menus import (
    NONE,
    ROTATE_ITEMS,
    CompressPicturesDialog,
    ObjectLook,
)
from atboffice.ui.shell.quire_layout_tools import (
    add_item,
    popup,
    register,
    select_objects,
    selected_objects,
)
from atboffice.ui.shell.quire_table_tools import add_ribbon_sync, size_spin

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

_FLIPS = {"h": "horizontal", "v": "vertical"}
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


def look_of(window: QuireWindow) -> ObjectLook:
    """What the selected object looks like, for the checks in the Format menus."""
    item = window.writer_view.canvas_view.selected_float()
    if item is None:
        return ObjectLook()
    fill, line = getattr(item, "fill", None), getattr(item, "line", None)
    raw = item.raw_data if isinstance(item.raw_data, dict) else {}
    picture = is_picture(item)
    shapes = [i for i in window.writer_view.canvas_view.selected_floats() if not is_picture(i)]
    return ObjectLook(
        fill=None if fill is None else str(fill.color) if fill.kind != "none" else NONE,
        line=None if line is None else str(line.color) if line.visible else NONE,
        line_width=getattr(line, "width", None),
        line_dash=getattr(line, "dash", None),
        effect=effect_of(raw.get("shadow"), raw.get("glow")),
        shadow=shadow_spec(item) is not None or bool(raw.get("inner_shadow")),
        arrows=arrows_of(getattr(line, "head", None), getattr(line, "tail", None)),
        is_line=any(is_line(i) for i in shapes) if shapes else None,
        brightness=item.brightness if picture else None,
        contrast=item.contrast if picture else None,
        artistic=(picture_effects(item)["effect"] or NONE) if picture else None,
    )


def shape_styles_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Shape Styles: fill, outline and text colour together."""

    def apply(chosen: ShapeStyle) -> Any:
        return style(window, fill=chosen.fill, line=chosen.line, text=chosen.text)

    return lambda: object_menus.shape_styles_menu(window, look_of(window), apply)


def picture_styles_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Picture Styles: ready-made borders and shadows."""

    def apply(chosen: PictureStyle) -> Any:
        values: dict[str, Any] = {"line": chosen.line, "effect": chosen.effect}
        if chosen.line != NONE:
            values |= {"line_width": chosen.width, "line_dash": "solid"}
        return style_pictures(window, **values)

    return lambda: object_menus.picture_styles_menu(window, apply)


def fill_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Shape Fill."""
    return lambda: object_menus.fill_menu(
        window, look_of(window), lambda color: style(window, fill=color)
    )


def outline_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Shape Outline and Picture Border: colour, weight, dashes and arrows."""
    return lambda: object_menus.outline_menu(
        window, look_of(window), lambda **values: style(window, **values)
    )


def effects_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Shape Effects and Picture Effects: shadows and glows."""
    return lambda: object_menus.effects_menu(
        window, look_of(window), lambda key: style(window, effect=key)
    )


def turn(window: QuireWindow, how: int | str) -> Any:
    """Turn the selected objects ``how`` degrees, or flip them ("h" / "v")."""
    if _selected(window) is None:
        return None
    change = {"by": how} if isinstance(how, int) else {"flip": _FLIPS[how]}
    return window.run_command("quire.object.turn", {"objects": selected_objects(window), **change})


def rotate_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Arrange > Rotate."""
    ids = (*(item[0] for item in ROTATE_ITEMS), None, "objectSizePosition")
    return lambda: object_menus.action_menu(window, window.action_registry, ids)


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


_CAPTION_LAYOUTS = (
    ("图片下方标题", "below"),
    ("图片上叠加标题", "overlay"),
    ("图片右侧文字", "right"),
)


def style_pictures(window: QuireWindow, **values: Any) -> Any:
    """Restyle the pictures among the selected objects."""
    return _on_pictures(window, "quire.object.style", **values)


def _on_pictures(window: QuireWindow, command: str, **values: Any) -> Any:
    numbers = _selected_pictures(window)
    return window.run_command(command, {"objects": numbers, **values}) if numbers else None


def corrections_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Corrections: brightness and contrast."""

    def apply(brightness: float, contrast: float) -> Any:
        values = {"brightness": brightness, "contrast": contrast}
        return _on_pictures(window, "quire.picture.correct", **values)

    return lambda: object_menus.corrections_menu(
        window, look_of(window), apply, window.open_format_object_dialog
    )


def artistic_menu(window: QuireWindow) -> Callable[[], QMenu]:
    """Artistic Effects; the one in use is checked."""
    return lambda: object_menus.artistic_menu(
        window,
        look_of(window),
        lambda key: _on_pictures(window, "quire.picture.apply_effects", effect=key),
    )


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
        (
            "shapeQuickStyles",
            "快速样式",
            shape_styles_menu,
            "themes",
            "更改形状的填充、轮廓和文字颜色",
        ),
        ("pictureQuickStyles", "快速样式", picture_styles_menu, "picture", "更改图片的边框和效果"),
        ("objectRotate", "旋转", rotate_menu, "rotateL", "旋转或翻转所选对象"),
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
    for aid, label, icon, how in ROTATE_ITEMS:
        register(window, aid, label, lambda h=how: turn(window, h), icon)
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
