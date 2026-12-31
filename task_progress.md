# Epic #1335: Excel vs. Ledger, Round 21

**Branch:** `agent/epic-1335-excel-r21-parity` (base `main@116a2a1`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. The workbooks they name are in `tests/docs/excel/craft`.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1336 | order of side by side bars and of the legend beside them | done |
| 2 | #1337 | room for large labels past the end of a bar | done |
| 3 | #1338 | closer lines in a legend placed by hand | done |
| 4 | #1339 | names of table columns whose heading is empty | done |
| 5 | #1340 | numbers in the Text format at the left | done |

Notes:
- There is no Excel here. The results were compared with the pictures in the issues.
- #1336: solid bars side by side run upwards too, and error bars follow their bars. No
  picture shows those two. A category axis that runs maxMin, and depth rows, keep their order.
- #1338: the lines go down to 1.05 times the size of the font; longer legends are cut as before.
- #1339: the name is only shown. The cell stays empty for formulas, the formula bar, AutoFit and saving.
- #1340: the field is `CellData.format_code`; `number_format`, which the issue names, does not exist.
- #1316 (Epic #1312) is not part of this: it waits for a decision.
