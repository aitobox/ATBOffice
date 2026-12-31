# Epic #1318: Word vs. Quire, Round 20

**Branch:** `agent/epic-1318-word-r20-parity` (base `main@eb67d00`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. The files they name are not kept in the repository; the tests rebuild what matters.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1319 | Strict packages stay Strict when saved | done; reopening in Word 2010 not tried |
| 2 | #1320 | black and white of VML patterns | done |
| 3 | #1321 | gradients of VML shapes and text boxes | done |
| 4 | #1322 | empty text boxes that fit their text | done |
| 5 | #1323 | stacked 3-D areas and their legend | done |
| 6 | #1324 | columns as wide as a nested table | done |
| 7 | #1325 | cast, double and embossed VML shadows | done |

Notes:
- #1319: read and saved through `vfs/strict_ooxml.py`, as xlsx and pptx are. There is no Word here:
  the packages were checked for mixed names, relations made twice and changed parts. Files that an
  earlier version saved mixed are made Strict again.
- #1322: an outline such a box has is still painted in the size the file gives.
- #1323: areas in depth rows (`grouping="standard"`) and views with right-angle axes are still flat.
  The colours of `c:style` are as before; Word's are lighter there.
- #1324: the first column of the file in the issue is 28.4% of the table, as in Word. The table still
  ends at the margin, where Word lets it run past.
- #1325: embossed WordArt was shown as a missing picture. No picture shows how Word paints `double` and
  `emboss`; they follow the VML reference.
