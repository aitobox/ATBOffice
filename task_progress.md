# Epic #1189: Excel vs. Ledger, Round 15

**Branch:** `agent/epic-1189-excel-craft-diff-r15` (base `main@820c781`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `EXCEL.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1190 | no edits inside a PivotTable | done |
| 2 | #1191 | x14 conditional formats | done |
| 3 | #1192 | previews of embedded OLE objects | done |
| 4 | #1193 | chart legend clipping, bar category labels | done |
| 5 | #1194 | offsets of line chart data labels | done |
| 6 | #1195 | captions of form controls | done |

Notes:
- #1194: offsets are shares of the whole chart, as Excel's own picture of the sample shows,
  not of the plot area as the issue proposes.
- #1195: the captions broke at line breaks of the VML markup, which are only spaces; the
  reader is fixed besides the painting.
