# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Picture Tools, Chart Tools > Layout and Format as Table (#852)."""

from __future__ import annotations

import copy
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QBuffer
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QColorDialog, QInputDialog, QMenu, QMessageBox

from atboffice.core.i18n import safe_tr
from atboffice.core.settings import AppSettings
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import CellAnchorPoint, FloatingObject
from atboffice.modules.spreadsheet.tools import tables
from atboffice.modules.spreadsheet.views.object_menu import object_image
from atboffice.ui.shell import ledger_object_tools as tools
from atboffice.ui.shell.ledger_window import LedgerWindow
from tests.spreadsheet.ledger_command_helpers import Book


@pytest.fixture(autouse=True)
def _reset_theme_settings():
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


def _png(color: str, w: int = 40, h: int = 20) -> bytes:
    image = QImage(w, h, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


def _object(kind: str, **kw: Any) -> FloatingObject:
    return FloatingObject(
        id=7,
        name=kind,
        kind=kind,
        from_point=CellAnchorPoint(col=1, row=1),
        to_point=CellAnchorPoint(col=4, row=9),
        line_visible=False,
        **kw,
    )


def _picture(color: str = "#6496C8") -> FloatingObject:
    return _object("image", image_data=_png(color))


def _chart(**data: Any) -> FloatingObject:
    return _object("chart", chart_data={**ChartData.create_sample().to_dict(), **data})


def _book(obj: FloatingObject) -> Book:
    book = Book()
    book.sheet().drawings = [obj]
    return book


def _add(win: LedgerWindow, obj: FloatingObject) -> Any:
    layer = win.spreadsheet_view.object_layer
    layer.add_object(obj)
    layer.select_object(obj)
    return layer


def _pixel(obj: FloatingObject) -> QColor:
    return QImage.fromData(obj.image_data).pixelColor(5, 5)


def _pick(menu: QMenu, *path: str) -> None:
    """Trigger the item reached through the submenu titles in ``path``."""
    *titles, last = path
    for title in titles:
        menu = next(m for m in menu.findChildren(QMenu) if m.title() == title)
    next(a for a in menu.actions() if a.text() == last).trigger()


# -- pictures -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("settings", "check"),
    [
        ({"brightness": 40}, lambda c: c.red() > 130 and c.blue() > 210),
        ({"brightness": -100}, lambda c: c.lightness() == 0),
        ({"contrast": -100}, lambda c: abs(c.red() - 128) < 3 and abs(c.blue() - 128) < 3),
        ({"contrast": 40}, lambda c: c.red() < 100 and c.blue() > 200),
        ({"recolor": "grayscale"}, lambda c: c.red() == c.green() == c.blue()),
        ({"recolor": "sepia"}, lambda c: c.red() > c.green() > c.blue()),
        ({"recolor": "washout"}, lambda c: c.lightness() > 200),
        ({"recolor": "black_white"}, lambda c: c.red() in (0, 255) and c.red() == c.blue()),
    ],
)
def test_adjustments_start_from_the_original(settings: dict[str, Any], check: Any) -> None:
    obj = _picture()
    book, original = _book(obj), obj.image_data
    book.ok("ledger.picture.adjust", object_id=7, brightness=20, recolor="grayscale")
    neutral = {"brightness": 0, "contrast": 0, "recolor": "", "effect": ""}
    book.ok("ledger.picture.adjust", object_id=7, **{**neutral, **settings})
    assert check(_pixel(obj)), _pixel(obj).name()
    book.ok("ledger.picture.adjust", object_id=7, **neutral)
    assert obj.image_data == original and obj.image_original is None
    book.undo()
    assert check(_pixel(book.sheet().drawings[0]))


def test_reset_and_compress_picture() -> None:
    noisy = QImage(400, 200, QImage.Format.Format_RGB32)
    for y in range(200):
        for x in range(400):
            noisy.setPixel(x, y, QColor((x * 7) % 256, (y * 5) % 256, (x * y) % 256).rgb())
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    noisy.save(buf, "PNG")
    obj = _object("image", image_data=bytes(buf.data()), shadow={"dist": 3.0}, rotation=90.0)
    book, original = _book(obj), obj.image_data
    book.ok("ledger.picture.adjust", object_id=7, effect="blur")
    book.ok("ledger.picture.reset", object_id=7)
    assert (obj.image_data, obj.shadow, obj.rotation) == (original, None, 0.0)
    result = book.ok("ledger.picture.compress", object_id=7, ppi=96)
    assert result["bytes_after"] < result["bytes_before"] == len(original)
    assert QImage.fromData(obj.image_data).width() < 400
    book.undo()
    assert book.sheet().drawings[0].image_data == original


