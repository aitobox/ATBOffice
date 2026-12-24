# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Excel 2010 contextual-tab, Formulas, Review and Page Layout controls (#779).

Shape Height/Width, Size and Properties, Rotate, Align, Selection Pane, Quick
Styles, Shape Fill/Outline/Effects, Table Style Options, Switch Row/Column, Other
Charts, Show Formulas, Calculation, Previous/Next comment and Scale to Fit.
"""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from atboffice.core.i18n import safe_tr
from atboffice.core.settings import AppSettings
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import AnchorType, FloatingObject
from atboffice.modules.spreadsheet.models.sheet_model import CellData, Table, TableStyleInfo
from atboffice.modules.spreadsheet.printing.setup import get_print_setup
from atboffice.ui.shell import ledger_ribbon_tools as tools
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
    window.close()


def _spec_items(spec) -> tuple[set[str], set[str]]:
    """(commands, labels) of every Ribbon item, contextual tabs included."""
    cmds: set[str] = set()
    labels: set[str] = set()

    def walk(items) -> None:
        for item in items:
            if isinstance(item, str):
                cmds.add(item)
                continue
            if getattr(item, "cmd", ""):
                cmds.add(item.cmd)
            if getattr(item, "label", None):
                labels.add(item.label)
            if getattr(item, "row", None):
                walk(item.row)

    for tab in spec.tabs:
        for grp in tab.groups:
            walk(grp.items)
    for cset in spec.contextual:
        for tab in cset.tabs:
            for grp in tab.groups:
                walk(grp.items)
    return cmds, labels


def _shape(name: str, x: int, y: int, w: int = 96, h: int = 48, kind: str = "rect"):
    return FloatingObject(
        id=hash(name) % 10_000,
        name=name,
        kind=kind,
        anchor_type=AnchorType.ABSOLUTE,
        abs_rect=(x, y, w, h),
    )


def _add_shapes(win: LedgerWindow, *objs: FloatingObject):
    layer = win.spreadsheet_view.object_layer
    for obj in objs:
        layer.add_object(obj)
    layer.select_object(objs[0])
    for obj in objs[1:]:
        layer.add_to_selection(obj)
    return layer


def test_new_controls_are_on_the_ribbon_with_handlers(win: LedgerWindow) -> None:
    cmds, labels = _spec_items(win.ribbon_bar.spec)
    wired = {
        "objRotateMenu",
        "objAlignMenu",
        "objSizeProps",
        "selectionPane",
        "shapeQuickStyles",
        "shapeEffects",
        "tableBandedRows",
        "tableFirstColumn",
        "tableLastColumn",
        "tableBandedColumns",
        "chartSwitchRowCol",
        "otherCharts",
        "allChartTypes",
        "showFormulas",
        "calcOptionsMenu",
        "calcNow",
        "calcSheet",
        "prevComment",
        "nextComment",
    }
    assert wired <= cmds, sorted(wired - cmds)
    for aid in wired:
        assert win.action_registry.get_action(aid) is not None, aid
    assert {"形状高度", "形状宽度", "宽度:", "高度:", "缩放比例:"} <= labels


def test_shape_size_boxes_resize_the_selected_object(win: LedgerWindow) -> None:
    shape = _shape("Box", 10, 10, 96, 48)
    _add_shapes(win, shape)
    assert tools.object_size_cm(win) == (round(48 / tools.PX_PER_CM, 2), 2.54)
    assert tools.set_object_size(win, height_cm=2.54, width_cm=5.08)
    assert shape.abs_rect == (10, 10, 192, 96)
    win.undo_service().undo()
    assert win.spreadsheet_view.model.drawings[0].abs_rect == (10, 10, 96, 48)


def test_shape_size_keeps_a_locked_aspect_ratio(win: LedgerWindow) -> None:
    shape = _shape("Pic", 0, 0, 100, 50)
    shape.lock_aspect = True
    _add_shapes(win, shape)
    tools.set_object_size(win, height_cm=100 / tools.PX_PER_CM)
    assert shape.abs_rect[2:] == (200, 100)


def test_rotate_and_flip(win: LedgerWindow) -> None:
    shape = _shape("Arrow", 0, 0)
    _add_shapes(win, shape)
    win.action_registry.get_action("objRotateRight90").trigger()
    assert shape.rotation == 90
    win.action_registry.get_action("objRotateLeft90").trigger()
    win.action_registry.get_action("objRotateLeft90").trigger()
    assert shape.rotation == 270
    win.action_registry.get_action("objFlipHorizontal").trigger()
    win.action_registry.get_action("objFlipVertical").trigger()
    assert shape.flip_h and shape.flip_v


def test_align_and_distribute(win: LedgerWindow) -> None:
    a, b, c = _shape("A", 10, 0, 50, 20), _shape("B", 100, 40, 30, 20), _shape("C", 300, 80, 40, 20)
    _add_shapes(win, a, b, c)
    assert tools.align_objects(win, "left")
    assert [o.abs_rect[0] for o in (a, b, c)] == [10, 10, 10]
    assert tools.align_objects(win, "bottom")
    assert {o.abs_rect[1] + o.abs_rect[3] for o in (a, b, c)} == {100}
    a.abs_rect, b.abs_rect, c.abs_rect = (0, 0, 20, 20), (30, 0, 20, 20), (200, 0, 20, 20)
    assert tools.align_objects(win, "distribute_h")
    assert [o.abs_rect[0] for o in (a, b, c)] == [0, 100, 200]


def test_align_needs_two_objects(win: LedgerWindow) -> None:
    _add_shapes(win, _shape("Only", 5, 5))
    assert not tools.align_objects(win, "left")


def _pick(menu, label: str) -> None:
    menu = menu() if callable(menu) else menu
    next(a for a in menu.actions() if a.text() == safe_tr(label)).trigger()


def test_quick_style_outline_and_effects(win: LedgerWindow) -> None:
    shape = _shape("Styled", 0, 0)
    _add_shapes(win, shape)
    _pick(tools.quick_styles_menu(win), "彩色填充 - 红色")
    assert (shape.fill_color, shape.line_color, shape.text_color) == (
        "#C0504D",
        "#8C3836",
        "#FFFFFF",
    )
    assert tools.style_objects(win, line="#00FF00")
    assert shape.line_color == "#00FF00" and shape.line_visible
    assert tools.style_objects(win, line="none")
    assert not shape.line_visible
    _pick(tools.effects_menu(win), "右下斜偏移投影")
    assert shape.shadow is not None and shape.glow is None
    _pick(tools.effects_menu(win), "无效果")
    assert shape.shadow is None


def test_selection_pane_lists_and_selects_objects(win: LedgerWindow) -> None:
    a, b = _shape("Back", 0, 0), _shape("Front", 0, 0)
    a.z_index, b.z_index = 1, 2
    layer = _add_shapes(win, a)
    layer.add_object(b)
    pane = tools.show_selection_pane(win)
    try:
        assert [pane.list.item(i).text() for i in range(pane.list.count())] == ["Front", "Back"]
        front = pane.list.visualItemRect(pane.list.item(0)).center()
        QTest.mouseClick(pane.list.viewport(), Qt.MouseButton.LeftButton, pos=front)
        assert layer.selected_object is b
    finally:
        pane.close()


def test_show_formulas_and_calculation_options(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    win.action_registry.get_action("showFormulas").trigger()
    assert view.model.view_state.show_formulas
    assert view.grid.show_formulas
    win.action_registry.get_action("showFormulas").trigger()
    assert not view.model.view_state.show_formulas

    win.action_registry.get_action("calcManual").trigger()
    assert view.workbook.manual_calc
    view.model.set_cell(0, 0, CellData(value=2))
    view.model.set_cell(0, 1, CellData(formula="A1*10", value=0))
    win.action_registry.get_action("calcSheet").trigger()
    assert view.model.get_cell_value(0, 1) == 20
    win.action_registry.get_action("calcAutomatic").trigger()
    assert not view.workbook.manual_calc


def test_previous_and_next_comment(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    for r, c in ((2, 1), (0, 3), (5, 0)):
        view.model.set_comment(r, c, "note", author="ATB")
    view.selection.select_cell(0, 0)
    seen = []
    for _ in range(4):
        win.action_registry.get_action("nextComment").trigger()
        seen.append(tuple(view.selection.active_cell))
    assert seen == [(0, 3), (2, 1), (5, 0), (0, 3)]
    win.action_registry.get_action("prevComment").trigger()
    assert tuple(view.selection.active_cell) == (5, 0)


def test_table_style_option_toggles_and_is_saved(win: LedgerWindow) -> None:
    view = win.spreadsheet_view
    table = Table(id=1, name="Sales", r1=0, c1=0, r2=3, c2=1, style_info=TableStyleInfo())
    view.model.tables.append(table)
    view.selection.select_cell(1, 1)
    win.action_registry.get_action("tableBandedRows").trigger()
    assert table.style_info.show_row_stripes
    assert win.action_registry.get_action("tableBandedRows").isChecked()
    win.undo_service().undo()
    assert not table.style_info.show_row_stripes


# -- Control-layer commands ---------------------------------------------------------------


def test_calc_commands() -> None:
    book = Book()
    book.ok("ledger.calc.set_mode", mode="manual")
    assert book.workbook.manual_calc
    book.undo()
    assert not book.workbook.manual_calc
    assert book.error("ledger.calc.set_mode", mode="sometimes")["code"] == "invalid_params"
    assert book.ok("ledger.calc.run")["sheet"] == ""


def test_page_fit_command() -> None:
    book = Book()
    book.ok("ledger.page.fit", width_pages=1, height_pages=0)
    setup = get_print_setup(book.sheet())
    assert setup.fit_to and (setup.fit_width, setup.fit_height) == (1, 0)
    book.ok("ledger.page.fit", width_pages=0, height_pages=0, scale=75)
    setup = get_print_setup(book.sheet())
    assert not setup.fit_to and setup.scale == 75
    book.undo()
    assert get_print_setup(book.sheet()).fit_to
    assert book.error("ledger.page.fit", scale=5)["code"] == "invalid_params"


def test_show_formulas_command() -> None:
    book = Book()
    book.ok("ledger.view.show_formulas", show=True)
    assert book.sheet().view_state.show_formulas


NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def _table_xlsx() -> bytes:
    sheet_rows = "".join(
        f'<row r="{r}"><c r="A{r}" t="inlineStr"><is><t>{v}</t></is></c>'
        f'<c r="B{r}"><v>{r}</v></c></row>'
        for r, v in ((1, "Name"), (2, "a"), (3, "b"))
    )
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/tables/table1.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.table+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" '
            f'Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>'
        ),
        "xl/workbook.xml": (
            f'<workbook xmlns="{NS}" xmlns:r="{REL}"><sheets>'
            '<sheet name="Data" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" '
            f'Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
        ),
        "xl/worksheets/sheet1.xml": (
            f'<worksheet xmlns="{NS}" xmlns:r="{REL}"><sheetData>{sheet_rows}</sheetData>'
            '<tableParts count="1"><tablePart r:id="rId1"/></tableParts></worksheet>'
        ),
        "xl/worksheets/_rels/sheet1.xml.rels": (
            f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" '
            f'Type="{REL}/table" Target="../tables/table1.xml"/></Relationships>'
        ),
        "xl/tables/table1.xml": (
            f'<table xmlns="{NS}" id="1" name="Sales" displayName="Sales" ref="A1:B3">'
            '<autoFilter ref="A1:B3"/><tableColumns count="2">'
            '<tableColumn id="1" name="Name"/><tableColumn id="2" name="Qty"/></tableColumns>'
            '<tableStyleInfo name="TableStyleMedium2" showFirstColumn="0" '
            'showLastColumn="0" showRowStripes="1" showColumnStripes="0"/></table>'
        ),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_table_style_options_command_is_saved_in_the_table_part() -> None:
    data = _table_xlsx()
    book = Book()
    book.workbook = read_xlsx(data)
    book.session = book.manager.create(kind="spreadsheet", model=book.workbook)
    out = book.ok("ledger.table.style_options", table="sales", banded_rows=False, last_column=True)
    assert out["banded_rows"] is False and out["last_column"] is True
    book.workbook.dirty = True
    saved = write_xlsx(book.workbook, source_opc=data)
    with zipfile.ZipFile(io.BytesIO(saved)) as zf:
        table_xml = zf.read("xl/tables/table1.xml").decode()
    assert 'showRowStripes="0"' in table_xml and 'showLastColumn="1"' in table_xml
    assert 'name="TableStyleMedium2"' in table_xml and "<autoFilter" in table_xml
    again = read_xlsx(saved).sheets[0].tables[0].style_info
    assert again.show_last_column and not again.show_row_stripes
    assert book.error("ledger.table.style_options", table="Nope")["code"] == "invalid_params"
