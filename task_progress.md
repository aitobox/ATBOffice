# Epic #1378: Word vs. Quire R21 remediation

**Branch:** `agent/epic-1378-word-craft-diff-r21` (base `main@bc1220f`), one pull request for all subtasks.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1379 | pictures in the shapes of a SmartArt drawing | done |
| 2 | #1380 | wrapped category labels of charts | done |
| 3 | #1381 | SmartArt layout `hProcess11` | done |
| 4 | #1382 | grid of an autofit table wider than its `w:tblW` | done |

Notes:
- Word is not available here, so nothing was reopened in it. Places are compared with the pictures
  attached to the issues.
- #1379: `fdo78284` also needs `a:fillRect`, and two pictures of `fdo74792` are WMF files. The
  drawing part of `fdo66474` is an orphan (no `dgm:relIds` leads to it), so it shows no diagram.
- #1380: only labels wider than their slot change. They take at most 30% of the chart area, in
  whole lines; charts with rows of category groups keep their labels as they were.
- #1381: the colours of the dots in `fdo79822` are set on the shapes themselves (`dgm:spPr`), and
  the labels have widths of their own (`custScaleX`); both are read. Ledger shows the layout too.
  The inner shadow of the dots is not painted: Quire paints none for any shape.
- #1382: a grid that does not fit its container is scaled as before. Table Properties now scales the
  columns itself, as a smaller preferred width would otherwise have no effect on an autofit table.
