# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The Selection pane works the same in Quire, Ledger and Lectern."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QInputDialog, QStyle, QStyleOptionViewItem

from atboffice.core.i18n import get_i18n_manager
from atboffice.core.settings import AppSettings
from atboffice.drawing.dml import DmlFill
from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.spreadsheet.models.floating_object import CellAnchorPoint, FloatingObject
from atboffice.modules.writer.models.drawing import FloatProperties, PositionH, ShapeItem
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from tests.writer.quire_command_helpers import make_document

EDITORS = [QuireWindow, LedgerWindow, LecternWindow]
NAMES = ["one", "two", "three"]  # bottom first


@pytest.fixture(autouse=True)
def _fresh_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def _add_objects(win) -> None:
    """Three boxes over each other, ``one`` at the bottom."""
    if isinstance(win, QuireWindow):
        doc = make_document("text")
        for n, name in enumerate(NAMES):
            box = ShapeItem(
                id=n + 1,
                name=name,
                width=80.0,
                height=40.0,
                fill=DmlFill(kind="solid", color="#4472C4"),
                line=DmlLine(visible=True, color="#112233", width=1.0),
                float_pr=FloatProperties(pos_h=PositionH(offset=20.0 * n), z_index=n + 1),
            )
            doc.main.blocks[0].runs.append(box)
        win.writer_view.canvas_view.set_document(doc)
    elif isinstance(win, LedgerWindow):
        for n, name in enumerate(NAMES):
            obj = FloatingObject(
                id=n + 1,
                name=name,
                kind="rect",
                from_point=CellAnchorPoint(col=n, row=1),
                to_point=CellAnchorPoint(col=n + 2, row=6),
                z_index=n,
            )
            win.spreadsheet_view.object_layer.add_object(obj)
    else:
        slide = win.presentation.slides[0]
        slide.shapes[:] = [
            Shape(id=f"s{n}", name=name, type="shape", geom="rect", x=50.0 * n, y=50, w=90, h=60)
            for n, name in enumerate(NAMES)
        ]
        win.lectern_commands.refresh([])


@pytest.fixture(params=EDITORS, ids=lambda cls: cls.__name__)
def shown(request, qtbot):
    """An editor's window with three objects, and its open Selection pane."""
    win = request.param()
    qtbot.addWidget(win)
    win.show()
    _add_objects(win)
    win.action_registry.trigger_action("selectionPane")
    yield win, win.selection_pane
    win.selection_pane.close()
    win.set_modified(False)
    win.close()


def _listed(pane) -> list[str]:
    return [pane.list.item(n).text() for n in range(pane.list.count())]


def _marked(pane) -> list[str]:
    return sorted(item.text() for item in pane.list.selectedItems())


def _unchecked(pane) -> list[str]:
    rows = [pane.list.item(n) for n in range(pane.list.count())]
    return [i.text() for i in rows if i.checkState() == Qt.CheckState.Unchecked]


def _click(pane, *names: str) -> None:
    """Click the rows, the ones after the first with Ctrl."""
    for n, name in enumerate(names):
        spot = pane.list.visualItemRect(pane.list.item(_listed(pane).index(name))).center()
        ctrl = Qt.KeyboardModifier.ControlModifier if n else Qt.KeyboardModifier.NoModifier
        QTest.mouseClick(pane.list.viewport(), Qt.MouseButton.LeftButton, ctrl, spot)


def _hide(pane, name: str) -> None:
    pane.list.item(_listed(pane).index(name)).setCheckState(Qt.CheckState.Unchecked)


def test_the_topmost_object_is_listed_first(shown):
    _win, pane = shown
    assert _listed(pane) == ["three", "two", "one"]
    assert _unchecked(pane) == [] and not pane.btn_show.isEnabled()


def test_a_click_selects_the_objects_in_the_document(shown):
    _win, pane = shown
    _click(pane, "one", "three")
    chosen = set(pane.source.selected())
    names = {row.name for row in pane.source.rows() if row.key in chosen}
    assert names == {"one", "three"} and _marked(pane) == ["one", "three"]
    assert not pane.btn_rename.isEnabled()  # one at a time


def test_a_hidden_object_keeps_its_row_marked_and_is_not_selected(shown):
    win, pane = shown
    _click(pane, "two")
    _hide(pane, "two")
    assert _unchecked(pane) == ["two"]
    assert _marked(pane) == ["two"] and pane.source.selected() == []
    win.undo()
    assert _unchecked(pane) == []


