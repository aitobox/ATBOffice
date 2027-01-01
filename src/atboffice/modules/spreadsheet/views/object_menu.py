# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The context menu of floating objects: pictures, shapes, charts and groups (#846, #847).

The grid (Shift+F10, or a right-click that reaches it) and the object layer both open
this menu, so an object offers the same commands however it was reached.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QRect
from PySide6.QtGui import QAction, QImage, QPainter
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox, QWidget

from atboffice.core.editor_window import editor_window
from atboffice.core.i18n import safe_tr
from atboffice.core.optional_modules import log_unavailable, package_available

if TYPE_CHECKING:
    from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
    from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer

_PICTURE_SUFFIX = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/bmp": "bmp"}

#: Pixels per sheet pixel when a drawn object is saved as a picture.
_EXPORT_SCALE = 2


def window_command(widget: QWidget, command: str) -> Callable[[], Any] | None:
    """The window's menu command ``command``, or None when it cannot run now."""
    registry = getattr(editor_window(widget), "action_registry", None)
    if registry is None or not registry.has_command(command):
        return None
    action = registry.get_action(command)
    if action is not None and not action.isEnabled():
        return None
    return lambda: registry.trigger_action(command)


def add_command(menu: QMenu, text: str, run: Callable[[], Any] | None) -> QAction:
    """Add an item; it is greyed out when ``run`` is None."""
    action = menu.addAction(text)
    if run is None:
        action.setEnabled(False)
    else:
        action.triggered.connect(lambda _checked=False: run())
    return action


def format_label(obj: FloatingObject) -> str:
    """The Format command, named after what the object is."""
    if obj.kind == "image":
        return safe_tr("设置图片格式(&O)…")
    if obj.kind == "chart":
        return safe_tr("设置图表区域格式(&F)…")
    if obj.kind == "textbox" or getattr(obj, "tx_box", False):
        return safe_tr("设置文本框格式(&O)…")
    if obj.kind in ("group", "diagram", "slicer"):
        return safe_tr("设置对象格式(&O)…")
    return safe_tr("设置自选图形格式(&O)…")


def build_object_menu(
    layer: SpreadsheetObjectLayer, obj: FloatingObject, parent: QWidget | None = None
) -> QMenu:
    """The context menu of ``obj``, with every item connected."""
    menu = QMenu(parent if parent is not None else layer)
    grid: Any = layer._owner_grid()

    def edit(command: str, grid_method: str) -> Callable[[], Any]:
        # The grid also checks protection and keeps one clipboard for cells and objects.
        if grid is not None:
            return getattr(grid, grid_method)  # type: ignore[no-any-return]
        return lambda: layer.run_context_command(command)

    can_paste = layer.has_clipboard_object or (grid is not None and grid.can_paste())
    add_command(menu, safe_tr("剪切(&T)"), edit("cut", "cut"))
    add_command(menu, safe_tr("复制(&C)"), edit("copy", "copy"))
    add_command(menu, safe_tr("粘贴(&P)"), edit("paste", "paste") if can_paste else None)
    add_command(menu, safe_tr("删除(&D)"), edit("delete", "clear_contents"))
    menu.addSeparator()

    def dialog(run: Callable[[], Any]) -> Callable[[], Any] | None:
        return run if has_dialogs else None  # greyed out in a build without the dialogs

    has_dialogs = package_available("atboffice.modules.spreadsheet.dialogs")
    if obj.kind == "chart":
        for text, run in (
            (safe_tr("图表类型(&Y)…"), lambda: layer.open_chart_type_dialog(obj)),
            (safe_tr("源数据(&S)..."), lambda: layer.open_chart_source_dialog(obj)),
            (safe_tr("图表选项(&O)…"), lambda: layer.open_chart_options_dialog(obj)),
        ):
            add_command(menu, text, dialog(run))
        menu.addSeparator()
    elif obj.kind in layer.TEXT_KINDS:
        add_command(menu, safe_tr("编辑文字(&X)"), lambda: layer.start_text_editing(obj))
        menu.addSeparator()
    elif obj.kind == "image":
        change = (lambda: change_picture(layer, obj)) if _runs_commands(layer) else None
        add_command(menu, safe_tr("更改图片(&A)…"), change)

    if obj.kind != "slicer":
        add_command(menu, safe_tr("另存为图片(&V)…"), lambda: save_as_picture(layer, obj))
        menu.addSeparator()

    if len(layer.selected_objects) > 1:
        add_command(menu, safe_tr("组合(&G)"), window_command(layer, "draw_group"))
    elif obj.kind == "group":
        add_command(menu, safe_tr("取消组合(&U)"), window_command(layer, "draw_ungroup"))

    order = menu.addMenu(safe_tr("叠放次序(&R)"))
    add_command(order, safe_tr("置于顶层(&T)"), lambda: layer.bring_to_front(obj))
    add_command(order, safe_tr("置于底层(&K)"), lambda: layer.send_to_back(obj))
    add_command(order, safe_tr("上移一层(&F)"), lambda: layer.bring_forward(obj))
    add_command(order, safe_tr("下移一层(&B)"), lambda: layer.send_backward(obj))
    menu.addSeparator()

    link = dialog(lambda: edit_hyperlink(layer, obj)) if _runs_commands(layer) else None
    if obj.hyperlink:
        add_command(menu, safe_tr("编辑超链接(&H)…"), link)
        follow = getattr(grid, "follow_link", None)
        target = dict(obj.hyperlink)
        add_command(menu, safe_tr("打开超链接(&K)"), follow and (lambda: follow(target)))
    else:
        add_command(menu, safe_tr("超链接(&H)…"), link)
    menu.addSeparator()

    size = dialog(lambda: layer.open_format_dialog(obj, "size"))
    add_command(menu, safe_tr("大小和属性(&Z)…"), size)
    add_command(menu, format_label(obj), dialog(lambda: layer.open_format_dialog(obj)))
    return menu


