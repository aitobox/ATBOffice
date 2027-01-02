# Epic #1373: Excel vs. Ledger R22 remediation

**Branch:** `agent/epic-1373-excel-craft-diff-r22` (base `main@5e48560`), one pull request for all subtasks.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1374 | best-fit pie labels leave slices too small for their text | done |
| 2 | #1375 | `c:separator` of data labels | done |
| 3 | #1376 | whole percents of a pie add up to 100% | done |

Notes:
- Excel is not available here, so nothing was reopened in it. Places are compared with the picture
  attached to the issues.
- #1374: a label stays on its slice when there is no room beside the pie, clear of the legend.
- #1376: of equal remainders the first slice gets the missing percent, and a stated `0%` format is
  left as it is. The issue says nothing about either.
