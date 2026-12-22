# Epic #787: Word vs Quire R1 parity (#788–#799)

**Branch:** `agent/epic-787-word-craft-diff-r1`  ·  **Base:** `main@e0070e8`

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #788 | `action_suite.docx` reopen failure | done: no note reference inside a note, "Update Table" replaces the whole TOC so its fields stay balanced, `w:gutter` always written. The `__bul` numIds and the header part saved as a footer in the attached file were already fixed by #752 |
| #789 | View > New Window | done: a second window on the same document and undo history, titled `name:1` / `name:2` |
| #790 | View > Split | done: a second pane sharing caret, selection and view options; Alt+Ctrl+S |
| #791 | Placeholder boxes on `sdsd.docx` | already fixed by #753; regression test added |
| #792 | `w:cnfStyle` | done: kept on rows, cells and paragraphs; `w:tcPr` in schema order |
| #793 | `w:tblLook` | done: saved as read unless edited; `w:val` ignored and missing flags on, as Word reads it |
| #794 | End-of-document insert | done: `at_end` on `quire.text.insert` |
| #795 | Comments, tracked changes, math | done: right-to-left lines keep their last word, upright digits and measured italics in math, tall brackets face the right way. Balloons and tracked-change colours were already right and now have tests. `SdtContent.docx` is not in this repository and was not checked |
| #796 | Table Style Options | done: six toggles on Table Tools > Design, `quire.table.style_options` |
| #797 | Alt+Ctrl+M | done: the shortcut existed but was lost in every language except English; the audit script also compared modifier order |
| #798 | Round 2 scenarios | not done: `scripts/office_diff/scenarios/word.json` and `tests/test_office_craft_diff_v2.py` are not in this repository |
| #799 | Corrupt-source triage | not done: `scripts/office_diff/office_craft_diff.py` and `tests/test_office_craft_diff.py` are not in this repository |

Live `WINWORD.EXE` reopen, visual pair and `craft-anything-cli` gates cannot run here.
