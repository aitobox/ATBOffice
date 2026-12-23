# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table Tools > Layout and Slide Master controls of PowerPoint 2010 (#827).

- Table: View Gridlines, Table Row Height, Table Column Width, Cell Margins.
- Slide Master: Master Layout, Content placeholder, Title, Hide Background Graphics
  (the last one is on the Design tab too, for the current slide).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog, QDoubleSpinBox, QMenu, QWidget

from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.io.layout_parts import footer_kinds
from atboffice.modules.presentation.io.pptx_table_styles import DEFAULT_CELL_MARGINS
from atboffice.modules.presentation.options import (
    LECTERN_OPTIONS_KEY,
    lectern_option,
    saved_lectern_options,
)
from atboffice.modules.presentation.tools import table_ops
from atboffice.ui.shell.lectern_deck_tools import (
    add_item,
    current_slide,
    register,
    register_menu,
    workspace,
)
from atboffice.ui.shell.lectern_format_tools import (
    PT_PER_CM,
    _run_on_layouts,
    insert_placeholder,
    reselect,
)
from atboffice.ui.styles.luna_2003 import ui_font_style

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow

#: Cell Margins: (Chinese name, left, top, right, bottom in points), as in PowerPoint.
CELL_MARGINS = (
    ("普通", DEFAULT_CELL_MARGINS),
    ("无", (0.0, 0.0, 0.0, 0.0)),
    ("窄", (3.6, 3.6, 3.6, 3.6)),
    ("宽", (10.8, 10.8, 10.8, 10.8)),
)

# -- tables ----------------------------------------------------------------------------


def _picked_cells(window: LecternWindow) -> tuple[Any, tuple[int, int, int, int]] | None:
    """The selected table's shape and its picked cells (all of them when none is)."""
    ws = workspace(window)
    if ws.view_mode == "master":
        return None
    for item in window.lectern_commands.selected_items():
        shape = item.model
        if shape.tbl:
            table_ops.normalize(shape.tbl)
            rows, cols = table_ops.dims(shape.tbl)
            if rows and cols:
                r1, c1, r2, c2 = item.table_sel or (0, 0, rows - 1, cols - 1)
                return shape, (r1, c1, min(r2, rows - 1), min(c2, cols - 1))
    return None


def _run_on_cells(window: LecternWindow, command: str, **values: Any) -> Any:
    """Run a table command on the picked cells, which stay picked."""
    for item in window.lectern_commands.selected_items():
        window.lectern_commands._commit_cell_editor(item)
    picked = _picked_cells(window)
    if picked is None:
        window.show_status_message(safe_tr("请先选择一个表格"))
        return None
    shape, (r1, c1, r2, c2) = picked
    item = workspace(window).scene.get_shape_item(shape.id)
    cells = item.table_sel if item is not None else None
    params = {
        "slide": current_slide(window),
        "shape_id": shape.id,
        "rows": [r1, r2],
        "cols": [c1, c2],
        **values,
    }
    result = window.run_command(command, params)
    reselect(window, [shape.id])
    item = workspace(window).scene.get_shape_item(shape.id)
    if item is not None:
        item.table_sel = cells
        item.update()
    workspace(window).scene.cellSelectionChanged.emit()
    return result


