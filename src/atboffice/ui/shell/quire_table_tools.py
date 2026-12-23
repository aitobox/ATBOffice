# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table Tools > Layout: AutoFit, cell size, the nine alignments and cell margins (#870)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import QDialog, QDoubleSpinBox, QMenu, QWidget

from atboffice.core.action_registry import ActionSpec
from atboffice.core.fault_guard import is_alive
from atboffice.core.i18n import safe_tr
from atboffice.modules.writer.dialogs.table_options import PT_PER_CM, TableOptionsDialog
from atboffice.ui.icons import get_office_icon, register_office_icon
from atboffice.ui.styles.luna_2003 import ui_font_style

if TYPE_CHECKING:
    from atboffice.ui.shell.quire_window import QuireWindow

#: AutoFit menu: action id, label, ``quire.table.autofit`` mode.
AUTOFIT_ITEMS: tuple[tuple[str, str, str], ...] = (
    ("tableAutofitContents", "根据内容自动调整表格", "contents"),
    ("tableAutofitWindow", "根据窗口自动调整表格", "window"),
    ("tableFixedWidth", "固定列宽", "fixed"),
)

#: The 3 x 3 alignment buttons, row by row: action id, label, horizontal, vertical.
CELL_ALIGNMENTS: tuple[tuple[str, str, str, str], ...] = (
    ("cellAlignTopLeft", "靠上两端对齐", "both", "top"),
    ("cellAlignTopCenter", "靠上居中对齐", "center", "top"),
    ("cellAlignTopRight", "靠上右对齐", "right", "top"),
    ("cellAlignMiddleLeft", "中部两端对齐", "both", "center"),
    ("cellAlignMiddleCenter", "水平居中", "center", "center"),
    ("cellAlignMiddleRight", "中部右对齐", "right", "center"),
    ("cellAlignBottomLeft", "靠下两端对齐", "both", "bottom"),
    ("cellAlignBottomCenter", "靠下居中对齐", "center", "bottom"),
    ("cellAlignBottomRight", "靠下右对齐", "right", "bottom"),
)


def add_ribbon_sync(window: QuireWindow, sync: Callable[[], None], owner: QWidget) -> None:
    """Call ``sync`` whenever the toolbars follow the caret, while ``owner`` exists."""
    window.ribbon_syncs.append((owner, sync))


def run_ribbon_syncs(window: QuireWindow) -> None:
    window.ribbon_syncs[:] = [(o, s) for o, s in window.ribbon_syncs if is_alive(o)]
    for _owner, sync in window.ribbon_syncs:
        sync()


def size_spin(
    parent: QWidget | None, name: str, prefix: str, label: str, minimum: float = 0.0
) -> QDoubleSpinBox:
    """A ribbon size box in centimetres; ``prefix`` and ``label`` are Chinese source text."""
    spin = QDoubleSpinBox(parent)
    spin.setObjectName(name)
    spin.setRange(minimum, 55.87)
    spin.setDecimals(2)
    spin.setSingleStep(0.1)
    spin.setKeyboardTracking(False)
    spin.setFont(ui_font_style("subheadline"))
    spin.setFixedHeight(26)
    spin.setPrefix(safe_tr(prefix) + " ")
    spin.setSuffix(" " + safe_tr("厘米"))
    spin.setAccessibleName(safe_tr(label))
    spin.setToolTip(safe_tr(label))
    return spin


def _context(window: QuireWindow) -> dict[str, Any] | None:
    return window.writer_view.canvas_view.get_current_table_context()


def cell_size_box(window: QuireWindow, which: str) -> Callable[[QWidget | None], QWidget]:
    """The Table Row Height / Table Column Width box; it follows the caret's cell."""
    is_row = which == "height"
    canvas = window.writer_view.canvas_view

    def build(parent: QWidget | None) -> QWidget:
        spin = size_spin(
            parent,
            f"Quire_Table{'RowHeight' if is_row else 'ColumnWidth'}Spin",
            "高度" if is_row else "宽度",
            "表格行高" if is_row else "表格列宽",
        )

        def sync() -> None:
            ctx = _context(window)
            spin.blockSignals(True)
            spin.setEnabled(ctx is not None)
            if ctx is not None:
                table = ctx["tbl"]
                if is_row:
                    size = table.rows[ctx["row_idx"]].tr_pr.h
                    if not size and spin.isVisible():  # an automatic height: the one laid out
                        size = canvas._laid_out_row_heights(table)[ctx["row_idx"]]
                else:
                    size = table.grid[ctx["col_idx"]] if ctx["col_idx"] < len(table.grid) else 0.0
                spin.setValue(float(size or 0.0) / PT_PER_CM)
            spin.blockSignals(False)

        def apply(cm: float) -> None:
            if cm > 0:
                window.run_command("quire.table.set_size", {which: round(cm * PT_PER_CM, 2)})
            sync()

        spin.valueChanged.connect(apply)
        add_ribbon_sync(window, sync, spin)
        sync()
        return spin

    return build


