#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""End-to-end Lectern (.pptx) presentation editing action suite and round-trip verifier."""

from __future__ import annotations

import argparse
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from action_suite_common import (
    ActionSuiteHarness,
    SuiteReport,
    make_sample_png_bytes,
    print_summary,
    write_json_report,
)
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from atboffice.modules.common.clipart_dialog import ClipartDialog
from atboffice.modules.common.wordart_gallery import WordArtGalleryDialog, WordArtTextDialog
from atboffice.modules.presentation.dialogs.action_settings_dialog import ActionSettingsDialog
from atboffice.modules.presentation.dialogs.background_dlg import BackgroundDialog
from atboffice.modules.presentation.dialogs.datasheet_dialog import DatasheetDialog
from atboffice.modules.presentation.dialogs.diagram_gallery_dialog import DiagramGalleryDialog
from atboffice.modules.presentation.dialogs.format_shape import FormatShapeDialog
from atboffice.modules.presentation.dialogs.header_footer import HeaderFooterDialog
from atboffice.modules.presentation.dialogs.options_dialog import LecternOptionsDialog
from atboffice.modules.presentation.dialogs.paragraph_dialog import LecternParagraphDialog
from atboffice.modules.presentation.dialogs.set_up_show_dialog import SetUpShowDialog
from atboffice.modules.presentation.dialogs.slide_layout import SlideLayoutDialog
from atboffice.modules.presentation.dialogs.slide_page_setup import SlidePageSetupDialog
from atboffice.modules.presentation.dialogs.wordart_gallery_dialog import EditWordArtTextDialog
from atboffice.modules.presentation.models.text import TextRun
from atboffice.modules.presentation.tools import table_ops
from atboffice.modules.spreadsheet.dialogs.sheet_spelling_dialog import SheetSpellingDialog
from atboffice.modules.writer.dialogs.font_dialog import FontDialog
from atboffice.modules.writer.dialogs.insert_table import InsertTableDialog
from atboffice.modules.writer.dialogs.reference_dialogs import HyperlinkDialog, SymbolDialog
from atboffice.ui.dialogs.document_properties_dialog import DocumentPropertiesDialog
from atboffice.ui.shell.lectern_commands import TableBordersShadingDialog
from atboffice.ui.shell.lectern_window import LecternWindow

NON_APPLICABLE_LECTERN_ACTIONS = {
    "new",
    "open",
    "close",
    "print",
    "printPreview",
    "help",
    "help_assistant",
    "check_updates",
    "window_minimize",
    "window_zoom",
    "window_bring_all",
    "theme_selector",
    "theme_luna_blue",
    "theme_luna_silver",
    "theme_luna_olive",
    "theme_classic",
    "officeClipboard",
    "taskPane",
    "slideshow_record",
    "start_slideshow",
    "start_slideshow_current",
    "rehearse",
    "slideshow_rehearse",
}


def _select_shape(ws: Any, shape: Any) -> None:
    ws.scene.clearSelection()
    item = ws.scene.get_shape_item(shape.id)
    if item is not None:
        item.setSelected(True)


def _start_text_edit(ws: Any, shape: Any) -> Any:
    item = ws.scene.get_shape_item(shape.id)
    assert item is not None, f"ShapeItem not found for {shape.id}"
    item.setSelected(True)
    if hasattr(item, "start_text_editing"):
        item.start_text_editing()
    return getattr(item, "_text_editor", None)


def _draw_on_canvas(
    h: ActionSuiteHarness,
    ws: Any,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> None:
    view = ws.canvas_view
    vp = view.viewport()
    p0 = view.mapFromScene(QPointF(x0, y0))
    p1 = view.mapFromScene(QPointF(x1, y1))
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=p0)
    QTest.mouseMove(vp, pos=p1)
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=p1)
    h.pump(1)


