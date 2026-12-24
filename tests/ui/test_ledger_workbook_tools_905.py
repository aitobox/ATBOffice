# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Ribbon controls of #905 are there, wired, and each is one undo step."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QMessageBox

from atboffice.modules.presentation.chart.io import chart_to_xml, parse_chart_xml
from atboffice.modules.presentation.chart.model import ChartData
from atboffice.modules.presentation.chart.renderers.line_area import draw_lines
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models import workbook_links
from atboffice.modules.spreadsheet.models.floating_object import AnchorType, FloatingObject
from atboffice.modules.spreadsheet.models.structure import shift_rows
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.ui.shell import ledger_workbook_tools as tools
from atboffice.ui.shell.ledger_ribbon import build_ledger_ribbon_spec
from atboffice.ui.shell.ledger_window import LedgerWindow

#: Excel 2010's label -> action, as the UI audit compares them.
CONTROLS = {
    "折线": "chartLines",
    "涨/跌柱线": "chartUpDownBars",
    "另存为模板": "chartSaveTemplate",
    "编辑形状": "editShape",
    "连接": "dataConnections",
    "编辑链接": "editLinks",
    "效果": "themeEffects",
    "允许用户编辑区域...": "allowEditRanges",
    "修订": "trackChangesMenu",
}


@pytest.fixture
def window(qtbot):
    win = LedgerWindow()
    qtbot.addWidget(win)
    sheet = win.spreadsheet_view.model
    for r, row in enumerate([["Item", "Qty"], ["a", 1], ["b", 2]]):
        for c, value in enumerate(row):
            sheet.set_cell_value(r, c, value)
    return win


def _add(win: LedgerWindow, obj: FloatingObject) -> FloatingObject:
    obj.anchor_type, obj.abs_rect = AnchorType.ABSOLUTE, (20, 20, 200, 120)
    win.spreadsheet_view.model.drawings.append(obj)
    win.spreadsheet_view.object_layer.select_object(obj)
    return obj


def _chart(win: LedgerWindow, **data) -> FloatingObject:
    series = [{"name": "s", "vals": [1, 5]}, {"name": "t", "vals": [4, 2]}]
    chart = {"kind": "line", "cats": ["a", "b"], "series": series, **data}
    return _add(win, FloatingObject(id=1, kind="chart", chart_data=chart))


def _undo(win: LedgerWindow) -> None:
    win.spreadsheet_view.grid.undo()


def _pick(menu, label: str) -> None:
    next(a for a in menu.actions() if a.text() == label).trigger()


def _saved(workbook: WorkbookModel) -> bytes:
    out = io.BytesIO()
    write_xlsx(workbook, out)
    return out.getvalue()


def test_every_control_is_on_the_ribbon_and_has_a_command(window) -> None:
    spec = build_ledger_ribbon_spec(window)
    tabs = [*spec.tabs, *(tab for context in spec.contextual for tab in context.tabs)]
    shown = {
        item if isinstance(item, str) else item.cmd
        for tab in tabs
        for group in tab.groups
        for item in group.items
    }
    for label, action_id in CONTROLS.items():
        assert action_id in shown, label
        assert window.action_registry.get_spec(action_id).label == label
        assert window.action_registry.has_command(action_id), label


def test_the_ui_audit_finds_every_control_on_the_ribbon(window) -> None:
    from scripts.office_diff.diff_msoffice_ui import match_control
    from scripts.office_diff.extract_atboffice_ui import (
        extract_action_registry,
        extract_ribbon_tree,
    )

    live = {
        "action_registry": extract_action_registry(window),
        "ribbon": extract_ribbon_tree(window, build_ledger_ribbon_spec(window)),
    }
    for label, action_id in CONTROLS.items():
        row = match_control(
            app="excel", section="ribbon", tab="数据", group="", control_name=label, atb_data=live
        )
        assert row["status"] == "MATCH", row
        # an entry of the control's own menu may carry the same name
        assert row["matched_action_id"] in (action_id, label), row


# -- Chart Tools ----------------------------------------------------------------------------


def test_chart_lines_and_up_down_bars(window) -> None:
    _chart(window)

    def data():
        return window.spreadsheet_view.model.drawings[0].chart_data

    _pick(tools.chart_lines_menu(window)(), "垂直线")
    assert data()["dropLines"] and not data()["hiLowLines"]
    _pick(tools.chart_lines_menu(window)(), "高低点连线")
    assert data()["hiLowLines"] and not data()["dropLines"]
    _pick(tools.up_down_bars_menu(window)(), "涨/跌柱线")
    assert data()["upDownBars"]
    checked = [a.text() for a in tools.up_down_bars_menu(window)().actions() if a.isChecked()]
    assert checked == ["涨/跌柱线"]
    _undo(window)
    assert not data().get("upDownBars")


