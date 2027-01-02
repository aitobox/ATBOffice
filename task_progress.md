# Epic #1408: Excel vs. Ledger R23 remediation

**Branch:** `agent/epic-1408-excel-craft-diff-r23` (base `main@d44832e`), one pull request for all subtasks.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1409 | empty chart and axis titles, charts without series | done |
| 2 | #1410 | relative references in defined names | done |
| 3 | #1411 | PivotTables to be calculated on opening | done |

Notes:
- Excel is not available here. Results are compared with the values and pictures in the issues.
- #1409: an axis title without any `c:tx` (`57362.xlsx`) keeps the words "Axis Title", which Office
  shows for it. Only a text that was written and is empty is left out. Charts with several series
  and an empty chart title are unchanged.
- #1410: `G13` and `G14` of the loan workbook also needed `INDEX(G:G, ...)` in column G not to be a
  circular reference, `MATCH` to pass by text over numbers, and `INDEX` of one column to give a value.
- #1411: only tabular reports with one value field and at most one column field are calculated. Other
  forms, OLAP, grouped and calculated fields stay empty as before. Excel's thin lines around the cells
  of a report without a style are not drawn.
