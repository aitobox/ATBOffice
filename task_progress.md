# Epic #1360: PowerPoint vs. Lectern R21 remediation

**Branch:** `agent/epic-1360-powerpoint-craft-diff-r21` (base `main@43af902`), one pull request for all subtasks.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1361 | `leftCircularArrow`, `circularArrow` adjust values, upright gear text | done |
| 2 | #1362 | SmartArt PictureStrips layout | done |
| 3 | #1363 | SmartArt BracketList+Icon layout | done |
| 4 | #1364 | `prstMaterial` shading under `twoPt` | done |
| 5 | #1365 | right-facing perspective shading, border of 3-D pictures | done |
| 6 | #1366 | gradient `tileRect`, theme stops, warped-text shadow | done |
| 7 | #1367 | WordArt round-trip shift, `textDeflate` width | done |
| 8 | #1368 | manual data label offsets on bar charts | done |
| 9 | #1369 | bullet gutter and bounds in edit mode | done |
| 10 | #1370 | `eaVert` in edit mode | done |
| 11 | #1371 | edit hand-off between shapes, pie and 3-D text area | done |

Notes:
- PowerPoint is not available here, so nothing was reopened in it. Places and colours are measured
  on the pictures attached to the issues.
- #1364: the materials were measured under one turn of the light only; other turns are lit as before.
- #1367: which of the added defaults moved the letters is not known, so untouched WordArt is saved
  to the letter. Edited WordArt is written from the model, as before.