def test_lines_are_refused_for_other_chart_types(window) -> None:
    obj = _chart(window, kind="col")
    before = dict(obj.chart_data)
    assert not tools.format_chart(window, up_down_bars=True)
    assert window.spreadsheet_view.model.drawings[0].chart_data == before


@pytest.mark.parametrize("kind", ["line", "lineMarkers", "area", "areaStacked"])
def test_chart_lines_survive_the_file(kind: str) -> None:
    chart = ChartData.create_sample(kind)
    chart.drop_lines = True
    if kind.startswith("line"):
        chart.high_low_lines = chart.up_down_bars = True
    xml = chart_to_xml(chart)
    back = parse_chart_xml(xml)
    assert (back.drop_lines, back.high_low_lines, back.up_down_bars) == (
        chart.drop_lines,
        chart.high_low_lines,
        chart.up_down_bars,
    )
    order = [xml.find(f"<c:{t}") for t in ("ser>", "dropLines", "hiLowLines", "upDownBars", "axId")]
    present = [at for at in order if at >= 0]
    assert present == sorted(present)
    assert ChartData.from_dict(back.to_dict()).drop_lines


def test_up_and_down_bars_are_drawn(qapp) -> None:
    def picture(**settings) -> QImage:
        chart = ChartData.from_dict(
            {
                "kind": "line",
                "cats": ["a", "b"],
                "series": [{"name": "s", "vals": [1, 5]}, {"name": "t", "vals": [5, 1]}],
                **settings,
            }
        )
        image = QImage(200, 100, QImage.Format.Format_RGB32)
        image.fill(QColor("#ABCDEF"))
        painter = QPainter(image)
        draw_lines(painter, chart, QRectF(0, 0, 200, 100))
        painter.end()
        return image

    plain, bars = picture(), picture(upDownBars=True)
    assert plain.pixelColor(40, 40) == QColor("#ABCDEF")
    assert bars.pixelColor(40, 40) == QColor("white")  # rising
    assert bars.pixelColor(160, 40) == QColor("#404040")  # falling


def test_chart_template_round_trip(window, monkeypatch, tmp_path: Path) -> None:
    path = tmp_path / "mine.crtx"
    source = _chart(window, kind="lineMarkers", legend="t", upDownBars=True)
    source.chart_data["series"][0]["color"] = "#112233"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(path), ""))
    assert tools.save_chart_template(window)
    with zipfile.ZipFile(path) as package:
        assert "chart/charts/chart1.xml" in package.namelist()

    target = _add(
        window,
        FloatingObject(
            id=2,
            kind="chart",
            chart_data={
                "kind": "col",
                "title": "Mine",
                "cats": ["x", "y", "z"],
                "series": [{"name": "n", "vals": [7, 8, 9], "color": "#FFFFFF"}],
                "source": {"data_range": "A1:B4"},
            },
        ),
    )
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_a, **_k: (str(path), ""))
    assert tools.apply_chart_template(window)
    data = next(d for d in window.spreadsheet_view.model.drawings if d.id == target.id).chart_data
    assert (data["kind"], data["legend"], data["upDownBars"]) == ("lineMarkers", "t", True)
    assert (data["title"], data["series"][0]["vals"]) == ("Mine", [7, 8, 9])
    assert data["series"][0]["color"].upper() == "#112233"
    assert data["source"] == {"data_range": "A1:B4"}


def test_chart_template_errors(window, tmp_path: Path, monkeypatch) -> None:
    _chart(window)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **_k: shown.append(a[2]))
    bad = tmp_path / "bad.crtx"
    bad.write_bytes(b"not a package")
    assert not tools._run(window, "ledger.chart.apply_template", "chart", path=str(bad))
    params = {"object_id": 1, "path": str(bad)}
    assert tools._query(window, "ledger.chart.save_template", **params) == {}  # it exists
    assert bad.read_bytes() == b"not a package"
    params = {"object_id": 1, "path": str(tmp_path / "no" / "dir.crtx")}
    assert tools._query(window, "ledger.chart.save_template", **params) == {}
    assert len(shown) == 3


# -- Drawing Tools --------------------------------------------------------------------------


