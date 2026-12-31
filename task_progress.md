# Epic #1326: PowerPoint vs. Lectern, Round 20

**Branch:** `agent/epic-1326-powerpoint-r20-parity` (base `main@31909fc`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. The decks they name are in `tests/docs/powerpoint/craft`.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1327 | picture bullets | done |
| 2 | #1328 | SmartArt Picture Accent Blocks (`bList2`) | done |
| 3 | #1329 | SmartArt Table List (`hList3`) | done |
| 4 | #1330 | off-axis isometric cameras and turned light | done |
| 5 | #1331 | dark sides of solids seen in perspective | done |
| 6 | #1332 | WordArt saved as it was, and as wide as in PowerPoint | done; reopening in PowerPoint not tried |

Notes:
- There is no PowerPoint here. The pictures in the issues were measured; nothing was reopened.
- #1327: in vertical text a dot stands in for the picture. Bullets of table cells are read without
  their pictures, as before.
- #1328, #1329: the lines are 1 pt and 2 pt wide, as in the two decks; the theme's width is not read.
- #1330: the angles of the off-axis cameras are those of the Office presets. Only
  `isometricOffAxis1Right` was compared with a picture. The harsh light is for that camera and the
  turn in the deck; other turns are read and saved, and lit as before.
- #1331: the sides are as dark as in PowerPoint, but still run back in parallel.
- #1332: which of the added settings moved the letters in PowerPoint is not known, so none is added
  any more. The issue says the WordArt was drawn too narrow; against the picture it was too wide,
  as the space after it was left out.
