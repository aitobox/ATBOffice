# Epic #925: Word vs Quire R5 (#926–#930)

**Branch:** `agent/epic-925-word-craft-diff-r5` (base `main@fd223d06`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #926 | `w:docGrid`, explicit zero `w:spacing` | done |
| #927 | `w:wBefore`, `w:wAfter`, `w:tcW` auto | done; the widths follow a resized table |
| #928 | Character borders, seams in cell fills | done, with other causes than the issue names (below) |
| #929 | 10 ribbon controls | done, with the limits below |
| #930 | Round 6 scenarios, markup guard, startup wait | done |

Worth knowing:

- #928: the box was painted, but the shading of the next characters covered it. A run whose only formatting
  was a border had none at all.
- #928: the seams were not inside merged cells, which were already filled whole. They were between cells of
  one colour; these are now filled in one pass.
- #929: no reading is suggested in Phonetic Guide, because there is no pinyin dictionary. Horizontal in
  Vertical is not in the Asian Layout menu. Conversion is character by character, without regional vocabulary.
- #929: Compare covers text and table cells. Formatting, headers, footers and notes are not compared; added
  or deleted table rows and pictures are counted in the status bar, not marked.
- #929: WordArt from Quire's gallery is a picture, so the text tools do not reach it.
- #930: `scenarios/word.json` is not in the repository, so 13 of the 23 scenarios are here.

Found but not changed: `w:pgNumType` (page number start and format) and `w:textDirection` of a section, and
`w:noWrap` and `w:hideMark` of a cell, are still dropped on save.

Not run here, they need Windows with Office 2010 and craft-anything-cli: live `WINWORD.EXE` reopen,
`paired-actions` with pixel comparison, `core-archives-compare` and the full `ui-audit`.