def cell_size_box(window: LecternWindow, which: str) -> Callable[[QWidget], QWidget]:
    """A Table Row Height / Table Column Width box in centimetres for the picked cells."""
    is_row = which == "height"

    def build(parent: QWidget) -> QWidget:
        spin = QDoubleSpinBox(parent)
        spin.setObjectName(f"Lectern_Table{'RowHeight' if is_row else 'ColumnWidth'}Spin")
        spin.setRange(0.0, 142.24)
        spin.setDecimals(2)
        spin.setSingleStep(0.1)
        spin.setKeyboardTracking(False)
        spin.setFont(ui_font_style("subheadline"))
        spin.setFixedHeight(26)
        spin.setPrefix(safe_tr("高度" if is_row else "宽度") + " ")
        spin.setSuffix(" " + safe_tr("厘米"))
        name = safe_tr("表格行高" if is_row else "表格列宽")
        spin.setAccessibleName(name)
        spin.setToolTip(name)

        def sync() -> None:
            if not is_alive(spin) or not is_alive(window) or not is_alive(workspace(window).scene):
                return
            picked = _picked_cells(window)
            spin.blockSignals(True)
            spin.setEnabled(picked is not None)
            if picked is not None:
                shape, (r1, c1, _r2, _c2) = picked
                size = (
                    float(shape.tbl["rows"][r1]["h"])
                    if is_row
                    else table_ops.scaled_cols(shape.tbl, shape.w)[c1]
                )
                spin.setValue(size / PT_PER_CM)
            spin.blockSignals(False)

        def apply(cm: float) -> None:
            if cm > 0:
                size = round(cm * PT_PER_CM, 2)
                _run_on_cells(window, "lectern.table.set_size", **{which: size})
            sync()

        spin.valueChanged.connect(apply)
        scene = workspace(window).scene
        for signal in (scene.selectionChanged, scene.contentEdited, scene.cellSelectionChanged):
            signal.connect(sync)
        sync()
        return spin

    return build


def set_cell_margins(window: LecternWindow, margins: Any) -> Any:
    sides = dict(zip(("left", "top", "right", "bottom"), margins))
    return _run_on_cells(window, "lectern.table.set_margins", **sides)


def _margins_of_first(window: LecternWindow) -> tuple[float, ...] | None:
    picked = _picked_cells(window)
    if picked is None:
        return None
    shape, (r1, c1, _r2, _c2) = picked
    cell = table_ops.cell(shape.tbl, *table_ops.origin_of(shape.tbl, r1, c1))
    return tuple(cell.get("mar") or DEFAULT_CELL_MARGINS)


