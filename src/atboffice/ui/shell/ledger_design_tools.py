# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Contextual and Formulas/Data controls of Excel 2010's Ribbon for Ledger (#881).

- Table Tools > Design: Table Name, Resize Table, Header Row.
- Picture Tools > Format: Crop, Picture Layout, Remove Background.
- Chart Tools: Trendline, Error Bars, Chart Wall, Chart Floor, Move Chart.
- Formulas > Defined Names: Use in Formula, Create from Selection.
- Data: Refresh All, Group and Outline settings.

Actions that need no question are bound to their ``ledger.*`` command; the others ask
first and then run one.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from atboffice.core.action_registry import ActionSpec
from atboffice.core.i18n import safe_tr
from atboffice.modules.spreadsheet.views import object_menu
from atboffice.ui.icons import get_office_icon
from atboffice.ui.shell.ledger_object_tools import (
    _adjustments,
    _chart_data,
    _choice,
    _menu,
    _run,
    _selected,
    format_chart,
)
from atboffice.ui.shell.ledger_ribbon_commands import _register
from atboffice.ui.shell.ledger_ribbon_tools import active_table

if TYPE_CHECKING:
    from atboffice.ui.shell.ledger_window import LedgerWindow

TRENDLINE_ITEMS = (
    ("none", "无趋势线"),
    ("linear", "线性趋势线"),
    ("exponential", "指数趋势线"),
    ("logarithmic", "对数趋势线"),
    ("polynomial", "多项式趋势线"),
    ("power", "幂趋势线"),
    ("moving_average", "双周期移动平均"),
)
ERROR_BAR_ITEMS = (
    ("none", "无误差线"),
    ("standard_error", "标准误差误差线"),
    ("percentage", "百分比误差线"),
    ("standard_deviation", "标准偏差误差线"),
)
CAPTION_ITEMS = (
    ("below", "图片下方标题"),
    ("overlay", "图片上叠加标题"),
    ("right", "图片右侧文字"),
)


def _buttons(dialog: QDialog) -> QDialogButtonBox:
    box = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dialog
    )
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


# -- Table Tools > Design ----------------------------------------------------------------


def _table(window: LedgerWindow) -> Any | None:
    table = active_table(window)
    if table is None:
        QMessageBox.information(window, safe_tr("表格"), safe_tr("请先选择表格中的一个单元格。"))
    return table


def rename_table(window: LedgerWindow) -> bool:
    table = _table(window)
    if table is None:
        return False
    old = table.display_name or table.name
    name, ok = QInputDialog.getText(
        window, safe_tr("表名称"), safe_tr("表名称:"), QLineEdit.EchoMode.Normal, old
    )
    if not ok or name.strip() == old:
        return False
    params = {"table": old, "name": name}
    return window.run_ledger_command("ledger.table.rename", params) is not None


def resize_table(window: LedgerWindow) -> bool:
    from atboffice.modules.spreadsheet.commands._common import a1

    table = _table(window)
    if table is None:
        return False
    now = a1((table.r1, table.c1, table.r2, table.c2))
    text, ok = QInputDialog.getText(
        window,
        safe_tr("调整表格大小"),
        safe_tr("为表格选择新的数据区域:"),
        QLineEdit.EchoMode.Normal,
        now,
    )
    if not ok or text.strip().upper() == now:
        return False
    params = {"table": table.name, "range": text.replace("$", "").strip()}
    return window.run_ledger_command("ledger.table.resize", params) is not None


def toggle_header_row(window: LedgerWindow) -> bool:
    table = _table(window)
    done = False
    if table is not None:
        params = {"table": table.name, "show": not table.has_header}
        done = window.run_ledger_command("ledger.table.header_row", params) is not None
    sync_header_row(window)
    return done


def sync_header_row(window: LedgerWindow) -> None:
    table = active_table(window)
    window.action_registry.set_checked("tableHeaderRow", bool(table and table.has_header))


# -- Picture Tools > Format ----------------------------------------------------------------


