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
| 4 | #1269 | 3-D shapes | |
| 5 | #1270 | VML WordArt with a picture fill | |
| 6 | #1271 | chart area and plot area borders | |
| 7 | #1272 | boxes of chart data labels | |
| 8 | #1273 | SmartArt equation1 and radial5 | |
| 9 | #1274 | w14:props3d text | |
| 10 | #1275 | text in footnote separators | |

Notes:
- #1266: the insets of Mongolian text are those of the page, as in Word's picture. `vert`,
  `eaVert` and `vert270` keep the frame they had. No Mongolian face is installed here, so the
  picture was checked with Noto Sans Mongolian, which is wider than Mongolian Baiti.
- #1267: slides keep the whole box of these shapes (`preset_text_rect`); only Quire uses the new
  frames. Diagram shapes bring a text frame of their own and are left alone.
- #1268: a cleared stop is kept in the file and in the paragraph, but not shown on the ruler or in
  the Tabs dialog.
