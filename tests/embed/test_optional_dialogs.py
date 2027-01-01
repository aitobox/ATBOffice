# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Commands backed by a dialog do nothing in a build without the dialogs (#1346)."""

from __future__ import annotations

from PySide6.QtCore import QPointF
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QMenu

from atboffice.core.optional_modules import package_available
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.views.chart_item import ChartGraphicsItem
from atboffice.modules.presentation.views.slide_canvas import SlideCanvasView, SlideScene
from atboffice.modules.spreadsheet.models.validation import DataValidation
from atboffice.modules.spreadsheet.view import SpreadsheetView
from atboffice.modules.spreadsheet.views.filter_dropdown import FilterDropdownPopup
from atboffice.modules.writer.view import WriterView


def _enabled(menu: QMenu) -> dict[str, bool]:
    return {action.text(): action.isEnabled() for action in menu.actions() if action.text()}


def test_package_available_looks_up_without_importing(trim) -> None:
    assert package_available("atboffice.modules.writer.dialogs")
    assert not package_available("atboffice.no_such_package")
    trim()
    assert not package_available("atboffice.modules.writer.dialogs")
    assert package_available("atboffice.modules.writer.commands")


def test_old_import_paths_still_work() -> None:
    from atboffice.modules.common import pattern_defs
    from atboffice.modules.spreadsheet.dialogs import pattern_defs as old
    from atboffice.modules.writer.views import picture_insert
    from atboffice.ui.shell import quire_commands

    for name in old.__all__:
        assert getattr(old, name) is getattr(pattern_defs, name)
    for name in ("make_picture_item", "insert_picture_bytes", "_insert_picture_item"):
        assert getattr(quire_commands, name) is getattr(picture_insert, name)


def test_writer_dialog_commands(qtbot, trim) -> None:
    view = WriterView()
    qtbot.addWidget(view)
    trim()
    view._on_tabs_dialog_requested()
    view._on_page_setup_requested()
    assert view.create_word_count_dialog() is None
    assert view.open_word_count_dialog() is None
    view.open_mail_merge_wizard()
    view.insert_merge_field()
    view.open_spelling_dialog()
    QGuiApplication.clipboard().setText("text")
    assert view.canvas_view.paste_special() is False


def test_ledger_dialog_commands(qtbot, trim) -> None:
    view = SpreadsheetView()
    qtbot.addWidget(view)
    grid = view.grid
    trim()
    assert grid.insert_cells_dialog() is False
    assert grid.delete_cells_dialog() is False
    grid.insert_comment(0, 0)
    assert grid.model.get_comment(0, 0) is None
    grid.open_format_cells_dialog()
    grid.paste_special()
    grid.open_sort_dialog()
    grid.editor_controller._on_fx_clicked()
    assert view.sheet_tab_bar.open_move_copy_dialog(0) is False


def test_ledger_menus_grey_out_dialog_commands(qtbot, trim) -> None:
    view = SpreadsheetView()
    qtbot.addWidget(view)
    full = _enabled(view.grid._build_cell_menu(0, 0))
    trim()
    trimmed = _enabled(view.grid._build_cell_menu(0, 0))
    assert full.keys() == trimmed.keys()
    off = {text for text in full if full[text] and not trimmed[text]}
    assert {t.split("(")[0] for t in off} == {
        "选择性粘贴",
        "插入",
        "删除",
        "插入批注",
        "设置单元格格式",
    }


def test_ledger_validation_without_the_alert(qtbot, trim) -> None:
    """Stop and Warning refuse the value, Information accepts it: each alert's default."""
    for style, accepted in (("stop", False), ("warning", False), ("information", True)):
        view = SpreadsheetView()
        qtbot.addWidget(view)
        grid = view.grid
        grid.model.data_validations.append(
            DataValidation(
                sqref="A1",
                ranges=[(0, 0, 0, 0)],
                type="whole",
                operator="between",
                formula1="1",
                formula2="5",
                error_style=style,
                show_error_alert=True,
            )
        )
        trim()
        grid.editor_controller.begin_edit(0, 0, initial_text="99")
        assert grid.editor_controller.commit() is accepted, style
        cell = grid.model.get_cell(0, 0)
        assert (cell is not None and cell.value == 99) is accepted, style
        grid.editor_controller.cancel()


def test_custom_filter_button(qtbot, trim) -> None:
    from atboffice.modules.spreadsheet.models.filter_model import AutoFilter

    view = SpreadsheetView()
    qtbot.addWidget(view)
    trim()
    popup = FilterDropdownPopup(view.grid.model, AutoFilter(0, 0, 3, 0), 0, view)
    qtbot.addWidget(popup)
    assert not popup.btn_custom.isEnabled()
    popup._on_custom()


def test_lectern_dialog_commands(qtbot, trim) -> None:
    pres = Presentation.create_new()
    scene = SlideScene(pres.slides[0], pres)
    view = SlideCanvasView(scene)
    qtbot.addWidget(view)
    chart = ChartGraphicsItem(Shape(id=900, type="chart", x=0, y=0, w=100, h=80, chart={}))
    scene.addItem(chart)
    trim()
    view._open_background_dialog()
    assert view.paste_formats() == []
    chart.open_datasheet_dialog()
    menu = view.build_context_menu(QPointF(-5000, -5000))
    assert _enabled(menu)["背景(&K)..."] is False
