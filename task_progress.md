# Epic #956: Word vs. Quire Round 6 (#957–#962)

**Branch:** `agent/epic-956-word-craft-diff-r6` (base `main@6b1d0357`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #957 | `tblW` auto, `noWrap`, `hideMark`, shading resets | done |
| #958 | Font slots and hints, `webHidden`, bookmarks between blocks | done |
| #959 | Comment shading, crop mark behind header lines | done |
| #960 | Large DOCX read and write | done, see below |
| #961 | Nine Ribbon and Backstage commands | done |
| #962 | Round 7 scenarios, checks for untouched markup | done |

Worth knowing:

- #959: The header mask was aligned already (`indent_left` includes the alignment). What showed was the
  piece of the mark in the space between two header lines.
- #960: About half the time of `main`, measured side by side on one machine (5.3-5.7 s to 2.7-2.9 s).
  The saved files are byte for byte the same. The 10 s of the issue were not measured on its machine,
  where half would be about 12 s.
- #961: Protection with a password is kept but not enforced, because Quire cannot check the password.
  Translate opens a website; there is no engine in the program. A signature line is a table, not a
  digital signature.
- #962: The footnote scenario showed that saving dropped the number of every note (`w:footnoteRef`).
  `atb__footnotes_endnotes.docx` and `atb__linked_section_headers.docx` are made for these scenarios;
  the repository has no file with endnotes.

Not run here, they need Windows with Office 2010: reopening in `WINWORD.EXE`, SSIM, the live paired
scenarios, `ui-audit` and the corpus sweep.
