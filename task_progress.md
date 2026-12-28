# Epic #1173: Word vs. Quire, Round 14

**Branch:** `agent/epic-1173-word-craft-diff-r14` (base `main@ea725fe`)

One branch, one PR; issue-scoped commits. The issue bodies and the files they link are the
specification. The paired `WINWORD.EXE` scenarios cannot run here.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1174 | tracked insertion and deletion of table rows | done |
| 2 | #1175 | VML pairs with one number | done |
| 3 | #1176 | tabs to a left stop at the margin | done |
| 4 | #1177 | floating tables in headers and footers | done, see note |
| 5 | #1178 | text beside a floating table pushed down | done |

Note on #1177: the issue asks for `body_top == 128.7` in the sample. It is 151.0: the two
empty paragraphs of the header are 51.7 pt high by themselves and start at 99.25 pt. The
table no longer adds to that, and all three `B` paragraphs are on page 1.
