#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""End-to-end Ledger (.xlsx) workbook editing action suite and round-trip verifier."""

from __future__ import annotations

import argparse
import sys
import tempfile
import zipfile
from pathlib import Path

from action_suite_common import (
    ActionSuiteHarness,
    SuiteReport,
    make_sample_png_bytes,
    print_summary,
    write_json_report,
)
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from atboffice.modules.common.clipart_dialog import ClipartDialog
from atboffice.modules.common.wordart_gallery import WordArtGalleryDialog, WordArtTextDialog
from atboffice.modules.spreadsheet.dialogs.chart_wizard import ChartWizardDialog
from atboffice.modules.spreadsheet.dialogs.comment_dialog import CommentDialog
from atboffice.modules.spreadsheet.dialogs.conditional_format_dialog import ConditionalFormatDialog
from atboffice.modules.spreadsheet.dialogs.data_validation_dialog import DataValidationDialog
from atboffice.modules.spreadsheet.dialogs.evaluate_formula_dialog import EvaluateFormulaDialog
from atboffice.modules.spreadsheet.dialogs.format_cells import FormatCellsDialog
from atboffice.modules.spreadsheet.dialogs.format_object_dialog import FormatObjectDialog
from atboffice.modules.spreadsheet.dialogs.function_wizard import (
    FunctionArgumentsDialog,
    InsertFunctionDialog,
)
from atboffice.modules.spreadsheet.dialogs.goal_seek_dlg import GoalSeekDialog
from atboffice.modules.spreadsheet.dialogs.hyperlink_dialog import HyperlinkDialog
from atboffice.modules.spreadsheet.dialogs.options_dialog import LedgerOptionsDialog
from atboffice.modules.spreadsheet.dialogs.page_setup_dialog import LedgerPageSetupDialog
from atboffice.modules.spreadsheet.dialogs.paste_special_dialog import PasteSpecialDialog
from atboffice.modules.spreadsheet.dialogs.pivot_dialog import PivotTableWizardDialog
from atboffice.modules.spreadsheet.dialogs.protect_dialog import (
    ProtectSheetDialog,
    ProtectWorkbookDialog,
)
from atboffice.modules.spreadsheet.dialogs.sheet_spelling_dialog import SheetSpellingDialog
from atboffice.modules.spreadsheet.dialogs.sort_dialog import SortDialog
from atboffice.modules.spreadsheet.dialogs.text_to_columns_wizard import TextToColumnsWizard
from atboffice.modules.writer.dialogs.reference_dialogs import SymbolDialog
from atboffice.ui.dialogs.document_properties_dialog import DocumentPropertiesDialog
from atboffice.ui.shell.ledger_commands import HeaderFooterDialog
from atboffice.ui.shell.ledger_window import LedgerWindow

NON_APPLICABLE_LEDGER_ACTIONS = {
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
    "draw_group",
    "draw_ungroup",
    "importHtml",
    "tools_solver",
    "solver",
    "scenarios",
    "tools_scenarios",
    "dataTable",
    "data_table",
    "consolidate",
    "data_consolidate",
    "advancedFilter",
    "data_advanced_filter",
    "insertPivotChart",
    "pivot_fields_pane",
}


def _select_range(
    win: LedgerWindow, r1: int, c1: int, r2: int | None = None, c2: int | None = None
) -> None:
    sel = win.spreadsheet_view.selection
    sel.select_cell(r1, c1)
    if r2 is not None and c2 is not None:
        sel.extend_to(r2, c2)
    win.spreadsheet_view.grid.viewport().update()


def _enter_cell(h: ActionSuiteHarness, win: LedgerWindow, ref: str, value: str) -> None:
    fb = win.spreadsheet_view.formula_bar
    fb.name_box.setFocus()
    fb.name_box.selectAll()
    QTest.keyClicks(fb.name_box, ref)
    QTest.keyClick(fb.name_box, Qt.Key.Key_Return)
    h.pump(1)
    fb.formula_input.setFocus()
    fb.formula_input.selectAll()
    QTest.keyClicks(fb.formula_input, value)
    QTest.keyClick(fb.formula_input, Qt.Key.Key_Return)
    h.pump(1)


