# Epic #1276: PowerPoint vs. Lectern, Round 18

**Branch:** `agent/epic-1276-powerpoint-craft-diff-r18` (base `main@ff26d90`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. The decks were fetched through the `/sd/` download path of the storage links; the
small ones the tests use are in `tests/docs/powerpoint/craft`.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1277 | focus of a path gradient outside its shape | done |
| 2 | #1278 | hairline outlines (`w="0"`) | done |
| 3 | #1279 | text of arrows inside the shaft | done |
| 4 | #1280 | SmartArt `pList2` | done |
| 5 | #1281 | SmartArt `radial3` | done |
| 6 | #1282 | place and number of comments | done |
| 7 | #1283 | slanted `textPlain` WordArt | done |
| 8 | #1284 | three-point light under `oblique*` cameras | done |

Notes:
- #1277: the shared reader (`drawing/dml.py`) had the same limit, so shapes in Ledger and charts keep
  their focus as well. `srcRect` is still limited.
- #1278: OK in Format AutoShape turned a hairline into no line; it now keeps it
  unless its weight is changed. A width of 0 without any fill is still no line.
- #1279: all six straight arrows have the text rectangle of ECMA-376. Drawings of diagrams give the
  place of their text themselves; the reader takes the preset's own margins off, so it stays there.
  Rotated text that is too long for its shape still runs out of it, as in PowerPoint.
- #1280: the picture is a placeholder; a picture of its own in the data model is not shown.
- #1282: PowerPoint has the *corner* of its bubble at the comment's place, Lectern the tip of the
  tail, as before. Files that Lectern saved with EMUs are recognised: they lie far off the
  slide. Modern comments have no number and show the initials only.
- #1283: the letters in PowerPoint's picture are solid, not hollow, only narrowed by the slant, so the
  fill is unchanged. Lectern still sets the lines closer together than PowerPoint does; that is so
  for upright text as well and was to stay as it is.
- #1284: only matching `oblique*` as well would have lit the wrong walls: there the walls turned
  *to* the light are the lit ones, and the front is far less highlighted. These cameras have shades
  of their own, measured on PowerPoint's picture. The direction of the depth is as before.