def custom_cell_margins(window: LecternWindow) -> Any:
    from atboffice.modules.presentation.dialogs.cell_margins_dialog import CellMarginsDialog

    now = _margins_of_first(window)
    if now is None:
        window.show_status_message(safe_tr("请先选择一个表格"))
        return None
    dialog = CellMarginsDialog(now, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    values = dialog.values()
    return set_cell_margins(window, values) if any(v is not None for v in values) else None


def build_cell_margins_menu(window: LecternWindow) -> QMenu:
    menu = QMenu(window)
    now = _margins_of_first(window)
    for name, margins in CELL_MARGINS:
        same = now is not None and all(abs(a - b) < 0.05 for a, b in zip(now, margins))
        add_item(
            menu,
            name,
            lambda m=margins: set_cell_margins(window, m),
            checked=same,
            enabled=now is not None,
        )
    menu.addSeparator()
    add_item(menu, "自定义边距...", lambda: custom_cell_margins(window), enabled=now is not None)
    return menu


def toggle_table_gridlines(window: LecternWindow) -> None:
    """Show or hide the dashed lines of cells without borders; the choice is remembered."""
    from atboffice.core.settings import AppSettings

    show = not bool(lectern_option("show_table_gridlines"))
    saved = {**saved_lectern_options(), "show_table_gridlines": show}
    AppSettings.get_instance().set_value(LECTERN_OPTIONS_KEY, saved)
    scene = workspace(window).scene
    scene.show_table_gridlines = show
    scene.update()
    window.action_registry.set_checked("tbl_view_gridlines", show)


# -- Slide Master ----------------------------------------------------------------------


def _layout(window: LecternWindow) -> Any | None:
    """The custom layout being edited, if one is."""
    ws = workspace(window)
    return ws.master_view.selected_layout() if ws.view_mode == "master" else None


def open_master_layout(window: LecternWindow) -> Any:
    from atboffice.modules.presentation.dialogs.master_layout_dialog import MasterLayoutDialog

    ws = workspace(window)
    if ws.view_mode != "master" or _layout(window) is not None:
        window.show_status_message(safe_tr("请先选择幻灯片母版"))
        return None
    design = ws.master_view._active_design()
    dialog = MasterLayoutDialog(footer_kinds(design), window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    params = {"design_id": design.id, **dialog.values()}
    return _run_on_layouts(window, "lectern.master.set_footers", params)


def toggle_layout_title(window: LecternWindow) -> Any:
    layout = _layout(window)
    result = None
    if layout is None:
        window.show_status_message(safe_tr("请先选择或插入一个自定义版式"))
    else:
        params = {"layout": layout.key, "show": not _has_title(layout)}
        result = _run_on_layouts(window, "lectern.layout.set_title", params)
    sync_layout_checks(window)
    return result


def _has_title(layout: Any) -> bool:
    return any(f["type"] in ("title", "ctrTitle") for f in layout.frames)


def toggle_background_graphics(window: LecternWindow) -> Any:
    """Hide Background Graphics for the layout being edited, else for the current slide."""
    ws = workspace(window)
    layout = _layout(window)
    result = None
    if layout is not None:
        params = {"layout": layout.key, "hidden": not layout.hides_master}
        result = _run_on_layouts(window, "lectern.layout.hide_graphics", params)
    elif ws.view_mode == "master":
        window.show_status_message(safe_tr("请先选择或插入一个自定义版式"))
    elif window.presentation.slides:
        index = current_slide(window)
        hidden = not window.presentation.slides[index].hide_master
        params = {"slides": [index], "hidden": hidden}
        result = window.run_command("lectern.slide.hide_graphics", params)
    sync_layout_checks(window)
    return result


def sync_layout_checks(window: LecternWindow) -> None:
    """Show the state of the layout or slide on the two check boxes."""
    ws = workspace(window)
    layout = _layout(window)
    slides = window.presentation.slides
    if layout is not None:
        hidden = layout.hides_master
    else:
        index = current_slide(window)
        hidden = ws.view_mode != "master" and index < len(slides) and slides[index].hide_master
    reg = window.action_registry
    reg.set_checked("hideBackgroundGraphics", bool(hidden))
    reg.set_checked("layoutTitle", layout is not None and _has_title(layout))


# -- registration ----------------------------------------------------------------------


def install_layout_tools(window: LecternWindow) -> None:
    """Register the commands above on ``window``."""
    register(
        window,
        "tbl_view_gridlines",
        "查看网格线",
        lambda: toggle_table_gridlines(window),
        tip="显示或隐藏表格中无边框单元格的虚线",
        checkable=True,
    )
    register_menu(
        window,
        "cellMargins",
        "单元格边距",
        build_cell_margins_menu,
        tip="设置单元格中文字与边框之间的距离",
    )
    register(
        window,
        "masterLayout",
        "母版版式",
        lambda: open_master_layout(window),
        tip="选择幻灯片母版包含的占位符",
    )
    register(
        window,
        "insertContentPlaceholder",
        "内容占位符",
        lambda: insert_placeholder(window, "obj"),
        tip="在当前版式中插入内容占位符",
    )
    register(
        window,
        "layoutTitle",
        "标题占位符",
        lambda: toggle_layout_title(window),
        tip="在当前版式中显示或删除标题占位符",
        checkable=True,
    )
    register(
        window,
        "hideBackgroundGraphics",
        "隐藏背景图形",
        lambda: toggle_background_graphics(window),
        tip="不显示母版中的背景图形",
        checkable=True,
    )
    window.action_registry.set_checked(
        "tbl_view_gridlines", bool(lectern_option("show_table_gridlines"))
    )
    ws = workspace(window)

    def sync(*_args: Any) -> None:
        if is_alive(window):
            sync_layout_checks(window)

    ws.master_view.master_changed.connect(sync)
    ws.slide_changed.connect(sync)
    window.presentation_view.presentation_loaded.connect(sync)
    sync()