def test_edit_shape_keeps_text_and_place(window) -> None:
    from atboffice.modules.spreadsheet.commands.drawings import SHAPES

    assert [key for key, _label in tools.SHAPE_LABELS] == list(SHAPES)
    _add(window, FloatingObject(id=1, kind="oval", text="hi", geometry_adj={"adj": 5}))
    _pick(tools.edit_shape_menu(window)(), "菱形")
    obj = window.spreadsheet_view.model.drawings[0]
    assert (obj.geometry, obj.text, obj.geometry_adj) == ("diamond", "hi", {})
    assert obj.abs_rect == (20, 20, 200, 120)
    back = read_xlsx(io.BytesIO(_saved(window.spreadsheet_view.workbook)))
    assert back.sheets[0].drawings[0].geometry == "diamond"
    _undo(window)
    assert window.spreadsheet_view.model.drawings[0].geometry == ""


# -- Theme Effects --------------------------------------------------------------------------


def test_theme_effects_reach_the_theme_part(window) -> None:
    _pick(tools.theme_effects_menu(window)(), "强烈")
    workbook = window.spreadsheet_view.workbook

    def theme() -> str:
        with zipfile.ZipFile(io.BytesIO(_saved(workbook))) as package:
            return package.read("xl/theme/theme1.xml").decode()

    assert theme().count("outerShdw blurRad") == 3
    assert 'typeface="Calibri"' in theme()
    _undo(window)
    assert "outerShdw" not in theme()


# -- Allow Users to Edit Ranges ---------------------------------------------------------------


def _edit_ranges(win: LedgerWindow):
    return win.spreadsheet_view.model.edit_ranges


def test_edit_range_dialog_and_protection(window, monkeypatch) -> None:
    window.spreadsheet_view.selection.select_block(1, 1, 2, 1)
    monkeypatch.setattr(tools.EditRangeDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    dialog = tools.EditRangesDialog(window)
    dialog.new_range()
    dialog.reload()
    assert [(er.name, er.sqref) for er in _edit_ranges(window)] == [("区域1", "B2:B3")]
    assert dialog.table.item(0, 1).text() == "B2:B3"

    assert window.run_ledger_command("ledger.protect.sheet", {}) is not None
    grid = window.spreadsheet_view.grid
    monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_k: None)
    grid.selection.select_cell(1, 1)
    assert not grid.guard_protect(cell_edit=True)
    grid.selection.select_cell(1, 0)
    assert grid.guard_protect(cell_edit=True)
    # ranges can only be changed while the sheet is not protected
    dialog.delete_range()
    assert len(_edit_ranges(window)) == 1


def test_a_password_opens_the_range_for_the_session(window, monkeypatch) -> None:
    params = {"name": "R", "range": "A1:A2 C1", "password": "pw"}
    assert window.run_ledger_command("ledger.protect.edit_ranges.set", params) is not None
    window.run_ledger_command("ledger.protect.sheet", {})
    grid = window.spreadsheet_view.grid
    grid.selection.select_cell(0, 2)
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **_k: shown.append(a[2]))
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: ("wrong", True))
    assert grid.guard_protect(cell_edit=True)
    assert "密码不正确。" in shown
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: ("pw", True))
    assert not grid.guard_protect(cell_edit=True)
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: pytest.fail("asked again"))
    assert not grid.guard_protect(cell_edit=True)


def test_edit_ranges_survive_the_file_and_follow_their_rows(window) -> None:
    params = {"name": 'A & "B"', "range": "B2:B3", "password": "pw"}
    window.run_ledger_command("ledger.protect.edit_ranges.set", params)
    back = read_xlsx(io.BytesIO(_saved(window.spreadsheet_view.workbook)))
    sheet = back.sheets[0]
    (er,) = sheet.edit_ranges
    assert (er.name, er.sqref, er.has_password) == ('A & "B"', "B2:B3", True)
    shift_rows(back, sheet, 0, 3)
    sheet.dirty = True
    again = read_xlsx(io.BytesIO(_saved(back))).sheets[0]
    assert (again.edit_ranges[0].sqref, again.edit_ranges[0].attrs) == ("B5:B6", er.attrs)
    again_ids = [er.name for er in again.edit_ranges]
    assert again_ids == ['A & "B"']


