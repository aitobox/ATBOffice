# Epic #1210: Excel vs. Ledger, Round 16

**Branch:** `agent/epic-1210-excel-craft-diff-r16` (base `main@ccbe9ed`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `EXCEL.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1218 | blank chart points stay blank; date axis | done |
| 2 | #1219 | crowded and multi-level category labels stay in the chart | done |
| 3 | #1220 | value and colours of ActiveX controls from their binary part | done |
| 4 | #1221 | merged cells across pages in Page Layout | open |

Notes:
- #1218: a blank is `nan` in `SeriesData.vals`, `None` in the chart's dictionary, and never
  reaches a renderer: `with_gaps` gives them 0 and names the points not to draw. A date axis
  is laid out for painting only (`on_date_axis`). Blank cells of a chart made from a range are
  gaps too. Without `c:dispBlanksAs` a chart leaves gaps, as the issue asks.
- #1219: Excel draws the six levels of the pivot chart over each other. Ledger shows the levels
  that fit, innermost first. Crowded single-level labels read upwards as in Excel; short ones
  (numbers) are thinned as before.
- #1220: system colours are those of Windows 10, as in the screenshot. Only a stated `BackColor`
  is painted; check boxes and option buttons of the VML drawing stay without a fill.
