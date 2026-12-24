# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Table Layout and Slide Master controls of Lectern's Ribbon (#827)."""

from __future__ import annotations

import zipfile

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QDialog, QDoubleSpinBox

from atboffice.core.settings import AppSettings
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.tools import table_ops
from atboffice.ui.shell.lectern_layout_tools import (
    PT_PER_CM,
    build_cell_margins_menu,
    cell_size_box,
    set_cell_margins,
)
from atboffice.ui.shell.lectern_window import LecternWindow


@pytest.fixture
def make_window(qapp: QApplication):
    """Opens Lectern windows and frees them; ones left over slow every later test."""
    AppSettings.reset_instance()
    windows: list[LecternWindow] = []

    def make() -> LecternWindow:
        windows.append(LecternWindow())
        return windows[-1]

    yield make
    for window in windows:
        window.set_modified(False)
        window.close()
        window.deleteLater()


@pytest.fixture
def win(make_window):
    return make_window()


def _ws(win):
    return win.presentation_view.workspace


def _table(win, rows: int = 3, cols: int = 3):
    win.insert_table(rows, cols)
    shape = _ws(win).current_slide.shapes[-1]
    return _ws(win).scene.get_shape_item(shape.id), shape


def _master_xml(path) -> str:
    with zipfile.ZipFile(path) as zf:
        return zf.read("ppt/slideMasters/slideMaster1.xml").decode()


def test_ribbon_has_the_controls(win) -> None:
    spec = win.build_ribbon_spec()
    groups = [g for t in spec.tabs for g in t.groups]
    groups += [g for c in spec.contextual for t in c.tabs for g in t.groups]
    cmds = {i if isinstance(i, str) else i.cmd for g in groups for i in g.items}
    assert {
        "tbl_view_gridlines",
        "cellMargins",
        "masterLayout",
        "insertContentPlaceholder",
        "layoutTitle",
        "hideBackgroundGraphics",
    } <= cmds
    for aid in ("tbl_view_gridlines", "masterLayout", "layoutTitle", "hideBackgroundGraphics"):
        assert win.action_registry.has_command(aid)


def test_row_height_and_column_width_boxes_follow_and_set_the_picked_cells(win) -> None:
    item, shape = _table(win)
    height = cell_size_box(win, "height")(win)
    width = cell_size_box(win, "width")(win)
    assert isinstance(height, QDoubleSpinBox) and height.isEnabled()
    other = shape.tbl["rows"][0]["h"]
    x, y, w, h = table_ops.cell_rect(shape.tbl, shape.w, 1, 2)
    item._select_table_cell_at(QPointF(x + w / 2, y + h / 2))
    assert width.value() == pytest.approx(w / PT_PER_CM, abs=0.01)

    height.setValue(2.0)
    shape = _ws(win).current_slide.shapes[-1]
    assert [round(r["h"], 1) for r in shape.tbl["rows"]] == pytest.approx(
        [other, 2 * PT_PER_CM, other], abs=0.1
    )
    assert shape.h == pytest.approx(table_ops.table_height(shape.tbl))
    assert _ws(win).scene.get_shape_item(shape.id).table_sel == (1, 2, 1, 2)

    before = shape.w
    width.setValue(3.0)
    shape = _ws(win).current_slide.shapes[-1]
    assert shape.tbl["cols"][2] == pytest.approx(3 * PT_PER_CM, abs=0.1)
    assert shape.w == pytest.approx(before - w + 3 * PT_PER_CM, abs=0.2)
    win.undo()
    assert _ws(win).current_slide.shapes[-1].w == pytest.approx(before)

    _ws(win).scene.clearSelection()
    assert not height.isEnabled() and not width.isEnabled()


def test_a_row_stays_as_high_as_its_text(win) -> None:
    _item, shape = _table(win)
    table_ops.cell(shape.tbl, 0, 0)["tx"] = table_ops.TextBody.from_plain_text("one\ntwo\nthree")
    table_ops.set_row_height(shape.tbl, shape.w, 0, 0, 15.0)
    assert shape.tbl["rows"][0]["h"] >= 3 * 18.0


def test_cell_margins_are_set_shown_and_saved(win, tmp_path) -> None:
    item, shape = _table(win)
    item.table_sel = (0, 0, 0, 1)
    menu = build_cell_margins_menu(win)
    checked = [a.isChecked() for a in menu.actions() if a.isCheckable()]
    assert checked == [True, False, False, False]
    set_cell_margins(win, (10.8, 10.8, 10.8, 10.8))
    shape = _ws(win).current_slide.shapes[-1]
    cells = shape.tbl["rows"][0]["cells"]
    assert cells[0]["mar"] == cells[1]["mar"] == [10.8] * 4 and "mar" not in cells[2]

    write_pptx(win.presentation, tmp_path / "m.pptx")
    back = read_pptx(tmp_path / "m.pptx")
    table = next(s for s in back.slides[0].shapes if s.type == "table")
    assert table.tbl["rows"][0]["cells"][0]["mar"] == pytest.approx([10.8] * 4)
    assert "mar" not in table.tbl["rows"][0]["cells"][2]


