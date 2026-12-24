# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert Table and Table Tools of Lectern, the same as Quire's.

- Insert > Table: the size grid and the Insert Table dialog with its AutoFit choices.
- Table Tools > Design: Table Style Options.
- Table Tools > Layout: Delete menu, Split Cells into rows and columns, AutoFit and the
  nine alignments.

Changes run through ``lectern.table.*`` commands on the picked cells.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog, QMenu

from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import safe_tr
from atboffice.modules.presentation.commands.tables import MAX_COLS, MAX_ROWS
from atboffice.modules.presentation.io.pptx_table_styles import TABLE_FLAGS
from atboffice.modules.presentation.tools import table_ops
from atboffice.modules.writer.dialogs.insert_table import InsertTableDialog
from atboffice.modules.writer.dialogs.table_dialogs import SplitCellsDialog
from atboffice.ui.components.table_tools import (
    AUTOFIT_ITEMS,
    AUTOFIT_TIP,
    CELL_ALIGNMENTS,
    DELETE_ITEMS,
    TABLE_OPTION_TIP,
    TABLE_OPTIONS,
    cell_alignment_icon,
)
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.lectern_deck_tools import (
    current_slide,
    register,
    register_menu,
    workspace,
)
from atboffice.ui.shell.lectern_format_tools import reselect
from atboffice.ui.shell.lectern_layout_tools import _picked_cells, _run_on_cells

if TYPE_CHECKING:
    from atboffice.ui.shell.lectern_window import LecternWindow

#: Option of the shared Table Style Options -> the flag of a slide table.
_OPTION_FLAGS = {
    "header_row": "firstRow",
    "total_row": "lastRow",
    "banded_rows": "bandRow",
    "first_column": "firstCol",
    "last_column": "lastCol",
    "banded_columns": "bandCol",
}
#: Shared alignment names -> those of ``lectern.table.align_cells``.
_HORIZONTAL = {"both": "left", "center": "center", "right": "right"}
_VERTICAL = {"top": "top", "center": "middle", "bottom": "bottom"}
_ALGN = {"l": "both", "just": "both", "ctr": "center", "r": "right"}
_ANCHOR = {"t": "top", "ctr": "center", "b": "bottom"}


# -- Insert > Table --------------------------------------------------------------------


def insert_table(
    window: LecternWindow, rows: int, cols: int, fit: str = "window", width: float | None = None
) -> Any:
    """Insert a table on the current slide and put the caret in its first cell."""
    if window.presentation_view.view_mode in ("sorter", "notes"):
        window.set_view_mode("normal")  # the slide canvas is hidden there
    ws = workspace(window)
    if ws is None or not ws.current_slide:
        return None
    params = {
        "slide": current_slide(window),
        "rows": rows,
        "cols": cols,
        "fit": fit,
        "col_width": width,
    }
    result = window.run_command("lectern.table.insert", params)
    if result is None or not result.ok:
        return result
    ws.scene.clearSelection()
    shape_id = result.data["shape_id"]
    reselect(window, [shape_id])
    item = ws.scene.get_shape_item(shape_id)
    if item is not None and ws.view_mode != "master":
        ws.canvas_view.setFocus()  # typing goes into the table, whatever had the focus
        item.start_cell_editing(0, 0)
    window.show_status_message(safe_tr("已插入表格"))
    return result


def open_insert_table_dialog(window: LecternWindow) -> Any:
    ws = workspace(window)
    if ws is None or not ws.current_slide:
        return None
    dialog = InsertTableDialog(
        window, app="lectern", max_cols=MAX_COLS, max_rows=MAX_ROWS, default_fit="window"
    )
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    cols, rows, fit, width = dialog.get_dimensions()
    return insert_table(window, rows, cols, fit, width)


# -- Table Tools -----------------------------------------------------------------------


def table_options_of(tbl: dict[str, Any]) -> dict[str, bool]:
    """Which Table Style Options ``tbl`` has on, by their shared names."""
    if not any(flag in tbl for flag in TABLE_FLAGS):  # what a new table shows
        return {name: name in ("header_row", "banded_rows") for name in _OPTION_FLAGS}
    return {name: bool(tbl.get(flag)) for name, flag in _OPTION_FLAGS.items()}


def toggle_table_option(window: LecternWindow, option: str) -> Any:
    picked = _picked_cells(window)
    result = None
    if picked is None:
        window.show_status_message(safe_tr("请先选择一个表格"))
    else:
        shape, _rect = picked
        on = table_options_of(shape.tbl)[option]
        result = _keep_cells(
            window,
            "lectern.table.set_style",
            shape.id,
            options={_OPTION_FLAGS[option]: not on},
        )
    sync_table_tools(window)
    return result


def _keep_cells(window: LecternWindow, command: str, shape_id: str, **values: Any) -> Any:
    """Run a command on the whole table; it stays selected with the same cells picked."""
    scene = workspace(window).scene
    item = scene.get_shape_item(shape_id)
    if item is not None:
        window.lectern_commands._commit_cell_editor(item)
    cells = item.table_sel if item is not None else None
    params = {"slide": current_slide(window), "shape_id": shape_id, **values}
    result = window.run_command(command, params)
    reselect(window, [shape_id])
    item = scene.get_shape_item(shape_id)
    if item is not None:
        item.table_sel = cells
        item.update()
    return result


def autofit(window: LecternWindow, mode: str) -> Any:
    picked = _picked_cells(window)
    if picked is None:
        window.show_status_message(safe_tr("请先选择一个表格"))
        return None
    return _keep_cells(window, "lectern.table.autofit", picked[0].id, mode=mode)


