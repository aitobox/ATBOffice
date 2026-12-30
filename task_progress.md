# Epic #1302: PowerPoint vs. Lectern, Round 19

**Branch:** `agent/epic-1302-powerpoint-craft-diff-r19` (base `main@5f1bd5e`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. The decks they name are in `tests/docs/powerpoint/craft`.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1303 | gradient outlines and see-through text | done |
| 2 | #1304 | upright text in turned shapes | done |
| 3 | #1305 | isometric cameras | done |
| 4 | #1306 | sides of solids in the colour of the outline | done |
| 5 | #1307 | Accent Process (`process3`) | done |
| 6 | #1308 | Continuous Block Process (`hProcess9`) | done |
| 7 | #1309 | legend beside stacked columns, lines of chart titles | done |

Notes:
- #1303: the markup of a gradient outline is kept and saved as it was, unless it only makes sense in
  a theme (`phClr`). Another colour drops the gradient, and makes see-through text opaque.
- #1304: where a shape lies more on its side than level, the text box swaps its sides, as in the
  picture. The arrow callouts had no text rectangle of their own, so their text ran over the arrow.
- #1305: the light is fitted to the four faces in the picture of `isometricRightUp` and used for that
  camera only; the other three presets are tilted and keep the shades they had.
- #1306: `lon` is 300 degrees, not 180. PowerPoint shows two greens for walls that look the same way;
  one green between them is used, the one the issue names.
- #1307: "c c" was one word in two runs, joined with a space when a diagram was read.
- #1309: the title wrapped early because its line break (`a:br`) was dropped, not for want of width,
  so the wrap width is unchanged. Bar and area charts keep their legend order: no picture of them.