def test_custom_margins_change_only_the_edited_side(win, monkeypatch) -> None:
    from atboffice.modules.presentation.dialogs.cell_margins_dialog import CellMarginsDialog

    item, _shape = _table(win)
    item.finish_text_editing()  # the caret is in the first cell; pick the whole table
    item.table_sel = None

    def edit(dialog) -> int:
        dialog.spins[1].setValue(1.0)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(CellMarginsDialog, "exec", edit)
    next(a for a in build_cell_margins_menu(win).actions() if a.text().endswith("...")).trigger()
    mar = _ws(win).current_slide.shapes[-1].tbl["rows"][2]["cells"][2]["mar"]
    assert mar == pytest.approx([7.2, PT_PER_CM, 7.2, 3.6], abs=0.01)


def test_view_gridlines_is_remembered(win, make_window) -> None:
    scene = _ws(win).scene
    start = scene.show_table_gridlines
    win.action_registry.trigger_action("tbl_view_gridlines")
    assert scene.show_table_gridlines is not start
    other = make_window()
    assert _ws(other).scene.show_table_gridlines is not start
    assert other.action_registry.get_action("tbl_view_gridlines").isChecked() is not start
    win.action_registry.trigger_action("tbl_view_gridlines")
    assert scene.show_table_gridlines is start


def test_hide_background_graphics_of_a_slide(win) -> None:
    win.action_registry.trigger_action("hideBackgroundGraphics")
    assert _ws(win).current_slide.hide_master is True
    assert win.action_registry.get_action("hideBackgroundGraphics").isChecked()
    win.undo()
    assert _ws(win).current_slide.hide_master is False


def test_layout_title_content_and_graphics(win, tmp_path) -> None:
    reg = win.action_registry
    reg.trigger_action("insertLayout")
    layout = _ws(win).master_view.selected_layout()
    assert reg.get_action("layoutTitle").isChecked()
    reg.trigger_action("layoutTitle")
    layout = _ws(win).master_view.selected_layout()
    assert not [f for f in layout.frames if f["type"] == "title"]
    assert not reg.get_action("layoutTitle").isChecked()
    reg.trigger_action("layoutTitle")
    reg.trigger_action("insertContentPlaceholder")
    reg.trigger_action("hideBackgroundGraphics")
    layout = _ws(win).master_view.selected_layout()
    assert [f["type"] for f in layout.frames] == ["title", "obj"]
    assert layout.hides_master and reg.get_action("hideBackgroundGraphics").isChecked()

    write_pptx(win.presentation, tmp_path / "a.pptx")
    deck = read_pptx(tmp_path / "a.pptx")
    custom = next(c for d in deck.designs.values() for c in d.layouts if c.key)
    assert custom.hides_master
    custom.hides_master = False
    write_pptx(deck, tmp_path / "b.pptx")
    again = read_pptx(tmp_path / "b.pptx")
    assert not any(c.hides_master for d in again.designs.values() for c in d.layouts)


def test_master_layout_removes_and_restores_footers(win, monkeypatch, tmp_path) -> None:
    from atboffice.modules.presentation.dialogs.master_layout_dialog import MasterLayoutDialog

    win.set_view_mode("master")
    ws = _ws(win)
    wanted = {"dt": False, "sldNum": True, "ftr": False}

    def edit(dialog) -> int:
        assert not dialog.checks["title"].isEnabled()
        for key, on in wanted.items():
            dialog.checks[key].setChecked(on)
        return int(QDialog.DialogCode.Accepted)

    monkeypatch.setattr(MasterLayoutDialog, "exec", edit)
    win.action_registry.trigger_action("masterLayout")
    shown = {s.placeholder.type for s in ws.master_view.master_slide.shapes if s.placeholder}
    assert "sldNum" in shown and not shown & {"dt", "ftr"}
    write_pptx(win.presentation, tmp_path / "a.pptx")
    xml = _master_xml(tmp_path / "a.pptx")
    assert 'type="sldNum"' in xml and 'type="dt"' not in xml

    # a deck from a file: the master's own part is patched, both ways
    deck = read_pptx(tmp_path / "a.pptx")
    write_pptx(deck, tmp_path / "same.pptx")
    assert _master_xml(tmp_path / "same.pptx") == xml, "an untouched master stays as it was"
    design = deck.get_design_for_slide(deck.slides[0])
    design.placeholder_frames.pop("sldNum")
    design.placeholder_frames["dt"] = (48.0, 491.0, 224.0, 37.0)
    write_pptx(deck, tmp_path / "b.pptx")
    xml = _master_xml(tmp_path / "b.pptx")
    assert 'type="dt"' in xml and 'type="sldNum"' not in xml