def _runs_commands(layer: SpreadsheetObjectLayer) -> bool:
    return hasattr(editor_window(layer), "run_ledger_command")


def _run(layer: SpreadsheetObjectLayer, command: str, params: dict[str, Any]) -> bool:
    """Run a ``ledger.*`` command on the layer's sheet; refusals are shown by the window."""
    run: Any = getattr(editor_window(layer), "run_ledger_command", None)
    if run is None:
        return False
    done = run(command, {"sheet": getattr(layer.model, "name", None), **params}) is not None
    layer.update()
    return done


def change_picture(
    layer: SpreadsheetObjectLayer, obj: FloatingObject, path: str | None = None
) -> bool:
    """Change Picture: another file in the same place, at the same size."""
    if path is None:
        path, _ = QFileDialog.getOpenFileName(
            layer.window(),
            safe_tr("更改图片"),
            "",
            safe_tr("图片文件 (*.png *.jpg *.jpeg *.bmp *.gif);;所有文件 (*.*)"),
        )
    if not path:
        return False
    return _run(layer, "ledger.picture.change", {"object_id": obj.id, "path": path})


def edit_hyperlink(layer: SpreadsheetObjectLayer, obj: FloatingObject) -> bool:
    """Hyperlink: add, change or remove the link on an object."""
    try:
        from atboffice.modules.spreadsheet.dialogs.hyperlink_dialog import HyperlinkDialog
    except ImportError as exc:
        log_unavailable(exc)
        return False

    link = obj.hyperlink or {}
    workbook = layer._workbook()
    dlg = HyperlinkDialog(
        existing_text=obj.name,
        existing_target=link.get("target", ""),
        existing_location=link.get("location", ""),
        existing_tooltip=link.get("tooltip", ""),
        sheets=[s.name for s in getattr(workbook, "sheets", None) or [layer.model] if s],
        is_existing=bool(link),
        cell_ref="A1",
        parent=layer.window(),
    )
    if not dlg.exec():
        return False
    data = dlg.get_data()
    values = {k: str(data.get(k) or "") for k in ("target", "location", "tooltip")}
    if data.get("is_removed"):
        values = {}
    elif not (values["target"] or values["location"]):
        return False
    return _run(layer, "ledger.object.set_hyperlink", {"object_id": obj.id, **values})


def object_image(layer: SpreadsheetObjectLayer, obj: FloatingObject) -> QImage:
    """``obj`` drawn on a transparent background, unrotated size plus room for its line."""
    rect = layer.object_frame(obj)
    pad = 2 + round(obj.line_width)
    image = QImage(
        (max(1, rect.width()) + 2 * pad) * _EXPORT_SCALE,
        (max(1, rect.height()) + 2 * pad) * _EXPORT_SCALE,
        QImage.Format.Format_ARGB32_Premultiplied,
    )
    image.fill(0)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(_EXPORT_SCALE, _EXPORT_SCALE)
        layer._paint_object(painter, obj, QRect(pad, pad, rect.width(), rect.height()))
    finally:
        painter.end()
    return image


def save_as_picture(
    layer: SpreadsheetObjectLayer, obj: FloatingObject, path: str | None = None
) -> bool:
    """Save as Picture: a picture's own file, or a drawing of any other object."""
    original = obj.image_data if obj.kind == "image" else None
    suffix = _PICTURE_SUFFIX.get(obj.image_mime, "png") if original else "png"
    if path is None:
        filters = [safe_tr("PNG 图片 (*.png)"), safe_tr("JPEG 图片 (*.jpg *.jpeg)")]
        if suffix not in ("png", "jpg"):
            filters.insert(0, f"{suffix.upper()} (*.{suffix})")
        elif suffix == "jpg":
            filters.reverse()
        path, _ = QFileDialog.getSaveFileName(
            layer.window(),
            safe_tr("另存为图片"),
            f"{obj.name}.{suffix}",
            ";;".join(filters),
        )
    if not path:
        return False
    target = Path(path)
    if not target.suffix:
        target = target.with_suffix(f".{suffix}")
    wanted = {"jpeg": "jpg"}.get(target.suffix[1:].lower(), target.suffix[1:].lower())
    try:
        if original and wanted == suffix:
            target.write_bytes(original)  # the file as it was, not decoded and encoded again
            return True
        image = QImage.fromData(original) if original else object_image(layer, obj)
        if wanted == "jpg":
            flat = QImage(image.size(), QImage.Format.Format_RGB32)
            flat.fill(0xFFFFFFFF)
            painter = QPainter(flat)
            painter.drawImage(0, 0, image)
            painter.end()
            image = flat
        if not image.save(str(target)):
            raise OSError(safe_tr("无法写入文件：{0}").format(str(target)))
    except OSError as exc:
        QMessageBox.warning(
            layer.window(), safe_tr("另存为图片"), safe_tr("无法保存图片：{0}").format(str(exc))
        )
        return False
    return True