class CropDialog(QDialog):
    """How much to cut from each side of the picture, in percent of the whole picture."""

    SIDES = (("left", "左(&L):"), ("top", "上(&T):"), ("right", "右(&R):"), ("bottom", "下(&B):"))

    def __init__(self, crop: list[float], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        form = QFormLayout(self)
        self.spins: dict[str, QDoubleSpinBox] = {}
        for (side, _label), value in zip(self.SIDES, crop, strict=True):
            spin = QDoubleSpinBox(self)
            spin.setRange(0.0, 99.0)
            spin.setDecimals(1)
            spin.setSuffix("%")
            spin.setValue(value * 100.0)
            self.spins[side] = spin
            form.addRow(" ", spin)
        self._labels = [form.labelForField(spin) for spin in self.spins.values()]
        form.addRow(_buttons(self))
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("裁剪图片"))
        for label, (_side, text) in zip(self._labels, self.SIDES, strict=True):
            label.setText(safe_tr(text))

    def values(self) -> dict[str, float]:
        return {side: spin.value() for side, spin in self.spins.items()}


def crop_picture(window: LedgerWindow) -> bool:
    if _selected(window, "image") is None:
        return False
    dlg = CropDialog(list(_adjustments(window).get("crop") or [0.0] * 4), window)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    return _run(window, "ledger.picture.crop", "image", **dlg.values())


def remove_background(window: LedgerWindow) -> bool:
    """Remove the background, or bring it back when it was removed."""
    removed = bool(_adjustments(window).get("remove_background"))
    return _run(window, "ledger.picture.adjust", "image", remove_background=not removed)


def add_caption(window: LedgerWindow, layout: str) -> bool:
    obj = _selected(window, "image")
    if obj is None:
        return False
    text, ok = QInputDialog.getText(
        window, safe_tr("图片版式"), safe_tr("标题文字:"), QLineEdit.EchoMode.Normal, obj.name
    )
    return ok and _run(window, "ledger.picture.caption", "image", layout=layout, text=text)


def picture_layout_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        for layout, label in CAPTION_ITEMS:
            object_menu.add_command(menu, safe_tr(label), lambda k=layout: add_caption(window, k))

    return _menu(window, fill)


# -- Chart Tools ----------------------------------------------------------------------------


def _first_series(window: LedgerWindow) -> dict[str, Any]:
    return next(iter(_chart_data(window).get("series") or []), {})


def trendline_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        from atboffice.modules.spreadsheet.commands.charts import TRENDLINES

        now = str(_first_series(window).get("trend") or "")
        for key, label in TRENDLINE_ITEMS:
            _choice(
                menu,
                safe_tr(label),
                lambda k=key: format_chart(window, trendline=k),
                TRENDLINES[key] == now,
            )

    return _menu(window, fill)


def error_bars_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    def fill(menu: QMenu) -> None:
        from atboffice.modules.spreadsheet.commands.charts import ERROR_BARS

        now = (_first_series(window).get("err") or {}).get("type")
        for key, label in ERROR_BAR_ITEMS:
            _choice(
                menu,
                safe_tr(label),
                lambda k=key: format_chart(window, error_bars=k),
                (ERROR_BARS[key] or {}).get("type") == now,
            )

    return _menu(window, fill)


def _wall_menu(window: LedgerWindow, setting: str, key: str) -> Callable[[], QMenu]:
    def pick() -> bool:
        if _selected(window, "chart") is None:
            return False
        start = QColor(str((_chart_data(window).get(key) or {}).get("c") or "#FFFFFF"))
        color = QColorDialog.getColor(start, window, safe_tr("填充颜色"))
        return color.isValid() and format_chart(window, **{setting: color.name().upper()})

    def fill(menu: QMenu) -> None:
        now = _chart_data(window).get(key)
        for value, label, checked in (
            ("none", "无填充", bool(now) and now.get("t") == "none"),
            ("auto", "自动", not now),
        ):
            _choice(
                menu,
                safe_tr(label),
                lambda v=value: format_chart(window, **{setting: v}),
                checked,
            )
        menu.addSeparator()
        object_menu.add_command(menu, safe_tr("其他颜色..."), pick)

    return _menu(window, fill)


