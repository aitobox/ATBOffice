# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Chinese conversion, sparklines, text effects and the toolbar's commands in Ledger (#970)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from atboffice.core.settings import AppSettings
from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.spreadsheet.dialogs.sparkline_dialog import SparklineDialog
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import CellAnchorPoint, FloatingObject
from atboffice.modules.spreadsheet.models.sheet_model import CellData, RichTextRun
from atboffice.modules.spreadsheet.views.object_menu import object_image
from atboffice.ui.dialogs.chinese_conversion_dialog import ChineseConversionDialog
from atboffice.ui.dialogs.customize_toolbar_dialog import MAX_COMMANDS, CustomizeToolbarDialog
from atboffice.ui.dialogs.text_effects_dialog import TextEffectsDialog
from atboffice.ui.shell.ledger_ribbon import build_ledger_ribbon_spec
from atboffice.ui.shell.ledger_window import LedgerWindow
from tests.spreadsheet.ledger_command_helpers import Book

#: Excel 2010's label -> action, as the UI audit compares them.
CONTROLS = {
    ("ribbon", "审阅", "繁转简"): "toSimplified",
    ("ribbon", "审阅", "简转繁"): "toTraditional",
    ("ribbon", "审阅", "简繁转换"): "convertChinese",
    ("ribbon", "插入", "盈亏"): "sparklineWinLoss",
    ("contextual", "绘图工具 / 格式", "设置文字效果格式..."): "formatTextEffects",
    ("contextual", "图表工具 / 格式", "设置文字效果格式..."): "formatTextEffects",
    ("backstage", "File", "自定义工具栏"): "customizeToolbar",
}


@pytest.fixture(autouse=True)
def _reset_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


@pytest.fixture
def win(qapp: QApplication):
    window = LedgerWindow()
    window.set_theme("blue", style="ribbon")
    yield window
    window.set_modified(False)
    window.close()


def _answer(monkeypatch, cls: type, fill=lambda dialog: None) -> list[Any]:
    shown: list[Any] = []

    def run(self) -> QDialog.DialogCode:
        shown.append(self)
        fill(self)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(cls, "exec", run)
    return shown


def _object(kind: str, **kw: Any) -> FloatingObject:
    ends = {"from_point": CellAnchorPoint(col=1, row=1), "to_point": CellAnchorPoint(col=5, row=9)}
    return FloatingObject(id=7, name=kind, kind=kind, **ends, **kw)


def _chart(**data: Any) -> FloatingObject:
    sample = ChartData.create_sample().to_dict()
    return _object("chart", chart_data={**sample, "title": "Sales", **data})


def _select(win: LedgerWindow, obj: FloatingObject) -> FloatingObject:
    layer = win.spreadsheet_view.object_layer
    layer.add_object(obj)
    layer.select_object(obj)
    return obj


def _object_7(win: LedgerWindow) -> FloatingObject:
    return next(o for o in win.spreadsheet_view.model.drawings if o.id == 7)


def test_controls_are_found_by_the_audit(win: LedgerWindow) -> None:
    from scripts.office_diff.diff_msoffice_ui import match_control
    from scripts.office_diff.extract_atboffice_ui import (
        extract_action_registry,
        extract_ribbon_tree,
    )

    live = {
        "action_registry": extract_action_registry(win),
        "ribbon": extract_ribbon_tree(win, build_ledger_ribbon_spec(win)),
    }
    for (section, tab, label), action_id in CONTROLS.items():
        row = match_control(
            app="excel", section=section, tab=tab, group="", control_name=label, atb_data=live
        )
        assert (row["status"], row["matched_action_id"]) == ("MATCH", action_id), label


# -- Chinese conversion -----------------------------------------------------------------


def _chinese_book() -> Book:
    book = Book()
    sheet = book.sheet()
    sheet.set_cell_value(0, 0, "汉语")
    sheet.set_cell(1, 0, CellData(value="简体", formula='="简"&"体"'))
    sheet.set_cell(2, 0, CellData(value=12))
    runs = [RichTextRun("软件", bold=True), RichTextRun("开发")]
    sheet.set_cell(0, 1, CellData(value="软件开发", rich_runs=runs))
    return book


def test_text_is_converted_and_undone_in_one_step() -> None:
    book = _chinese_book()
    assert book.ok("ledger.text.convert_chinese", to="traditional")["changed"] == 2
    assert (book.value("A1"), book.value("A2"), book.value("A3")) == ("漢語", "简体", 12)
    cell = book.cell("B1")
    assert cell.value == "".join(r.text for r in cell.rich_runs)
    assert cell.value != "软件开发" and cell.rich_runs[0].bold
    assert book.steps == 1
    book.undo()
    assert (book.value("A1"), book.cell("B1").rich_runs[0].text) == ("汉语", "软件")
    book.redo()
    assert book.ok("ledger.text.convert_chinese", to="simplified", range="A1")["changed"] == 1
    assert book.value("A1") == "汉语" and book.value("B1") != "软件开发"


