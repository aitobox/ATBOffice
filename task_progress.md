# Epic #1312: Excel vs. Ledger, Round 20

**Branch:** `agent/epic-1312-excel-r20-parity` (base `main@9e21ab7`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. The workbooks they name are in `tests/docs/excel/craft`.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1313 | ends of a three-colour scale on ties | done |
| 2 | #1314 | 3-D bars and columns on a date axis | done |
| 3 | #1315 | fill and opacity of single 3-D bars | done |
| 4 | #1316 | bold headers of PivotStyleLight16 | not done: the pictures show the opposite |

Notes:
- #1313: a range of equal values is painted in the last colour, by the order the issue gives. No
  picture shows it. Thresholds out of order are read as before.
- #1314: bridged months and blank points get no box in any 3-D view. The labels follow the format in the
  file (`m/d/yy`); Excel's picture has four-digit years from the regional settings of that PC.
- #1315: opacity is kept as `#AARRGGBB` in `point_colors`. Pie slices are still painted solid.
- #1316: in the attached Excel picture, "sszeg" in the header "Összeg" has the same pixels as in the bold
  grand total "Végösszeg", and body text is thinner. The header is bold in Excel, as in Ledger now.
