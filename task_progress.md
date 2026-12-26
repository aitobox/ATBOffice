# Epic #1046: Word vs. Quire Round 9

**Branch:** `agent/epic-1046-word-craft-diff-r9` (base `main@9186efc`)

One branch, one PR; issue-scoped commits. Word is not available where this was made:
the reopen and similarity figures the issues ask for still need a run on Windows.

| Issue | Subject | Status |
|---|---|---|
| #1047 | Page border shadow | done: `w:shadow`, `w:frame`, `w:display`, `w:zOrder` kept; shadow painted |
| #1048 | Drop caps | done: as wide as the letters, in the margin or beside the text, on Word's baseline. Runs with different `w:position` were already kept apart; now tested |
| #1049 | `EQ` phonetic guides, `hpsRaise` | done: such a field is one character with a guide, drawn like `w:ruby`; the offset of both is kept to |
| #1050 | CJK watermark | done: fitted text paths fill the shape in one line, with the opacity of the fill; `SimSun-ExtB` falls back to SimSun |
| #1051 | VML WordArt | done: all 40 Office presets (136-175); curve, cascade, ring and pour presets take the closest shape |
