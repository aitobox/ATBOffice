# Epic #1180: Excel vs. Ledger, Round 14

**Branch:** `agent/epic-1180-excel-craft-diff-r14` (base `main@f5689fa`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `EXCEL.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1181 | recalculation freeze with shared ranges | done, see note |
| 2 | #1182 | vertical alignment of the in-cell editor | done |
| 3 | #1183 | row style of new cells, selection without an active cell | open |
| 4 | #1184 | data bar limits by formula, number format of a rule | open |
| 5 | #1185 | value axis on top, number format of data labels | open |
| 6 | #1186 | cropped pictures | open |
| 7 | #1187 | CRUD worker of the office diff | open |

Note on #1181: the graph was half of the freeze. `VLOOKUP` over whole columns read a million
rows for each key it did not find, so large tables are now searched by the cells they hold.
