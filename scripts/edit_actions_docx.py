#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""End-to-end Quire (.docx) document editing action suite and round-trip verifier."""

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
    type_text,
    write_json_report,
)
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from atboffice.core.search import SearchOptions
from atboffice.modules.common.clipart_dialog import ClipartDialog
from atboffice.modules.common.wordart_gallery import WordArtGalleryDialog, WordArtTextDialog
from atboffice.modules.writer.dialogs.borders_shading import BordersShadingDialog
from atboffice.modules.writer.dialogs.break_dialog import BreakDialog
from atboffice.modules.writer.dialogs.columns_dialog import ColumnsDialog
from atboffice.modules.writer.dialogs.font_dialog import FontDialog
from atboffice.modules.writer.dialogs.format_object_dialog import FormatObjectDialog
from atboffice.modules.writer.dialogs.insert_table import InsertTableDialog
from atboffice.modules.writer.dialogs.mailmerge_wizard import (
    InsertMergeFieldDialog,
    MailMergeWizardDialog,
)
from atboffice.modules.writer.dialogs.page_formatting_dialogs import (
    ChangeCaseDialog,
    DocumentThemeDialog,
    DropCapDialog,
    PageNumbersDialog,
    TextDirectionDialog,
    WatermarkDialog,
)
from atboffice.modules.writer.dialogs.page_setup import PageSetupDialog
from atboffice.modules.writer.dialogs.paragraph_dialog import ParagraphDialog
from atboffice.modules.writer.dialogs.reference_dialogs import (
    BookmarkDialog,
    CaptionDialog,
    CrossRefDialog,
    DateTimeDialog,
    FieldDialog,
    FootnoteDialog,
    HyperlinkDialog,
    IndexTablesDialog,
    SymbolDialog,
)
from atboffice.modules.writer.dialogs.spelling_dialog import SpellingGrammarDialog
from atboffice.modules.writer.dialogs.table_dialogs import (
    DeleteCellsDialog,
    InsertCellsDialog,
    SplitCellsDialog,
    TableAutoFormatDialog,
    TableFormulaDialog,
    TableSortDialog,
)
from atboffice.modules.writer.dialogs.table_properties import TablePropertiesDialog
from atboffice.modules.writer.dialogs.tabs_dialog import TabsDialog
from atboffice.modules.writer.dialogs.tools_dialogs import (
    AutoCorrectDialog,
    HyphenationDialog,
    QuireOptionsDialog,
)
from atboffice.modules.writer.dialogs.word_count_dlg import WordCountDialog
from atboffice.modules.writer.models.document import (
    Document,
    FieldBeginItem,
    Paragraph,
    TextItem,
)
from atboffice.modules.writer.models.drawing import (
    FloatProperties,
    PictureItem,
    PositionH,
    PositionV,
    ShapeItem,
    WrapMode,
)
from atboffice.modules.writer.models.table import Table
from atboffice.modules.writer.views.caret_controller import DocPos, Selection
from atboffice.modules.writer.views.review_pane import CommentEditDialog
from atboffice.ui.dialogs.document_properties_dialog import DocumentPropertiesDialog
from atboffice.ui.shell.quire_window import QuireWindow

NON_APPLICABLE_QUIRE_ACTIONS = {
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
    "background",
    "mmMergePrint",
    "mmMainDoc",
    "mmGreeting",
    "mmAddress",
    "envelopes",
    "letterWizard",
    "autoSummarize",
    "theme_selector",
    "theme_luna_blue",
    "theme_luna_silver",
    "theme_luna_olive",
    "theme_classic",
    "officeClipboard",
    "taskPane",
}


def _watermark_text(doc: Any) -> str:
    """Text of the header watermark shape (a behind-text shape since #520)."""
    from atboffice.modules.writer.models.document import plain_text

    out = []
    for story in doc.hf.values():
        for para in story.blocks:
            for run in getattr(para, "runs", []):
                if str(getattr(run, "name", "")).startswith("PowerPlusWaterMarkObject"):
                    st = getattr(run, "story", None)
                    out.extend(
                        plain_text(b) for b in getattr(st, "blocks", []) if hasattr(b, "runs")
                    )
    return " ".join(out)


def _para_text(p: Paragraph) -> str:
    return "".join(getattr(it, "text", "") for it in p.runs)


def _all_body_text(doc: Document) -> str:
    lines: list[str] = []
    for blk in doc.main.blocks:
        if isinstance(blk, Paragraph):
            lines.append(_para_text(blk))
        elif isinstance(blk, Table):
            for row in blk.rows:
                for cell in row.cells:
                    for cb in cell.blocks:
                        if isinstance(cb, Paragraph):
                            lines.append(_para_text(cb))
    return "\n".join(lines)


def _select_range(canvas: Any, para: Paragraph, start: int, end: int) -> None:
    canvas.controller.pos = DocPos(para.id, end)
    canvas.controller.selection = Selection(DocPos(para.id, start), DocPos(para.id, end))


def _move_to_end(canvas: Any, para: Paragraph) -> None:
    length = len(_para_text(para))
    canvas.controller.pos = DocPos(para.id, length)
    canvas.controller.selection = Selection(DocPos(para.id, length), DocPos(para.id, length))


