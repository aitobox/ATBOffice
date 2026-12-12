# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #562: sticky Format Painter on double-click, and system fonts in the font combos."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QFontDatabase, QKeyEvent
from PySide6.QtWidgets import QApplication, QComboBox

from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import TextBody
from atboffice.modules.spreadsheet.models.sheet_model import CellData
from atboffice.modules.writer.models.document import TextItem
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.ui.shell.lectern_window import LecternWindow
from atboffice.ui.shell.ledger_window import LedgerWindow
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.utils.font_registry import toolbar_font_families

OLD_EIGHT = {"Arial", "Calibri", "宋体", "黑体", "微软雅黑", "Times New Roman", "Courier New"}


def _esc() -> QKeyEvent:
    return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)


def _double_click(win, action_id: str) -> None:
    """Two triggers within the double-click interval, as a double-click on the button."""
    win.action_registry.trigger_action(action_id)
    win.action_registry.trigger_action(action_id)


# Quire ----------------------------------------------------------------------------------


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    canvas = win.writer_view.canvas_view
    para = canvas.doc.main.blocks[0]
    para.runs = [TextItem("bold"), TextItem(" one two")]
    para.runs[0].r_pr.b = True
    canvas.refresh_layout()
    canvas.controller.pos = DocPos(para.id, 1)
    return win


def _quire_paint(win, start: int, end: int) -> bool:
    canvas = win.writer_view.canvas_view
    para = canvas.doc.main.blocks[0]
    canvas.controller.selection = Selection(DocPos(para.id, start), DocPos(para.id, end))
    return canvas._apply_format_painter()


def test_quire_double_click_keeps_painter_until_esc(quire):
    canvas = quire.writer_view.canvas_view
    _double_click(quire, "painter")
    assert canvas.format_painter_props is not None
    assert canvas.format_painter_sticky
    assert _quire_paint(quire, 5, 8)
    assert _quire_paint(quire, 9, 12)
    assert canvas.format_painter_props is not None
    canvas.keyPressEvent(_esc())
    assert canvas.format_painter_props is None


def test_quire_single_click_paints_once(quire):
    canvas = quire.writer_view.canvas_view
    quire.action_registry.trigger_action("painter")
    assert not canvas.format_painter_sticky
    assert _quire_paint(quire, 5, 8)
    assert canvas.format_painter_props is None


def test_quire_click_on_sticky_painter_turns_it_off(quire, monkeypatch):
    canvas = quire.writer_view.canvas_view
    _double_click(quire, "painter")
    monkeypatch.setattr(QApplication, "doubleClickInterval", staticmethod(lambda: 0))
    quire.action_registry.trigger_action("painter")
    assert canvas.format_painter_props is None


# Ledger ---------------------------------------------------------------------------------


def test_ledger_double_click_keeps_painter_until_esc(qtbot):
    win = LedgerWindow()
    qtbot.addWidget(win)
    model = win.spreadsheet_view.model
    grid = win.spreadsheet_view.grid
    model.set_cell(0, 0, CellData(value="Source", bold=True))
    grid.selection.select_cell(0, 0)

    _double_click(win, "formatPainter")
    assert win._format_painter_active and win._format_painter_sticky
    win.apply_format_painter_to_range(1, 0, 1, 0)
    win.apply_format_painter_to_range(2, 0, 2, 0)
    assert model.get_cell(2, 0).bold
    assert win._format_painter_active
    grid.keyPressEvent(_esc())
    assert not win._format_painter_active


# Lectern --------------------------------------------------------------------------------


@pytest.fixture
def lectern(qtbot):
    win = LecternWindow()
    qtbot.addWidget(win)
    win.resize(1280, 860)
    win.show()
    for sid, x in (("src", 100.0), ("a", 300.0), ("b", 500.0)):
        shape = Shape(id=sid, type="shape", name=sid, x=x, y=100.0, w=120.0, h=60.0)
        shape.text = TextBody.from_plain_text(sid)
        win.add_shape(shape)
    return win


def _scene(win):
    return win.presentation_view.workspace.scene


def _lectern_paint(win, sid: str) -> bool:
    item = _scene(win).get_shape_item(sid)
    return win.lectern_commands._paint_format_at(item.mapToScene(QPointF(10, 10)))


def test_lectern_double_click_keeps_painter_until_esc(lectern):
    sc = _scene(lectern)
    src = sc.get_shape_item("src")
    src.model.fill.color = "#123456"
    sc.clearSelection()
    src.setSelected(True)
    _double_click(lectern, "formatPainter")
    act = lectern.action_registry.get_action("formatPainter")
    assert act.isChecked()

    assert _lectern_paint(lectern, "a")
    assert _lectern_paint(lectern, "b")
    assert sc.get_shape_item("b").model.fill.color == "#123456"
    assert act.isChecked()

    view = lectern.presentation_view.workspace.canvas_view
    QApplication.sendEvent(view.viewport(), _esc())
    assert not act.isChecked()
    assert lectern.lectern_commands._painter_source is None


def test_lectern_esc_clears_a_single_click_painter(lectern):
    sc = _scene(lectern)
    sc.clearSelection()
    sc.get_shape_item("src").setSelected(True)
    lectern.action_registry.trigger_action("formatPainter")
    view = lectern.presentation_view.workspace.canvas_view
    QApplication.sendEvent(view.viewport(), _esc())
    assert not lectern.action_registry.get_action("formatPainter").isChecked()
    assert lectern.lectern_commands._painter_source is None


# Font combos ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cls", "name"),
    [
        (QuireWindow, "Quire_FontCombo"),
        (LedgerWindow, "Ledger_FontCombo"),
        (LecternWindow, "Lectern_FontCombo"),
    ],
)
def test_font_combos_list_the_system_fonts(qtbot, cls, name):
    win = cls()
    qtbot.addWidget(win)
    combo = win.findChild(QComboBox, name)
    assert combo is not None
    items = [combo.itemText(i) for i in range(combo.count())]
    assert items == toolbar_font_families()
    installed = set(QFontDatabase.families())
    assert set(items) <= installed
    assert installed - {f for f in installed if QFontDatabase.isPrivateFamily(f)} <= set(items)
    assert not (OLD_EIGHT - installed) & set(items)
