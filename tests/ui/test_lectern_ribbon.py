# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #667: Lectern Home Slides/Font/Paragraph Ribbon and canvas context menu."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QInputDialog

from atboffice.core.settings import AppSettings
from atboffice.modules.presentation.models.text import Run
from atboffice.ui.shell.lectern_window import LecternWindow


def _collect_spec_cmds(spec) -> set[str]:
    cmds: set[str] = set()

    def walk_items(items) -> None:
        for item in items:
            if isinstance(item, str):
                if item != "|":
                    cmds.add(item)
            else:
                if getattr(item, "cmd", ""):
                    cmds.add(item.cmd)
                if getattr(item, "row", None):
                    walk_items(item.row)

    for tab in spec.tabs:
        for grp in tab.groups:
            walk_items(grp.items)
    for cset in spec.contextual:
        for tab in cset.tabs:
            for grp in tab.groups:
                walk_items(grp.items)
    return cmds


@pytest.fixture(autouse=True)
def _reset_theme_settings():
    AppSettings.reset_instance()
    yield
    AppSettings.reset_instance()


def test_lectern_ribbon_home_and_promoted_actions(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    win = LecternWindow()
    try:
        win.set_theme("blue", style="ribbon")
        rb = win.ribbon_bar
        assert rb is not None

        expected_cmds = {
            "slideLayout",
            "resetSlide",
            "strikethrough",
            "changeCase",
            "clearFormats",
            "lineSpacing",
            "justify",
            "textDirection",
            "wa_spacing_normal",
            "wa_align_justify",
            "bringForward",
            "sendBackward",
        }
        all_cmds = _collect_spec_cmds(rb.spec)
        missing = expected_cmds - all_cmds
        assert not missing, f"Commands missing from Lectern Ribbon: {sorted(missing)}"
        for cmd in expected_cmds:
            assert not rb.resolve_icon(cmd).isNull(), f"Missing Ribbon icon for {cmd}"

        # Select first shape with text on current slide
        ws = win.presentation_view.workspace
        scene = ws.scene
        items = [it for it in scene.items() if getattr(it, "model", None) is not None]
        assert items
        shape_item = items[0]
        scene.clearSelection()
        shape_item.setSelected(True)
        shape = shape_item.model
        assert shape.text is not None and shape.text.paragraphs
        if not shape.text.paragraphs[0].runs:
            shape.text.paragraphs[0].runs.append(Run(text="Hello World"))
        else:
            shape.text.paragraphs[0].runs[0].text = "Hello World"

        # Strikethrough
        win.action_registry.trigger_action("strikethrough")
        assert shape.text.paragraphs[0].runs[0].strike is True
        assert win.action_registry.get_action("strikethrough").isChecked() is True

        # Justify
        win.action_registry.trigger_action("justify")
        assert shape.text.paragraphs[0].props.get("algn") == "just"
        assert win.action_registry.get_action("justify").isChecked() is True

        # Change Case
        monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **kw: ("全部大写", True))
        win.action_registry.trigger_action("changeCase")
        assert shape.text.paragraphs[0].runs[0].text == "HELLO WORLD"

        # Line spacing
        monkeypatch.setattr(QInputDialog, "getItem", lambda *a, **kw: ("1.5", True))
        win.action_registry.trigger_action("lineSpacing")
        assert shape.text.paragraphs[0].props.get("lnSpc") == {"pct": 150.0}

        # Text direction
        before_vert = shape.text.vert
        win.action_registry.trigger_action("textDirection")
        assert shape.text.vert != before_vert

        # Clear formats
        shape.text.paragraphs[0].runs[0].bold = True
        win.action_registry.trigger_action("clearFormats")
        assert shape.text.paragraphs[0].runs[0].bold is False
        assert shape.text.paragraphs[0].runs[0].strike is False

        # Reset slide reapplies layout
        called_layouts: list[str] = []
        monkeypatch.setattr(
            win, "_on_reapply_master_layout", lambda key: called_layouts.append(key)
        )
        win.action_registry.trigger_action("resetSlide")
        assert called_layouts

        # Canvas context menu on empty slide exposes New Slide, Duplicate, Slide Layout, Reset
        menu = ws.canvas_view.build_context_menu(QPointF(5.0, 5.0))
        texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        assert any("新建幻灯片" in t or "New Slide" in t for t in texts)
        assert any("重置" in t or "Reset" in t for t in texts)
    finally:
        win.close()
