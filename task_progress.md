# Epic #1294: Word vs. Quire, Round 19

**Branch:** `agent/epic-1294-word-craft-diff-r19` (base `main@7eab774`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. The corpus files they name are not in the repository; the tests rebuild what matters.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1295 | two-colour pattern page backgrounds | done |
| 2 | #1296 | data labels of area charts | done |
| 3 | #1297 | 100% stacked charts end at 100% | done |
| 4 | #1298 | glow and shadow of groups | done |
| 5 | #1299 | table borders under `none`/`sz=0` cell sides | done |
| 6 | #1300 | VML horizontal lines fill the text width | done |
| 7 | #1301 | room beside brackets, above and below limits | done |

Notes:
- #1295: the black pixels of the mask take `fillcolor`: Word's 25% pattern is a quarter black. The
  mask is coloured when it is painted, as the readers do not use Qt.
- #1296: a label at an end of the plot is centred on the edge, as in Word's picture, so half of it is
  outside. Plain (unstacked) areas have their labels at the points, as the issue says.
- #1298: a shadow switched on or off for a group in Format Object is now visible, so it is saved too.
- #1299: only `val="none"` with `sz="0"`, and only against borders the table itself states. A pen of
  no line that Quire writes keeps its width and still removes a border.
- #1300: the width is decided in layout; the model and the file keep `width:0`. Dragging, wrapping and
  Format Object start from the width on the page. Beside an object the line fills what is left; the
  pictures do not show what Word does there. A column that follows its text gives it 72 pt.
- #1301: brackets keep off their neighbours only, so a formula of one bracket is as wide as before (the
  tests of #1246). The extra room of limits is on their far side, not next to the operator.
