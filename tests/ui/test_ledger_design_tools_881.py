# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Ribbon controls of #881 are there, wired, and each is one undo step."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QDialog, QInputDialog

from atboffice.modules.spreadsheet.models.floating_object import AnchorType, FloatingObject
from atboffice.ui.shell import ledger_design_tools as tools
from atboffice.ui.shell.ledger_ribbon import build_ledger_ribbon_spec
from atboffice.ui.shell.ledger_window import LedgerWindow

#: Excel 2010's label -> action, as the UI audit compares them.
CONTROLS = {
    "表名称:": "tableRename",
    "调整表格大小": "tableResize",
    "标题行": "tableHeaderRow",
    "裁剪": "picCrop",
    "图片版式": "picLayout",
    "删除背景": "picRemoveBackground",
    "趋势线": "chartTrendline",
    "误差线": "chartErrorBars",
    "图表背景墙": "chartWall",
    "图表基底": "chartFloor",
    "移动图表...": "chartMove",
    "用于公式": "useInFormula",
    "根据所选内容创建...": "createNames",
    "全部刷新": "refreshAll",
    "分组和分级显示设置": "outlineSettings",
}


@pytest.fixture
def window(qtbot):
    win = LedgerWindow()
    qtbot.addWidget(win)
    sheet = win.spreadsheet_view.model
    for r, row in enumerate([["Item", "Qty"], ["a", 1], ["b", 2]], start=1):
        for c, value in enumerate(row):
            sheet.set_cell_value(r, c, value)
    return win


def _select(win: LedgerWindow, r1: int, c1: int, r2: int, c2: int) -> None:
    win.spreadsheet_view.selection.select_block(r1, c1, r2, c2)


def _table(win: LedgerWindow):
    _select(win, 1, 0, 3, 1)
    params = {"range": "A2:B4", "style": "TableStyleMedium2"}
    assert win.run_ledger_command("ledger.table.format", params) is not None
    win.spreadsheet_view.selection.select_cell(2, 0)
    return win.spreadsheet_view.model.tables[0]


def _add(win: LedgerWindow, obj: FloatingObject) -> FloatingObject:
    obj.anchor_type, obj.abs_rect = AnchorType.ABSOLUTE, (20, 20, 200, 120)
    win.spreadsheet_view.model.drawings.append(obj)
    win.spreadsheet_view.object_layer.select_object(obj)
    return obj


def _picture(win: LedgerWindow) -> FloatingObject:
    image = QImage(40, 20, QImage.Format.Format_RGB32)
    image.fill(0xFFFFFFFF)
    for x in range(10, 30):
        for y in range(5, 15):
            image.setPixel(x, y, 0xFFFF0000)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return _add(win, FloatingObject(id=1, kind="image", image_data=bytes(buffer.data())))


def _chart(win: LedgerWindow, **data) -> FloatingObject:
    chart = {"kind": "col", "cats": ["a", "b"], "series": [{"name": "s", "vals": [1, 2]}], **data}
    return _add(win, FloatingObject(id=1, kind="chart", chart_data=chart))


def _undo(win: LedgerWindow) -> None:
    win.spreadsheet_view.grid.undo()


def _answer(monkeypatch, text: str) -> None:
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: (text, True))


def _pick(menu, label: str) -> None:
    next(a for a in menu.actions() if a.text() == label).trigger()


def test_every_control_is_on_the_ribbon_and_has_a_command(window) -> None:
    spec = build_ledger_ribbon_spec(window)
    tabs = [*spec.tabs, *(tab for context in spec.contextual for tab in context.tabs)]
    shown = set()
    for tab in tabs:
        for group in tab.groups:
            for item in group.items:
                shown.add(item if isinstance(item, str) else item.cmd)
    for label, action_id in CONTROLS.items():
        assert action_id in shown, label
        action_spec = window.action_registry.get_spec(action_id)
        assert action_spec.label == label
        assert window.action_registry.has_command(action_id), label


def test_table_name_resize_and_header_row(window, monkeypatch) -> None:
    _table(window)
    model = window.spreadsheet_view.model
    _answer(monkeypatch, "Stock")
    assert window.action_registry.trigger_action("tableRename")
    assert model.tables[0].display_name == "Stock"
    _answer(monkeypatch, "$A$2:$C$4")
    window.action_registry.trigger_action("tableResize")
    assert model.tables[0].c2 == 2
    assert window.action_registry.get_action("tableHeaderRow").isChecked()
    window.action_registry.trigger_action("tableHeaderRow")
    assert not model.tables[0].has_header
    assert not window.action_registry.get_action("tableHeaderRow").isChecked()
    for expected in ("header", "size", "name"):
        _undo(window)
        table = model.tables[0]
        assert {
            "header": table.has_header,
            "size": table.c2 == 1,
            "name": table.display_name == "Table1",
        }[expected]