def test_nothing_to_convert_and_protection() -> None:
    book = _chinese_book()
    assert book.ok("ledger.text.convert_chinese", to="simplified")["changed"] == 0
    book.sheet().protection = {"enabled": True, "attrs": {"sheet": "1"}}
    assert book.error("ledger.text.convert_chinese", to="traditional")["code"] == "protected"
    assert book.error("ledger.text.convert_chinese", to="x")["code"] == "invalid_params"


def test_the_buttons_and_the_dialog_convert(win: LedgerWindow, monkeypatch) -> None:
    sheet = win.spreadsheet_view.model
    for r in range(3):
        sheet.set_cell_value(r, 0, "汉语")
    win.spreadsheet_view.selection.select_block(0, 0, 1, 0)
    win.action_registry.trigger_action("toTraditional")
    assert [sheet.get_cell_value(r, 0) for r in range(3)] == ["漢語", "漢語", "汉语"]
    shown = _answer(
        monkeypatch, ChineseConversionDialog, lambda d: d.radio_traditional.setChecked(True)
    )
    win.spreadsheet_view.selection.select_block(0, 0, 0, 0)
    win.action_registry.trigger_action("convertChinese")
    assert shown[0].check_all.isChecked() and "工作表" in shown[0].check_all.text()
    assert sheet.get_cell_value(2, 0) == "漢語"


# -- sparklines -------------------------------------------------------------------------


def test_win_loss_button_inserts_beside_the_selection(win: LedgerWindow, monkeypatch) -> None:
    sheet = win.spreadsheet_view.model
    for c in range(3):
        sheet.set_cell_value(0, c, c - 1)
    win.spreadsheet_view.selection.select_block(0, 0, 0, 2)
    shown = _answer(monkeypatch, SparklineDialog, lambda d: d.edit_location.setText("E1"))
    win.action_registry.trigger_action("sparklineWinLoss")
    assert shown[0].edit_data.text() == "A1:C1"
    assert [(g.kind, g.items[0].cell) for g in sheet.sparklines] == [("win_loss", "E1")]
    win.spreadsheet_view.grid.undo()
    assert not sheet.sparklines


def test_a_wrong_range_is_reported(win: LedgerWindow, monkeypatch) -> None:
    said: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, _t, text, *a: said.append(text))
    _answer(monkeypatch, SparklineDialog, lambda d: d.edit_data.setText("A1:C3"))
    win.action_registry.trigger_action("sparklineLine")
    assert said and not win.spreadsheet_view.model.sparklines


# -- text effects ------------------------------------------------------------------------


def _set_effects(dialog: TextEffectsDialog) -> None:
    dialog.combo_line.setCurrentIndex(dialog.combo_line.findData("#C00000"))
    dialog.spin_width.setValue(1.5)
    dialog.combo_effect.setCurrentIndex(dialog.combo_effect.findData("glow_blue"))
    dialog.check_reflection.setChecked(True)


def test_shape_text_effects_are_set_saved_and_undone(win: LedgerWindow, monkeypatch) -> None:
    _select(win, _object("textbox", text="Title", font_size=20))
    _answer(monkeypatch, TextEffectsDialog, _set_effects)
    win.action_registry.trigger_action("formatTextEffects")
    effects = _object_7(win).text_effects
    assert effects["line"] == {"color": "#C00000", "alpha": 1.0, "width": 2.0}
    assert effects["glow"] and effects["reflection"]
    saved = read_xlsx(write_xlsx(win.spreadsheet_view.workbook)).sheets[0].drawings[0]
    assert saved.text_effects["line"]["width"] == pytest.approx(2.0, abs=0.01)
    assert saved.text_effects["reflection"] == pytest.approx(effects["reflection"])
    shown = _answer(monkeypatch, TextEffectsDialog)
    win.action_registry.trigger_action("formatTextEffects")
    assert shown[0].look.line == "#C00000" and shown[0].look.line_width == pytest.approx(1.5)
    assert shown[0].look.effect == "glow_blue" and shown[0].look.reflection
    win.spreadsheet_view.grid.undo()
    assert not _object_7(win).text_effects


