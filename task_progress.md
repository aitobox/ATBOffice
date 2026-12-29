# Epic #1265: Word vs. Quire, Round 18

**Branch:** `agent/epic-1265-word-craft-diff-r18` (base `main@8e7d941`)

One branch, one PR; issue-scoped commits. The issue bodies and the pictures attached to them are the
specification. The corpus files were fetched through the `/sd/` download path of the storage links
(the `/@s/` links of the issues answer with a web page) and are not kept in the repository; the
tests rebuild the part of each file that matters (`tests/modules/writer/_word_r18.py`).

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1266 | Mongolian vertical text boxes | done |
| 2 | #1267 | text inside triangles, ellipses, diamonds | done |
| 3 | #1268 | cleared tab stops | done |
| 4 | #1269 | 3-D shapes | done |
| 5 | #1270 | VML WordArt with a picture fill | done |
| 6 | #1271 | chart area and plot area borders | done |
| 7 | #1272 | boxes of chart data labels | done |
| 8 | #1273 | SmartArt equation1 and radial5 | done |
| 9 | #1274 | w14:props3d text | done |
| 10 | #1275 | text in footnote separators | done |

Notes:
- #1266: the insets of Mongolian text are those of the page, as in Word's picture. `vert`,
  `eaVert` and `vert270` keep the frame they had. No Mongolian face is installed here, so the
  picture was checked with Noto Sans Mongolian, which is wider than Mongolian Baiti.
- #1267: slides keep the whole box of these shapes (`preset_text_rect`); only Quire uses the new
  frames. Diagram shapes bring a text frame of their own and are left alone.
- #1268: a cleared stop is kept in the file and in the paragraph, but not shown on the ruler or in
  the Tabs dialog.
- #1269: the parser of `a:scene3d`/`a:sp3d` moved from Lectern's shape parser to
  `drawing/scene3d_xml.py`, which both editors use. The optional change to the inherited `noProof`
  was left out: the issue says that it loses nothing.
- #1270: Word sets each line of this WordArt type (`o:spt` 167, and 166) in a band of its own, so
  these two now use the presets the shared code already had for them.
- #1271: the outline of the plot area is drawn for charts with axes; that of a pie, a radar or a
  3-D chart is kept in the file but not painted.
- #1273: the measures of `equation1`, `radial5` and `vList5` are those of their layout definitions
  and are shared by the three editors (`drawing/diagram_layouts.py`). `hierarchy1` was mapped
  already and looks as before. Word's picture shows the equation and the top of the radial only.
- #1274: old-style figures (`w14:numForm`) are kept but not drawn.
- #1275: Quire does not continue a footnote on the next page, so the text of the
  `continuationSeparator` is read and kept but never shown.
