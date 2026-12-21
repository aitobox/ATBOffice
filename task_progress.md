# Epic #736 — Excel (EXCEL.EXE) vs. Ledger Parity & Save-Compatibility

**Branch:** `agent/epic-736-excel-craft-diff`  ·  **Base:** `main@158a454` (rebased after #766)

| # | Subtask | Issue | Depends on | Status |
|---|---|---|---|---|
| 1 | fix(ledger/io): ActiveX VML, Strict OOXML, edit-reopen corruption | #737 | — | done |
| 2 | fix(ledger/io): keep pivotCacheDefinition on save | #738 | #737 | done: caches no PivotTable uses are kept (rels + workbook pivotCaches + part) |
| 3 | fix(ledger/controls): render ActiveX controls | #739 | — | done: ActiveX toggle, list, combo, scroll, spin, slider, frame, image; captions from the binary stream |
| 4 | feat(ledger/io): .xltm templates | #740 | — | done: .xltm opens and saves with vbaProject.bin and the macro template type; .xltx keeps the template type |
| 5 | fix(ledger/ui): English labels, font combo default | #741 | — | done: Review, Format, Conditional Formatting; Ribbon groups Cells, Styles, Editing; Ribbon font/size combos follow the cell |
| 6 | feat(ledger/ribbon): P0 MISSING Ribbon/Backstage controls | #742 | #741 | partial: Orientation, Cell Styles, Table, Print Titles, Recently Used, Arrange All, View Side by Side, Synchronous Scrolling, Reset Window Position, Switch Windows. Not done: Background, Custom Views, Ruler, New Window, Save Workspace, Save & Send backstage, contextual tab quick wins |
| 7 | fix(ledger/grid): distributed alignment, text overflow | #743 | — | done: fill repeats the text across the cell; distributed spreads words across the cell (single line) |
| 8 | fix(ledger/scaling): row/col DPI scaling, shape label wrap | #744 | — | done: merged cells no longer grow rows; Calibri MDW 7px; shape labels keep wrap="none" |
| 9 | fix(ledger/view): Page Layout, Odd Footer, PBP watermark | #745 | — | done: full-size pages, first/even headers and footers, empty-header prompt, topLeftCell keeps margins, watermark sized to the page. poi__45540_form_Header had no attached fixture |
| 10 | fix(ledger/viewport): topLeftCell, bold numeric clipping | #746 | — | partial: padded bold numbers narrowed to fit. The opening scroll still reveals the active cell (Excel does so for 49156 and coffeeSalesProject); stress020 opens at A1 in Excel, which stays different |
| 11 | fix(ledger/objects): slicers, fills, 3D bars, multi-level labels | #747 | — | partial: slicer buttons/styles/clear-filter icon, table slicers, 00RRGGBB palette fills, bar category order, multi-level year labels. 3-D bars stay oblique (no perspective); 5ba20 colour mismatch not reproduced without its Excel image; 5c39bbfe had no fixture |
| 12 | fix(ledger/calc): nested IF/VLOOKUP array constants | #748 | — | done: unquoted CJK sheet names parse; array IF; approximate lookups skip other types. 5b7ae: 0 unparseable, all values match the cached ones |
| 13 | fix(ledger/tables): table/pivot styles, filter icons, dates | #749 | — | partial: hiddenButton, funnel on filtered columns, total row menu, pivot header buttons only on captions. Not done: locale short dates (numFmt 14 follows the OS in Excel), PivotStyleLight banding, sort-arrow icons, cell-level red text over header, outer-only border |
| 14 | fix(ledger/polish): font fallback, WordArt, UIA roles, scorer alias | #750 | — | partial: serif/mono substitutes kept in fallback lists, Ribbon tabs are PageTab with ids, 底纹 matches 填充颜色. Not done: WordArt gradient/outline, glow, title shadow and underline |

Rules: one branch, one PR; issue-scoped commits; no per-subtask PR.
