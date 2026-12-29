# Epic #1231: Excel vs. Ledger, Round 17

**Branch:** `agent/epic-1231-excel-craft-diff-r17` (base `main@c2fd1f8`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `EXCEL.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1232 | data bars of negative numbers, zero axis | done |
| 2 | #1233 | all rings of a doughnut chart | done |
| 3 | #1234 | fill and border of chart titles and legends | done |
| 4 | #1235 | alignment of check box and option button captions | done |
| 5 | #1236 | shapes drawn on a chart (`c:userShapes`) | done |

Notes:
- #1232: a rule without the Excel 2010 extension keeps its bars, as in Excel 2007.
- #1233: `c:explosion` pulls only the outermost ring apart. The issue asks for it per series, but
  the Excel picture attached to it shows the inner ring whole although it states 25%.
- #1235: a caption is centred in the whole control, as Excel does, unless it would touch the box.
- #1236: only a pie or doughnut that has shapes drawn on it is laid out by the
  `c:manualLayout` of its plot area, so that the arrows point at it. Pictures on a chart and
  the shadows and bevels of the sample are not shown.
