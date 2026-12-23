# Epic #830: Word vs Quire R2 page layout and typesetting (#831–#841)

**Branch:** `agent/epic-830-word-craft-diff-r2` (base `main@38f6e79d`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #831 | Inserted tables | done: Table Grid style and 0.5 pt borders on every table Quire creates; HTML paste stays borderless |
| #832 | Inline picture on the grid | done: the baseline stays inside its line |
| #833 | Ghost of rotated pictures | done: the zero-size anchor paints nothing |
| #834 | Table Tools controls | done: pen style, weight and colour, View Gridlines, Split Table, Repeat Header Rows, Convert to Text, Formula |
| #835 | Tight and through wrapping | done: a word that does not fit beside the object moves on; a corner in the leading no longer splits a line |
| #836 | Floating table in columns | done: full width, columns balance above and below it |
| #837 | Mirrored pictures | done: read, painted, saved, and followed by the wrap outline |
| #838 | Table size grid | done: 10 x 8 in Insert > Table, mouse and keyboard |
| #839 | Dragging objects | done: Layout Options button, throttled live reflow, Escape cancels |
| #840 | Table handles | done: move (floats the table) and corner resize |
| #841 | Diff harness | done: captures and suite files carry a code stamp; damaged source parts are listed apart; `word_round3.json` |

Also fixed: table commands in a nested table act on that table, not the outer one.

`scenarios/word.json` and `tests/test_office_craft_diff_v2.py` are not in this repository. An
insert without a place now goes to the end, so `word.json` gets the `at_end` behaviour too.

Not run here, they need Windows with Word 2010: live `WINWORD.EXE` reopen, visual pairs,
`core-archives-compare`, `ui-audit` (the 80 % gate) and `page_layout_audit.py`.