def chart_wall_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    return _wall_menu(window, "wall_fill", "wall")


def chart_floor_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    return _wall_menu(window, "floor_fill", "floor")


class MoveChartDialog(QDialog):
    """Move Chart: a new sheet, or an object in one the workbook has."""

    def __init__(
        self, sheets: list[str], current: str, new_name: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        form = QFormLayout(self)
        self.radio_new = QRadioButton(self)
        self.edit_new = QLineEdit(new_name, self)
        self.radio_in = QRadioButton(self)
        self.combo_in = QComboBox(self)
        self.combo_in.addItems(sheets)
        self.combo_in.setCurrentText(current)
        self.radio_in.setChecked(True)
        form.addRow(self.radio_new, self.edit_new)
        form.addRow(self.radio_in, self.combo_in)
        self.edit_new.textEdited.connect(lambda _t: self.radio_new.setChecked(True))
        self.combo_in.activated.connect(lambda _i: self.radio_in.setChecked(True))
        form.addRow(_buttons(self))
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("移动图表"))
        self.radio_new.setText(safe_tr("新工作表(&S):"))
        self.radio_in.setText(safe_tr("对象位于(&O):"))

    def target(self) -> str:
        if self.radio_new.isChecked():
            return self.edit_new.text().strip()
        return self.combo_in.currentText()


def move_chart(window: LedgerWindow) -> bool:
    if _selected(window, "chart") is None:
        return False
    view = window.spreadsheet_view
    names = [sheet.name for sheet in view.workbook.sheets]
    number = 1
    while f"chart{number}" in {name.lower() for name in names}:
        number += 1
    dlg = MoveChartDialog(names, view.model.name, f"Chart{number}", window)
    if dlg.exec() != QDialog.DialogCode.Accepted or dlg.target() == view.model.name:
        return False
    done = _run(window, "ledger.chart.move", "chart", to_sheet=dlg.target())
    if done:
        view.object_layer.select_object(None)
        target = dlg.target().lower()
        index = [sheet.name.lower() for sheet in view.workbook.sheets].index(target)
        view.workbook.set_active_sheet_index(index)
    return done


# -- Formulas > Defined Names -----------------------------------------------------------------


def use_in_formula_menu(window: LedgerWindow) -> Callable[[], QMenu]:
    """The names a formula on this sheet can use; choosing one types it."""

    def fill(menu: QMenu) -> None:
        from atboffice.modules.spreadsheet.models import defined_names

        view = window.spreadsheet_view
        workbook = view.workbook
        here = list(workbook.sheets).index(view.model)
        names = {
            dn.name for dn in defined_names.visible(workbook) if dn.local_sheet_id in (None, here)
        }
        for name in sorted(names, key=str.lower):
            object_menu.add_command(
                menu,
                name.replace("&", "&&"),
                lambda n=name: view.editor_controller.insert_text(n),
            )
        if not names:
            menu.addAction(safe_tr("(没有已定义的名称)")).setEnabled(False)

    return _menu(window, fill)