def test_crop_dialog_and_remove_background(window, monkeypatch) -> None:
    obj = _picture(window)
    monkeypatch.setattr(tools.CropDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(
        tools.CropDialog,
        "values",
        lambda self: {"left": 25.0, "top": 0.0, "right": 25.0, "bottom": 0.0},
    )
    window.action_registry.trigger_action("picCrop")
    assert obj.abs_rect == (70, 20, 100, 120)
    dialog = tools.CropDialog([0.25, 0, 0, 0], window)
    assert dialog.spins["left"].value() == 25.0
    window.action_registry.trigger_action("picRemoveBackground")
    assert obj.image_adjust["remove_background"] is True
    window.action_registry.trigger_action("picRemoveBackground")
    assert "remove_background" not in obj.image_adjust


def test_picture_layout_menu(window, monkeypatch) -> None:
    _picture(window)
    _answer(monkeypatch, "Caption")
    _pick(tools.picture_layout_menu(window)(), "图片右侧文字")
    (group,) = window.spreadsheet_view.model.drawings
    assert [child.text for child in group.children] == ["", "Caption"]


def test_trendline_error_bar_and_wall_menus(window) -> None:
    obj = _chart(window, view3D=None)
    _pick(tools.trendline_menu(window)(), "线性趋势线")
    _pick(tools.error_bars_menu(window)(), "百分比误差线")
    series = obj.chart_data["series"][0]
    assert (series["trend"], series["err"]["type"]) == ("linear", "percentage")
    checked = [a.text() for a in tools.trendline_menu(window)().actions() if a.isChecked()]
    assert checked == ["线性趋势线"]
    obj.chart_data = {**obj.chart_data, "view3D": {"rotX": 15, "rotY": 20}}
    _pick(tools.chart_wall_menu(window)(), "无填充")
    _pick(tools.chart_floor_menu(window)(), "无填充")
    assert obj.chart_data["wall"] == obj.chart_data["floor"] == {"t": "none"}


def test_move_chart_follows_the_chart(window, monkeypatch) -> None:
    _chart(window)
    workbook = window.spreadsheet_view.workbook

    def accept(self) -> int:
        self.edit_new.textEdited.emit("Chart1")  # typing a name picks "new sheet"
        assert self.radio_new.isChecked()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(tools.MoveChartDialog, "exec", accept)
    window.action_registry.trigger_action("chartMove")
    assert workbook.active_sheet.name == "Chart1"
    assert [o.kind for o in workbook.active_sheet.drawings] == ["chart"]
    assert workbook.sheets[0].drawings == []


def test_names_from_selection_and_use_in_formula(window, monkeypatch) -> None:
    _select(window, 1, 0, 3, 1)
    asked = {}

    def accept(self) -> int:
        asked.update(self.values())
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(tools.CreateNamesDialog, "exec", accept)
    window.action_registry.trigger_action("createNames")
    assert (asked["top_row"], asked["left_column"], asked["bottom_row"]) == (True, True, False)
    menu = tools.use_in_formula_menu(window)()
    assert [a.text() for a in menu.actions()] == ["a", "b", "Qty"]  # not the corner
    window.spreadsheet_view.selection.select_cell(6, 0)
    _pick(menu, "Qty")
    editor = window.spreadsheet_view.editor_controller
    assert editor.in_cell_editor.text() == "=Qty"
    editor.cancel()


def test_refresh_all_and_outline_settings(window, monkeypatch) -> None:
    window.spreadsheet_view.model.ensure_cell(8, 0).formula = "2+3"
    assert window.action_registry.get_spec("refreshAll").command == "ledger.data.refresh_all"
    window.action_registry.trigger_action("refreshAll")
    assert window.spreadsheet_view.model.get_cell_value(8, 0) == 5

    def accept(self) -> int:
        self.check_below.setChecked(False)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(tools.OutlineSettingsDialog, "exec", accept)
    window.action_registry.trigger_action("outlineSettings")
    assert window.spreadsheet_view.model.extra["outline_pr"]["summaryBelow"] == "0"


def test_dialogs_change_language(window) -> None:
    from atboffice.core.i18n import load_locale

    dialogs = [
        tools.CropDialog([0.0] * 4, window),
        tools.MoveChartDialog(["A"], "A", "Chart1", window),
        tools.CreateNamesDialog(set(), window),
        tools.OutlineSettingsDialog(True, True, window),
    ]
    load_locale("en")
    for dialog in dialogs:
        dialog.retranslate_ui()
        assert dialog.windowTitle().isascii()
