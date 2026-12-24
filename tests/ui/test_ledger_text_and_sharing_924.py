# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text Fill, Text Outline and Text Effects of shapes, and Share Workbook (#924)."""

from __future__ import annotations

import copy
import io
import zipfile

import pytest
from PySide6.QtWidgets import QColorDialog, QDialog, QMessageBox

from atboffice.control.commands import CommandError
from atboffice.core.i18n import load_locale
from atboffice.drawing.dml import DmlFill
from atboffice.modules.spreadsheet.commands.object_style import StyleObjectsParams, style_objects
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import AnchorType, FloatingObject
from atboffice.modules.spreadsheet.models.tracked_changes import is_tracking
from atboffice.ui.shell import ledger_ribbon_tools as tools
from atboffice.ui.shell.ledger_ribbon import build_ledger_ribbon_spec
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.ledger_workbook_tools import ShareWorkbookDialog

#: Excel 2010's label -> action, as the UI audit compares them.
CONTROLS = {
    "文本填充": "textFill",
    "文本轮廓": "textOutline",
    "文本效果": "textEffects",
    "共享工作簿...": "shareWorkbook",
    "保护并共享工作簿...": "protectShareWorkbook",
}
GRADIENT = DmlFill(kind="gradient", stops=[(0.0, "#FF0000", 1.0), (1.0, "#0000FF", 0.5)], angle=45)


@pytest.fixture
def window(qtbot):
    win = LedgerWindow()
    qtbot.addWidget(win)
    return win


def _add(win: LedgerWindow, **fields) -> FloatingObject:
    obj = FloatingObject(id=1, kind="textbox", text="Hello", **fields)
    obj.anchor_type, obj.abs_rect = AnchorType.ABSOLUTE, (20, 20, 200, 60)
    win.spreadsheet_view.model.drawings.append(obj)
    win.spreadsheet_view.object_layer.select_object(obj)
    return obj


def _shape(win: LedgerWindow) -> FloatingObject:
    return win.spreadsheet_view.model.drawings[0]


def _pick(menu, label: str) -> None:
    next(a for a in menu.actions() if a.text() == label).trigger()


def _reread(win: LedgerWindow) -> FloatingObject:
    data = write_xlsx(win.spreadsheet_view.workbook)
    return read_xlsx(io.BytesIO(data)).sheets[0].drawings[0]


def test_controls_are_found_on_the_ribbon_by_the_audit(window) -> None:
    from scripts.office_diff.diff_msoffice_ui import match_control
    from scripts.office_diff.extract_atboffice_ui import (
        extract_action_registry,
        extract_ribbon_tree,
    )

    live = {
        "action_registry": extract_action_registry(window),
        "ribbon": extract_ribbon_tree(window, build_ledger_ribbon_spec(window)),
    }
    pages = {"最近所用文件": "recent_files", "信息": "properties"}
    for label, action_id in {**CONTROLS, **pages}.items():
        row = match_control(
            app="excel", section="ribbon", tab="格式", group="", control_name=label, atb_data=live
        )
        assert (row["status"], row["matched_action_id"]) == ("MATCH", action_id), label


def test_text_outline_is_drawn_saved_and_undone(window) -> None:
    _add(window)
    _pick(tools.text_outline_menu(window)(), "红色")
    line = _shape(window).text_effects["line"]
    assert line == {"color": line["color"], "alpha": 1.0, "width": 1.0}
    back = _reread(window)
    assert back.text_effects == {"line": line}
    assert back.text_color == "#000000"
    window.spreadsheet_view.grid.undo()
    assert _shape(window).text_effects is None


def test_no_outline_takes_only_the_outline_off(window) -> None:
    glow = {"rad": 4.0, "color": "#00FF00", "alpha": 0.6}
    line = {"color": "#112233", "alpha": 1.0, "width": 2.0}
    _add(window, text_effects={"glow": glow, "line": line})
    _pick(tools.text_outline_menu(window)(), "无轮廓")
    assert _shape(window).text_effects == {"glow": glow}


def test_text_effects_menu_marks_and_changes_the_effect(window) -> None:
    _add(window)
    menu = tools.text_effects_menu(window)()
    labels = [a.text() for a in menu.actions()]
    assert menu.actions()[0].isChecked()  # none
    menu.actions()[1].trigger()
    assert _shape(window).text_effects["shadow"]
    assert _shape(window).shadow is None  # the shape's own shadow is another setting
    assert _reread(window).text_effects["shadow"]
    again = tools.text_effects_menu(window)()
    assert [a.text() for a in again.actions() if a.isChecked()] == [labels[1]]
    again.actions()[0].trigger()
    assert _shape(window).text_effects is None


