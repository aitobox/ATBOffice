# Epic #900: Excel vs Ledger R4 parity (#901–#906)

**Branch:** `agent/epic-900-excel-craft-diff-r4` (base `main@9338f42a`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #901 | Comment boxes and rich text | done: untouched comments keep their markup; new notes sit beside their cell |
| #902 | PivotStyleLight15-28 | done: accent text, thin lines, no shading without stripes; header text stays in its cell |
| #903 | Page Layout pages | done: gutters between pages, blank pages dimmed, theme tokens |
| #904 | Column widths, slicers, scroll | done: widths follow the display scaling; slicer items use `numFmtId` |
| #905 | Ribbon controls | nine of ten practical controls done; Insert Object is not |
| #906 | Round 5 scenarios | done: five scenarios; changed notes, runs or validation rules fail a scenario |

Worth knowing:

- #904: the reference captures were taken in Excel at 200% display scaling, where a digit of Arial 10,
  Calibri 11 and SimSun 11 is 7.5px wide. At 100% it is 7px or 8px, as before. Ledger now takes the scale
  of its screen when a workbook is read. `scripts/office_diff/capture.py` draws offscreen, so it takes the
  scale of the reference screen; `ATB_REFERENCE_SCALE` sets it by hand.
- #905: tracked changes last while the workbook is open and are not saved. Theme effects show in Ledger
  after the workbook is reopened.
- #905: Insert Object needs Ledger to show embedded objects first, and its files need a check in Excel.
- #906: the slicer scenario uses a file of the full corpus, which is not in the repository.

Not run here, they need Windows with Office 2010 and craft-anything-cli: live `EXCEL.EXE` reopen,
`paired-actions` with pixel comparison, `core-archives-compare`, the full `ui-audit` score and `mae_sim`.
