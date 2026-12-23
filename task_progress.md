# Epic #866: Word vs Quire R3 parity (#867–#873)

**Branch:** `agent/epic-866-word-craft-diff-r3` (base `main@ce71c256`)

One branch, one PR; issue-scoped commits in topological order.

| Issue | Subject | Status |
|---|---|---|
| #867 | `mc:Ignorable` | done: read from every story part and restored on the rebuilt root; later-version prefixes the content brings along are listed too |
| #868 | Charts in Word files | done: point fills, percentage labels, legend keys, transparent areas; a row grows to hold a wrapped object |
| #869 | Fonts and hyphen leaders | done: leader at mid x-height with the font's own hyphen pitch; Verdana falls back to DejaVu Sans |
| #870 | Table Tools Layout | done: AutoFit, cell size boxes, nine alignments, Table Options |
| #871 | Page Layout and Insert Object | done: Page Color, Effects, Selection Pane, Group, embedded and linked files |
| #872 | Picture and Drawing Tools | done: fill, outline, effects, size, text alignment, change and compress pictures |
| #873 | Round 4 scenarios | done: embeddings, charts, comments; suite counts derived from the result lists |

Where the issue and the attached files differ:

- #869 asks for Body Text in serif Times New Roman. `styles.xml` of `complex2010.docx` sets Body Text
  to Tahoma, and the attached Word 2010 picture shows Tahoma. The style's own face is kept, and
  tests cover the docDefaults, Normal, Body Text and run cascade.

Found on the way and fixed: chart data labels were never written to files; the status bar's language
fallback raised an exception; picture borders and glows were lost from view after reopening; editing
the look of an embedded object dropped its file.

Not run here, they need Windows with Office 2010 and craft-anything-cli: live `WINWORD.EXE` reopen,
`paired-actions`, `ui-audit`, `core-archives-compare` and the `mae_sim` scores.
