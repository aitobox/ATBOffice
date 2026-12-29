# Epic #1222: Word vs. Quire, Round 16

**Branch:** `agent/epic-1222-word-craft-diff-r16` (base `main@dee213c`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `WINWORD.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1223 | charts and diagrams that are members of a group | done |
| 2 | #1224 | `w:pict` with nothing but a shape type | done |
| 3 | #1225 | `SRCAND` + `SRCPAINT` icons of metafiles | done |
| 4 | #1226 | bullets and numbers of SmartArt text | done |
| 5 | #1227 | colour of formula text, formulas in line with a space | done |
| 6 | #1228 | acute, grave and ring accents | done |

Notes:
- #1223: a chart taken out of its group keeps its chart part. The chart of the file has a
  logarithmic category axis, which the shared chart painter draws as a linear one; that is
  older than this epic and also so for a chart outside a group.
- #1226: the font of a diagram may come from the document, so the width of a bullet is not known
  when the file is read. The tab behind it has stops a point apart from the margin on.
- #1227: only a paragraph without `m:oMathPara` is affected by a space beside its formula.
- #1228: the file has 12 accents, one of them as U+02D9, a character of its own.