def test_text_fill_replaces_a_gradient_and_keeps_the_outline(window) -> None:
    line = {"color": "#112233", "alpha": 1.0, "width": 2.0}
    _add(window, text_effects={"fill": GRADIENT, "line": line})
    _pick(tools.text_fill_menu(window)(), "红色")
    assert _shape(window).text_effects == {"line": line}
    assert _reread(window).text_color == _shape(window).text_color != "#000000"


def test_a_gradient_survives_an_edit_beside_it(window) -> None:
    _add(window, text_effects={"fill": copy.deepcopy(GRADIENT)})
    _pick(tools.text_outline_menu(window)(), "红色")
    fill = _reread(window).text_effects["fill"]
    assert fill.kind == "gradient" and fill.stops == GRADIENT.stops and fill.angle == 45


def test_more_colors_can_be_cancelled(window, monkeypatch) -> None:
    _add(window)

    class Cancelled:
        def isValid(self) -> bool:  # noqa: N802
            return False

    monkeypatch.setattr(QColorDialog, "getColor", lambda *_a, **_k: Cancelled())
    tools.text_outline_menu(window)().actions()[-1].trigger()
    assert _shape(window).text_effects is None


def test_menus_open_without_a_shape(window) -> None:
    for build in (tools.text_fill_menu, tools.text_outline_menu, tools.text_effects_menu):
        menu = build(window)()
        assert menu.actions() and not any(a.isChecked() for a in menu.actions())
        menu.actions()[0].trigger()  # says what to select, and changes nothing
    assert window.spreadsheet_view.model.drawings == []


def test_pictures_have_no_text(window) -> None:
    picture = _add(window)
    picture.kind = "image"
    session = window.ensure_session()
    for setting in ({"text_line": "#FF0000"}, {"text_effect": "shadow_center"}):
        with pytest.raises(CommandError):
            style_objects(session, StyleObjectsParams(object_ids=[1], **setting))
    with pytest.raises(CommandError):
        style_objects(session, StyleObjectsParams(object_ids=[1], text_line="red"))


def test_copies_keep_plain_text_effects() -> None:
    line = {"color": "#112233", "alpha": 1.0, "width": 2.0}
    obj = FloatingObject(text="x", text_effects={"fill": GRADIENT, "line": line})
    data = obj.to_dict()
    assert data["text_effects"] == {"line": line}
    assert FloatingObject.from_dict(data).text_effects == {"line": line}
    assert "text_effects" not in FloatingObject(text="x").to_dict()


@pytest.mark.parametrize("protect", [False, True])
def test_share_workbook_offers_track_changes_and_protection(
    window, monkeypatch, protect: bool
) -> None:
    opened: list[ShareWorkbookDialog] = []
    monkeypatch.setattr(QDialog, "exec", lambda self: opened.append(self) or 0)
    window.action_registry.trigger_action("protectShareWorkbook" if protect else "shareWorkbook")
    (dialog,) = opened
    workbook = window.spreadsheet_view.workbook
    assert dialog.lock.isVisibleTo(dialog) is protect
    assert not dialog.track.isChecked()
    dialog.track.click()
    assert is_tracking(workbook) and dialog.track.isChecked()

    window.spreadsheet_view.model.set_cell_value(0, 0, "edited")
    monkeypatch.setattr(
        QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.No, raising=True
    )
    dialog.track.click()  # asked whether to stop: no
    assert is_tracking(workbook) and dialog.track.isChecked()
    with zipfile.ZipFile(io.BytesIO(write_xlsx(workbook))) as package:
        assert not [n for n in package.namelist() if "revision" in n]


def test_share_dialog_is_translated(window) -> None:
    dialog = ShareWorkbookDialog(window, protect=True)
    try:
        load_locale("en")
        dialog.retranslate_ui()
        assert dialog.windowTitle() == "Protect and Share Workbook"
        assert dialog.notice.text().startswith("ATBOffice cannot have several people")
        assert dialog.notice.wordWrap()
    finally:
        load_locale("zh-CN")
