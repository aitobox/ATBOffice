# Epic #1197: Word vs. Quire, Round 15

**Branch:** `agent/epic-1197-word-craft-diff-r15` (base `main@7f8a7af`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `WINWORD.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1198 | footnote and endnote numbers, start and restart | done |
| 2 | #1199 | right-to-left footnote rule, raised marks | done |
| 3 | #1200 | lists do not count covered merged cells | done |
| 4 | #1201 | zero-padded custom list formats | done |
| 5 | #1202 | right-to-left lists | done |
| 6 | #1203 | table row action ids of the CRUD worker | done |

Notes:
- #1198: two tests of #1089 took the id of a note for its number; they now set `w:numStart`.
- #1199: runs of an RTL line also keep their colour and font, not only size and rise.
- #1202: justified RTL lines are spread to both margins, in and outside lists, as Word's own
  picture of the sample shows. Only lists have their indents mirrored; other RTL paragraphs
  with an indent keep it on the side they had it.
