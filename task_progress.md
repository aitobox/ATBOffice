# Epic #918: Excel vs Ledger R5 (#919–#924)

**Branch:** `agent/epic-918-excel-craft-diff-r5` (base `main@ff41fada`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #919 | Theme Excel 2010 can open | done: three entries per list; none added to a file without a theme |
| #922 | `<col width>` text | done: kept per column, moves with it, hidden columns included |
| #920 | Gridlines, row and header heights | done, with two different causes than the issue names (below) |
| #921 | PivotTable filters, totals, headers | done |
| #923 | Selection shade, first scroll | shade done; the scroll already matched Excel (below) |
| #924 | Guards, Round 6 scenarios, controls | done, except text tools for charts (below) |

Worth knowing:

- #920: the captures were taken at 200% scaling, where Excel makes SimSun 12 rows 21px, not 19. That is the
  "CJK drift". `5c4e775123d0b.xlsx` was shifted by a column header that followed the sheet's default row height.
- #920: the gridline in the captures is `#DADCDD`, not `#D0D7E5` as the issue says. The bluish colour also
  makes the comparison count gridlines as content.
- #923: Excel shows the same sliver of column C in `5ba20cb53b837.xlsx`, so column D is not flush left.
- #924: the chart model has no outline or effects for text, so Text Fill, Outline and Effects are for shapes only.
- #924: File > Recent and Info already existed as Recent Files and Properties; the audit now knows the names.
- #924: three Round 6 fixtures are files of the full corpus and not in the repository, so CI skips them.

Not run here, they need Windows with Office 2010 and craft-anything-cli: live `EXCEL.EXE` reopen,
`paired-actions` with pixel comparison, `core-archives-compare` and the full `ui-audit`.
