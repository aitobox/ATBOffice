# Epic #1353: audit remediation for `atboffice.embed`

**Branch:** `agent/epic-1353-upstream-embed-audit` (base `main@218e3e7`), one pull request for all subtasks.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1354 | `is_dirty()` without side effects, `can_redo()`, live format signals in slide text | done |
| 2 | #1355 | `office_only` of the factory, stale password, host translator in `en` | done |
| 3 | #1356 | typing of `atboffice.embed`, guide | done |
| 4 | #1357 | subprocess tests without an installed package, full verification | done |

Notes:
- #1354: `QGraphicsTextItem` has no signal for a moved caret, so the widget watches the key and mouse
  events of its scene. Only `isModified()` tells whether an open text is unsaved: its undo steps
  outlive a save.
- #1354: found on the way: opening a table cell left an undo step that emptied it. Fixed for the
  standalone editor too.
- #1356: `mypy src/atboffice/embed` passes; `ci.yml` does not run it yet.
