# Epic #1023: Excel vs. Ledger Round 8

**Branch:** `agent/epic-1023-excel-craft-diff-r8` (base `main@8ac1dad`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #1024 | Incremental recalculation, undo | done: synthetic 30k-formula book, first edit 73.7 s to 19 ms, undo 71 s to 5 ms. The issue's workbooks (from `_agent-assets`), first edit once idle: 49, 18 and 23 ms |
| #1025 | Protected-sheet warning, Ribbon state | done |
| #1026 | Page Layout vertical ruler, Row 19 | done: the ruler measures a page in view; the row draws to its border. Excel's rows in this view are about 0.4 px shorter (printer metrics), not modelled |
| #1027 | 3D bar chart calibration | pending |
| #1028 | Pivot header weight, column widths, Ribbon labels | pending |
