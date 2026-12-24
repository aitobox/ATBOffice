# Epic #932: Quire table caret flow, layout and text wrapping (#933–#939)

**Branch:** `agent/epic-932-quire-table-wrap-parity` (base `main@7995b98d`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #933 | Paragraph after a table, tables in text and in cells | done |
| #935 | Up/Down, Enter and Ctrl+Shift+Enter in tables, nested hit-testing | done |
| #934 | Clicks right of a float, first-line indent, many obstacles | done |
| #936 | Reflow around floats placed higher on the page, anchors that change page | done |
| #938 | simplePos, character/line anchors, inside/outside margins, overlap, cells | done |
| #937 | Vertical distances of outlines, concave outlines, Edit Wrap Points | done |
| #939 | Table text wrapping, AutoFit to contents, Format Object, Layout Options | done |

Worth knowing:

- #935: Down stopped at the start of a wrapped line in any paragraph, because the caret was drawn at the end
  of the line above. Fixed with the table navigation.
- #936: The document is laid out again, at most three times, with the object on its page from the start. An
  object whose anchor would leave the page because of that stays as it was.
- #938: Text in a cell wraps only around objects placed from the column, character, paragraph or line. A cell
  does not know its place on the page while it is laid out.
- #939: Columns follow the contents only in tables where no cell states a width (`w:tcW`). Word takes a stated
  width first, and most files state one, so their layout does not change.
- #939: Nested tables cannot float; their Text Wrapping group is disabled.
- Tests that relied on the old behaviour were changed: documents that end in a table now have one more
  paragraph, and four table fixtures now state a fixed layout.

Not run here, they need Windows with Office 2010: comparison with `WINWORD.EXE`.
