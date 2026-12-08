# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Insert and edit OMML equations in Quire (#522)."""

from __future__ import annotations

from typing import Any

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog

from atboffice.modules.writer.dialogs.equation_dialog import EquationDialog
from atboffice.modules.writer.models.math_linear import linear_to_nodes, nodes_to_linear
from atboffice.modules.writer.models.omml import (
    MathFraction,
    MathMatrix,
    MathNary,
    MathRadical,
    MathSubSup,
    OfficeMathItem,
)
from atboffice.modules.writer.views.caret_controller import DocPos
from atboffice.ui.shell.quire_window import QuireWindow
from tests.gui.closed_loop import ClosedLoop


@pytest.fixture
def quire(qtbot):
    win = QuireWindow()
    qtbot.addWidget(win)
    win.resize(1100, 800)
    win.show()
    yield win
    win.set_modified(False)
    win.close()


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("(a+b)/c", MathFraction),
        ("√(3&x)", MathRadical),
        ("x_i^2", MathSubSup),
        ("∫_0^1 f(x)dx", MathNary),
        ("■(a&b@c&d)", MathMatrix),
    ],
)
def test_linear_format_parses_common_structures_and_round_trips(text: str, kind: type) -> None:
    nodes = linear_to_nodes(text)
    assert isinstance(nodes[0], kind)
    assert nodes_to_linear(linear_to_nodes(nodes_to_linear(nodes))) == nodes_to_linear(nodes)


def test_dialog_palette_and_live_preview(qapp) -> None:
    dlg = EquationDialog()
    dlg.insert_template("()/()")
    dlg.edit.insert("1")
    assert dlg.edit.text() == "(1)/()"
    dlg.edit.setText("a/b")
    assert isinstance(dlg.get_nodes()[0], MathFraction)
    pix = dlg.preview.pixmap()
    assert pix is not None and not pix.isNull() and pix.width() > 40


def _items(win: Any) -> list[OfficeMathItem]:
    doc = win.writer_view.canvas_view.doc
    return [r for p in doc.main.paras for r in p.runs if isinstance(r, OfficeMathItem)]


def _accept_with(monkeypatch: Any, text: str) -> None:
    def fake_exec(dlg: EquationDialog) -> int:
        dlg.edit.setText(text)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(EquationDialog, "exec", fake_exec)


def test_insert_equation_closed_loop(qtbot, tmp_path, monkeypatch) -> None:
    loop = ClosedLoop(QuireWindow, tmp_path, qtbot)
    try:
        _accept_with(monkeypatch, "√(x^2+1)/2")

        def insert(win: Any) -> None:
            assert win.action_registry.trigger_action("insertEquation") is True

        def has_eq(win: Any) -> None:
            items = _items(win)
            assert len(items) == 1 and isinstance(items[0].nodes[0], MathFraction)

        loop.edit(insert, has_eq)
        loop.undo_redo(lambda win: _items(win) == [] or pytest.fail("not undone"), has_eq)
        loop.save_and_reopen(has_eq)
    finally:
        loop.close()


def test_double_click_edits_an_existing_equation(quire, monkeypatch, tmp_path, qtbot) -> None:
    canvas = quire.writer_view.canvas_view
    _accept_with(monkeypatch, "a/b")
    quire.action_registry.trigger_action("insertEquation")
    item = _items(quire)[0]
    para = canvas.doc.main.paras[0]
    page_idx, pt, h = canvas.controller.pos_to_canvas(DocPos(para.id, 0))
    r = canvas.page_rect_canvas(page_idx)
    vp = QPoint(
        int(r.left() + canvas.pt_to_px(pt.x() + 2) - canvas.horizontalScrollBar().value()),
        int(r.top() + canvas.pt_to_px(pt.y() + h / 2) - canvas.verticalScrollBar().value()),
    )
    _accept_with(monkeypatch, "x^2")
    QTest.mouseDClick(
        canvas.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, vp
    )
    assert nodes_to_linear(_items(quire)[0].nodes) == "x^2"
    assert item.raw_xml is None
    quire.undo()
    assert nodes_to_linear(_items(quire)[0].nodes) == "a/b"

    out = tmp_path / "eq.docx"
    quire.redo()
    assert quire.save_file(out, confirm_overwrite=False) is True
    other = QuireWindow()
    qtbot.addWidget(other)
    try:
        assert other.open_file(out) is True
        assert nodes_to_linear(_items(other)[0].nodes) == "x^2"
    finally:
        other.set_modified(False)
        other.close()


def test_equation_command_is_in_the_insert_menu_and_ribbon(quire) -> None:
    menu = quire.menu_bar.menu_map["insert"]
    action = quire.action_registry.get_action("insertEquation")
    assert action in menu.actions()
    from atboffice.ui.shell import quire_ribbon

    assert "insertEquation" in open(quire_ribbon.__file__, encoding="utf-8").read()
