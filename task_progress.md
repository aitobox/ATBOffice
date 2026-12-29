# Epic #1204: PowerPoint vs. Lectern, Round 15

**Branch:** `agent/epic-1204-powerpoint-craft-diff-r15` (base `main@a3d1c3e`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `POWERPNT.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1205 | run gradients along a path, see-through stops, outline details | done |
| 2 | #1206 | a glow without a radius has none | done |
| 3 | #1207 | SmartArt text turned back half round is upright | done |
| 4 | #1208 | centred text that overflows does so above and below | done |
| 5 | #1209 | empty paragraphs have the height of their `a:endParaRPr` | done |

Notes:
- #1205: a gradient that is more than stops and an angle keeps its `a:gradFill` markup in
  `TextRun.grad["xml"]`; another fill replaces `grad` and so drops it.
- #1207: only Lectern can turn text half round in a shape. Quire and Ledger read the same
  `dsp:txXfrm` but have no such text direction, so nothing changes there.
- #1208: titles that are taller than their placeholder move up a little in existing decks.
