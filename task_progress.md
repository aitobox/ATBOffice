# Epic #1287: Excel vs. Ledger, Round 19

**Branch:** `agent/epic-1287-excel-craft-diff-r19` (base `main@4667589`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. The workbooks the tests use are in `tests/docs/excel/craft`.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1288 | underlines of text boxes and their colours | done |
| 2 | #1289 | character spacing of text boxes | done |
| 3 | #1290 | compact PivotTables in PivotStyleLight22 | done |
| 4 | #1291 | filter icons and [-] buttons of PivotTables | done |
| 5 | #1292 | manually placed chart labels | done |

Notes:
- #1288: Lectern and Ledger share the strokes (`drawing/text_underline.py`); Lectern's look is
  unchanged. Text with an underline keeps its runs even when they are all alike, so there is no
  second way to draw it. Weights, dashes and place are measured on Excel's picture.
- #1289: Qt takes letter spacing in pixels, not points, so 10 pt are 13.3 sheet pixels (the issue's
  formula lacks the 96/72); that is also what Excel's picture measures.
- #1290: both samples have the same cell styles, so those are not the cause. The bold text and the
  grey grid are kept to Light 22 in compact form, which Excel's picture shows; the tests of #902
  hold tabular Light 22 to the look of Light 24, and no picture shows it otherwise.
- #1291: the buttons are in `views/filter_glyphs.py`, for lists, tables and PivotTables alike. Row
  fields that share a button in compact form show any filter among them and the order of the first.
  A report filter counts as filtered when the file hides items, not when one item is picked.
- #1292: Excel breaks a moved label at a fifth of the chart's width, less its margins. The sample is
  512 pixels wide in Excel's picture; where columns are narrower its third label is broken as well.
  Labels no one moved, and labels with `wrap="none"`, stay on one line.
