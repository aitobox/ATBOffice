# Epic #892: Word vs Quire R4 parity (#893–#898)

**Branch:** `agent/epic-892-word-craft-diff-r4` (base `main@248a65bb`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #893 | Comment range marks | done: marks between blocks, rows, cells and in content controls keep their place |
| #894 | Align menu | done: on Page Layout, Picture Tools and Drawing Tools; `quire.object.align` / `distribute` |
| #895 | Text box, crop marks, fonts | done: text cut at the insets, marks stay off headers, serif stand-ins from the font table |
| #896 | References tab | done: Add Text, Next Footnote, Show Notes, Insert Table of Figures, Update Table |
| #897 | Object tabs | done: Corrections, Artistic Effects, Remove Background, Picture Layout, Create Link |
| #898 | Round 5 scenarios | done: four scenarios; a dropped comment mark fails any Word scenario |

Also fixed:

- A file with linked text boxes could not be laid out: the boxes after the first hold no story.
- Captions hold a `SEQ` field, which Word needs to update a table of figures. Update TOC no longer
  takes a table of figures for the table of contents.

Worth knowing:

- #895: Word 2010 also lets the text box reach into the margin and cuts its text in the middle of a
  line; the picture attached to the issue shows it. Quire now does the same.
- #895: only `roman` and `decorative` faces get a serif stand-in, as the issue asks. `script` does not.
- #897: artistic effects and removed backgrounds are stored as pixels. The original picture comes back
  while the document is open, not after it was saved and reopened.
- #898: a tracked move (`tdf149711.docx`) is saved as an insertion and a deletion. This was so before.
- #898 expects 21 scenarios; the repository's Word files hold fewer (rounds 1-2 are not in it).

Not run here, they need Windows with Office 2010 and craft-anything-cli: live `WINWORD.EXE` reopen,
`paired-actions` with pixel comparison, `core-archives-compare`, the full `ui-audit` score and `mae_sim`.
A test matches the 13 controls of this Epic against a live Quire window with the audit's own matcher.