def test_hide_all_and_show_all_are_one_step_each(shown):
    win, pane = shown
    _hide(pane, "one")
    pane.btn_hide.click()
    assert _unchecked(pane) == ["three", "two", "one"] and not pane.btn_hide.isEnabled()
    pane.btn_show.click()
    assert _unchecked(pane) == [] and not pane.btn_show.isEnabled()
    win.undo()
    win.undo()
    assert _unchecked(pane) == ["one"]


def test_objects_move_together_and_stop_at_the_end(shown):
    win, pane = shown
    _click(pane, "one", "two")
    assert not pane.btn_down.isEnabled()
    pane.btn_up.click()
    assert _listed(pane) == ["two", "one", "three"] and _marked(pane) == ["one", "two"]
    assert not pane.btn_up.isEnabled() and pane.btn_down.isEnabled()
    win.undo()
    assert _listed(pane) == ["three", "two", "one"]


def test_renaming_undoes_and_ignores_an_empty_name(shown, monkeypatch):
    win, pane = shown
    _click(pane, "two")
    answers = ["  ", " Logo "]
    monkeypatch.setattr(QInputDialog, "getText", lambda *_a, **_k: (answers.pop(0), True))
    pane.btn_rename.click()
    assert _listed(pane) == ["three", "two", "one"]
    pane.btn_rename.click()
    assert _listed(pane) == ["three", "Logo", "one"] and _marked(pane) == ["Logo"]
    win.undo()
    assert _listed(pane) == ["three", "two", "one"]


def test_the_open_pane_follows_the_language(shown):
    win, pane = shown
    manager = get_i18n_manager()
    before = manager.current_locale
    try:
        manager.set_locale("en")
        win.retranslate_ui()
        assert (pane.windowTitle(), pane.btn_up.text()) == (
            "Selection and Visibility",
            "Bring Forward",
        )
    finally:
        manager.set_locale(before)


def test_new_shapes_have_names_of_their_own(shown):
    win, pane = shown
    for _ in range(2):
        if isinstance(win, QuireWindow):
            win.writer_view.canvas_view.insert_shape("oval")
        elif isinstance(win, LedgerWindow):
            win.insert_shape("oval")
        else:
            scene = win.presentation_view.workspace.scene
            tool = {"kind": "shape", "geom": "ellipse"}
            scene._create_shape_from_tool(tool, QPointF(10, 10), QPointF(90, 90))
            win.lectern_commands.refresh([])
    assert _listed(pane)[:2] == ["椭圆 2", "椭圆 1"]


def test_the_pane_is_opened_once(shown):
    win, pane = shown
    pane.close()
    win.action_registry.trigger_action("selectionPane")
    assert win.selection_pane is pane and pane.isVisible()


@pytest.mark.parametrize("shown", [LedgerWindow], indirect=True)
def test_a_refused_change_leaves_the_check_box_as_it_was(shown):
    win, pane = shown
    assert win.run_ledger_command("ledger.protect.sheet", {})
    _hide(pane, "two")
    assert _unchecked(pane) == []
    assert not any(o.hidden for o in win.spreadsheet_view.model.drawings)


def test_the_check_box_answers_to_the_mouse(shown):
    _win, pane = shown
    item = pane.list.item(1)
    option = QStyleOptionViewItem()
    pane.list.initViewItemOption(option)
    option.rect = pane.list.visualItemRect(item)
    option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
    part = QStyle.SubElement.SE_ItemViewItemCheckIndicator
    box = pane.list.style().subElementRect(part, option, pane.list)
    for unchecked in (["two"], []):
        QTest.mouseClick(
            pane.list.viewport(),
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            box.center(),
        )
        assert _unchecked(pane) == unchecked


def test_ledger_lists_the_objects_of_the_sheet_shown(qtbot):
    win = LedgerWindow()
    qtbot.addWidget(win)
    win.show()
    _add_objects(win)
    view = win.spreadsheet_view
    view.workbook.add_sheet("Other")
    win.action_registry.trigger_action("selectionPane")
    view.set_active_sheet_index(1)
    assert _listed(win.selection_pane) == []
    view.set_active_sheet_index(0)
    assert _listed(win.selection_pane) == ["three", "two", "one"]
    win.selection_pane.close()
    win.set_modified(False)


def test_lectern_lists_the_objects_of_the_slide_shown(qtbot):
    win = LecternWindow()
    qtbot.addWidget(win)
    win.show()
    _add_objects(win)
    win.presentation.add_slide("blank")
    win.action_registry.trigger_action("selectionPane")
    ws = win.presentation_view.workspace
    ws.set_current_slide_index(1)
    assert "two" not in _listed(win.selection_pane)
    ws.set_current_slide_index(0)
    assert _listed(win.selection_pane) == ["three", "two", "one"]
    win.selection_pane.close()
    win.set_modified(False)
