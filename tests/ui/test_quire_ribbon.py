# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for Issue #662: Quire References Ribbon tab and classic-only promotions."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from atboffice.core.settings import AppSettings
from atboffice.ui.shell.quire_window import QuireWindow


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


def test_quire_references_tab_and_classic_promotions(qapp: QApplication) -> None:
    win = QuireWindow()
    try:
        win.set_theme("blue", style="ribbon")
        rb = win.ribbon_bar
        assert rb is not None

        tab_ids = [t.tab_id for t in rb.spec.tabs]
        assert "references" in tab_ids
        assert tab_ids.index("layout") < tab_ids.index("references") < tab_ids.index("mailings")

        ref_tab = next(t for t in rb.spec.tabs if t.tab_id == "references")
        assert ref_tab.label == "引用"
        ref_cmds = {
            item if isinstance(item, str) else item.cmd
            for grp in ref_tab.groups
            for item in grp.items
            if (isinstance(item, str) and item != "|") or getattr(item, "cmd", "")
        }
        assert {
            "indexTables",
            "updateTOC",
            "gotoTOC",
            "footnote",
            "caption",
            "crossReference",
        }.issubset(ref_cmds)

        promoted = {
            "wsFontLarger",
            "wsFontSmaller",
            "changeCase",
            "clearFormats",
            "wsSubscript",
            "tbl_shade_yellow",
            "bookmark",
            "crossReference",
            "dropCap",
            "theme_selector",
            "hyphenation",
            "watermark",
            "footnote",
            "caption",
            "indexTables",
            "updateTOC",
            "gotoTOC",
            "envelopes",
            "insertCells",
            "draw_align_center",
        }
        all_cmds = _collect_spec_cmds(rb.spec)
        missing = promoted - all_cmds
        assert not missing, f"Commands missing from Quire Ribbon: {sorted(missing)}"

        for cmd in promoted:
            assert not rb.resolve_icon(cmd).isNull(), f"Missing Ribbon icon for {cmd}"
    finally:
        win.close()