def run_suite(out_dir: Path, keep_files: bool = True) -> SuiteReport:
    out_dir.mkdir(parents=True, exist_ok=True)
    pptx_path = out_dir / "action_suite.pptx"
    sample_png = out_dir / "sample_lectern.png"
    sample_png.write_bytes(make_sample_png_bytes(160, 100))

    with ActionSuiteHarness("pptx", pptx_path) as h:
        win = LecternWindow()
        h.attach_window(win)
        win.resize(1280, 820)
        win.show()
        h.pump(3)
        ws = win.presentation_view.workspace

        # 1. Slides, designs, layouts, backgrounds, page setup, header/footer, notes, views
        def step_slides_design_views() -> str:
            # Add slides so we have 4 slides
            h.trigger(win, "newSlide")
            h.trigger(win, "newSlide")
            h.trigger(win, "newSlide")
            assert len(win.presentation.slides) >= 4
            h.pump(3)  # flush PresentationHistory checkpoint before undo

            # Undo / Redo slide creation check (note: _restore replaces win.presentation)
            cnt = len(win.presentation.slides)
            h.trigger(win, "undo")
            assert len(win.presentation.slides) == cnt - 1
            h.trigger(win, "redo")
            assert len(win.presentation.slides) == cnt

            # Design / Layout / Color / Animation panes
            h.trigger(win, "slideDesign")
            h.trigger(win, "color_schemes")
            h.trigger(win, "animation_schemes")
            with h.patch_dialog(SlideLayoutDialog):
                h.trigger(win, "slideLayout")

            # Page setup (16:10 widescreen -> 960x600)
            with h.patch_dialog(SlidePageSetupDialog, lambda d: d.combo_preset.setCurrentIndex(2)):
                h.trigger(win, "pageSetup")
            assert abs(win.presentation.w - 960.0) < 1.0 and abs(win.presentation.h - 600.0) < 1.0

            # Background and comment on slide 0
            ws.set_current_slide_index(0)
            h.pump(1)
            with h.patch_dialog(BackgroundDialog):
                h.trigger(win, "background")
            with h.patch_input_dialog(text_value="Action Suite slide comment"):
                h.trigger(win, "insertComment")
            assert len(win.presentation.slides[0].comments) >= 1

            # Header/Footer
            with h.patch_dialog(
                HeaderFooterDialog,
                lambda d: (
                    d.chk_footer.setChecked(True) if hasattr(d, "chk_footer") else None,
                    (
                        d.edit_footer.setText("ATBOffice Lectern Suite")
                        if hasattr(d, "edit_footer")
                        else None
                    ),
                    d.chk_slide_num.setChecked(True) if hasattr(d, "chk_slide_num") else None,
                ),
            ):
                h.trigger(win, "headerFooter")

            # Hide slide 3
            ws.set_current_slide_index(3)
            h.pump(1)
            h.trigger(win, "hideSlide")
            assert win.presentation.slides[3].hidden is True

            # Speaker notes on slide 0
            ws.set_current_slide_index(0)
            h.pump(1)
            with h.patch_input_dialog(text_value="Presenter notes for Action Suite slide 1"):
                h.trigger(win, "speakerNotes")

            # View modes & master views & grid/ruler/zoom
            h.trigger(win, "viewSorter")
            h.trigger(win, "sorter_newSlide")
            h.trigger(win, "sorter_slideDesign")
            h.trigger(win, "viewNotesPage")
            h.trigger(win, "viewNotes")
            h.trigger(win, "viewMaster")
            h.trigger(win, "insertSlideMaster")
            h.trigger(win, "insertTitleMaster")
            h.trigger(win, "preserveMaster")
            with h.patch_input_dialog(text_value="ActionSuiteMaster"):
                h.trigger(win, "renameMaster")
            with h.expect_message_box(QMessageBox.StandardButton.Yes):
                h.trigger(win, "deleteTitleMaster")
            h.trigger(win, "closeMaster")
            h.trigger(win, "view_handout_master")
            h.trigger(win, "view_notes_master")
            h.trigger(win, "viewNormal")

            h.trigger(win, "viewGray")
            h.trigger(win, "view_black_and_white")
            h.trigger(win, "view_color")
            h.trigger(win, "view_ruler")
            h.trigger(win, "view_ruler")
            h.trigger(win, "showGrid")
            h.trigger(win, "showGrid")
            h.trigger(win, "zoom_in")
            h.trigger(win, "zoom_out")
            h.trigger(win, "zoom_reset")
            h.trigger(win, "view_fullscreen")
            h.trigger(win, "view_fullscreen")
            return (
                f"slides={len(win.presentation.slides)}, "
                f"size=({win.presentation.w},{win.presentation.h})"
            )

        h.run_step(
            "Slides, designs, layouts, backgrounds, page setup, comments, notes, masters, views",
            "slides_views",
            step_slides_design_views,
            [
                "newSlide",
                "undo",
                "redo",
                "slideDesign",
                "color_schemes",
                "animation_schemes",
                "slideLayout",
                "pageSetup",
                "background",
                "insertComment",
                "headerFooter",
                "hideSlide",
                "speakerNotes",
                "viewSorter",
                "sorter_newSlide",
                "sorter_slideDesign",
                "viewNotesPage",
                "viewNotes",
                "viewMaster",
                "insertSlideMaster",
                "insertTitleMaster",
                "preserveMaster",
                "renameMaster",
                "deleteTitleMaster",
                "closeMaster",
                "view_handout_master",
                "view_notes_master",
                "viewNormal",
                "viewGray",
                "view_black_and_white",
                "view_color",
                "view_ruler",
                "showGrid",
                "zoom_in",
                "zoom_out",
                "zoom_reset",
                "view_fullscreen",
            ],
        )

        # 2. Text authoring, rich formatting, bullets/numbering, outline ops, hyperlink, symbol
        def step_text_formatting() -> str:
            ws.set_current_slide_index(0)
            h.pump(1)
            slide0 = ws.current_slide
            # Ensure a textbox shape with multiple paragraphs
            h.trigger(win, "textBox")
            _draw_on_canvas(h, ws, 80, 320, 420, 420)
            tb = slide0.shapes[-1]
            editor = _start_text_edit(ws, tb)
            if editor is not None:
                editor.setPlainText(
                    "ATBOffice Presentation Title\nBullet point alpha\nBullet point beta"
                )
                editor.selectAll()
            h.trigger(win, "bold")
            h.trigger(win, "italic")
            h.trigger(win, "underline")
            h.trigger(win, "shadowText")
            h.trigger(win, "growFont")
            h.trigger(win, "shrinkFont")
            h.trigger(win, "alignCenter")
            h.trigger(win, "alignRight")
            h.trigger(win, "alignLeft")
            h.trigger(win, "bullets")
            h.trigger(win, "numbering")
            h.trigger(win, "demote")
            h.trigger(win, "promote")
            h.trigger(win, "moveParaDown")
            h.trigger(win, "moveParaUp")
            if editor is not None and hasattr(editor, "commit_and_finish"):
                editor.commit_and_finish()

            _select_shape(ws, tb)
            with h.patch_dialog(
                FontDialog,
                lambda d: (
                    d.combo_latin_font.setCurrentText("Arial"),
                    d.combo_size.setCurrentIndex(d.combo_size.findData(20.0)),
                    d.combo_style.setCurrentIndex(0),
                ),
            ):
                h.trigger(win, "format_font")
            runs = [r for para in tb.text.paragraphs for r in para.runs if r.text]
            assert runs and all((r.font, r.size, r.bold) == ("Arial", 20.0, False) for r in runs), (
                f"format_font did not apply: {[(r.font, r.size, r.bold) for r in runs]}"
            )
            with h.patch_dialog(LecternParagraphDialog, lambda d: d.spin_space_after.setValue(6.0)):
                h.trigger(win, "format_paragraph")
            with h.patch_dialog(SymbolDialog):
                h.trigger(win, "insert_symbol")
            with h.patch_dialog(
                HyperlinkDialog,
                lambda d: (
                    d.edit_text.setText("Lectern Link"),
                    d.edit_address.setText("https://example.org/lectern"),
                ),
            ):
                h.trigger(win, "hyperlink")
            with h.patch_dialog(ActionSettingsDialog):
                h.trigger(win, "actionSettings")

            h.trigger(win, "expandAll")
            h.trigger(win, "showFormatting")
            h.trigger(win, "showFormatting")
            h.trigger(win, "find")
            h.trigger(win, "replace")
            if getattr(win.lectern_commands, "_find_dialog", None) is not None:
                win.lectern_commands._find_dialog.hide()
            return f"slide0 shapes={len(slide0.shapes)}"

        h.run_step(
            "Text authoring, font/paragraph formatting, lists, outline, hyperlink, symbol",
            "text",
            step_text_formatting,
            [
                "textBox",
                "bold",
                "italic",
                "underline",
                "shadowText",
                "growFont",
                "shrinkFont",
                "alignLeft",
                "alignCenter",
                "alignRight",
                "bullets",
                "numbering",
                "demote",
                "promote",
                "moveParaDown",
                "moveParaUp",
                "format_font",
                "format_paragraph",
                "insert_symbol",
                "hyperlink",
                "actionSettings",
                "expandAll",
                "showFormatting",
                "find",
                "replace",
            ],
        )

        # 3. Shapes, AutoShapes, Z-Order, Alignment, Grouping, FormatPainter
        def step_shapes_and_grouping() -> str:
            ws.set_current_slide_index(1)
            h.pump(1)
            slide1 = ws.current_slide

            for idx, scmd in enumerate(
                (
                    "drawRect",
                    "drawOval",
                    "drawLine",
                    "drawArrow",
                    "insert_shape",
                    "ashape_basic",
                    "ashape_arrows",
                    "ashape_flowchart",
                    "ashape_stars",
                    "ashape_callouts",
                    "ashape_connectors",
                )
            ):
                h.trigger(win, scmd)
                x0 = 40.0 + (idx % 6) * 140.0
                y0 = 60.0 + (idx // 6) * 160.0
                _draw_on_canvas(h, ws, x0, y0, x0 + 100.0, y0 + 80.0)

            assert len(slide1.shapes) >= 6
            s_a = slide1.shapes[-2]
            s_b = slide1.shapes[-1]
            _select_shape(ws, s_a)
            for zcmd in (
                "draw_dash_dash",
                "draw_arrow_end",
                "draw_shadow_bottom_right",
                "bringFront",
                "sendBack",
                "bringForward",
                "sendBackward",
            ):
                h.trigger(win, zcmd)
            with h.patch_dialog(FormatShapeDialog):
                h.trigger(win, "formatObject")

            # Format Painter from s_a -> s_b
            _select_shape(ws, s_a)
            h.trigger(win, "formatPainter")
            h.trigger(win, "formatPainter")  # toggle cleanly off after activating

            # Multi-select alignment, distribution, group/ungroup/regroup
            ws.scene.clearSelection()
            for sp in (s_a, s_b):
                it = ws.scene.get_shape_item(sp.id)
                if it is not None:
                    it.setSelected(True)
            win._sync_toolbar_states()
            for acmd in (
                "draw_align_left",
                "draw_align_center",
                "draw_align_right",
                "alignTop",
                "alignMiddle",
                "alignBottom",
                "distributeH",
                "distributeV",
            ):
                h.trigger(win, acmd)
            h.trigger(win, "group")
            h.trigger(win, "ungroup")
            h.trigger(win, "regroup")

            # Clipboard copy/cut/paste
            h.pump(2)
            h.trigger(win, "copy")
            h.trigger(win, "paste")
            h.trigger(win, "cut")
            h.pump(2)
            h.trigger(win, "undo")
            h.trigger(win, "selectAll")
            return f"slide1 shapes={len(slide1.shapes)}"

        h.run_step(
            "Shapes, AutoShapes, styles, z-order, align, distribute, group/regroup, clipboard",
            "shapes",
            step_shapes_and_grouping,
            [
                "drawRect",
                "drawOval",
                "drawLine",
                "drawArrow",
                "insert_shape",
                "ashape_basic",
                "ashape_arrows",
                "ashape_flowchart",
                "ashape_stars",
                "ashape_callouts",
                "ashape_connectors",
                "draw_dash_dash",
                "draw_arrow_end",
                "draw_shadow_bottom_right",
                "bringFront",
                "sendBack",
                "bringForward",
                "sendBackward",
                "formatObject",
                "formatPainter",
                "draw_align_left",
                "draw_align_center",
                "draw_align_right",
                "alignTop",
                "alignMiddle",
                "alignBottom",
                "distributeH",
                "distributeV",
                "group",
                "ungroup",
                "regroup",
                "copy",
                "paste",
                "cut",
                "selectAll",
            ],
        )

        # 4. Tables & Charts
        def step_tables_and_charts() -> str:
            ws.set_current_slide_index(2)
            h.pump(1)
            slide2 = ws.current_slide
            with h.patch_dialog(
                InsertTableDialog,
                lambda d: (d.spin_cols.setValue(3), d.spin_rows.setValue(3)),
            ):
                h.trigger(win, "insertTable")
            tbls = [s for s in slide2.shapes if getattr(s, "tbl", None) is not None]
            assert len(tbls) >= 1, "Table shape not created"
            tbl = tbls[0]
            tx0 = table_ops.ensure_tx(tbl.tbl["rows"][0]["cells"][0])
            if not tx0.paragraphs[0].runs:
                tx0.paragraphs[0].runs.append(TextRun(text="Quarter"))
            else:
                tx0.paragraphs[0].runs[0].text = "Quarter"
            tx1 = table_ops.ensure_tx(tbl.tbl["rows"][0]["cells"][1])
            if not tx1.paragraphs[0].runs:
                tx1.paragraphs[0].runs.append(TextRun(text="Revenue"))
            else:
                tx1.paragraphs[0].runs[0].text = "Revenue"
            _select_shape(ws, tbl)
            win._sync_toolbar_states()

            with h.patch_color_dialog(QColor("#1F4E79")):
                for tcmd in (
                    "tbl_insert_row_below",
                    "tbl_insert_row_above",
                    "tbl_insert_col_right",
                    "tbl_insert_col_left",
                    "tbl_line_dash",
                    "tbl_weight_15",
                    "tbl_color_blue",
                    "tbl_shade_blue",
                    "tbl_border_all",
                    "tableBordersAll",
                    "cellMiddle",
                    "cellBottom",
                    "cellTop",
                    "distRows",
                    "distCols",
                    "tbl_select_table",
                ):
                    h.trigger(win, tcmd)
                with h.patch_dialog(TableBordersShadingDialog):
                    h.trigger(win, "tbl_borders_and_shading")

            # Select one cell before deleting last row/col (tbl_select_table selected whole table)
            tbl_item = ws.scene.get_shape_item(tbl.id)
            if tbl_item is not None:
                tbl_item.table_sel = (1, 1, 1, 1)
            h.trigger(win, "tbl_delete_row")
            h.trigger(win, "tbl_delete_col")

            # Insert Chart
            with h.patch_dialog(DatasheetDialog):
                h.trigger(win, "insertChart")
            charts = [s for s in slide2.shapes if getattr(s, "chart", None) is not None]
            assert len(charts) >= 1, "Chart shape not created"
            return f"tables={len(tbls)}, charts={len(charts)}"

        h.run_step(
            "Tables (rows/cols, borders/shading, align, distribute) and Charts",
            "tables_charts",
            step_tables_and_charts,
            [
                "insertTable",
                "tbl_insert_row_below",
                "tbl_insert_row_above",
                "tbl_insert_col_right",
                "tbl_insert_col_left",
                "tbl_delete_row",
                "tbl_delete_col",
                "tbl_line_dash",
                "tbl_weight_15",
                "tbl_color_blue",
                "tbl_shade_blue",
                "tbl_border_all",
                "tableBordersAll",
                "cellMiddle",
                "cellBottom",
                "cellTop",
                "distRows",
                "distCols",
                "tbl_select_table",
                "tbl_borders_and_shading",
                "insertChart",
            ],
        )

        # 5. Pictures, ClipArt, WordArt, SmartArt Diagrams
        def step_media_wordart_smartart() -> str:
            ws.set_current_slide_index(3)
            h.pump(1)
            slide3 = ws.current_slide

            with h.patch_file_dialog(sample_png):
                h.trigger(win, "insert_picture")
            pics = [
                s
                for s in slide3.shapes
                if getattr(s, "type", "") == "pic" or getattr(s, "media", None)
            ]
            assert len(pics) >= 1, "Picture shape not inserted"
            _select_shape(ws, pics[0])
            win._sync_toolbar_states()
            for pcmd in (
                "picMoreBright",
                "picLessBright",
                "picMoreContrast",
                "picLessContrast",
                "pic_color_gray",
                "pic_color_bw",
                "pic_color_washout",
                "pic_color_auto",
                "pic_weight_15",
                "rotateLeft",
                "picCrop",
                "picReset",
            ):
                h.trigger(win, pcmd)

            with h.patch_dialog(ClipartDialog):
                h.trigger(win, "insert_clipart")

            with h.patch_dialog(WordArtGalleryDialog):
                with h.patch_dialog(WordArtTextDialog):
                    h.trigger(win, "insert_wordart")
            was = [s for s in slide3.shapes if getattr(s, "wordart", None) is not None]
            if was:
                _select_shape(ws, was[-1])
                win._sync_toolbar_states()
                for wcmd in (
                    "wa_shape_wave",
                    "wa_shape_arch_up",
                    "wa_align_center",
                    "wa_spacing_loose",
                    "waSameHeight",
                    "waVertical",
                ):
                    h.trigger(win, wcmd)
                with h.patch_dialog(WordArtGalleryDialog):
                    with h.patch_dialog(WordArtTextDialog):
                        with h.patch_dialog(EditWordArtTextDialog):
                            h.trigger(win, "wordartEdit")

            # SmartArt Diagram
            with h.patch_dialog(DiagramGalleryDialog):
                h.trigger(win, "draw_insertDiagram")
            diags = [s for s in slide3.shapes if getattr(s, "sa", None) is not None]
            assert len(diags) >= 1, "SmartArt diagram not inserted"
            _select_shape(ws, diags[0])
            win._sync_toolbar_states()
            for dcmd in (
                "diagramAddShape",
                "diagramAddAfter",
                "diagramAddBelow",
                "diagramPromote",
                "diagramDemote",
                "diagramMoveUp",
                "diagramMoveDown",
                "diag_layout_cycle",
                "diag_color_colorful",
                "diag_style_3d",
                "diagramTextPane",
                "diagramReset",
            ):
                h.trigger(win, dcmd)
            return f"pics={len(pics)}, was={len(was)}, diags={len(diags)}"

        h.run_step(
            "Pictures, ClipArt, WordArt, and SmartArt diagrams",
            "media_diagrams",
            step_media_wordart_smartart,
            [
                "insert_picture",
                "picMoreBright",
                "picLessBright",
                "picMoreContrast",
                "picLessContrast",
                "pic_color_gray",
                "pic_color_bw",
                "pic_color_washout",
                "pic_color_auto",
                "pic_weight_15",
                "rotateLeft",
                "picCrop",
                "picReset",
                "insert_clipart",
                "insert_wordart",
                "wa_shape_wave",
                "wa_shape_arch_up",
                "wa_align_center",
                "wa_spacing_loose",
                "waSameHeight",
                "waVertical",
                "wordartEdit",
                "draw_insertDiagram",
                "diagramAddShape",
                "diagramAddAfter",
                "diagramAddBelow",
                "diagramPromote",
                "diagramDemote",
                "diagramMoveUp",
                "diagramMoveDown",
                "diag_layout_cycle",
                "diag_color_colorful",
                "diag_style_3d",
                "diagramTextPane",
                "diagramReset",
            ],
        )

        # 6. Transitions, Animations, Setup Show, Summary Slide, Tools, Properties
        def step_slideshow_and_tools() -> str:
            ws.set_current_slide_index(0)
            h.pump(1)
            h.trigger(win, "slideshow_transition")
            win.presentation.slides[0].transition.type = "fade"
            h.trigger(win, "customAnimation")
            with h.patch_dialog(SetUpShowDialog):
                h.trigger(win, "slideshow_setup")
            h.trigger(win, "summarySlide")
            with h.expect_message_box(QMessageBox.StandardButton.Ok):
                with h.patch_dialog(SheetSpellingDialog):
                    h.trigger(win, "spelling")
            h.trigger(win, "research")
            h.trigger(win, "thesaurus")
            with h.patch_input_dialog(item_value="English (United States)"):
                h.trigger(win, "tools_language")
            with h.patch_dialog(LecternOptionsDialog):
                h.trigger(win, "tools_options")
            with h.patch_dialog(DocumentPropertiesDialog):
                h.trigger(win, "properties")
            return f"slides_with_summary={len(win.presentation.slides)}"

        h.run_step(
            "Transitions, animations, setup show, summary slide, spelling, tools, properties",
            "slideshow_tools",
            step_slideshow_and_tools,
            [
                "slideshow_transition",
                "customAnimation",
                "slideshow_setup",
                "summarySlide",
                "spelling",
                "research",
                "thesaurus",
                "tools_language",
                "tools_options",
                "properties",
            ],
        )

        # 7. Save .pptx and reopen in fresh LecternWindow
        pre_slide_count = len(win.presentation.slides)
        pre_total_shapes = sum(len(s.shapes) for s in win.presentation.slides)
        pre_size = (win.presentation.w, win.presentation.h)
        pre_comments = sum(len(s.comments) for s in win.presentation.slides)

        def step_save() -> str:
            h.save_as_new_file(win, pptx_path)
            with zipfile.ZipFile(pptx_path) as zf:
                names = set(zf.namelist())
                assert "ppt/presentation.xml" in names, f"Missing ppt/presentation.xml in {names}"
            return f"Saved {pptx_path.stat().st_size} bytes"

        h.run_step("Save .pptx via ActionRegistry", "save", step_save, ["save_as"])
        report = h.build_report(win, NON_APPLICABLE_LECTERN_ACTIONS)
        win.set_modified(False)
        win.close()
        h.pump(2)

        win2 = LecternWindow()
        h.attach_window(win2)
        assert win2.do_open(pptx_path), f"Failed to reopen {pptx_path}"
        pres2 = win2.presentation

        def rt_check_slides_notes() -> str:
            assert len(pres2.slides) == pre_slide_count, (
                f"Slide count mismatch: {len(pres2.slides)} != {pre_slide_count}"
            )
            assert any(s.hidden for s in pres2.slides), "Hidden slide flag lost in round-trip"
            assert any("Presenter notes" in (s.notes or "") for s in pres2.slides), (
                "Speaker notes lost"
            )
            assert pres2.slides[0].transition.type == "fade", (
                f"Slide transition lost: {pres2.slides[0].transition}"
            )
            assert abs(pres2.w - pre_size[0]) < 1.0 and abs(pres2.h - pre_size[1]) < 1.0, (
                f"Slide size lost: {(pres2.w, pres2.h)} != {pre_size}"
            )
            comments2 = sum(len(s.comments) for s in pres2.slides)
            assert comments2 >= pre_comments, f"Comments lost: {comments2} < {pre_comments}"
            return f"slides={len(pres2.slides)}, size=({pres2.w},{pres2.h}), comments={comments2}"

        def rt_check_shapes_tables_charts() -> str:
            total_shapes2 = sum(len(s.shapes) for s in pres2.slides)
            assert total_shapes2 >= pre_total_shapes - 2, (
                f"Shapes lost: {total_shapes2} vs {pre_total_shapes}"
            )
            tbls2 = [
                sp
                for sl in pres2.slides
                for sp in sl.shapes
                if getattr(sp, "tbl", None) is not None
            ]
            charts2 = [
                sp
                for sl in pres2.slides
                for sp in sl.shapes
                if getattr(sp, "chart", None) is not None
            ]
            pics2 = [
                sp
                for sl in pres2.slides
                for sp in sl.shapes
                if getattr(sp, "type", "") == "pic" or getattr(sp, "media", None)
            ]
            diags2 = [
                sp for sl in pres2.slides for sp in sl.shapes if getattr(sp, "sa", None) is not None
            ]
            assert len(tbls2) >= 1, "Table lost in round-trip"
            assert len(charts2) >= 1, "Chart lost in round-trip"
            assert len(pics2) >= 1, "Picture lost in round-trip"
            assert len(diags2) >= 1, "SmartArt diagram lost in round-trip"
            return (
                f"tables={len(tbls2)}, charts={len(charts2)}, "
                f"pics={len(pics2)}, diags={len(diags2)}"
            )

        h.run_roundtrip_check(
            "Slides, hidden flag, speaker notes, transitions", rt_check_slides_notes
        )
        h.run_roundtrip_check(
            "Shapes, tables, charts, pictures, SmartArt diagrams",
            rt_check_shapes_tables_charts,
        )

        win2.set_modified(False)
        win2.close()
        h.pump(1)

    if not keep_files and pptx_path.exists():
        pptx_path.unlink()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Lectern (.pptx) action suite")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(tempfile.mkdtemp(prefix="atboffice-pptx-suite-")),
    )
    parser.add_argument("--report-json", type=Path, default=None)
    parser.add_argument("--keep-files", action="store_true", default=True)
    args = parser.parse_args()

    report = run_suite(args.out_dir, keep_files=args.keep_files)
    print_summary(report)
    if args.report_json is not None:
        write_json_report(report, args.report_json)
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
