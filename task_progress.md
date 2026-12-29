# Epic #1210: Excel vs. Ledger, Round 16

**Branch:** `agent/epic-1210-excel-craft-diff-r16` (base `main@ccbe9ed`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `EXCEL.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1218 | blank chart points stay blank; date axis | done |
| 2 | #1219 | crowded and multi-level category labels stay in the chart | open |
| 3 | #1220 | value and colours of ActiveX controls from their binary part | open |
| 4 | #1221 | merged cells across pages in Page Layout | open |

Notes:
- #1218: a blank is `nan` in `SeriesData.vals`, `None` in the chart's dictionary, and never
  reaches a renderer: `with_gaps` gives them 0 and names the points not to draw. A date axis
  is laid out for painting only (`on_date_axis`). Blank cells of a chart made from a range are
  gaps too. Without `c:dispBlanksAs` a chart leaves gaps, as the issue asks.