def open_table_options(window: QuireWindow) -> Any:
    ctx = _context(window)
    if ctx is None:
        window.show_status_message(safe_tr("请先将光标置于表格中"))
        return None
    from atboffice.modules.writer.layout.table_layout import resolve_table_style_props

    margins = resolve_table_style_props(window.writer_view.canvas_view.doc, ctx["tbl"])["cell_mar"]
    dialog = TableOptionsDialog(margins, ctx["tbl"].tbl_pr.cell_spacing, window)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    values = dialog.values()
    return window.run_command("quire.table.set_margins", values) if values else None


def autofit_menu(window: QuireWindow) -> Callable[[], QMenu]:
    def build() -> QMenu:
        menu = QMenu(window)
        for aid, _label, _mode in AUTOFIT_ITEMS:
            action = window.action_registry.get_action(aid)
            if action is not None:
                menu.addAction(action)
        return menu

    return build


def sync_cell_alignment(window: QuireWindow) -> None:
    """Check the alignment button that describes the caret's cell and paragraph."""
    from atboffice.modules.writer.models.document import info
    from atboffice.modules.writer.models.styles import resolve_p_props_readonly

    canvas = window.writer_view.canvas_view
    ctx = _context(window)
    now: tuple[str, str] | None = None
    if ctx is not None and ctx["cell"] is not None:
        para = (info(canvas.doc, canvas.controller.pos.para_id) or {}).get("p")
        jc = (resolve_p_props_readonly(canvas.doc, para).jc if para is not None else "") or "left"
        now = ("both" if jc in ("left", "start") else jc, ctx["cell"].tc_pr.v_align or "top")
    for aid, _label, horizontal, vertical in CELL_ALIGNMENTS:
        window.action_registry.set_checked(aid, now == (horizontal, vertical))


def _alignment_icon(horizontal: str, vertical: str) -> str:
    """Register (once) and name the icon of an alignment button: three lines in a cell."""
    name = f"cellAlign_{horizontal}_{vertical}"
    top = {"top": 3.5, "center": 6.0, "bottom": 8.5}[vertical]
    lines = ""
    for i, width in enumerate((9.0, 5.0, 9.0) if horizontal != "both" else (9.0, 9.0, 5.0)):
        x = {"both": 3.5, "center": 8.0 - width / 2, "right": 12.5 - width}[horizontal]
        lines += f'<path d="M{x} {top + i * 2}h{width}" stroke="#333"/>'
    register_office_icon(
        name,
        '<rect x="1.5" y="1.5" width="13" height="13" fill="#fff" stroke="#556"/>' + lines,
    )
    return name


def install_table_tools(window: QuireWindow) -> None:
    """Register the commands above on ``window``."""
    reg = window.action_registry

    def add(spec: ActionSpec) -> None:
        if reg.get_spec(spec.id) is None:
            reg.register_action(spec, parent=window)

    for aid, label, mode in AUTOFIT_ITEMS:
        add(
            ActionSpec(
                id=aid,
                label=label,
                icon=get_office_icon("autofit"),
                command="quire.table.autofit",
                params=lambda m=mode: {"mode": m},
            )
        )
    add(
        ActionSpec(
            id="tableAutofit",
            label="自动调整",
            tip="根据内容或窗口调整表格的列宽，或固定列宽",
            icon=get_office_icon("autofit"),
            is_drop=True,
            command="quire.table.autofit",
            params=lambda: {"mode": "contents"},
        )
    )
    for aid, label, horizontal, vertical in CELL_ALIGNMENTS:
        add(
            ActionSpec(
                id=aid,
                label=label,
                icon=get_office_icon(_alignment_icon(horizontal, vertical)),
                checkable=True,
                command="quire.table.align_cells",
                params=lambda h=horizontal, v=vertical: {"horizontal": h, "vertical": v},
            )
        )
    add(
        ActionSpec(
            id="tableCellMargins",
            label="单元格边距...",
            tip="设置表格的默认单元格边距和单元格间距",
            icon=get_office_icon("tableProps"),
        )
    )
    reg.set_handler("tableCellMargins", lambda: open_table_options(window))
