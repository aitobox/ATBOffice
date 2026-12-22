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


# -- #754: Word 2010 P0 Ribbon, Backstage and status bar controls --------------------

P0_COMMANDS = {
    "charBorder",
    "textEffects",
    "charShading",
    "multilevelList",
    "alignDistribute",
    "insertChart",
    "lineNumbers",
    "arrangeAll",
    "viewSideBySide",
    "synchronousScrolling",
    "resetWindowPosition",
    "switchWindows",
}


def test_word_p0_controls_are_on_the_ribbon_and_handled(qapp: QApplication) -> None:
    win = QuireWindow()
    try:
        win.set_theme("blue", style="ribbon")
        spec = win.ribbon_bar.spec
        assert P0_COMMANDS <= _collect_spec_cmds(spec)
        assert "saveAndSend" in spec.file_actions
        reg = win.action_registry
        for aid in P0_COMMANDS | {"saveAndSend"}:
            assert reg.has_command(aid), aid
            assert reg.get_action(aid).isVisible(), aid
        menu = reg.get_action("saveAndSend").menu()
        assert menu is not None
        assert {a.objectName() or a.text() for a in menu.actions()}
    finally:
        win.close()


def _first_text_run(win: QuireWindow):
    from atboffice.modules.writer.models.document import Paragraph, TextItem

    para = next(b for b in win.writer_view.canvas_view.doc.main.blocks if isinstance(b, Paragraph))
    return next(r for r in para.runs if isinstance(r, TextItem))


def _doc_with_text(win: QuireWindow, text: str = "Hello world") -> None:
    canvas = win.writer_view.canvas_view
    canvas.controller.insert_text(text)
    canvas.controller.select_all()


def test_character_border_and_shading_toggle_and_save(qapp: QApplication, tmp_path) -> None:
    import io
    import zipfile

    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.io.docx_writer import write_docx

    win = QuireWindow()
    try:
        _doc_with_text(win)
        reg = win.action_registry
        reg.get_action("charBorder").trigger()
        reg.get_action("charShading").trigger()
        run = _first_text_run(win)
        assert run.r_pr.bdr is not None and run.r_pr.bdr.val == "single"
        assert run.r_pr.shd is not None and run.r_pr.shd.val == "pct15"

        data = write_docx(win.writer_view.canvas_view.doc)
        xml = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
        assert '<w:bdr w:val="single"' in xml
        assert 'w:val="pct15"' in xml
        again = read_docx(data)
        runs = [r for b in again.main.blocks for r in getattr(b, "runs", [])]
        assert any(getattr(r.r_pr, "bdr", None) is not None for r in runs)

        reg.get_action("charBorder").trigger()
        assert _first_text_run(win).r_pr.bdr is None
    finally:
        win.close()


def test_distributed_alignment_and_line_numbers(qapp: QApplication) -> None:
    from atboffice.modules.writer.io.docx_writer import write_docx

    win = QuireWindow()
    try:
        _doc_with_text(win)
        reg = win.action_registry
        reg.get_action("alignDistribute").trigger()
        canvas = win.writer_view.canvas_view
        para = next(b for b in canvas.doc.main.blocks if getattr(b, "runs", None))
        assert para.p_pr.jc == "distribute"

        reg.get_action("lineNumbersRestartSection").trigger()
        assert canvas.doc.sect.ln_num == {"countBy": "1", "restart": "newSection"}
        assert reg.get_action("lineNumbersRestartSection").isChecked()
        assert b'<w:lnNumType w:countBy="1" w:restart="newSection"/>' in __import__(
            "zipfile"
        ).ZipFile(__import__("io").BytesIO(write_docx(canvas.doc))).read("word/document.xml")
        canvas.undo()
        assert canvas.doc.sect.ln_num is None
        reg.get_action("lineNumbersContinuous").trigger()
        reg.get_action("lineNumbersNone").trigger()
        assert canvas.doc.sect.ln_num is None
    finally:
        win.close()


def test_insert_chart_places_a_chart_picture(qapp: QApplication) -> None:
    from atboffice.modules.writer.models.drawing import PictureItem
    from atboffice.ui.shell.quire_ribbon_commands import insert_chart

    win = QuireWindow()
    try:
        assert insert_chart(win, edit_data=False)
        canvas = win.writer_view.canvas_view
        pics = [
            r
            for b in canvas.doc.main.blocks
            for r in getattr(b, "runs", [])
            if isinstance(r, PictureItem)
        ]
        assert len(pics) == 1
    finally:
        win.close()


def test_status_bar_shows_insert_and_overtype(qapp: QApplication) -> None:
    win = QuireWindow()
    try:
        win.update_status_fields()
        field = win.status_bar.field("ovr")
        assert field is not None
        before = field.text()
        win._toggle_overtype_from_status()
        assert win.writer_view.canvas_view.controller.overtype
        assert field.text() != before
    finally:
        win.close()


# -- #757: English Ribbon group names and the Ribbon font combos ---------------------

TDF123389 = (
    __import__("pathlib").Path(__file__).resolve().parents[1]
    / "docs"
    / "word"
    / "craft"
    / "libreoffice__00028a1beb24__tdf123389.docx"
)


def test_home_groups_and_tabs_read_as_in_word_in_english(qapp: QApplication) -> None:
    from atboffice.core.i18n import load_locale

    win = QuireWindow()
    try:
        win.set_theme("blue", style="ribbon")
        load_locale("en")
        home = next(t for t in win.ribbon_bar.spec.tabs if t.tab_id == "home")
        assert [g.display_label() for g in home.groups] == [
            "Clipboard",
            "Font",
            "Paragraph",
            "Styles",
            "Editing",
        ]
        from atboffice.core.i18n import safe_tr

        assert [safe_tr(t.label) for t in win.ribbon_bar.spec.tabs] == [
            "Home",
            "Insert",
            "Page Layout",
            "References",
            "Mailings",
            "Review",
            "View",
        ]
    finally:
        load_locale("zh-CN")
        win.close()


def test_ribbon_font_combos_follow_the_document(qapp: QApplication) -> None:
    win = QuireWindow()
    try:
        win.set_theme("blue", style="ribbon")
        win.show()
        assert win.open_file(TDF123389)
        qapp.processEvents()
        win._sync_toolbar_states()
        fonts = [m.currentText() for m in win.font_combo._ribbon_mirrors]
        sizes = [m.currentText() for m in win.size_combo._ribbon_mirrors]
        assert fonts and set(fonts) == {win.font_combo.currentText()} == {"Calibri"}
        assert sizes and set(sizes) == {win.size_combo.currentText()}
        assert "Tahoma" not in fonts
    finally:
        win.close()