def run_suite(out_dir: Path, keep_files: bool = True) -> SuiteReport:
    out_dir.mkdir(parents=True, exist_ok=True)
    xlsx_path = out_dir / "action_suite.xlsx"
    sample_png = out_dir / "sample_ledger.png"
    sample_png.write_bytes(make_sample_png_bytes(140, 90))

    with ActionSuiteHarness("xlsx", xlsx_path) as h:
        win = LedgerWindow()
        h.attach_window(win)
        win.resize(1280, 820)
        win.show()
        h.pump(3)
        sv = win.spreadsheet_view
        wb = win.workbook

        # 1. Multi-sheet authoring, data types, formulas, AutoSum, Name, Evaluate, Undo/Redo
        def step_authoring_formulas() -> str:
            wb.rename_sheet(0, "Sales")
            wb.add_sheet("Summary")
            wb.add_sheet("Analysis")
            wb.set_active_sheet_index(0)
            h.pump(1)

            rows = [
                ("A1", "Category"),
                ("B1", "Region"),
                ("C1", "Qty"),
                ("D1", "Price"),
                ("E1", "Total"),
                ("A2", "Alpha"),
                ("B2", "North"),
                ("C2", "10"),
                ("D2", "15.5"),
                ("E2", "=C2*D2"),
                ("A3", "Beta"),
                ("B3", "South"),
                ("C3", "5"),
                ("D3", "20"),
                ("E3", "=C3*D3"),
                ("A4", "Alpha"),
                ("B4", "East"),
                ("C4", "8"),
                ("D4", "12.5"),
                ("E4", "=C4*D4"),
                ("A5", "Gamma"),
                ("B5", "North"),
                ("C5", "12"),
                ("D5", "10"),
                ("E5", "=C5*D5"),
            ]
            for ref, val in rows:
                _enter_cell(h, win, ref, val)

            _enter_cell(h, win, "A6", "Grand Total")
            _select_range(win, 5, 4)  # E6
            # AutoSum proposes its formula in the editor; Enter confirms it.
            h.trigger(win, "autoSum")
            win.spreadsheet_view.editor_controller.commit()
            h.trigger(win, "autoSum_sum")
            win.spreadsheet_view.editor_controller.commit()

            _enter_cell(h, win, "C7", "=AVERAGE(C2:C5)")
            _enter_cell(h, win, "D7", '=COUNTIF(A2:A5,"Alpha")')
            _enter_cell(h, win, "E7", '=IF(E6>400,"High","Low")')
            _enter_cell(h, win, "F2", "=UPPER(A2)")

            # AutoSum variants on F3..F6
            _select_range(win, 2, 5)
            for aid in ("autoSum_average", "autoSum_count", "autoSum_max", "autoSum_min"):
                h.trigger(win, aid)
                win.spreadsheet_view.editor_controller.commit()

            # Function wizard & Evaluate formula
            _select_range(win, 7, 4)  # E8
            with h.patch_dialog(InsertFunctionDialog):
                # Excel will not keep "=SUM()" (too few arguments), so give it a range.
                with h.patch_dialog(
                    FunctionArgumentsDialog,
                    lambda d: d.arg_rows[0][1].setText("E2:E7") if d.arg_rows else None,
                ):
                    h.trigger(win, "insert_function")
            _select_range(win, 1, 4)  # E2 (=C2*D2)
            with h.patch_dialog(EvaluateFormulaDialog):
                h.trigger(win, "evaluateFormula")

            # Define Name
            _select_range(win, 1, 4, 4, 4)  # E2:E5
            from atboffice.modules.spreadsheet.dialogs.name_manager_dialog import (
                NameManagerDialog,
            )

            def _name_it(dlg: NameManagerDialog) -> None:
                dlg.edit_name.setText("SalesTotals")
                dlg.add_or_update()

            with h.patch_dialog(NameManagerDialog, _name_it):
                h.trigger(win, "defineName")

            # Cross-sheet formula in Summary
            wb.set_active_sheet_index(1)
            h.pump(1)
            _enter_cell(h, win, "A1", "Total Sales")
            _enter_cell(h, win, "B1", "=Sales!E6")
            assert float(wb.sheets[1].get_cell_value(0, 1)) == 475.0, (
                f"Expected 475.0, got {wb.sheets[1].get_cell_value(0, 1)}"
            )

            # Undo / Redo check
            wb.set_active_sheet_index(0)
            _enter_cell(h, win, "G1", "TempUndo")
            assert sv.model.get_cell_value(0, 6) == "TempUndo"
            h.trigger(win, "undo")
            assert sv.model.get_cell_value(0, 6) in (None, "")
            h.trigger(win, "redo")
            assert sv.model.get_cell_value(0, 6) == "TempUndo"
            _select_range(win, 0, 6)
            h.trigger(win, "clearAll")
            return f"E6={sv.model.get_cell_value(5, 4)}, sheets={[s.name for s in wb.sheets]}"

        h.run_step(
            "Multi-sheet authoring, formulas, AutoSum, DefineName, Undo/Redo",
            "authoring",
            step_authoring_formulas,
            [
                "autoSum",
                "autoSum_sum",
                "autoSum_average",
                "autoSum_count",
                "autoSum_max",
                "autoSum_min",
                "insert_function",
                "evaluateFormula",
                "defineName",
                "undo",
                "redo",
                "clearAll",
            ],
        )

        # 2. Formatting, styles, borders, number formats, conditional formatting, painter, clear*
        def step_formatting() -> str:
            wb.set_active_sheet_index(0)
            _select_range(win, 0, 0, 0, 4)  # A1:E1 header
            h.trigger(win, "bold")
            h.trigger(win, "italic")
            h.trigger(win, "underline")
            h.trigger(win, "alignCenter")
            h.trigger(win, "border_all")
            h.trigger(win, "border_color_blue")

            _select_range(win, 1, 3, 4, 4)  # D2:E5 prices & totals
            h.trigger(win, "currencyStyle")
            h.trigger(win, "incDecimal")
            h.trigger(win, "decDecimal")
            _select_range(win, 5, 4)  # E6
            h.trigger(win, "commaStyle")
            _select_range(win, 6, 2)  # C7
            h.trigger(win, "percentStyle")
            _select_range(win, 1, 0)
            h.trigger(win, "alignLeft")
            h.trigger(win, "alignRight")
            h.trigger(win, "incIndent")
            h.trigger(win, "decIndent")

            # Merge & Center on title banner A9:E9
            _enter_cell(h, win, "A9", "Merged Banner")
            _select_range(win, 8, 0, 8, 4)
            h.trigger(win, "mergeCenter")
            assert len(sv.model.merges) >= 1

            # Borders presets & FormatCellsDialog
            _select_range(win, 1, 0, 4, 4)
            for bcmd in (
                "border_thick_box",
                "border_bottom_double",
                "border_top",
                "border_left",
                "border_right",
                "border_bottom",
                "bordersApply",
                "bordersPalette",
                "borderOutline",
                "borderThickOutline",
                "border_pal_all",
                "border_pal_outside",
                "border_pal_thick",
                "border_pal_top",
                "border_pal_bottom",
                "border_color_black",
                "border_color_red",
                "border_color_gray",
                "border_color_auto",
            ):
                h.trigger(win, bcmd)

            _select_range(win, 1, 4)
            with h.patch_dialog(FormatCellsDialog):
                h.trigger(win, "format_cells")
            with h.patch_dialog(FormatCellsDialog):
                h.trigger(win, "format_font")
            with h.patch_dialog(FormatCellsDialog):
                h.trigger(win, "format_borders")

            # AutoFormat & Conditional Formatting
            _select_range(win, 0, 0, 4, 4)
            with h.patch_input_dialog():
                h.trigger(win, "autoFormat")

            _select_range(win, 1, 4, 4, 4)
            with h.patch_dialog(
                ConditionalFormatDialog,
                lambda d: (
                    # The default condition is "between", which needs both bounds.
                    (d.rows[0].edit_val1.setText("100"), d.rows[0].edit_val2.setText("500"))
                    if d.rows and hasattr(d.rows[0], "edit_val2")
                    else None
                ),
            ):
                h.trigger(win, "condFormat")

            # Format Painter + Clear scratch
            _select_range(win, 0, 0)
            h.trigger(win, "formatPainter")
            _select_range(win, 9, 0)
            _enter_cell(h, win, "H1", "ScratchFmt")
            _select_range(win, 0, 7)
            h.trigger(win, "bold")
            h.trigger(win, "clearFormats")
            h.trigger(win, "clearContents")
            return f"merges={len(sv.model.merges)}, cfs={len(sv.model.conditional_formats)}"

        h.run_step(
            "Formatting, number styles, merge, borders, autoformat, conditional format",
            "formatting",
            step_formatting,
            [
                "bold",
                "italic",
                "underline",
                "alignLeft",
                "alignCenter",
                "alignRight",
                "incIndent",
                "decIndent",
                "mergeCenter",
                "currencyStyle",
                "percentStyle",
                "commaStyle",
                "incDecimal",
                "decDecimal",
                "border_all",
                "borderOutline",
                "border_thick_box",
                "border_bottom_double",
                "border_top",
                "border_left",
                "border_right",
                "border_bottom",
                "border_color_blue",
                "format_cells",
                "format_font",
                "format_borders",
                "autoFormat",
                "condFormat",
                "formatPainter",
                "clearFormats",
                "clearContents",
            ],
        )

        # 3. Rows, Columns, Outlines, Freeze/Split, Page Breaks, Views, Page Setup, Header/Footer
        def step_structure_and_views() -> str:
            wb.set_active_sheet_index(0)
            # Insert/delete scratch row & column
            _select_range(win, 10, 0)
            h.trigger(win, "insertRows")
            h.trigger(win, "deleteRows")
            _select_range(win, 0, 8)
            h.trigger(win, "insertCols")
            h.trigger(win, "deleteCols")

            # Outline Group on rows 2..3 (indices 1..2)
            _select_range(win, 1, 0, 2, 4)
            with h.patch_input_dialog(item_value="行"):
                h.trigger(win, "outlineGroup")
            h.trigger(win, "outlineHideDetail")
            h.trigger(win, "outlineShowDetail")

            # Window Split / Freeze at B2
            _select_range(win, 1, 1)
            h.trigger(win, "windowSplit")
            sv.model.freeze_rows = 1
            sv.model.freeze_cols = 1
            sv.model.dirty = True

            # Page break at row 5
            _select_range(win, 4, 0)
            h.trigger(win, "insert_page_break")

            # Views & zoom
            h.trigger(win, "view_page_break")
            h.trigger(win, "view_normal")
            h.trigger(win, "zoom_in")
            h.trigger(win, "zoom_out")
            h.trigger(win, "zoom_reset")
            h.trigger(win, "view_fullscreen")
            h.trigger(win, "view_fullscreen")

            with h.patch_dialog(LedgerPageSetupDialog):
                h.trigger(win, "pageSetup")
            with h.patch_dialog(
                HeaderFooterDialog,
                lambda d: (
                    d.edit_header.setText("Action Suite Sheet"),
                    d.edit_footer.setText("Page &[页码]"),
                ),
            ):
                h.trigger(win, "headerFooter")
            return (
                f"row_breaks={sv.model.view_state.row_breaks}, "
                f"freeze=({sv.model.freeze_rows},{sv.model.freeze_cols})"
            )

        h.run_step(
            "Rows/cols, outline grouping, split/freeze, page breaks, views, page setup",
            "structure",
            step_structure_and_views,
            [
                "insertRows",
                "deleteRows",
                "insertCols",
                "deleteCols",
                "outlineGroup",
                "outlineHideDetail",
                "outlineShowDetail",
                "windowSplit",
                "insert_page_break",
                "view_page_break",
                "view_normal",
                "zoom_in",
                "zoom_out",
                "zoom_reset",
                "view_fullscreen",
                "pageSetup",
                "headerFooter",
            ],
        )

        # 4. Data Tools: Sort, Filter, Validation, TextToColumns, Subtotals, Pivot, GoalSeek
        def step_data_tools() -> str:
            wb.set_active_sheet_index(0)
            # Sort Asc / Desc / Dialog on A1:E5
            _select_range(win, 0, 0, 4, 4)
            h.trigger(win, "sortAsc")
            h.trigger(win, "sortDesc")
            with h.patch_dialog(SortDialog):
                h.trigger(win, "sortDlg")

            # AutoFilter
            _select_range(win, 0, 0, 4, 4)
            h.trigger(win, "autoFilter")
            h.trigger(win, "showAllFilter")

            # Data Validation + Circle Invalid + Clear Circles
            _select_range(win, 1, 2, 4, 2)  # C2:C5
            with h.patch_dialog(DataValidationDialog):
                h.trigger(win, "data_validation")
            with h.expect_message_box(QMessageBox.StandardButton.Ok):
                h.trigger(win, "circleInvalid")
            h.trigger(win, "clearCircles")

            # TextToColumns on scratch column J1:J2
            _enter_cell(h, win, "J1", "x,y")
            _enter_cell(h, win, "J2", "1,2")
            _select_range(win, 0, 9, 1, 9)
            with h.patch_dialog(TextToColumnsWizard):
                h.trigger(win, "textToColumns")

            # Pivot table onto new sheet
            _select_range(win, 0, 0, 4, 4)
            with h.patch_dialog(PivotTableWizardDialog):
                h.trigger(win, "data_pivottable")

            # Goal Seek on Summary!B1 -> Analysis scratch
            wb.set_active_sheet_index(2)  # Analysis
            wb.rename_sheet(2, "Analysis")
            _enter_cell(h, win, "A1", "InputX")
            _enter_cell(h, win, "B1", "5")
            _enter_cell(h, win, "A2", "TargetY")
            _enter_cell(h, win, "B2", "=B1*2+10")
            _select_range(win, 1, 1)
            with h.patch_dialog(
                GoalSeekDialog,
                lambda d: (
                    d.edit_target_cell.setText("B2"),
                    d.edit_goal_value.setText("50"),
                    d.edit_changing_cell.setText("B1"),
                ),
            ):
                h.trigger(win, "tools_goal_seek")
            return f"sheets_after_pivot={len(wb.sheets)}"

        h.run_step(
            "Sort, AutoFilter, Data Validation, TextToColumns, PivotTable, GoalSeek",
            "data_tools",
            step_data_tools,
            [
                "sortAsc",
                "sortDesc",
                "sortDlg",
                "autoFilter",
                "showAllFilter",
                "data_validation",
                "circleInvalid",
                "clearCircles",
                "textToColumns",
                "data_pivottable",
                "tools_goal_seek",
            ],
        )

        # 5. Comments, Hyperlinks, Auditing, Protection
        def step_comments_auditing_protection() -> str:
            wb.set_active_sheet_index(0)
            _select_range(win, 0, 0)
            with h.patch_dialog(
                CommentDialog,
                lambda d: d.edit_text.setPlainText("Sales table header comment"),
            ):
                h.trigger(win, "insertComment")
            _select_range(win, 0, 1)
            with h.patch_dialog(
                CommentDialog, lambda d: d.edit_text.setPlainText("Scratch comment")
            ):
                h.trigger(win, "rev_insertComment")
            h.trigger(win, "deleteComment")
            _select_range(win, 0, 0)
            h.trigger(win, "showHideComment")
            h.trigger(win, "showComments")
            h.trigger(win, "showComments")

            # Hyperlink & Symbol
            _select_range(win, 9, 1)  # B10
            with h.patch_dialog(
                HyperlinkDialog,
                lambda d: (
                    d.edit_text.setText("Project Site"),
                    d.edit_addr.setText("https://example.org/ledger"),
                ),
            ):
                h.trigger(win, "hyperlink")
            _select_range(win, 9, 2)  # C10
            with h.patch_dialog(SymbolDialog):
                h.trigger(win, "insert_symbol")

            # Auditing arrows & watch window
            _select_range(win, 1, 4)  # E2
            h.trigger(win, "tracePrecedents")
            h.trigger(win, "traceDependents")
            h.trigger(win, "removeArrows")
            with h.expect_message_box(QMessageBox.StandardButton.Ok):
                h.trigger(win, "traceError")
            h.trigger(win, "watchWindow")

            # Protect Analysis sheet and Workbook
            wb.set_active_sheet_index(2)
            h.pump(1)
            with h.patch_dialog(
                ProtectSheetDialog,
                lambda d: (d.check_protect_contents.setChecked(True), d._on_ok()),
            ):
                h.trigger(win, "protectSheet")
            with h.patch_dialog(
                ProtectWorkbookDialog,
                lambda d: (d.chk_structure.setChecked(True), d._on_ok()),
            ):
                h.trigger(win, "protectWorkbook")
            wb.set_active_sheet_index(0)
            h.pump(1)
            return f"comments={len(sv.model.comments)}, links={len(sv.model.links)}"

        h.run_step(
            "Comments, hyperlinks, symbol, auditing arrows, watch window, protection",
            "auditing_protection",
            step_comments_auditing_protection,
            [
                "insertComment",
                "rev_insertComment",
                "deleteComment",
                "showHideComment",
                "showComments",
                "hyperlink",
                "insert_symbol",
                "tracePrecedents",
                "traceDependents",
                "removeArrows",
                "traceError",
                "watchWindow",
                "protectSheet",
                "protectWorkbook",
            ],
        )

        # 6. Charts, Shapes, TextBoxes, Pictures, WordArt, ClipArt
        def step_charts_and_drawings() -> str:
            wb.set_active_sheet_index(0)
            _select_range(win, 0, 0, 4, 4)
            with h.patch_dialog(ChartWizardDialog, lambda d: d.btn_finish.click()):
                h.trigger(win, "insertChart")
            charts = [d for d in sv.model.drawings if getattr(d, "kind", "") == "chart"]
            assert len(charts) >= 1, "Chart was not created"
            sv.object_layer.select_object(charts[-1])
            h.pump(1)
            for ctype in (
                "chart_type_bar",
                "chart_type_line",
                "chart_type_pie",
                "chart_type_area",
                "chart_type_scatter",
                "chart_type_radar",
                "chart_type_column",
            ):
                h.trigger(win, ctype)

            h.trigger(win, "insertShape")
            h.trigger(win, "insertTextBox")
            with h.patch_file_dialog(sample_png):
                h.trigger(win, "insertPicture")
            with h.patch_dialog(WordArtGalleryDialog):
                with h.patch_dialog(WordArtTextDialog):
                    h.trigger(win, "insert_wordart")
            with h.patch_dialog(ClipartDialog):
                h.trigger(win, "insert_clipart")

            if sv.model.drawings:
                sv.object_layer.select_object(sv.model.drawings[-1])
                h.pump(1)
                h.trigger(win, "bringToFront")
                h.trigger(win, "sendToBack")
                with h.patch_dialog(FormatObjectDialog):
                    h.trigger(win, "formatObject")
            return f"drawings={len(sv.model.drawings)}"

        h.run_step(
            "Charts, shapes, textboxes, pictures, WordArt, ClipArt, z-order",
            "objects",
            step_charts_and_drawings,
            [
                "insertChart",
                "chart_type_bar",
                "chart_type_line",
                "chart_type_pie",
                "chart_type_area",
                "chart_type_scatter",
                "chart_type_radar",
                "chart_type_column",
                "insertShape",
                "insertTextBox",
                "insertPicture",
                "insert_wordart",
                "insert_clipart",
                "bringToFront",
                "sendToBack",
                "formatObject",
            ],
        )

        # 7. Clipboard, Search, Spelling, Research, Properties, Options
        def step_clipboard_and_tools() -> str:
            wb.set_active_sheet_index(0)
            _select_range(win, 1, 0)
            h.trigger(win, "copy")
            _select_range(win, 12, 0)
            h.trigger(win, "paste")
            _select_range(win, 12, 0)
            h.trigger(win, "cut")
            _select_range(win, 12, 1)
            with h.patch_dialog(PasteSpecialDialog):
                h.trigger(win, "pasteSpecial")
            h.trigger(win, "selectAll")

            h.trigger(win, "find")
            h.trigger(win, "replace")
            if win._find_replace_dialog is not None:
                win._find_replace_dialog.hide()

            with h.expect_message_box(QMessageBox.StandardButton.Ok):
                with h.patch_dialog(SheetSpellingDialog):
                    h.trigger(win, "spelling")
            h.trigger(win, "research")
            h.trigger(win, "thesaurus")
            with h.patch_dialog(LedgerOptionsDialog):
                h.trigger(win, "tools_options")
            with h.patch_dialog(DocumentPropertiesDialog):
                h.trigger(win, "properties")
            return "Clipboard, search, spelling, research, options, properties exercised"

        h.run_step(
            "Clipboard, paste special, search, spelling, research, options, properties",
            "tools",
            step_clipboard_and_tools,
            [
                "copy",
                "paste",
                "cut",
                "pasteSpecial",
                "selectAll",
                "find",
                "replace",
                "spelling",
                "research",
                "thesaurus",
                "tools_options",
                "properties",
            ],
        )

        # 8. Save .xlsx and reopen in fresh LedgerWindow
        sales_sheet = wb.sheets[0]
        pre_sheets = [s.name for s in wb.sheets]
        pre_drawings = len(sales_sheet.drawings)
        pre_merges = len(sales_sheet.merges)
        pre_cfs = len(sales_sheet.conditional_formats)
        pre_dvs = len(sales_sheet.data_validations)
        pre_comments = len(sales_sheet.comments)
        pre_links = len(sales_sheet.links)

        def step_save() -> str:
            with h.patch_file_dialog(xlsx_path):
                h.trigger(win, "save_as")
            assert xlsx_path.exists() and xlsx_path.stat().st_size > 0
            with zipfile.ZipFile(xlsx_path) as zf:
                names = set(zf.namelist())
                assert "xl/workbook.xml" in names, f"Missing xl/workbook.xml in {names}"
            return f"Saved {xlsx_path.stat().st_size} bytes"

        h.run_step("Save .xlsx via ActionRegistry", "save", step_save, ["save_as"])
        report = h.build_report(win, NON_APPLICABLE_LEDGER_ACTIONS)
        win.set_modified(False)
        win.close()
        h.pump(2)

        win2 = LedgerWindow()
        h.attach_window(win2)
        assert win2.do_open(xlsx_path), f"Failed to reopen {xlsx_path}"
        wb2 = win2.workbook
        s2 = wb2.sheets[0]

        def rt_check_sheets_formulas() -> str:
            names2 = [s.name for s in wb2.sheets]
            assert names2 == pre_sheets, f"Sheet names mismatch: {names2} != {pre_sheets}"
            assert s2.get_cell(5, 4) is not None and s2.get_cell(5, 4).formula, "Formula in E6 lost"
            assert (
                wb2.sheets[1].get_cell(0, 1) is not None and wb2.sheets[1].get_cell(0, 1).formula
            ), "Cross-sheet formula in Summary!B1 lost"
            assert "SalesTotals" in (wb2.extra.get("defined_names") or {}), (
                "Defined name SalesTotals lost"
            )
            return f"sheets={names2}"

        def rt_check_formatting_structure() -> str:
            assert len(s2.merges) >= pre_merges, f"Merges lost: {len(s2.merges)} < {pre_merges}"
            assert len(s2.conditional_formats) >= pre_cfs, (
                f"Conditional formats lost: {len(s2.conditional_formats)} < {pre_cfs}"
            )
            assert len(s2.data_validations) >= pre_dvs, (
                f"Data validations lost: {len(s2.data_validations)} < {pre_dvs}"
            )
            assert s2.freeze_rows > 0 or s2.freeze_cols > 0, (
                f"Freeze/split panes lost: ({s2.freeze_rows}, {s2.freeze_cols})"
            )
            assert len(s2.view_state.row_breaks) >= 1, "Row page breaks lost"
            assert any((s2.extra.get("outline_rows") or {}).values()), (
                f"Row outline levels lost: {s2.extra.get('outline_rows')}"
            )
            assert s2.auto_filter is not None, "AutoFilter lost in round-trip"
            return "Merges, CF, DV, freeze, page breaks, outline, autofilter survived"

        def rt_check_comments_links_protection() -> str:
            assert len(s2.comments) >= pre_comments, (
                f"Comments lost: {len(s2.comments)} < {pre_comments}"
            )
            assert len(s2.links) >= pre_links, f"Hyperlinks lost: {len(s2.links)} < {pre_links}"
            analysis2 = wb2.sheets[2]
            prot = analysis2.protection or {}
            assert prot.get("sheet") == "1" and prot.get("enabled") is True, (
                f"Sheet protection lost: {analysis2.protection}"
            )
            wb_prot = wb2.extra.get("protection") or {}
            assert wb_prot.get("lockStructure") == "1", f"Workbook protection lost: {wb_prot}"
            return "Comments, hyperlinks, and protection survived"

        def rt_check_drawings_charts() -> str:
            assert len(s2.drawings) >= pre_drawings, (
                f"Drawings lost: {len(s2.drawings)} < {pre_drawings}"
            )
            return f"drawings={len(s2.drawings)}"

        h.run_roundtrip_check(
            "Sheets, formulas, cross-sheet refs, defined names", rt_check_sheets_formulas
        )
        h.run_roundtrip_check(
            "Merges, CF, DV, freeze, breaks, outline, autofilter", rt_check_formatting_structure
        )
        h.run_roundtrip_check(
            "Comments, hyperlinks, sheet/workbook protection",
            rt_check_comments_links_protection,
        )
        h.run_roundtrip_check("Charts, shapes, pictures, WordArt", rt_check_drawings_charts)

        win2.set_modified(False)
        win2.close()
        h.pump(1)

    if not keep_files and xlsx_path.exists():
        xlsx_path.unlink()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Ledger (.xlsx) action suite")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(tempfile.mkdtemp(prefix="atboffice-xlsx-suite-")),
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
