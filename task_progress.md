# Excel craft-diff follow-ups (#768–#772)

**Branch:** `agent/craft-diff-leftovers-768-772`  ·  **Base:** `main@0277f0d`

Follow-ups from Epic #736 (merged in #767). One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #769 | Opening scroll vs. active cell | done: the active cell is kept in view only when Excel's saved window (`workbookView windowWidth/Height`) showed it from A1, so stress020 opens at A1 while 49156 and coffeeSalesProject still show theirs |
| #768 | Ribbon and Backstage controls | done: Background (`ledger.sheet.background`, `<picture>` round trip), Custom Views (`ledger.view.*`, `customWorkbookViews`/`customSheetViews` round trip), Ruler (horizontal, Page Layout view), New Window (shared workbook and undo, `:1`/`:2` titles), Save Workspace (`.atbw`), Save & Send, contextual quick wins. Vertical ruler not added |
| #770 | 3-D bar perspective | partial: perspective (`rAngAx` off) converges walls, gridlines and boxes toward a vanishing point; Excel also rotates the whole plot by rotX/rotY, which is not done. 5ba20 fill and 5c39bbfe still need the Excel reference image / fixture |
| #771 | Tables and PivotTables | done: system short date for built-in formats 14/22, PivotStyleLight stripes and subheadings, sort arrows, first/last header and total cells, Light 8-14 outline only |
| #772 | DrawingML text effects | done: WordArt gradient/picture fill, outline, shadow, glow; group glow; chart title shadow and underline (title fixtures were not attached; built from the spec) |

Live `EXCEL.EXE` gates cannot run on Linux CI.