def test_changing_a_range_keeps_its_password(window) -> None:
    run = window.run_ledger_command
    run("ledger.protect.edit_ranges.set", {"name": "R", "range": "A1", "password": "pw"})
    attrs = dict(_edit_ranges(window)[0].attrs)
    dialog = tools.EditRangeDialog("R", "A1:B2", True)
    run("ledger.protect.edit_ranges.set", dialog.params())
    assert (_edit_ranges(window)[0].sqref, _edit_ranges(window)[0].attrs) == ("A1:B2", attrs)
    _undo(window)
    _undo(window)
    assert _edit_ranges(window) == []


# -- Track Changes ----------------------------------------------------------------------------


def test_track_accept_and_reject(window) -> None:
    model = window.spreadsheet_view.model
    run = window.run_ledger_command
    assert tools.toggle_tracking(window)
    run("ledger.cell.set_values", {"range": "B2", "values": [[10]]})
    run("ledger.cell.set_formulas", {"range": "C1", "formulas": [["=B2*2"]]})
    run("ledger.cell.clear", {"range": "A3"})
    dialog = tools.ChangesDialog(window)
    listed = [tuple(dialog.table.item(r, c).text() for c in (1, 2, 3)) for r in range(3)]
    assert listed == [("C1", "", "=B2*2"), ("B2", "1", "10"), ("A3", "b", "")]

    dialog.table.selectRow(0)
    dialog.decide("accept")
    dialog.reload()
    assert dialog.table.rowCount() == 2
    dialog.decide("reject", every=True)
    assert model.get_cell_value(1, 1) == 1 and model.get_cell_value(2, 0) == "b"
    assert model.get_cell_value(0, 2) == 2  # the accepted formula, recalculated
    dialog.reload()
    assert dialog.table.rowCount() == 0


def test_undo_of_accept_brings_the_change_back(window) -> None:
    run = window.run_ledger_command
    tools.toggle_tracking(window)
    run("ledger.cell.set_values", {"range": "B2", "values": [[10]]})
    run("ledger.changes.accept", {})
    assert tools._query(window, "ledger.changes.list")["count"] == 0
    _undo(window)
    assert tools._query(window, "ledger.changes.list")["count"] == 1


def test_inserted_rows_are_not_changes(window) -> None:
    tools.toggle_tracking(window)
    view = window.spreadsheet_view
    shift_rows(view.workbook, view.model, 1, 2)
    assert tools._query(window, "ledger.changes.list")["count"] == 0


def test_changed_cells_are_marked(window) -> None:
    grid = window.spreadsheet_view.grid
    window.show()
    grid.selection.select_cell(8, 5)
    tools.toggle_tracking(window)
    cell = grid.cell_rect(1, 1)
    before = grid.grab().toImage().pixelColor(cell.left() + 1, cell.top() + 1)
    window.run_ledger_command("ledger.cell.set_values", {"range": "B2", "values": [[10]]})
    after = grid.grab().toImage().pixelColor(cell.left() + 1, cell.top() + 1)
    assert after != before


def test_stopping_asks_only_when_changes_wait(window, monkeypatch) -> None:
    asked = []
    no = QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: asked.append(1) or no)
    tools.toggle_tracking(window)
    assert tools.toggle_tracking(window) and not asked
    tools.toggle_tracking(window)
    window.run_ledger_command("ledger.cell.set_values", {"range": "B2", "values": [[10]]})
    assert not tools.toggle_tracking(window) and asked


# -- Connections and links ------------------------------------------------------------------------