def test_chart_title_effects_are_set_drawn_and_saved(win: LedgerWindow, monkeypatch) -> None:
    layer = win.spreadsheet_view.object_layer
    plain: QImage = object_image(layer, _select(win, _chart()))
    _answer(monkeypatch, TextEffectsDialog, _set_effects)
    win.action_registry.trigger_action("formatTextEffects")
    chart = _object_7(win)
    effects = chart.chart_data["titleTx"]["effects"]
    assert effects["line"]["width"] == 1.5 and effects["glow"] and effects["reflection"]
    assert object_image(layer, chart) != plain
    again = parse_chart_xml(chart_to_xml(chart.chart_data).encode())
    assert again.title_tx["effects"]["line"]["color"] == "#C00000"
    assert again.title_tx["effects"]["reflection"] == pytest.approx(effects["reflection"])


def test_a_title_shadow_and_colour_survive_an_edit_of_the_chart() -> None:
    shadow = {"dx": 2.0, "dy": 2.0, "blur": 3.0, "color": "#112233", "alpha": 0.5}
    chart = _chart(titleTx={"color": "#445566", "shadow": shadow}).chart_data
    again = parse_chart_xml(chart_to_xml(chart).encode()).title_tx
    assert again["color"] == "#445566" and "effects" not in again
    assert again["shadow"]["dx"] == pytest.approx(2.0, abs=0.01)
    assert again["shadow"]["color"] == "#112233"


def test_a_chart_without_a_title_is_refused(win: LedgerWindow) -> None:
    book = Book()
    book.sheet().drawings = [_chart(title="")]
    assert book.error("ledger.chart.format", object_id=7, title_effect="glow_blue")
    book.sheet().drawings = [_chart()]
    assert book.error("ledger.chart.format", object_id=7, title_effect="sparkle")
    assert book.error("ledger.chart.format", object_id=7, title_line_width=0)
    book.ok("ledger.chart.format", object_id=7, title_reflection=True)
    book.undo()
    assert not (book.sheet().drawings[0].chart_data.get("titleTx") or {}).get("effects")


# -- the toolbar -------------------------------------------------------------------------


def _shown(win: LedgerWindow) -> list[str]:
    return [item.cmd for _btn, _act, item, _icon in win.ribbon_bar._qat_buttons]


def test_toolbar_commands_are_chosen_kept_and_reset(win: LedgerWindow, monkeypatch) -> None:
    default = _shown(win)
    assert default == ["new", "open", "save", "printPreview", "undo", "redo"]

    def choose(dialog: CustomizeToolbarDialog) -> None:
        dialog.list_current.setCurrentRow(0)
        dialog.remove_command()
        dialog.edit_filter.setText("加粗")
        rows = range(dialog.list_available.count())
        item = next(i for r in rows if not (i := dialog.list_available.item(r)).isHidden())
        dialog.list_available.setCurrentItem(item)
        dialog.list_current.setCurrentRow(0)
        dialog.add_command()
        dialog.move_command(-1)
        assert not dialog.btn_add.isEnabled()  # it is on the toolbar already

    _answer(monkeypatch, CustomizeToolbarDialog, choose)
    win.action_registry.trigger_action("customizeToolbar")
    chosen = ["bold", "open", "save", "printPreview", "undo", "redo"]
    assert _shown(win) == chosen
    other = LedgerWindow()
    other.set_theme("blue", style="ribbon")
    assert _shown(other) == chosen
    other.close()
    _answer(monkeypatch, CustomizeToolbarDialog, lambda d: d.btn_reset.click())
    win.action_registry.trigger_action("customizeToolbar")
    assert _shown(win) == default
    undo = next(b for b, _a, item, _i in win.ribbon_bar._qat_buttons if item.cmd == "undo")
    assert undo.menu() is not None


def test_unknown_or_damaged_toolbar_settings_do_no_harm(win: LedgerWindow) -> None:
    bar = win.ribbon_bar
    settings = AppSettings.get_instance()
    settings.set_value("ui/ribbon_quick_access_ledger", '["save", "goneCommand"]')
    bar.set_quick_access(bar.quick_access())
    assert _shown(win) == ["save"]
    settings.set_value("ui/ribbon_quick_access_ledger", "{broken")
    assert bar.quick_access() == bar.default_quick_access()


def test_the_toolbar_takes_only_so_many_commands(win: LedgerWindow) -> None:
    choices = win.ribbon_bar.quick_access_choices()
    ids = list(choices)
    dialog = CustomizeToolbarDialog(choices, ids[:MAX_COMMANDS], ids[:3], win)
    rows = range(dialog.list_available.count())
    missing = next(r for r in rows if dialog.list_available.item(r).data(256) not in ids[:16])
    dialog.list_available.setCurrentRow(missing)
    assert not dialog.btn_add.isEnabled()
