# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Panes and dialogs that edit through ``lectern.*`` commands (#711)."""

from __future__ import annotations

from PySide6.QtWidgets import QDialog

from atboffice.modules.presentation.chart.model import ChartData
from atboffice.ui.shell.lectern_window import LecternWindow


def _window(qtbot, qapp) -> LecternWindow:  # type: ignore[no-untyped-def]
    win = LecternWindow()
    qtbot.addWidget(win)
    qapp.processEvents()
    return win


def test_the_layout_pane_changes_the_layout_through_a_command(qtbot, qapp) -> None:
    win = _window(qtbot, qapp)
    ws = win.presentation_view.workspace
    assert ws.command_runner == win.run_command
    ws.apply_layout("twoText")
    assert ws.current_slide.layout == "twoText"
    assert win.history.service.stack.count() == 1
    assert ws.scene.slide is ws.current_slide

    win.history.service.undo()
    qapp.processEvents()
    assert ws.current_slide.layout != "twoText"


def test_a_refused_layout_shows_why_and_changes_nothing(qtbot, qapp) -> None:
    win = _window(qtbot, qapp)
    result = win.run_command("lectern.slide.set_layout", {"layout": "no-such-layout"})
    assert result is not None and not result.ok
    assert win.history.service.stack.count() == 0


def test_the_datasheet_updates_the_chart_through_a_command(qtbot, qapp, monkeypatch) -> None:
    from atboffice.modules.presentation.dialogs import datasheet_dialog

    win = _window(qtbot, qapp)
    ws = win.presentation_view.workspace
    win.insert_chart(edit_data=False)
    win.flush_pending_edits()
    steps = win.history.service.stack.count()
    shape = ws.current_slide.shapes[-1]

    updated = ChartData.create_sample("pie")
    updated.title = "Pie from the datasheet"
    updated.series[0].color = "#123456"

    class _Datasheet:
        def __init__(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            pass

        def exec(self):  # type: ignore[no-untyped-def]
            return QDialog.DialogCode.Accepted

        def get_chart_data(self):  # type: ignore[no-untyped-def]
            return updated

    monkeypatch.setattr(datasheet_dialog, "DatasheetDialog", _Datasheet)
    assert win.edit_chart_data(shape) is True
    chart = ChartData.from_dict(shape.chart)
    assert (chart.kind, chart.title) == ("pie", "Pie from the datasheet")
    assert chart.series[0].color == "#123456"
    assert win.history.service.stack.count() == steps + 1
    assert ws.scene.get_shape_item(shape.id).chart_data.title == "Pie from the datasheet"

    win.history.service.undo()
    qapp.processEvents()
    restored = next(s for s in ws.current_slide.shapes if s.id == shape.id)
    assert ChartData.from_dict(restored.chart).kind != "pie"
