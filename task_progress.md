# Epic #1388: PowerPoint vs. Lectern R22 remediation

**Branch:** `agent/epic-1388-powerpoint-craft-diff-r22` (base `main@87066d9`), one pull request for all subtasks.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1389 | GUIDs in `ppt/commentAuthors.xml` | done |
| 2 | #1390 | SmartArt text on its side | done |
| 3 | #1391 | harsh light from the right | done |
| 4 | #1392 | front of a turned `legacyObliqueFront` solid | done |
| 5 | #1393 | reflections of runs | done |
| 6 | #1394 | icons in empty picture places, wide display formulas | done |
| 7 | #1395 | lines of Square WordArt | done |

Notes:
- PowerPoint is not available here, so nothing was reopened in it. Places and colours are compared
  with the pictures attached to the issues.
- #1389: a legacy comment by an author known from `ppt/authors.xml` only gets the next free number.
  Files that older versions saved with a GUID there are mended on the next save.
- #1390: the formula in the issue holds for shapes that are not turned. In a turned shape the text's
  box is measured on the page (`tdf145528_SmartArt_Matrix.pptx`), so both angles count.
- #1391, #1392: lit as measured for these cameras and lights only. How dark the legacy front is at
  other angles than 60 degrees is an estimate. The two greens of the arrow's sides stay one.
- #1393: reflections of runs were painted already (#1034). They were too short: PowerPoint fades them
  over the ascent of the font. The bevel of these letters is not painted.
- #1394: the icon is for editing only, like prompts; shows, print and export have none.
- #1395: this applies to all `textPlain` text of several lines, also Latin
  (`tdf155327_WordArtDefaultColor.pptx`), for which there is no picture of PowerPoint at hand.
