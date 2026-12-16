# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #666: Ledger Chart Tools Layout tab and Formula Library categories."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QInputDialog

from atboffice.core.settings import AppSettings
from atboffice.modules.spreadsheet.tools.chart_builder import build_chart_data
from atboffice.modules.spreadsheet.views.object_layer import FloatingObject
from atboffice.ui.shell.ledger_window import LedgerWindow


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def test_chart_layout_tab_and_undoable_operations(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = LedgerWindow()
    try:
        win.set_theme("blue", style="ribbon")
        rb = win.ribbon_bar
        assert rb is not None

        chart_set = next(cs for cs in rb.spec.contextual if cs.set_id == "chart")
        tab_ids = [t.tab_id for t in chart_set.tabs]
        assert tab_ids == ["chartDesign", "chartLayout", "chartFormat"]

        layout_tab = chart_set.tabs[1]
        assert layout_tab.label == "布局"
        cmds = {
            item if isinstance(item, str) else item.cmd
            for grp in layout_tab.groups
            for item in grp.items
        }
        assert {
            "chart_title",
            "chart_axis_titles",
            "chart_legend",
            "chart_data_labels",
            "chart_data_table",
            "chart_gridlines",
        }.issubset(cmds)
        for cmd in cmds:
            assert not rb.resolve_icon(cmd).isNull(), f"Missing Ribbon icon for {cmd}"

        # Add & select a real chart object
        model = win.spreadsheet_view.model
        model.set_cell_value(0, 0, "A")
        model.set_cell_value(0, 1, 10)
        cdata = build_chart_data({"type": "column", "title": "Sales"}, None, model)
        chart = FloatingObject(
            id=1,
            kind="chart",
            name="Chart 1",
            abs_rect=(40, 40, 300, 200),
            chart_data=cdata,
        )
        model.drawings.append(chart)
        win.spreadsheet_view.object_layer.select_object(chart)

        # Edit chart title
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("Q4 Revenue", True))
        win.action_registry.trigger_action("chart_title")
        assert chart.chart_data["title"] == "Q4 Revenue"
        assert chart.name == "Q4 Revenue"

        # Toggle data labels undoably
        win.action_registry.trigger_action("chart_data_labels")
        assert model.drawings[0].chart_data["labels"] is True
        assert win.action_registry.get_action("chart_data_labels").isChecked() is True
        assert win.undo_service().undo() is True
        assert model.drawings[0].chart_data["labels"] is False

        # Re-select restored chart and toggle gridlines
        win.spreadsheet_view.object_layer.select_object(model.drawings[0])
        win.action_registry.trigger_action("chart_gridlines")
        assert model.drawings[0].chart_data["gridY"] is False
        assert win.action_registry.get_action("chart_gridlines").isChecked() is False

        # Edit axis titles
        answers = iter([("Quarter", True), ("USD", True)])
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: next(answers))
        win.action_registry.trigger_action("chart_axis_titles")
        assert model.drawings[0].chart_data["ax"]["c"]["title"] == "Quarter"
        assert model.drawings[0].chart_data["ax"]["v"]["title"] == "USD"
    finally:
        win.close()


def test_formula_library_categories_and_wizard_launch(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = LedgerWindow()
    try:
        win.set_theme("blue", style="ribbon")
        rb = win.ribbon_bar
        assert rb is not None

        formulas_tab = next(t for t in rb.spec.tabs if t.tab_id == "formulas")
        lib_grp = formulas_tab.groups[0]
        cat_specs = {
            item.cmd: item
            for item in lib_grp.items
            if not isinstance(item, str) and item.cmd.startswith("formula_cat_")
        }
        expected = {
            "formula_cat_financial": "PMT",
            "formula_cat_logical": "IF",
            "formula_cat_text": "LEFT",
            "formula_cat_datetime": "DATE",
            "formula_cat_lookup": "VLOOKUP",
            "formula_cat_math": "SUM",
        }
        assert set(expected).issubset(cat_specs)

        launched: list[str | None] = []
        monkeypatch.setattr(
            win, "open_function_wizard", lambda default_fn=None: launched.append(default_fn)
        )

        for cid, sample_fn in expected.items():
            assert not rb.resolve_icon(cid).isNull(), f"Missing Ribbon icon for {cid}"
            spec = cat_specs[cid]
            assert spec.menu_builder is not None
            menu = spec.menu_builder()
            texts = [a.text() for a in menu.actions() if not a.isSeparator()]
            assert sample_fn in texts, f"{sample_fn} not found in {cid}: {texts[:10]}"
            target_act = next(a for a in menu.actions() if a.text() == sample_fn)
            target_act.trigger()
            assert launched[-1] == sample_fn
    finally:
        win.close()
