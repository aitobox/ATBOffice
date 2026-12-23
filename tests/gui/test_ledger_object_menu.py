# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Ledger context menus: one object menu, no shared accelerators, Excel 2010 items (#846, #847)."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor, QContextMenuEvent, QImage
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu

from atboffice.core.i18n import get_i18n_manager, safe_tr
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import CellAnchorPoint, FloatingObject
from atboffice.modules.spreadsheet.models.sheet_model import CellComment
from atboffice.modules.spreadsheet.views import grid_menus, object_menu, sheet_tab_bar
from atboffice.ui.shell.ledger_window import LedgerWindow

KINDS = ("rect", "roundRect", "oval", "textbox", "shape", "image", "chart", "group", "line")


@pytest.fixture
def win(qapp: QApplication):
    window = LedgerWindow()
    QApplication.clipboard().clear()
    yield window
    window.set_modified(False)
    window.close()


def _png(path: Path, color: str) -> bytes:
    image = QImage(8, 6, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return path.read_bytes()


def _object(kind: str, obj_id: int = 1, **kw: Any) -> FloatingObject:
    if kind == "image":
        image = QImage(8, 6, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        from PySide6.QtCore import QBuffer

        buf = QBuffer()
        buf.open(QBuffer.OpenModeFlag.WriteOnly)
        image.save(buf, "PNG")
        kw.setdefault("image_data", bytes(buf.data()))
    return FloatingObject(
        id=obj_id,
        name=f"{kind} {obj_id}",
        kind=kind,
        from_point=CellAnchorPoint(col=1, row=1),
        to_point=CellAnchorPoint(col=3, row=5),
        **kw,
    )


def _add(win: LedgerWindow, obj: FloatingObject) -> FloatingObject:
    layer = win.spreadsheet_view.object_layer
    layer.add_object(obj)
    layer.select_object(obj)
    return obj


def _items(menu: QMenu) -> dict[str, Any]:
    return {a.text(): a for a in menu.actions() if not a.isSeparator()}


def _item(menu: QMenu, source: str) -> Any:
    return _items(menu)[safe_tr(source)]


def _sub_item(menu: QMenu, name: str, item: str) -> Any:
    """``item`` of the submenu ``name``, found through its parent, which owns it."""
    submenus = {m.title(): m for m in menu.findChildren(QMenu)}
    return _item(submenus[safe_tr(name)], item)


def _stub_menus(patch: pytest.MonkeyPatch, run: Callable[..., Any]) -> None:
    """Make opened menus call ``run(menu)`` in place of waiting for a click."""

    class Menu(QMenu):
        def exec(self, *_args: Any) -> Any:  # type: ignore[override]
            return run(self)

    for module in (grid_menus, object_menu, sheet_tab_bar):
        patch.setattr(module, "QMenu", Menu)


def _duplicates(menu: QMenu) -> list[str]:
    keys = [m.group(1).upper() for t in _items(menu) if (m := re.search(r"&(\w)", t))]
    found = sorted({k for k in keys if keys.count(k) > 1})
    for action in menu.actions():
        if action.menu() is not None:
            found += _duplicates(action.menu())
    return found


def _tab_menu(win: LedgerWindow, index: int, patch: pytest.MonkeyPatch, pick: str = "") -> Any:
    """Open the sheet tab menu, choose ``pick`` and return its item texts."""
    seen: dict[str, Any] = {}

    def run(menu: QMenu) -> Any:
        seen["duplicates"] = _duplicates(menu)
        seen["enabled"] = {t: a.isEnabled() for t, a in _items(menu).items()}
        return _items(menu).get(safe_tr(pick)) if pick else None

    _stub_menus(patch, run)
    win.spreadsheet_view.sheet_tab_bar._show_tab_context_menu(index, QPoint())
    return seen


@pytest.mark.parametrize("locale", ["zh-CN", "en"])
def test_no_menu_uses_an_accelerator_twice(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch, locale: str
) -> None:
    manager = get_i18n_manager()
    before = manager.current_locale
    manager.set_locale(locale)
    try:
        grid = win.spreadsheet_view.grid
        model = grid.model
        model.set_cell_value(0, 0, "x")
        menus = {"plain": grid._build_cell_menu(0, 0)}
        grid.selection.select_cell(0, 0)
        grid.copy()
        model.comments[(1, 1)] = CellComment(text="note")
        model.links = [{"r": 1, "c": 1, "ref": "B2", "target": "http://example.com"}]
        menus["comment+link"] = grid._build_cell_menu(1, 1)
        monkeypatch.setattr(grid, "pivot_table_at", lambda r, c: object())
        monkeypatch.setattr(grid, "table_at", lambda r, c: None)
        menus["everything"] = grid._build_cell_menu(1, 1)
        menus["column"] = grid._build_col_header_menu(0)
        menus["row"] = grid._build_row_header_menu(0)
        layer = win.spreadsheet_view.object_layer
        for n, kind in enumerate(KINDS, start=1):
            obj = _add(win, _object(kind, n, hyperlink={"target": "http://a"} if n % 2 else None))
            menus[kind] = object_menu.build_object_menu(layer, obj)
        layer.add_to_selection(layer.objects[0])
        menus["several"] = object_menu.build_object_menu(layer, obj)
        assert {name: d for name, menu in menus.items() if (d := _duplicates(menu))} == {}

        win.spreadsheet_view.workbook.add_sheet("Two")
        win.spreadsheet_view.workbook.add_sheet("Three")
        bar = win.spreadsheet_view.sheet_tab_bar
        assert _tab_menu(win, 0, monkeypatch)["duplicates"] == []
        bar.select_all_sheets()
        grouped = _tab_menu(win, 0, monkeypatch)
        assert grouped["duplicates"] == [] and safe_tr("取消成组工作表(&N)") in grouped["enabled"]
    finally:
        manager.set_locale(before)


@pytest.mark.parametrize("axis", ["col", "row"])
def test_cell_in_whole_lines_opens_their_menu(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch, axis: str
) -> None:
    grid = win.spreadsheet_view.grid
    (grid.selection.select_cols if axis == "col" else grid.selection.select_rows)(1, 2)
    shown: list[QMenu] = []
    _stub_menus(monkeypatch, shown.append)
    x = grid.row_header_width + grid.geometry_mapper.col_pos(1) + 5
    y = grid.col_header_height + grid.geometry_mapper.row_pos(1) + 5
    grid.open_context_menu(QPoint(), QPoint(x, y), QContextMenuEvent.Reason.Mouse)
    texts = _items(shown[0])
    assert (safe_tr("列宽(&W)…") in texts) is (axis == "col")
    assert (safe_tr("行高(&R)…") in texts) is (axis == "row")


@pytest.mark.parametrize("kind", KINDS)
def test_grid_and_layer_offer_the_same_object_menu(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    obj = _add(win, _object(kind))
    layer = win.spreadsheet_view.object_layer
    shown: list[QMenu] = []
    _stub_menus(monkeypatch, shown.append)
    monkeypatch.setattr(layer, "hit_test", lambda x, y: (obj, None))
    layer.contextMenuEvent(
        QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(5, 5), QPoint(5, 5))
    )
    from_grid = win.spreadsheet_view.grid._build_object_menu(obj)
    assert list(_items(shown[0])) == list(_items(from_grid))
    has_text = kind in ("rect", "roundRect", "oval", "textbox", "shape")
    assert (safe_tr("编辑文字(&X)") in _items(from_grid)) is has_text
    label = {
        "image": "设置图片格式(&O)…",
        "chart": "设置图表区域格式(&F)…",
        "textbox": "设置文本框格式(&O)…",
        "group": "设置对象格式(&O)…",
    }.get(kind, "设置自选图形格式(&O)…")
    assert safe_tr(label) in _items(from_grid)


def test_right_click_keeps_a_multi_selection_for_group(win: LedgerWindow) -> None:
    layer = win.spreadsheet_view.object_layer
    a, b = _add(win, _object("rect", 1)), _object("oval", 2)
    layer.add_object(b)
    layer.add_to_selection(b)
    _item(object_menu.build_object_menu(layer, a), "组合(&G)").trigger()
    assert [o.kind for o in layer.objects] == ["group"]
    group = layer.objects[0]
    layer.select_object(group)
    _item(object_menu.build_object_menu(layer, group), "取消组合(&U)").trigger()
    assert sorted(o.kind for o in layer.objects) == ["oval", "rect"]


def test_protect_acts_on_the_tab_that_was_right_clicked(
    win: LedgerWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    win.spreadsheet_view.workbook.add_sheet("Two")
    win.spreadsheet_view.sheet_tab_bar.set_active_index(0)
    asked = []
    win.action_registry.set_handler(
        "protectSheet", lambda: asked.append(win.spreadsheet_view.model.name)
    )
    seen = _tab_menu(win, 1, monkeypatch, "保护工作表(&P)...")
    assert asked == ["Two"]
    assert safe_tr("查看代码(&V)") not in seen["enabled"]


def test_paste_options_follow_the_clipboard(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    grid.model.set_cell_value(0, 0, 2)
    grid.model.set_cell_value(0, 1, 3)
    grid.model.ensure_cell(0, 2).formula = "A1*B1"
    grid.model.get_cell(0, 2).bold = True
    grid._recalculate_workbook()
    assert not _item(grid._build_cell_menu(4, 0), "粘贴选项(&V)").isEnabled()

    grid.selection.select_cell(0, 0)
    grid.selection.extend_to(0, 2)
    grid.copy()

    def run(row: int, name: str) -> None:
        grid.selection.select_cell(row, 0)
        _sub_item(grid._build_cell_menu(row, 0), "粘贴选项(&V)", name).trigger()

    run(4, "值(&V)")
    assert (grid.model.get_cell(4, 2).value, grid.model.get_cell(4, 2).formula) == (6, None)
    run(6, "公式(&F)")
    assert grid.model.get_cell(6, 2).formula == "A7*B7" and not grid.model.get_cell(6, 2).bold
    run(8, "转置(&T)")
    assert [grid.model.get_cell_value(r, 0) for r in (8, 9)] == [2, 3]
    run(12, "格式(&R)")
    assert grid.model.get_cell(12, 2).bold and grid.model.get_cell(12, 2).value is None

    grid.selection.select_cell(0, 0)
    grid.cut()
    assert not _item(grid._build_cell_menu(4, 0), "粘贴选项(&V)").isEnabled()


def test_sort_filter_and_define_name_items(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    for r, value in enumerate(["Item", "b", "a", "b"]):
        grid.model.set_cell_value(r, 0, value)
        grid.model.set_cell_value(r, 1, "Qty" if r == 0 else r)
    grid.selection.select_cell(2, 1)
    _sub_item(grid._build_cell_menu(2, 1), "排序(&O)", "降序(&O)").trigger()
    assert [grid.model.get_cell_value(r, 1) for r in range(4)] == ["Qty", 3, 2, 1]
    grid.undo()

    by_value = "按所选单元格的值筛选(&V)"
    menu = grid._build_cell_menu(0, 0)
    assert not _sub_item(menu, "筛选(&E)", by_value).isEnabled(), "the header row is not data"
    menu = grid._build_cell_menu(1, 0)
    assert not _sub_item(menu, "筛选(&E)", "清除此列的筛选(&C)").isEnabled()
    _sub_item(menu, "筛选(&E)", by_value).trigger()
    assert grid.model.auto_filter.filtered_rows == {2}
    menu = grid._build_cell_menu(1, 0)
    assert _sub_item(menu, "筛选(&E)", "自动筛选(&F)").isChecked()
    _sub_item(menu, "筛选(&E)", "清除此列的筛选(&C)").trigger()
    assert not grid.model.auto_filter.filtered_rows
    grid.undo()
    grid.undo()
    assert grid.model.auto_filter is None, "turning the filter on and using it is one step"

    asked: list[bool] = []
    win.action_registry.set_handler("defineName", lambda: asked.append(True))
    _item(grid._build_cell_menu(1, 0), "定义名称(&A)…").trigger()
    assert asked == [True]


def test_insert_copied_cells(win: LedgerWindow) -> None:
    grid = win.spreadsheet_view.grid
    model = grid.model
    for r in range(3):
        model.set_cell_value(r, 0, r + 1)
        model.ensure_cell(r, 1).formula = f"A{r + 1}*$A$3"
    grid._recalculate_workbook()
    name = safe_tr("插入复制的单元格(&B)…")
    assert name not in _items(grid._build_cell_menu(0, 0))

    grid.selection.select_cell(0, 0)
    grid.selection.extend_to(0, 1)
    grid.copy()
    grid.selection.select_cell(1, 0)
    assert name in _items(grid._build_cell_menu(1, 0))
    assert grid.insert_copied_cells("down")
    assert [model.get_cell_value(r, 0) for r in range(4)] == [1, 1, 2, 3]
    assert [model.get_cell(r, 1).formula for r in range(4)] == [
        "A1*$A$4",
        "A2*$A$4",
        "A3*$A$4",
        "A4*$A$4",
    ]
    assert [model.get_cell_value(r, 1) for r in range(4)] == [3, 3, 6, 9]
    assert name not in _items(grid._build_cell_menu(1, 0)), "copying ended"
    grid.undo()
    assert [model.get_cell_value(r, 0) for r in range(4)] == [1, 2, 3, None]

    grid.selection.select_rows(2, 2)
    grid.copy()
    grid.selection.select_rows(0, 0)
    assert grid.insert_copied_cells()  # whole rows need no question
    assert [model.get_cell_value(r, 0) for r in range(4)] == [3, 1, 2, 3]
    grid.undo()

    grid.selection.select_cell(0, 0)
    grid.copy()
    model.set_cell_value(0, 0, 99)
    assert not grid.can_insert_copied_cells(), "the copied cell changed since"


def test_change_picture_and_save_as_picture(
    win: LedgerWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blue = _png(tmp_path / "blue.png", "blue")
    pic = _add(win, _object("image"))
    red = pic.image_data
    layer = win.spreadsheet_view.object_layer
    picked = str(tmp_path / "blue.png")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (picked, ""))
    _item(object_menu.build_object_menu(layer, pic), "更改图片(&A)…").trigger()
    assert layer.objects[0].image_data == blue
    win.spreadsheet_view.grid.undo()
    assert layer.objects[0].image_data == red

    saved = tmp_path / "copy.png"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(saved), ""))
    _item(object_menu.build_object_menu(layer, layer.objects[0]), "另存为图片(&V)…").trigger()
    assert saved.read_bytes() == red
    shape = _add(win, _object("rect", 2, fill_color="#00FF00"))
    for name in ("shape.png", "shape.jpg"):
        assert object_menu.save_as_picture(layer, shape, str(tmp_path / name))
        image = QImage(str(tmp_path / name))
        centre = image.pixelColor(image.width() // 2, image.height() // 2)
        assert centre.green() > 240 and centre.red() < 20
    assert not object_menu.save_as_picture(layer, shape, str(tmp_path / "none" / "x.png"))


def test_a_file_that_is_no_picture_changes_nothing(win: LedgerWindow, tmp_path: Path) -> None:
    pic = _add(win, _object("image"))
    before = pic.image_data
    junk = tmp_path / "junk.png"
    junk.write_text("not a picture")
    layer = win.spreadsheet_view.object_layer
    assert not object_menu.change_picture(layer, pic, str(junk))
    assert pic.image_data == before


def test_object_hyperlink_is_edited_saved_and_followed(
    win: LedgerWindow, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from atboffice.modules.spreadsheet.dialogs import hyperlink_dialog

    layer = win.spreadsheet_view.object_layer
    data = {"target": "https://example.com/?a=1&b=2", "location": "", "tooltip": 'Say "hi"'}
    monkeypatch.setattr(hyperlink_dialog.HyperlinkDialog, "exec", lambda self: 1)
    monkeypatch.setattr(hyperlink_dialog.HyperlinkDialog, "get_data", lambda self: data)
    pic, shape = _add(win, _object("image", 1)), _object("rect", 2)
    _item(object_menu.build_object_menu(layer, pic), "超链接(&H)…").trigger()
    assert layer.objects[0].hyperlink == data
    _add(win, shape)
    data = {"target": "", "location": "'Sheet1'!C3", "tooltip": ""}
    _item(object_menu.build_object_menu(layer, shape), "超链接(&H)…").trigger()

    path = tmp_path / "links.xlsx"
    write_xlsx(win.spreadsheet_view.workbook, path)
    again = read_xlsx(path).sheets[0].drawings
    assert [o.hyperlink for o in again] == [
        {"target": "https://example.com/?a=1&b=2", "location": "", "tooltip": 'Say "hi"'},
        {"target": "", "location": "'Sheet1'!C3", "tooltip": ""},
    ]
    with zipfile.ZipFile(path) as zf:
        rels = zf.read("xl/drawings/_rels/drawing1.xml.rels").decode()
    assert rels.count("TargetMode") == 1 and 'Target="#' in rels

    _item(object_menu.build_object_menu(layer, layer.objects[1]), "打开超链接(&K)").trigger()
    assert win.spreadsheet_view.grid.selection.active_cell == (2, 2)
    data = {"is_removed": True}
    _item(object_menu.build_object_menu(layer, layer.objects[1]), "编辑超链接(&H)…").trigger()
    assert layer.objects[1].hyperlink is None
    win.spreadsheet_view.grid.undo()
    assert layer.objects[1].hyperlink["location"] == "'Sheet1'!C3"
