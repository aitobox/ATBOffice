# Epic #943: Quire caret below tables, floating table clicks and wrapping edge cases (#944–#948)

**Branch:** `agent/epic-943-quire-table-wrap-r2` (base `main@9d299d0f`)

One branch, one PR; issue-scoped commits.

| Issue | Subject | Status |
|---|---|---|
| #945 | Clicks beside and below a floating table | done |
| #944 | A paragraph below a table on its own page, double-click below a table | done |
| #947 | Up/Down in tables of headers, footers and text boxes, tables over many pages | done |
| #946 | Wrapping in cells from the margin, reflow for objects in tables and floating tables | done |
| #948 | allowOverlap="0" for every wrap mode, turned objects and either object | done |

Worth knowing:

- #944: A single click below a table that ends its page changes nothing in the document; a double-click
  starts the paragraph, as Click and Type does in Word.
- #945: A table set to float that is taller than its column flows with the text, and is hit like any other.
- #946: The left and right margins of an object laid out in its cell are those of the cell, in the page
  layout and in the wrapping. Objects with "Layout in table cell" off still count from the page.
- #947: Tables in footnotes were not laid out at all; they are now. Home and End in tables outside the body
  work as before.
- #948: Objects of the header and footer do not push those of the body. A test of #938 that let an object
  overlap one that forbids it was changed.

Not run here, they need Windows with Office 2010: comparison with `WINWORD.EXE`.

Known limits: a footnote table higher than 80 % of the page is left out, since footnotes do not go on on the
next page. Objects in one table cell that may not overlap are not moved apart. Tables in text boxes that are
themselves in a header are not in reach of the caret, as before.