def split_cells(window: LecternWindow) -> Any:
    """Split Cells: ask for the number of columns and rows, as Quire does."""
    for item in window.lectern_commands.selected_items():
        window.lectern_commands._commit_cell_editor(item)
    picked = _picked_cells(window)
    if picked is None:
        window.show_status_message(safe_tr("请先选择一个表格"))
        return None
    shape, rect = picked
    r1, c1, r2, c2 = table_ops.expand_to_merges(shape.tbl, rect)
    several = table_ops.span_of(shape.tbl, r1, c1) != (r1, c1, r2, c2)
    dialog = SplitCellsDialog(can_merge=several, parent=window)
    dialog.chk_merge_before_split.setEnabled(several)
    dialog.spin_cols.setMaximum(MAX_COLS)
    dialog.spin_rows.setMaximum(MAX_ROWS)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    cols, rows, merge_first = dialog.get_dimensions()
    result = _run_on_cells(
        window, "lectern.table.split", into_rows=rows, into_cols=cols, merge_first=merge_first
    )
    if result is not None and result.ok:
        window.show_status_message(safe_tr("已拆分单元格"))
    return result


def delete_table(window: LecternWindow) -> Any:
    picked = _picked_cells(window)
    if picked is None:
        window.show_status_message(safe_tr("请先选择一个表格"))
        return None
    for item in window.lectern_commands.selected_items():
        window.lectern_commands._commit_cell_editor(item)
    params = {"slide": current_slide(window), "shape_ids": [picked[0].id]}
    result = window.run_command("lectern.shape.delete", params)
    if result is not None and result.ok:
        window.show_status_message(safe_tr("已删除表格"))
    return result


def _action_menu(ids: tuple[str, ...]) -> Callable[[LecternWindow], QMenu]:
    def build(window: LecternWindow) -> QMenu:
        menu = QMenu(window)
        for aid in ids:
            action = window.action_registry.get_action(aid)
            if action is not None:
                menu.addAction(action)
        return menu

    return build


build_autofit_menu = _action_menu(tuple(aid for aid, _label, _mode in AUTOFIT_ITEMS))
build_delete_menu = _action_menu(tuple(aid for aid, _label in DELETE_ITEMS))


def sync_table_tools(window: LecternWindow) -> None:
    """Check the style options and the alignment the picked cells have."""
    if not is_alive(window):
        return
    reg = window.action_registry
    picked = _picked_cells(window)
    options: dict[str, bool] = {}
    now: tuple[str, str] | None = None
    if picked is not None:
        shape, (r1, c1, _r2, _c2) = picked
        options = table_options_of(shape.tbl)
        body = table_ops.ensure_tx(
            table_ops.cell(shape.tbl, *table_ops.origin_of(shape.tbl, r1, c1))
        )
        algn = (body.paragraphs[0].props or {}).get("algn") if body.paragraphs else None
        now = (_ALGN.get(str(algn or "l"), ""), _ANCHOR.get(body.anchor or "t", "top"))
    for aid, _label, option in TABLE_OPTIONS:
        reg.set_checked(aid, options.get(option, False))
        reg.set_enabled(aid, picked is not None)
    for aid, _label, horizontal, vertical in CELL_ALIGNMENTS:
        reg.set_checked(aid, now == (horizontal, vertical))
        reg.set_enabled(aid, picked is not None)
    for aid in ("tableAutofit", "tableDelete", "tbl_delete_table", *(a[0] for a in AUTOFIT_ITEMS)):
        reg.set_enabled(aid, picked is not None)


def align_cells(window: LecternWindow, horizontal: str, vertical: str) -> Any:
    result = _run_on_cells(
        window,
        "lectern.table.align_cells",
        horizontal=_HORIZONTAL[horizontal],
        vertical=_VERTICAL[vertical],
    )
    sync_table_tools(window)
    return result


def install_table_tools(window: LecternWindow) -> None:
    """Register the commands above on ``window``."""
    for aid, label, option in TABLE_OPTIONS:
        register(
            window,
            aid,
            label,
            lambda o=option: toggle_table_option(window, o),
            tip=TABLE_OPTION_TIP,
            checkable=True,
            icon=get_office_icon("insertTable"),
        )
    for aid, label, mode in AUTOFIT_ITEMS:
        register(
            window,
            aid,
            label,
            lambda m=mode: autofit(window, m),
            icon=get_office_icon("autofit"),
        )
    register_menu(
        window,
        "tableAutofit",
        "自动调整",
        build_autofit_menu,
        tip=AUTOFIT_TIP,
        icon=get_office_icon("autofit"),
    )
    for aid, label, horizontal, vertical in CELL_ALIGNMENTS:
        register(
            window,
            aid,
            label,
            lambda h=horizontal, v=vertical: align_cells(window, h, v),
            checkable=True,
            icon=get_office_icon(cell_alignment_icon(horizontal, vertical)),
        )
    register(
        window,
        "tbl_delete_table",
        "删除表格(&T)",
        lambda: delete_table(window),
        tip="删除整个表格",
        icon=get_office_icon("deleteTable"),
    )
    register_menu(
        window,
        "tableDelete",
        "删除",
        build_delete_menu,
        tip="删除行、列或整个表格",
        icon=get_office_icon("deleteTable"),
    )
    register(window, "tableSplitCell", "拆分单元格(&P)...", lambda: split_cells(window))

    scene = workspace(window).scene
    for signal in (scene.selectionChanged, scene.contentEdited, scene.cellSelectionChanged):
        signal.connect(lambda: sync_table_tools(window))
    sync_table_tools(window)
