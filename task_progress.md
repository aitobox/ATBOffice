# Epic #1240: Word vs. Quire, Round 17

**Branch:** `agent/epic-1240-word-craft-diff-r17` (base `main@7be92ab`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `WINWORD.EXE` scenarios cannot run here; renders are compared with the
Word pictures attached to the issues.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1241 | theme colours and series borders of bar charts | done |
| 2 | #1242 | no shadow through translucent fills | done |
| 3 | #1243 | miter limit and glow of shapes | done |
| 4 | #1244 | vertical text boxes that grow to fit | done |
| 5 | #1245 | theme fonts of SmartArt text | done |
| 6 | #1246 | width of math delimiters drawn as text | done |
| 7 | #1247 | DrawingML WordArt warps | done |

Notes:
- #1241: the outline is kept in `SeriesData.border`, not `SeriesData.line` as the issue proposes.
  `line` is what line and scatter charts draw, so a bar chart with `<a:ln><a:noFill/>` (Office's
  default) would lose its lines when a person makes it a line chart.
- #1242: the shadow is not cut out from under a see-through fill but is as weak as the fill, inside
  and outside the shape. That gives the colours of the Word picture (`#E7E7BE` in the middle of the
  star); without any shadow it would be `#FFFFD6`.
- #1243: the spike came from segments 0.0003 pt long in the path of `blockArc`, not from the miter
  limit, which is honoured all the same. The glow starts at the outer edge of the outline.
- #1244: the box keeps its left edge and grows to the right, as in the Word picture (the issue text
  says to the left). The width in the file is written back unless a person changes it.
- #1246: a delimiter drawn as a character takes the width of the character, a narrow one too, so
  `|4|` is no longer wider on one side. The Word picture of this sample shows the page at 10 %, so
  only the overlap could be checked against the issue.
- #1247: all lines fill the box as one block, as in the Word picture. Lectern still stretches each
  line on its own. All letters have the look of the first ones, as in Lectern.
- #1247: a box with tracked changes or a picture in its text is still drawn unbent.