class CreateNamesDialog(QDialog):
    """Create Names from Selection: where the labels are."""

    SIDES = (
        ("top_row", "首行(&T)"),
        ("left_column", "最左列(&L)"),
        ("bottom_row", "末行(&B)"),
        ("right_column", "最右列(&R)"),
    )

    def __init__(self, checked: set[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.boxes = {side: QCheckBox(self) for side, _label in self.SIDES}
        for side, box in self.boxes.items():
            box.setChecked(side in checked)
            layout.addWidget(box)
        layout.addWidget(_buttons(self))
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("以选定区域创建名称"))
        for side, label in self.SIDES:
            self.boxes[side].setText(safe_tr(label))

    def values(self) -> dict[str, bool]:
        return {side: box.isChecked() for side, box in self.boxes.items()}


def create_names(window: LedgerWindow) -> bool:
    from atboffice.modules.spreadsheet.commands._common import a1

    view = window.spreadsheet_view
    pr = view.selection.primary_range
    rect = (pr.min_r, pr.min_c, pr.max_r, pr.max_c)

    def label_at(r: int, c: int) -> bool:
        return isinstance(view.model.get_cell_value(r, c), str)

    # As Excel does, tick the edges that hold text.
    checked = set()
    if rect[2] > rect[0] and label_at(rect[0], rect[3]):
        checked.add("top_row")
    if rect[3] > rect[1] and label_at(rect[2], rect[1]):
        checked.add("left_column")
    dlg = CreateNamesDialog(checked, window)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    params = {"range": a1(rect), "sheet": view.model.name, **dlg.values()}
    return window.run_ledger_command("ledger.name.create_from_selection", params) is not None


# -- Data ---------------------------------------------------------------------------------------


class OutlineSettingsDialog(QDialog):
    """Group and Outline > Settings: where summary rows and columns are."""

    def __init__(self, below: bool, right: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        self.check_below = QCheckBox(self)
        self.check_below.setChecked(below)
        self.check_right = QCheckBox(self)
        self.check_right.setChecked(right)
        for widget in (self.check_below, self.check_right, _buttons(self)):
            layout.addWidget(widget)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(safe_tr("分级显示设置"))
        self.check_below.setText(safe_tr("明细数据的下方(&B)"))
        self.check_right.setText(safe_tr("明细数据的右侧(&R)"))


def outline_settings(window: LedgerWindow) -> bool:
    from atboffice.modules.spreadsheet.models import outline

    sheet = window.spreadsheet_view.model
    dlg = OutlineSettingsDialog(
        not outline.summary_first(sheet, "row"), not outline.summary_first(sheet, "col"), window
    )
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    params = {
        "sheet": sheet.name,
        "summary_below": dlg.check_below.isChecked(),
        "summary_right": dlg.check_right.isChecked(),
    }
    done = window.run_ledger_command("ledger.outline.settings", params) is not None
    window.spreadsheet_view.grid.outline_changed()
    return done


def install_ledger_design_tools(window: LedgerWindow) -> None:
    """Register the commands above on ``window``."""
    drop: Callable[[LedgerWindow], Any] = lambda _w: None  # noqa: E731 - the menu does the work
    commands: tuple[tuple[str, str, str, Callable[[LedgerWindow], Any]], ...] = (
        ("tableRename", "表名称:", "tableProps", rename_table),
        ("tableResize", "调整表格大小", "table", resize_table),
        ("picCrop", "裁剪", "picture", crop_picture),
        ("picRemoveBackground", "删除背景", "picture", remove_background),
        ("picLayout", "图片版式", "picture", drop),
        ("chartTrendline", "趋势线", "chart", drop),
        ("chartErrorBars", "误差线", "chart", drop),
        ("chartWall", "图表背景墙", "chart", drop),
        ("chartFloor", "图表基底", "chart", drop),
        ("chartMove", "移动图表...", "chart", move_chart),
        ("useInFormula", "用于公式", "fx", drop),
        ("createNames", "根据所选内容创建...", "table", create_names),
        ("outlineSettings", "分组和分级显示设置", "group", outline_settings),
    )
    for aid, label, icon, handler in commands:
        _register(window, aid, label, lambda h=handler: h(window), icon=get_office_icon(icon))
    _register(
        window,
        "tableHeaderRow",
        "标题行",
        lambda: toggle_header_row(window),
        checkable=True,
        icon=get_office_icon("tableProps"),
    )
    registry = window.action_registry
    if registry.get_spec("refreshAll") is None:
        registry.register_action(
            ActionSpec(
                id="refreshAll",
                label="全部刷新",
                icon=get_office_icon("calcNow"),
                command="ledger.data.refresh_all",
            ),
            parent=window,
        )
    selection = window.spreadsheet_view.selection
    selection.selection_changed.connect(lambda *_: sync_header_row(window))
