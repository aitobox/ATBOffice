# Issue #1342: no blinking caret after opening a file

**Branch:** `agent/clever-lamport-y9z1zx` (base `main@aedbe5e`)

A standalone issue; no Epic was open.

| Step | Subject | Status |
|---|---|---|
| 1 | reproduce on Linux (X11 and offscreen) | done |
| 2 | `open_file()` activates the window and focuses the document | done |
| 3 | Quire: caret on after an open, view at the start of the document | done |
| 4 | regression tests for the three editors | done |
| 5 | check on macOS | **open**: no Mac here |

Notes:
- Reproduced: the focus stays in a toolbar box after an open; in a window Qt does not
  consider active, typing works but no editor draws a caret; Quire keeps the old scroll position.
- Not reproduced: a missing caret after a plain open with the focus in the document. The carets
  of `InCellEditor`, `FormulaBar` and `ShapeTextEditorItem` blink on Linux without a change.
- `apply_text_caret()` does restart the blink timer, through `repaginate_and_refresh()`.
