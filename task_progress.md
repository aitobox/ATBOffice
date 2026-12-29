# Epic #1257: Excel vs. Ledger, Round 18

**Branch:** `agent/epic-1257-excel-craft-diff-r18` (base `main@49795c6`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. `EXCEL.EXE` cannot run here, and the storage links of the issues answer with a web page
instead of the workbooks; the copies in `tests/docs/excel` are used, and the two data bar workbooks,
which are not there, are rebuilt in the test.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1258 | pale end of gradient data bars | done |
| 2 | #1259 | table headers beside AutoFilter buttons, narrow faces | done |
| 3 | #1260 | manual layout of chart titles and legends | done |
| 4 | #1261 | prompt on empty pages in Page Layout view | done |
| 5 | #1262 | rounded chart frame, shadows of title and legend | done |

Notes:
- #1258: the attached Excel pictures end at 84-85 % towards white, not at 70-75 % as the issue
  estimates; 85 % is used.
- #1259: wrapped headers and headers several rows high keep their full width, since the button only
  covers their lower corner. The narrow stand-in applies to cells only; slides keep Arial for
  Tw Cen MT, as PowerPoint does (#915).
- #1260: a title or legend placed by hand is painted over the plot, as in Office. Without `overlay`
  the plot keeps the room it had, less what a larger legend box takes. Choosing another legend position drops the place set by hand.
- #1261: the band above the first row was already right. The two halves of the attached picture have
  different scales (0.50 and 0.78), and its right half was taken with an older build. Put to one
  scale, Excel leaves about 7px above the paper and 73px above row 1; Ledger 6px and 72px. Nothing
  was moved; a test holds the geometry.
- #1262: the shadow of the chart area itself is kept in the file but not painted, since it lies
  outside the chart's own rectangle. A box without a fill paints no shadow.
