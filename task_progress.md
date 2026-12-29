# Epic #1211: PowerPoint vs. Lectern, Round 16

**Branch:** `agent/epic-1211-powerpoint-craft-diff-r16` (base `main@9a01abe`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `POWERPNT.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1212 | table styles the file does not describe | done |
| 2 | #1213 | SmartArt text colour from the text point | done |
| 3 | #1214 | texture and outline of the chart area | done |
| 4 | #1215 | turned and stacked text in table cells | done |
| 5 | #1216 | funnel preset | done |
| 6 | #1217 | text columns are filled, not balanced | done |

Notes:
- #1212: `{793D81CF-...}` is the built-in Medium Style 1. It has a `lt1` fill and a `dk1`
  header, so its cells are white rather than transparent; on the white slide of the deck, whose
  header cells say `a:noFill`, both look alike. Ids nobody knows get no fill and `tx1` lines.
- #1213: only a point named like the shape plus `Tx` counts. Any point of the same node would
  also match the bullets under a heading and turn white headings black.
- #1214: the picture is kept in the chart as a data URI, since a chart has no access to media.
- #1217: 21 lines in 3 columns are 8/8/5 in PowerPoint; balanced they would be 7/7/7.
- The CDN links of the issues (`/@s/...`) open a web page; the files are at `/sd/...`.
