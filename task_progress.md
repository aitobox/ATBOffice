# Epic #1384: Word vs. Quire R22 remediation

**Branch:** `agent/epic-1384-word-craft-diff-r22` (base `main@b1f58a3`), one pull request for all subtasks.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1385 | pictures in the shapes of a SmartArt diagram without a drawing | done |
| 2 | #1386 | 3-D bubbles and axes with room for them | done |
| 3 | #1387 | inline equations wider than the column | done |

Notes:
- Word is not available here, so nothing was reopened in it. Places are compared with the pictures
  attached to the issues.
- #1385: the thin bevel line around the see-through first circle of `SmartArt1.docx` stays; Word
  shows none. Ledger keeps its plain colours for such shapes. The third diagram of the file
  (`hList2`) is still laid out as a plain list, without its three small pictures.
- #1386: only charts with `c:bubble3D` change. Their bubbles are 0.3 of the shorter plot side at
  most and go by area, as measured in the picture of Word. The legend keeps its square key, and the
  small shadow under each bubble is not painted.
- #1387: an equation wider than a whole line breaks after an operator, behind the text if one fits
  there, else in lines of its own after any character. This also wraps line 3 of `equation.docx`,
  at the same place as Word. `m:oMathPara` and single structures (fractions, brackets) are not
  broken. If such an equation goes on in a column of another width, it is laid out whole again.