def _linked_book() -> bytes:
    """A workbook with two external links and one connection."""
    wb = WorkbookModel()
    sheet = wb.sheets[0]
    for r, formula in enumerate(
        ["[1]Data!A1+1", "SUM([2]Other!A1:A2)", "'[2]My Sheet'!B1&\"[1]x!\""]
    ):
        sheet.set_cell_value(r, 0, r + 10)
        sheet.cells[r, 0].formula = formula
    base = _saved(wb)
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ct = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            text = src.read(name).decode()
            if name == "xl/workbook.xml":
                refs = "".join(
                    f'<externalReference xmlns:q="{rel}" q:id="rIdL{n}"/>' for n in (1, 2)
                )
                text = text.replace(
                    "</sheets>", f"</sheets><externalReferences>{refs}</externalReferences>"
                )
            elif name == "xl/_rels/workbook.xml.rels":
                extra = "".join(
                    f'<Relationship Id="rIdL{n}" Type="{rel}/externalLink" '
                    f'Target="externalLinks/externalLink{n}.xml"/>'
                    for n in (1, 2)
                )
                extra += (
                    f'<Relationship Id="rIdC" Type="{rel}/connections" Target="connections.xml"/>'
                )
                text = text.replace("</Relationships>", f"{extra}</Relationships>")
            elif name == "[Content_Types].xml":
                extra = "".join(
                    f'<Override PartName="/xl/externalLinks/externalLink{n}.xml" '
                    f'ContentType="{ct}.externalLink+xml"/>'
                    for n in (1, 2)
                )
                extra += (
                    f'<Override PartName="/xl/connections.xml" ContentType="{ct}.connections+xml"/>'
                )
                text = text.replace("</Types>", f"{extra}</Types>")
            dst.writestr(name, text)
        for n, sheet_name in ((1, "Data"), (2, "Other")):
            dst.writestr(
                f"xl/externalLinks/externalLink{n}.xml",
                f'<externalLink xmlns="{main}"><externalBook xmlns:r="{rel}" r:id="rId1">'
                f'<sheetNames><sheetName val="{sheet_name}"/></sheetNames></externalBook>'
                "</externalLink>",
            )
            dst.writestr(
                f"xl/externalLinks/_rels/externalLink{n}.xml.rels",
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f'<Relationship Id="rId1" Type="{rel}/externalLinkPath" Target="book%20{n}.xlsx" '
                'TargetMode="External"/></Relationships>',
            )
        dst.writestr(
            "xl/connections.xml",
            f'<connections xmlns="{main}"><connection id="1" name="Sales" description="d" type="5">'
            '<dbPr connection="Provider=X" command="SELECT 1"/></connection></connections>',
        )
    return out.getvalue()


@pytest.fixture
def linked(window, tmp_path: Path) -> LedgerWindow:
    path = tmp_path / "linked.xlsx"
    path.write_bytes(_linked_book())
    assert window.open_file(str(path))
    return window


def test_connections_and_links_are_listed(linked) -> None:
    dialog = tools.ConnectionsDialog(linked)
    assert [dialog.table.item(0, c).text() for c in range(4)] == [
        "Sales",
        "d",
        "OLE DB",
        "SELECT 1",
    ]
    links = tools.EditLinksDialog(linked)
    rows = [tuple(links.table.item(r, c).text() for c in range(3)) for r in range(2)]
    assert rows == [("book 1.xlsx", "Data", "1"), ("book 2.xlsx", "Other", "2")]


def test_break_link_turns_formulas_into_values(linked, monkeypatch) -> None:
    yes = QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: yes)
    dialog = tools.EditLinksDialog(linked)
    dialog.table.selectRow(0)
    dialog.break_link()
    dialog.reload()
    assert dialog.table.rowCount() == 1
    view = linked.spreadsheet_view

    def formulas() -> list[str | None]:
        return [view.workbook.sheets[0].cells[r, 0].formula for r in range(3)]

    assert formulas() == [None, "SUM([1]Other!A1:A2)", "'[1]My Sheet'!B1&\"[1]x!\""]
    assert view.workbook.sheets[0].get_cell_value(0, 0) == 10
    data = _saved(view.workbook)
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        names = package.namelist()
        assert "xl/externalLinks/externalLink1.xml" not in names
        assert "xl/externalLinks/_rels/externalLink1.xml.rels" not in names
        assert "externalLink1.xml" not in package.read("[Content_Types].xml").decode()
        assert "externalLink1.xml" not in package.read("xl/_rels/workbook.xml.rels").decode()
    assert [k.target for k in workbook_links.links(read_xlsx(io.BytesIO(data)))] == ["book 2.xlsx"]
    _undo(linked)
    assert formulas()[0] == "[1]Data!A1+1"
    assert len(workbook_links.links(view.workbook)) == 2


def test_change_source(linked, monkeypatch) -> None:
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName", lambda *_a, **_k: ("/tmp/new book.xlsx", "")
    )
    dialog = tools.EditLinksDialog(linked)
    dialog.table.selectRow(1)
    dialog.change_source()
    data = _saved(linked.spreadsheet_view.workbook)
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        rels = package.read("xl/externalLinks/_rels/externalLink2.xml.rels").decode()
        untouched = package.read("xl/externalLinks/_rels/externalLink1.xml.rels").decode()
    assert "file:///tmp/new%20book.xlsx" in rels
    assert "book%201.xlsx" in untouched


def test_link_numbers_in_formulas() -> None:
    assert workbook_links.indexes('=Table1[1]+[3]S!A1&"[4]S!"') == {3}
    assert workbook_links.indexes("=SUM('[12]a b'!A1,[2]!Name)") == {2, 12}
    assert workbook_links.indexes("=A1") == set()