def run_suite(out_dir: Path, keep_files: bool = True) -> SuiteReport:
    out_dir.mkdir(parents=True, exist_ok=True)
    docx_path = out_dir / "action_suite.docx"
    sample_png = out_dir / "sample_quire.png"
    sample_png.write_bytes(make_sample_png_bytes(160, 100))
    csv_path = out_dir / "mailmerge_contacts.csv"
    csv_path.write_text("Name,City\nAlice,Beijing\nBob,Shanghai\n", encoding="utf-8")

    with ActionSuiteHarness("docx", docx_path) as h:
        win = QuireWindow()
        h.attach_window(win)
        win.resize(1280, 820)
        win.show()
        h.pump(3)
        canvas = win.writer_view.canvas_view

        # 1. Text authoring, styles, clipboard, undo/redo, find/replace
        def step_authoring() -> str:
            canvas.setFocus()
            h.pump(1)
            QTest.keyClicks(canvas, "ATBOffice Action Suite Title")
            QTest.keyClick(canvas, Qt.Key.Key_Return)
            QTest.keyClicks(canvas, "Section One Overview")
            QTest.keyClick(canvas, Qt.Key.Key_Return)
            type_text(canvas, "First body paragraph with rich text formatting and 中文测试。")
            QTest.keyClick(canvas, Qt.Key.Key_Return)
            QTest.keyClicks(
                canvas, "Second body paragraph for bullet list and find replace targetword."
            )
            QTest.keyClick(canvas, Qt.Key.Key_Return)
            QTest.keyClicks(canvas, "Third body paragraph for numbered list.")
            QTest.keyClick(canvas, Qt.Key.Key_Return)
            QTest.keyClicks(canvas, "dropcap paragraph demonstrates drop cap formatting in docx.")
            h.pump(2)

            paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
            assert len(paras) >= 6, f"Expected >=6 paragraphs, got {len(paras)}"
            # Apply Heading 1 / Heading 2 style
            paras[0].p_pr.style = "Heading1"
            paras[1].p_pr.style = "Heading2"

            # Bold, Italic, Underline on first body para
            p_body = paras[2]
            _select_range(canvas, p_body, 0, 10)
            h.trigger(win, "bold")
            _select_range(canvas, p_body, 11, 20)
            h.trigger(win, "italic")
            _select_range(canvas, p_body, 21, 30)
            h.trigger(win, "underline")

            assert any(isinstance(r, TextItem) and r.r_pr.b for r in p_body.runs)
            assert any(isinstance(r, TextItem) and r.r_pr.i for r in p_body.runs)
            assert any(
                isinstance(r, TextItem) and r.r_pr.u not in (None, "", "none") for r in p_body.runs
            )

            # Format Painter
            _select_range(canvas, p_body, 0, 5)
            h.trigger(win, "painter")
            _select_range(canvas, paras[3], 0, 6)
            canvas._apply_format_painter()

            # FontDialog & ChangeCaseDialog
            _select_range(canvas, p_body, 31, 41)
            with h.patch_dialog(
                FontDialog,
                lambda d: (
                    d.combo_font.setCurrentText("Arial") if hasattr(d, "combo_font") else None,
                    d.spin_size.setValue(14) if hasattr(d, "spin_size") else None,
                ),
            ):
                h.trigger(win, "format_font")

            with h.patch_dialog(
                ChangeCaseDialog,
                lambda d: d.radio_upper.setChecked(True),
            ):
                h.trigger(win, "changeCase")

            # Clipboard + Undo/Redo
            _select_range(canvas, paras[3], 0, 6)
            h.trigger(win, "copy")
            _move_to_end(canvas, paras[3])
            h.trigger(win, "paste")
            assert "Second" in _para_text(paras[3])[6:]
            h.trigger(win, "undo")
            h.trigger(win, "redo")

            # Cut & undo restore
            _select_range(canvas, paras[3], 0, 6)
            h.trigger(win, "cut")
            h.trigger(win, "undo")

            # SelectAll check
            h.trigger(win, "selectAll")
            assert not canvas.controller.selection.is_collapsed
            _move_to_end(canvas, paras[-1])

            # Find / Replace via SearchController
            h.trigger(win, "find")
            h.trigger(win, "replace")
            if win._find_replace_dialog is not None:
                win._find_replace_dialog.hide()
            with h.expect_message_box(QMessageBox.StandardButton.Ok):
                win.search_controller.replace_all(
                    SearchOptions(text="targetword", replace_text="replacedword")
                )
            assert "replacedword" in _all_body_text(canvas.doc)
            return f"{len(paras)} paragraphs authored"

        h.run_step(
            "Text authoring, rich runs, font/case dialogs, clipboard, undo/redo, find/replace",
            "authoring",
            step_authoring,
            [
                "bold",
                "italic",
                "underline",
                "painter",
                "format_font",
                "changeCase",
                "copy",
                "cut",
                "paste",
                "undo",
                "redo",
                "selectAll",
                "find",
                "replace",
            ],
        )

        # 2. Paragraph, Lists, Tabs, Borders, Columns, DropCap, Watermark, PageSetup
        def step_paragraph_layout() -> str:
            paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
            _move_to_end(canvas, paras[0])
            h.trigger(win, "alignCenter")
            assert paras[0].p_pr.jc == "center"
            _move_to_end(canvas, paras[2])
            h.trigger(win, "alignRight")
            h.trigger(win, "justify")
            h.trigger(win, "alignLeft")
            h.trigger(win, "incIndent")
            h.trigger(win, "decIndent")
            h.trigger(win, "line_spacing_1_5")
            h.trigger(win, "line_spacing_2_0")
            h.trigger(win, "line_spacing_1_0")

            # Bullets & Numbering
            _move_to_end(canvas, paras[3])
            h.trigger(win, "bullets")
            assert paras[3].p_pr.num is not None
            _move_to_end(canvas, paras[4])
            h.trigger(win, "numbering")
            assert paras[4].p_pr.num is not None

            # Paragraph, Tabs, Borders dialogs + presets
            _move_to_end(canvas, paras[2])
            with h.patch_dialog(ParagraphDialog):
                h.trigger(win, "format_paragraph")
            with h.patch_dialog(TabsDialog):
                h.trigger(win, "format_tabs")
            with h.patch_dialog(BordersShadingDialog):
                h.trigger(win, "format_borders")

            h.trigger(win, "border_all")
            h.trigger(win, "border_outside")
            h.trigger(win, "border_bottom")
            h.trigger(win, "border_none")
            h.trigger(win, "borderBtn")

            # Drop Cap on paras[5]
            _move_to_end(canvas, paras[5])
            with h.patch_dialog(
                DropCapDialog,
                lambda d: (d.radio_dropped.setChecked(True), d.spin_lines.setValue(3)),
            ):
                h.trigger(win, "dropCap")
            # Word stores a drop cap as its own framed paragraph before the text (#520).
            blocks = canvas.doc.main.blocks
            cap = blocks[blocks.index(paras[5]) - 1]
            assert cap.p_pr.frame_pr and cap.p_pr.frame_pr.get("dropCap") == "drop"

            # Watermark (background), PageSetup, Columns, TextDirection, Hyphenation, Theme, Break
            with h.patch_dialog(
                WatermarkDialog,
                lambda d: (
                    d.radio_text.setChecked(True),
                    d.combo_text.setCurrentText("CONFIDENTIAL"),
                ),
            ):
                h.trigger(win, "watermark")
            assert "CONFIDENTIAL" in _watermark_text(canvas.doc)

            with h.patch_dialog(PageSetupDialog):
                h.trigger(win, "pageSetup")

            with h.patch_dialog(
                ColumnsDialog,
                lambda d: d.spin_cols.setValue(2) if hasattr(d, "spin_cols") else None,
            ):
                h.trigger(win, "columns")
            h.trigger(win, "col_2")
            h.trigger(win, "col_3")
            h.trigger(win, "col_left")
            h.trigger(win, "col_right")
            h.trigger(win, "col_1")

            with h.patch_dialog(TextDirectionDialog):
                h.trigger(win, "textDirection")
            with h.patch_dialog(HyphenationDialog, lambda d: d.chk_auto.setChecked(True)):
                h.trigger(win, "hyphenation")
            with h.patch_dialog(DocumentThemeDialog):
                h.trigger(win, "theme")
            with h.patch_dialog(BreakDialog):
                h.trigger(win, "break")
            h.trigger(win, "insert_page_break")
            return "Paragraph, lists, borders, drop cap, watermark, columns, page setup applied"

        h.run_step(
            "Paragraph, lists, tabs, borders, drop cap, watermark, columns, page setup",
            "layout",
            step_paragraph_layout,
            [
                "alignLeft",
                "alignCenter",
                "alignRight",
                "justify",
                "incIndent",
                "decIndent",
                "line_spacing_1_0",
                "line_spacing_1_5",
                "line_spacing_2_0",
                "bullets",
                "numbering",
                "format_paragraph",
                "format_tabs",
                "format_borders",
                "borderBtn",
                "border_all",
                "border_outside",
                "border_bottom",
                "border_none",
                "dropCap",
                "watermark",
                "pageSetup",
                "columns",
                "col_1",
                "col_2",
                "col_3",
                "col_left",
                "col_right",
                "textDirection",
                "hyphenation",
                "theme",
                "break",
                "insert_page_break",
            ],
        )

        # 3. Tables (insert, edit, rows/cols, merge/split, borders/shading, formula, sort)
        def step_tables() -> str:
            paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
            _move_to_end(canvas, paras[-1])
            with h.patch_dialog(
                InsertTableDialog,
                lambda d: (d.spin_rows.setValue(3), d.spin_cols.setValue(3)),
            ):
                h.trigger(win, "insertTable_dialog")

            tables = [b for b in canvas.doc.main.blocks if isinstance(b, Table)]
            assert len(tables) >= 1, "Table was not inserted"
            tbl = tables[0]
            # Populate cells: header + numeric rows for formula & sort
            tbl.rows[0].cells[0].blocks[0].runs = [TextItem("Item")]
            tbl.rows[0].cells[1].blocks[0].runs = [TextItem("Amount")]
            tbl.rows[0].cells[2].blocks[0].runs = [TextItem("Total")]
            tbl.rows[1].cells[0].blocks[0].runs = [TextItem("Beta")]
            tbl.rows[1].cells[1].blocks[0].runs = [TextItem("10")]
            tbl.rows[2].cells[0].blocks[0].runs = [TextItem("Alpha")]
            tbl.rows[2].cells[1].blocks[0].runs = [TextItem("25")]
            canvas.refresh_layout()

            # Focus cell (1, 1) and insert row/col
            c11 = tbl.rows[1].cells[1].blocks[0]
            _move_to_end(canvas, c11)
            h.trigger(win, "tbl_insert_row_below")
            h.trigger(win, "tbl_insert_row_above")
            h.trigger(win, "tbl_insert_col_right")
            h.trigger(win, "tbl_insert_col_left")
            h.trigger(win, "insertTable_row_above")
            h.trigger(win, "insertTable_col_left")
            assert len(tbl.rows) >= 5 and len(tbl.rows[0].cells) >= 5

            # Put cursor in cell (2, 2) for autoSum / tableFormula
            tbl.rows[2].cells[0].blocks[0].runs = [TextItem("12")]
            tbl.rows[2].cells[1].blocks[0].runs = [TextItem("18")]
            c22 = tbl.rows[2].cells[2].blocks[0]
            _move_to_end(canvas, c22)
            h.trigger(win, "autoSum")
            with h.patch_dialog(TableFormulaDialog):
                h.trigger(win, "tableFormula")

            # Styling, borders, shading, alignment, distribute, sort, autoformat, properties
            _move_to_end(canvas, tbl.rows[0].cells[0].blocks[0])
            h.trigger(win, "tbl_line_double")
            h.trigger(win, "tbl_weight_15")
            h.trigger(win, "tbl_color_blue")
            h.trigger(win, "tbl_border_all")
            h.trigger(win, "tbl_shade_gray")
            h.trigger(win, "tbl_align_center")
            h.trigger(win, "tbl_align_bottom")
            h.trigger(win, "tbl_align_top")
            h.trigger(win, "distRows")
            h.trigger(win, "distCols")
            h.trigger(win, "tableBorderBtn")
            h.trigger(win, "sortAsc")
            h.trigger(win, "sortDesc")
            with h.patch_dialog(TableSortDialog):
                h.trigger(win, "tableSort")
            with h.patch_dialog(TableAutoFormatDialog):
                h.trigger(win, "tableAutoFormat")
            with h.patch_dialog(TablePropertiesDialog):
                h.trigger(win, "table_properties")
            with h.patch_dialog(
                SplitCellsDialog,
                lambda d: (d.spin_cols.setValue(2), d.spin_rows.setValue(1)),
            ):
                h.trigger(win, "splitCells")
            with h.patch_dialog(InsertCellsDialog):
                h.trigger(win, "insertCells")
            with h.patch_dialog(DeleteCellsDialog):
                h.trigger(win, "deleteCells")
            h.trigger(win, "table_select")

            # Insert scratch table via tbl_insert_table & delete it
            paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
            _move_to_end(canvas, paras[-1])
            h.trigger(win, "tbl_insert_table")
            tables_after = [b for b in canvas.doc.main.blocks if isinstance(b, Table)]
            assert len(tables_after) >= 2
            _move_to_end(canvas, tables_after[-1].rows[0].cells[0].blocks[0])
            with h.patch_dialog(DeleteCellsDialog, lambda d: d.radio_row.setChecked(True)):
                h.trigger(win, "table_delete")
            return f"Table count={len([b for b in canvas.doc.main.blocks if isinstance(b, Table)])}"

        h.run_step(
            "Tables insert, rows/cols, formula, borders, shading, sort, split, autoformat",
            "tables",
            step_tables,
            [
                "insertTable_dialog",
                "tbl_insert_row_below",
                "tbl_insert_row_above",
                "tbl_insert_col_right",
                "tbl_insert_col_left",
                "insertTable_row_above",
                "insertTable_col_left",
                "autoSum",
                "tableFormula",
                "tbl_line_double",
                "tbl_weight_15",
                "tbl_color_blue",
                "tbl_border_all",
                "tbl_shade_gray",
                "tbl_align_center",
                "tbl_align_bottom",
                "tbl_align_top",
                "distRows",
                "distCols",
                "tableBorderBtn",
                "sortAsc",
                "sortDesc",
                "tableSort",
                "tableAutoFormat",
                "table_properties",
                "splitCells",
                "insertCells",
                "deleteCells",
                "table_select",
                "tbl_insert_table",
                "table_delete",
            ],
        )

        # 4. Header/Footer, References, Bookmarks, Hyperlinks, Footnotes, TOC, Symbols
        def step_references_hf() -> str:
            paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
            _move_to_end(canvas, paras[0])

            # Header & Footer
            h.trigger(win, "headerFooter")
            h.trigger(win, "hfPageNum")
            h.trigger(win, "hfNumPages")
            h.trigger(win, "hfDate")
            h.trigger(win, "hfTime")
            h.trigger(win, "hf_at_confidential")
            h.trigger(win, "hfShowText")
            h.trigger(win, "hfShowText")
            h.trigger(win, "hfLinkPrev")
            h.trigger(win, "hfSwitch")
            h.trigger(win, "hf_at_page_x_of_y")
            h.trigger(win, "hfNext")
            h.trigger(win, "hfPrev")
            h.trigger(win, "hfClose")

            # Page numbers, date/time, symbol, field
            _move_to_end(canvas, paras[2])
            with h.patch_dialog(PageNumbersDialog):
                h.trigger(win, "insert_page_number")
            with h.patch_dialog(DateTimeDialog):
                h.trigger(win, "insert_date_time")
            with h.patch_dialog(SymbolDialog):
                h.trigger(win, "insert_symbol")
            with h.patch_dialog(FieldDialog):
                h.trigger(win, "field")

            # Bookmark
            _select_range(canvas, paras[1], 0, 7)
            with h.patch_dialog(
                BookmarkDialog,
                lambda d: (d.edit_name.setText("ActionSuiteBookmark"), d.btn_add.click()),
            ):
                h.trigger(win, "bookmark")

            # Hyperlink
            _move_to_end(canvas, paras[2])
            with h.patch_dialog(
                HyperlinkDialog,
                lambda d: (
                    d.edit_text.setText("ATBOffice Link"),
                    d.edit_address.setText("https://example.org/atboffice"),
                ),
            ):
                h.trigger(win, "hyperlink")

            # Footnote and Endnote
            _move_to_end(canvas, paras[2])
            with h.patch_dialog(FootnoteDialog, lambda d: d.radio_fn.setChecked(True)):
                h.trigger(win, "footnote")
            _move_to_end(canvas, paras[2])  # the caret went into the new footnote
            with h.patch_dialog(
                FootnoteDialog,
                lambda d: d.radio_en.setChecked(True) if hasattr(d, "radio_en") else None,
            ):
                h.trigger(win, "footnote")

            # Caption, CrossRef, TOC
            _move_to_end(canvas, paras[2])
            with h.patch_dialog(CaptionDialog, lambda d: d.edit_caption.setText("Sample Figure")):
                h.trigger(win, "caption")
            with h.patch_dialog(CrossRefDialog):
                h.trigger(win, "crossReference")
            with h.patch_dialog(
                IndexTablesDialog,
                lambda d: d.tab_widget.setCurrentWidget(d.tab_toc),
            ):
                h.trigger(win, "indexTables")
            h.trigger(win, "updateTOC")
            h.trigger(win, "gotoTOC")
            return f"fn={len(canvas.doc.fn)}, en={len(canvas.doc.en)}, hf={len(canvas.doc.hf)}"

        h.run_step(
            "Header/Footer, bookmarks, hyperlinks, footnotes, captions, TOC, symbols, fields",
            "references",
            step_references_hf,
            [
                "headerFooter",
                "hfPageNum",
                "hfNumPages",
                "hfDate",
                "hfTime",
                "hf_at_confidential",
                "hfShowText",
                "hfLinkPrev",
                "hfSwitch",
                "hf_at_page_x_of_y",
                "hfNext",
                "hfPrev",
                "hfClose",
                "insert_page_number",
                "insert_date_time",
                "insert_symbol",
                "field",
                "bookmark",
                "hyperlink",
                "footnote",
                "caption",
                "crossReference",
                "indexTables",
                "updateTOC",
                "gotoTOC",
            ],
        )

        # 5. Shapes, Pictures, ClipArt, WordArt & Floating Object Formatting
        def step_drawings_pictures_wordart() -> str:
            paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
            _move_to_end(canvas, paras[2])

            for sid in (
                "drawRect",
                "drawOval",
                "drawLine",
                "drawArrow",
                "textBox",
                "insert_shape",
                "as_basic",
                "as_arrows",
                "as_stars",
                "as_callouts",
            ):
                h.trigger(win, sid)
                if getattr(canvas, "shape_tool", None) is not None:
                    # AutoShape commands start a drawing tool; a click on the page draws.
                    page = canvas.page_rect_canvas(0)
                    at = QPointF(
                        page.left() + canvas.pt_to_px(150), page.top() + canvas.pt_to_px(300)
                    )
                    QTest.mouseClick(
                        canvas.viewport(),
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier,
                        canvas.canvas_to_viewport(at).toPoint(),
                    )

            # Select a shape and apply drawing commands + FormatObjectDialog
            def _select_float_item(obj: Any) -> None:
                from atboffice.modules.writer.views import float_edit

                for idx, pg in enumerate(canvas.pagination.pages):
                    if float_edit.box_for_item(pg, obj) is not None:
                        canvas.select_float(idx, obj)
                        return
                canvas.select_float(0, obj)

            shapes = [
                it
                for p in canvas.doc.main.paras
                for it in p.runs
                if isinstance(it, ShapeItem) and not getattr(it, "is_wordart", False)
            ]
            assert len(shapes) >= 2
            _select_float_item(shapes[0])
            h.pump(1)
            for cmd in (
                "wrap_square",
                "wrap_tight",
                "wrap_behind",
                "wrap_front",
                "draw_weight_075",
                "draw_dash_dash",
                "draw_arrow_1",
                "draw_shadow_1",
                "draw_order_front",
                "draw_order_back",
                "draw_nudge_up",
                "draw_nudge_down",
                "draw_align_left",
                "draw_rotate_right",
            ):
                h.trigger(win, cmd)
            with h.patch_dialog(FormatObjectDialog):
                h.trigger(win, "formatObject")
            _select_float_item(shapes[1])
            h.pump(1)
            h.trigger(win, "wrap_inline")

            # Insert Picture via file dialog
            with h.patch_file_dialog(sample_png):
                h.trigger(win, "insertPicture")
            pics = [
                it for p in canvas.doc.main.paras for it in p.runs if isinstance(it, PictureItem)
            ]
            assert len(pics) >= 1, "PictureItem not inserted"
            if pics[0].float_pr is None:
                pics[0].float_pr = FloatProperties(
                    wrap=WrapMode.SQUARE,
                    pos_h=PositionH(rel="margin", offset=48.0),
                    pos_v=PositionV(rel="paragraph", offset=12.0),
                )
                canvas.refresh_layout()
            _select_float_item(pics[0])
            h.pump(1)
            for pcmd in (
                "picRotate",
                "picMoreBright",
                "picLessBright",
                "picMoreContrast",
                "picLessContrast",
                "pic_color_gray",
                "pic_color_bw",
                "pic_color_wash",
                "pic_color_auto",
                "picReset",
                "picCrop",
            ):
                h.trigger(win, pcmd)

            # Insert ClipArt
            with h.patch_dialog(ClipartDialog):
                h.trigger(win, "insert_clipart")
            with h.patch_dialog(ClipartDialog):
                h.trigger(win, "insertClipArt")

            # Insert WordArt & edit
            with h.patch_dialog(WordArtGalleryDialog):
                with h.patch_dialog(
                    WordArtTextDialog,
                    lambda d: (
                        d.edit_text.setPlainText("ATBOffice WordArt")
                        if hasattr(d, "edit_text")
                        else None
                    ),
                ):
                    h.trigger(win, "insertWordArt")
            was = [
                it
                for p in canvas.doc.main.paras
                for it in p.runs
                if (isinstance(it, ShapeItem) and getattr(it, "is_wordart", False))
                or (
                    isinstance(it, PictureItem)
                    and isinstance(getattr(it, "raw_data", None), dict)
                    and it.raw_data.get("is_wordart")
                )
            ]
            assert len(was) >= 1, "WordArt not inserted"
            if was[0].float_pr is None:
                was[0].float_pr = FloatProperties(
                    wrap=WrapMode.SQUARE,
                    pos_h=PositionH(rel="margin", offset=96.0),
                    pos_v=PositionV(rel="paragraph", offset=24.0),
                )
                canvas.refresh_layout()
            _select_float_item(was[0])
            h.pump(1)
            for wcmd in (
                "wa_shape_wave",
                "wa_shape_arch_up",
                "wa_shape_arch_down",
                "wa_shape_circle",
                "wa_shape_plain",
            ):
                h.trigger(win, wcmd)
            with h.patch_dialog(WordArtTextDialog):
                h.trigger(win, "wa_format")
            with h.patch_dialog(WordArtGalleryDialog):
                with h.patch_dialog(WordArtTextDialog):
                    h.trigger(win, "wordartEdit")
            return f"shapes={len(shapes)}, pics={len(pics)}, wordarts={len(was)}"

        h.run_step(
            "Shapes, AutoShapes, Pictures, ClipArt, WordArt & floating object commands",
            "objects",
            step_drawings_pictures_wordart,
            [
                "drawRect",
                "drawOval",
                "drawLine",
                "drawArrow",
                "textBox",
                "insert_shape",
                "as_basic",
                "as_arrows",
                "as_stars",
                "as_callouts",
                "wrap_square",
                "wrap_tight",
                "wrap_behind",
                "wrap_front",
                "wrap_inline",
                "draw_weight_075",
                "draw_dash_dash",
                "draw_arrow_1",
                "draw_shadow_1",
                "draw_order_front",
                "draw_order_back",
                "draw_nudge_up",
                "draw_nudge_down",
                "draw_align_left",
                "draw_rotate_right",
                "formatObject",
                "insertPicture",
                "picRotate",
                "picMoreBright",
                "picLessBright",
                "picMoreContrast",
                "picLessContrast",
                "pic_color_gray",
                "pic_color_bw",
                "pic_color_wash",
                "pic_color_auto",
                "picReset",
                "picCrop",
                "insert_clipart",
                "insertClipArt",
                "insertWordArt",
                "wordartEdit",
                "wa_shape_wave",
                "wa_shape_arch_up",
                "wa_shape_arch_down",
                "wa_shape_circle",
                "wa_shape_plain",
                "wa_format",
            ],
        )

        # 6. Reviewing: Track Changes & Comments
        def step_reviewing() -> str:
            paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
            _move_to_end(canvas, paras[2])
            h.trigger(win, "trackChanges")
            QTest.keyClicks(canvas, " [TrackedEdit]")
            h.pump(1)
            h.trigger(win, "trackChanges")  # turn off after creating tracked edit

            _select_range(canvas, paras[2], 0, 5)
            # Insert Comment asks for the comment text in the comment editor (#518).
            with h.patch_dialog(
                CommentEditDialog,
                lambda d: d.editor.setPlainText("Action Suite Reviewer Comment"),
            ):
                h.trigger(win, "insertComment")

            h.trigger(win, "reviewingPane")
            h.trigger(win, "rev_final_markup")
            h.trigger(win, "rev_final")
            h.trigger(win, "rev_original")
            h.trigger(win, "rev_original_markup")
            h.trigger(win, "rev_final_markup")
            h.trigger(win, "rev_show_comments")
            h.trigger(win, "rev_show_comments")
            h.trigger(win, "rev_show_ins_del")
            h.trigger(win, "rev_show_ins_del")
            h.trigger(win, "rev_show_formatting")
            h.trigger(win, "rev_show_formatting")
            h.trigger(win, "nextChange")
            h.trigger(win, "prevChange")

            assert len(canvas.doc.comments) >= 1, "Comment not added"
            return f"comments={len(canvas.doc.comments)}"

        h.run_step(
            "Track changes, comments, reviewing pane and markup display modes",
            "reviewing",
            step_reviewing,
            [
                "trackChanges",
                "insertComment",
                "reviewingPane",
                "rev_final_markup",
                "rev_final",
                "rev_original",
                "rev_original_markup",
                "rev_show_comments",
                "rev_show_ins_del",
                "rev_show_formatting",
                "nextChange",
                "prevChange",
            ],
        )

        # 7. Outline, Views, Mail Merge, Tools & Properties
        def step_views_mailmerge_tools() -> str:
            # Views & Outline
            h.trigger(win, "view_outline")
            for ocmd in (
                "promote",
                "demote",
                "demoteBody",
                "moveUp",
                "moveDown",
                "collapse",
                "expand",
                "olFirstLine",
                "olFormatting",
            ):
                h.trigger(win, ocmd)
            h.trigger(win, "view_web")
            h.trigger(win, "view_normal")
            h.trigger(win, "view_reading")
            h.trigger(win, "view_print")
            h.trigger(win, "view_ruler")
            h.trigger(win, "view_ruler")
            h.trigger(win, "view_thumbnails")
            h.trigger(win, "view_thumbnails")
            h.trigger(win, "view_doc_map")
            h.trigger(win, "view_doc_map")
            h.trigger(win, "stylesPane")
            h.trigger(win, "showMarks")
            h.trigger(win, "showMarks")
            h.trigger(win, "zoom_in")
            h.trigger(win, "zoom_out")
            h.trigger(win, "zoom_reset")
            h.trigger(win, "view_fullscreen")
            h.trigger(win, "view_fullscreen")

            # Tools
            with h.patch_dialog(WordCountDialog):
                h.trigger(win, "tools_word_count")
            with h.expect_message_box(QMessageBox.StandardButton.Ok):
                with h.patch_dialog(SpellingGrammarDialog):
                    h.trigger(win, "spelling")
            h.trigger(win, "research")
            h.trigger(win, "thesaurus")
            with h.patch_input_dialog(item_value="English (United States)"):
                h.trigger(win, "tools_language")
            with h.patch_dialog(AutoCorrectDialog):
                h.trigger(win, "autoCorrect")
            with h.patch_dialog(QuireOptionsDialog):
                h.trigger(win, "options")
            with h.patch_dialog(
                DocumentPropertiesDialog,
                lambda d: (
                    d.edit_title.setText("Action Suite DOCX") if hasattr(d, "edit_title") else None,
                    d.edit_author.setText("ATBOffice QA") if hasattr(d, "edit_author") else None,
                ),
            ):
                h.trigger(win, "properties")

            # Mail Merge
            with h.patch_dialog(MailMergeWizardDialog):
                with h.patch_file_dialog(csv_path):
                    h.trigger(win, "mmOpenSource")
            with h.patch_dialog(InsertMergeFieldDialog):
                h.trigger(win, "mmInsertField")
            h.trigger(win, "mmViewData")
            h.trigger(win, "mmNext")
            h.trigger(win, "mmPrev")
            h.trigger(win, "mmLast")
            h.trigger(win, "mmFirst")
            with h.patch_dialog(MailMergeWizardDialog):
                h.trigger(win, "mmRecipients")
            return "Views, outline, mail merge, and tools exercised"

        h.run_step(
            "Views, outline mode, mail merge, spelling, word count, properties",
            "views_tools",
            step_views_mailmerge_tools,
            [
                "view_outline",
                "promote",
                "demote",
                "demoteBody",
                "moveUp",
                "moveDown",
                "collapse",
                "expand",
                "olFirstLine",
                "olFormatting",
                "view_web",
                "view_normal",
                "view_reading",
                "view_print",
                "view_ruler",
                "view_thumbnails",
                "view_doc_map",
                "stylesPane",
                "showMarks",
                "zoom_in",
                "zoom_out",
                "zoom_reset",
                "view_fullscreen",
                "tools_word_count",
                "spelling",
                "research",
                "thesaurus",
                "tools_language",
                "autoCorrect",
                "options",
                "properties",
                "mmOpenSource",
                "mmInsertField",
                "mmViewData",
                "mmNext",
                "mmPrev",
                "mmLast",
                "mmFirst",
                "mmRecipients",
            ],
        )

        # 8. Save to .docx and reopen in a fresh QuireWindow to verify OOXML round-trip
        pre_save_tables = len([b for b in canvas.doc.main.blocks if isinstance(b, Table)])
        pre_save_comments = len(canvas.doc.comments)
        pre_save_fn = len(canvas.doc.fn)
        pre_save_en = len(canvas.doc.en)
        pre_save_pics = sum(
            1 for p in canvas.doc.main.paras for it in p.runs if isinstance(it, PictureItem)
        )
        pre_save_shapes = sum(
            1 for p in canvas.doc.main.paras for it in p.runs if isinstance(it, ShapeItem)
        )

        def step_save() -> str:
            with h.patch_file_dialog(docx_path):
                h.trigger(win, "save_as")
            assert docx_path.exists() and docx_path.stat().st_size > 0
            with zipfile.ZipFile(docx_path) as zf:
                names = set(zf.namelist())
                assert "word/document.xml" in names, f"Missing word/document.xml in {names}"
            return f"Saved {docx_path.stat().st_size} bytes"

        h.run_step("Save .docx via ActionRegistry", "save", step_save, ["save_as"])

        report = h.build_report(win, NON_APPLICABLE_QUIRE_ACTIONS)
        win.set_modified(False)
        win.close()
        h.pump(2)

        # Reopen in fresh QuireWindow
        win2 = QuireWindow()
        h.attach_window(win2)
        assert win2.do_open(docx_path), f"Failed to reopen {docx_path}"
        doc2 = win2.writer_view.canvas_view.doc
        rt_text = _all_body_text(doc2)

        def rt_check_text_and_runs() -> str:
            assert "ATBOffice Action Suite Title" in rt_text
            assert "replacedword" in rt_text
            assert "中文测试" in rt_text
            all_runs = [r for p in doc2.main.paras for r in p.runs if isinstance(r, TextItem)]
            assert any(r.r_pr.b for r in all_runs), "Bold run lost in round-trip"
            assert any(r.r_pr.i for r in all_runs), "Italic run lost in round-trip"
            assert any(r.r_pr.u not in (None, "", "none") for r in all_runs), (
                "Underline run lost in round-trip"
            )
            return "Text and rich formatting survived"

        def rt_check_lists_and_layout() -> str:
            numbered = [p for p in doc2.main.paras if p.p_pr.num is not None]
            assert len(numbered) >= 2, (
                f"Expected >=2 numbered/bulleted paras after reload, got {len(numbered)}"
            )
            assert "CONFIDENTIAL" in _watermark_text(doc2), "Watermark lost in round-trip"
            drop_caps = [
                p for p in doc2.main.paras if p.p_pr.frame_pr and p.p_pr.frame_pr.get("dropCap")
            ]
            assert len(drop_caps) >= 1, "DropCap frame_pr lost in round-trip"
            return f"numbered_paras={len(numbered)}, drop_caps={len(drop_caps)}"

        def rt_check_tables() -> str:
            tables2 = [b for b in doc2.main.blocks if isinstance(b, Table)]
            assert len(tables2) == pre_save_tables and len(tables2) >= 1, (
                f"Table count mismatch: {len(tables2)} != {pre_save_tables}"
            )
            return f"tables={len(tables2)}"

        def rt_check_refs_hf_comments() -> str:
            assert len(doc2.hf) >= 1, "Headers/Footers lost in round-trip"
            assert len(doc2.comments) >= pre_save_comments, (
                f"Comments lost: {len(doc2.comments)} < {pre_save_comments}"
            )
            assert len(doc2.fn) >= pre_save_fn, f"Footnotes lost: {len(doc2.fn)} < {pre_save_fn}"
            assert len(doc2.en) >= pre_save_en, f"Endnotes lost: {len(doc2.en)} < {pre_save_en}"
            links = [
                r
                for p in doc2.main.paras
                for r in p.runs
                if (isinstance(r, TextItem) and getattr(r, "link", None))
                or (
                    isinstance(r, FieldBeginItem) and "HYPERLINK" in (getattr(r, "instr", "") or "")
                )
            ]
            assert len(links) >= 1 or "ATBOffice Link" in rt_text, "Hyperlink lost in round-trip"
            return (
                f"hf={len(doc2.hf)}, comments={len(doc2.comments)}, "
                f"fn={len(doc2.fn)}, en={len(doc2.en)}"
            )

        def rt_check_objects() -> str:
            pics2 = [it for p in doc2.main.paras for it in p.runs if isinstance(it, PictureItem)]
            shapes2 = [it for p in doc2.main.paras for it in p.runs if isinstance(it, ShapeItem)]
            assert len(pics2) >= pre_save_pics, f"Pictures lost: {len(pics2)} < {pre_save_pics}"
            assert len(shapes2) >= pre_save_shapes, (
                f"Shapes lost: {len(shapes2)} < {pre_save_shapes}"
            )
            return f"pics={len(pics2)}, shapes={len(shapes2)}"

        h.run_roundtrip_check("Text, headings, bold/italic/underline", rt_check_text_and_runs)
        h.run_roundtrip_check("Bullets/numbering, watermark, drop cap", rt_check_lists_and_layout)
        h.run_roundtrip_check("Tables", rt_check_tables)
        h.run_roundtrip_check(
            "Header/Footer, comments, footnotes/endnotes, hyperlinks",
            rt_check_refs_hf_comments,
        )
        h.run_roundtrip_check("Pictures and shapes", rt_check_objects)

        win2.set_modified(False)
        win2.close()
        h.pump(2)

    if not keep_files and docx_path.exists():
        docx_path.unlink()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Quire (.docx) action suite")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(tempfile.mkdtemp(prefix="atboffice-docx-suite-")),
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
