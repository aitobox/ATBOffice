# Epic #1345: `atboffice.embed`, an API for PySide6 hosts

**Branch:** `agent/epic-1345-upstream-embed` (base `main@de219d5`), one pull request for all subtasks.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1346 | import seams, guarded dialogs, architecture gate | done |
| 2 | #1347 | missing fonts, dictionaries and catalogs; ancestor-scoped theme | done |
| 3 | #1348 | silent read-only mode in the three editors | done |
| 4 | #1349 | the facade: runtime, probe, base class, passwords, factory | open |
| 5 | #1350 | the three embed widgets | open |
| 6 | #1351 | verification suite and CI gates | open |

Notes:
- #1346: a command whose dialog is not in the build logs a warning and does nothing; menus grey
  it out (`core/optional_modules.py`). A validation alert that cannot be shown takes the
  default button of its style.
- #1348: Quire's `refuses_edit()` refuses silently; the grid's protection guards do the same and
  `core/read_only.py` `@edits` guards the commands that had none. In Lectern, a double-click on
  text opens it for selecting and copying only.