def test_refused_picture_commands_change_nothing() -> None:
    book = _book(_chart())
    assert book.error("ledger.picture.adjust", object_id=7)["code"] == "invalid_params"
    assert book.error("ledger.picture.reset", object_id=8)["code"] == "invalid_params"
    book = _book(_picture())
    assert book.error("ledger.picture.adjust", object_id=7, recolor="x")["code"] == "invalid_params"
    assert book.error("ledger.picture.compress", object_id=7, ppi=1)["code"] == "invalid_params"
    book.sheet().protection = {"enabled": True, "attrs": {"objects": "1"}}
    assert book.error("ledger.picture.adjust", object_id=7, contrast=9)["code"] == "protected"
    assert book.steps == 0


def test_picture_style_is_drawn_and_saved(win: LedgerWindow, tmp_path: Path) -> None:
    layer = _add(win, _picture())
    _pick(tools.picture_styles_menu(win)(), safe_tr("简单框架，黑色"))
    framed = object_image(layer, layer.objects[0])
    pad = 2 * (2 + 3)
    assert framed.pixelColor(pad, framed.height() // 2).lightness() < 40
    _pick(tools.picture_styles_menu(win)(), safe_tr("矩形投影"))
    layer.objects[0].line_visible = True
    path = tmp_path / "p.xlsx"
    write_xlsx(win.spreadsheet_view.workbook, path)
    saved = read_xlsx(path).sheets[0].drawings[0]
    assert saved.line_visible and saved.line_color.upper() == "#000000"
    assert saved.shadow and saved.shadow["dist"] == pytest.approx(3.0)


def test_flipped_picture_is_drawn_flipped(win: LedgerWindow) -> None:
    image = QImage(40, 20, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    for y in range(20):
        for x in range(20):
            image.setPixel(x, y, QColor("black").rgb())
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    layer = _add(win, _object("image", image_data=bytes(buf.data()), flip_h=True))
    drawn = object_image(layer, layer.objects[0])
    mid = drawn.height() // 2
    assert drawn.pixelColor(drawn.width() // 4, mid).lightness() > 200
    assert drawn.pixelColor(3 * drawn.width() // 4, mid).lightness() < 50


def test_picture_menus_run_the_commands(win: LedgerWindow, monkeypatch: pytest.MonkeyPatch) -> None:
    layer = _add(win, _picture())
    _pick(tools.corrections_menu(win)(), safe_tr("亮度: {0}  对比度: {1}", "+20%", "+0%"))
    _pick(tools.color_menu(win)(), safe_tr("灰度"))
    _pick(tools.artistic_menu(win)(), safe_tr("虚化"))
    assert layer.objects[0].image_adjust == {
        "brightness": 20,
        "recolor": "grayscale",
        "effect": "blur",
    }
    assert win.action_registry.trigger_action("picReset")
    assert layer.objects[0].image_adjust == {}
    layer.select_object(None)
    told: list[str] = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: told.append(a[2]))
    win.action_registry.trigger_action("picCompress")
    assert told == [safe_tr("请先选择一张图片。")]


# -- charts -------------------------------------------------------------------------------


def test_chart_settings_survive_a_save(tmp_path: Path) -> None:
    book = _book(_chart(view3D={"rotX": 15, "rotY": 20, "depth": 100}))
    book.ok(
        "ledger.chart.format",
        object_id=7,
        horizontal_axis=False,
        plot_fill="#ffeecc",
        chart_fill="#112233",
        legend="b",
        rotation_x=30,
        rotation_y=40,
    )
    path = tmp_path / "c.xlsx"
    write_xlsx(book.workbook, path)
    data = read_xlsx(path).sheets[0].drawings[0].chart_data
    assert data["ax"]["c"]["delete"] is True and not data["ax"]["v"].get("delete")
    assert (data["plotBg"]["c"], data["bg"]["c"], data["legend"]) == ("#FFEECC", "#112233", "b")
    assert (data["view3D"]["rotX"], data["view3D"]["rotY"]) == (30, 40)
    book.undo()
    assert "plotBg" not in book.sheet().drawings[0].chart_data


def test_chart_layout_reset_and_refusals() -> None:
    obj = _chart()
    book = _book(obj)
    book.ok("ledger.chart.format", object_id=7, layout=2, chart_fill="none")
    data = obj.chart_data
    assert (data["legend"], data["labels"], data["gridY"]) == ("t", True, False)
    assert data["ax"]["v"]["delete"] is True and data["bg"] == {"t": "none"}
    data["series"][0]["color"] = "#010203"
    book.ok("ledger.chart.format", object_id=7, reset=True)
    assert obj.chart_data["series"][0]["color"] != "#010203"
    assert obj.chart_data["bg"] == {"c": "#FFFFFF"} and obj.chart_data["legend"] == "t"
    steps = book.steps
    for bad in ({"layout": 9}, {"legend": "x"}, {"plot_fill": "red"}, {"rotation_x": 10}):
        assert book.error("ledger.chart.format", object_id=7, **bad)["code"] == "invalid_params"
    assert book.steps == steps


def test_format_selection_follows_the_chart_element(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    layer = _add(win, _chart())
    monkeypatch.setattr(QColorDialog, "getColor", lambda *_a: QColor("#ABCDEF"))
    _pick(tools.chart_elements_menu(win)(), safe_tr("绘图区"))
    win.action_registry.trigger_action("chartFormatSelection")
    assert layer.objects[0].chart_data["plotBg"] == {"c": "#ABCDEF"}
    _pick(tools.chart_elements_menu(win)(), safe_tr("图例"))
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a: (a[3][2], True))
    win.action_registry.trigger_action("chartFormatSelection")
    assert layer.objects[0].chart_data["legend"] == "t"
    _pick(tools.axes_menu(win)(), safe_tr("主要纵坐标轴"))
    assert layer.objects[0].chart_data["ax"]["v"]["delete"] is True
    _pick(tools.plot_area_menu(win)(), safe_tr("无填充"))
    assert layer.objects[0].chart_data["plotBg"] == {"t": "none"}


# -- Format as Table ----------------------------------------------------------------------


def test_format_as_table_makes_a_table_that_reopens(tmp_path: Path) -> None:
    book = Book()
    sheet = book.sheet()
    for r, row in enumerate([["Item", "Item", None, 2026], ["a", 1, 2, 3], ["b", 4, 5, 6]]):
        for c, value in enumerate(row):
            if value is not None:
                sheet.set_cell_value(r, c, value)
    result = book.ok("ledger.table.format", range="B2", style="TableStyleMedium3")
    assert result["range"] == "A1:D3"
    headings = [book.value(ref) for ref in ("A1", "B1", "C1", "D1")]
    assert headings == ["Item", "Item2", f"{safe_tr('列')}3", "2026"]
    path = tmp_path / "t.xlsx"
    write_xlsx(book.workbook, path)
    table = read_xlsx(path).sheets[0].tables[0]
    assert [c.name for c in table.columns] == headings
    assert table.style_info.name == "TableStyleMedium3" and table.style_info.show_row_stripes
    book.ok("ledger.table.format", range="A2", style="TableStyleDark1")
    assert len(sheet.tables) == 1 and sheet.tables[0].style_info.name == "TableStyleDark1"
    book.undo()
    book.undo()
    assert not sheet.tables and book.value("D1") == 2026


def test_format_as_table_refuses_overlaps() -> None:
    book = Book()
    sheet = book.sheet()
    sheet.merges = [(2, 0, 2, 1)]
    for params in (
        {"range": "A1:B4"},
        {"range": "D1:E3", "style": "TableStyleMedium99"},
    ):
        assert book.error("ledger.table.format", **params)["code"] == "invalid_params"
    assert not sheet.tables and book.steps == 0


def test_new_tables_are_saved_beside_those_of_the_file(tmp_path: Path) -> None:
    """Insert > Table was lost on save; ids and names stay unique in the workbook."""
    first, second = tmp_path / "1.xlsx", tmp_path / "2.xlsx"
    book = Book("One", "Two")
    for name in ("One", "Two"):
        for r in range(3):
            book.sheet(name).set_cell_value(r, 0, f"v{r}")
    book.ok("ledger.table.format", range="A1:A3", sheet="One")
    write_xlsx(book.workbook, first)
    workbook = read_xlsx(first)
    assert workbook.sheets[0].tables[0].part
    tables.format_range(workbook, workbook.sheets[1], (0, 0, 2, 0))
    copied = copy.deepcopy(workbook.sheets[0])
    workbook.add_sheet(name="Copy", sheet=copied)
    write_xlsx(workbook, second, source_opc=first)
    found = [t for sh in read_xlsx(second).sheets for t in sh.tables]
    assert len(found) == 3
    assert len({t.id for t in found}) == len({t.name.lower() for t in found}) == 3
    with zipfile.ZipFile(second) as zf:
        assert len([n for n in zf.namelist() if n.startswith("xl/tables/")]) == 3
        assert zf.read("[Content_Types].xml").count(b"spreadsheetml.table+xml") == 3


def test_insert_table_is_one_undo_step(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.model.set_cell_value(0, 0, "Name")
    grid.model.set_cell_value(1, 0, 5)
    grid.selection.select_cell(1, 0)
    grid.create_list()
    table = grid.model.tables[0]
    assert (table.r1, table.r2, grid.model.auto_filter) == (0, 1, None)
    grid.undo()
    assert not grid.model.tables


def test_format_as_table_button(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    for r in range(3):
        grid.model.set_cell_value(r, 0, "Name" if r == 0 else r)
    grid.selection.select_cell(1, 0)
    title = safe_tr("中等深浅")
    _pick(tools.table_styles_menu(win)(), title, f"{title} 2")
    assert grid.model.tables[0].style_info.name == "TableStyleMedium2"
    assert grid.model.table_at(2, 0) is grid.model.tables[0]


def _turned(win, obj: FloatingObject) -> tuple[int, int, int, int]:
    """``obj`` at (300, 300), 300 x 40 pixels, turned upright (#1113)."""
    from atboffice.modules.spreadsheet.models.floating_object import (
        object_sheet_rect,
        rotate_object,
        set_object_sheet_rect,
    )

    geometry = win.spreadsheet_view.model.geometry
    set_object_sheet_rect(obj, geometry, 300, 300, 300, 40)
    rotate_object(obj, geometry, 90)
    return object_sheet_rect(obj, geometry)


def test_reset_puts_a_turned_picture_upright_at_its_size(win) -> None:
    from atboffice.modules.spreadsheet.models.floating_object import object_sheet_rect

    obj = _picture("blue")
    _add(win, obj)
    before = _turned(win, obj)
    assert before == (300, 300, 300, 40)
    assert win.run_ledger_command("ledger.picture.reset", {"object_id": obj.id}) is not None
    sheet = win.spreadsheet_view.model
    (picture,) = sheet.drawings
    assert picture.rotation == 0
    assert object_sheet_rect(picture, sheet.geometry) == before
    win.undo()
    (picture,) = win.spreadsheet_view.model.drawings
    assert picture.rotation == 90
    assert object_sheet_rect(picture, sheet.geometry) == before


def test_group_holds_a_turned_shape_by_its_own_frame(win) -> None:
    from atboffice.modules.spreadsheet.models.floating_object import object_sheet_rect

    turned, other = _object("rect"), _object("rect")
    other.id = turned.id + 1
    _add(win, turned)
    _turned(win, turned)
    _add(win, other)
    layer = win.spreadsheet_view.object_layer
    layer.select_object(turned)
    layer.add_to_selection(other)
    assert win.ledger_commands.group()
    sheet = win.spreadsheet_view.model
    (group,) = sheet.drawings
    _x, _y, w, h = object_sheet_rect(group, sheet.geometry)
    child = next(c for c in group.children if c.rotation)
    assert round(child.group_frac[2] * w) == 300
    assert round(child.group_frac[3] * h) == 40
