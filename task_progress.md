# Epic #874: Excel vs Ledger R3 parity (#875–#882)

**Branch:** `agent/epic-874-excel-craft-diff-r3` (base `main@38c1946a`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #875 | Row heights | done: fixed, cached and absent heights are kept apart; exact `ht` text; heights follow moved and sorted rows |
| #876 | Empty criterion cells | done: read as 0 in `COUNTIF`/`SUMIF`/`AVERAGEIF` and their `IFS` forms; `COUNTIF($C:$C,$C6)` takes 2 ms |
| #877 | Workspace past the sheet's end | done: gray `#C0C0C0`, header strip included; 16,000 hidden columns no longer slow a paint |
| #878 | Rich text in shapes | done: runs kept, drawn, saved and preserved while typing |
| #879 | Slicers, chart text, first scroll | done: workbook-defined slicer styles, axis titles, dense labels, line legend keys, Calibri chart text |
| #880 | PivotTable bands and VML lines | done: bands on empty label cells, no gridlines, alternating accents; VML lines drawn |
| #881 | Ribbon controls | done: 15 controls, 8 new `ledger.*` commands and more settings on two existing ones |
| #882 | Large sheets and Round 4 | done: opens in 4 s and saves after an edit in 8 s (was minutes); four Round 4 scenarios |

Where the issue and the attached files differ:

- #877 asks for `#B0B0B0`; the attached Excel 2010 picture shows `#C0C0C0`, which is used.
- #876 asks for bounded whole-column scans; they already were. Only the coercion was wrong.
- #879: `SlicerStyleDark3 2` is a style the workbook defines, not a built-in one. The 3-D bar chart's
  bottom legend was already drawn; a test now covers it.
- #877: 宋体 12pt digits are 8px wide in Excel 2010 (72px for a width of 9), so one older test that
  expected 9px was changed.

`mae_sim` measured here against the Excel pictures attached to the issues (Linux fonts):

| Workbook | Before | After | Target |
|---|---|---|---|
| `5c39bbfe2e07e.xlsx` (#877) | 0.721 | 0.876 | 0.88 |
| `5c23413c29442.xlsx` (#878) | 0.894 | 0.896 | 0.92 |
| `supplemental__coffeeSalesProject.xlsx` (#879) | 0.868 | 0.897 | 0.90 |
| `openxml-sdk__RelationalPivotA4.xlsx` (#880) | 0.900 | 0.905 | 0.93 |

The rest of the difference is the row and column pitch of the reference machine and its fonts.

Found on the way and fixed: tables of a file kept their old range after rows were inserted above them;
deleting a sheet's last comment dropped its VML lines; hidden rows were saved with a height of 0; axis
titles set in Ledger were neither drawn nor saved; drawings were missing until the first resize.

Not run here, they need Windows with Office 2010 and craft-anything-cli: live `EXCEL.EXE` reopen,
`paired-actions`, `ui-audit`, `core-archives-compare`, `corpus-sweep` and the 0.95 similarity of #875.
