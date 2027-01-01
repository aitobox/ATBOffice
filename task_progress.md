# Epic #1345: `atboffice.embed`, an API for PySide6 hosts

**Branch:** `agent/epic-1345-upstream-embed` (base `main@de219d5`), one pull request for all subtasks.

| Step | Issue | Subject | Status |
|---|---|---|---|
| 1 | #1346 | import seams, guarded dialogs, architecture gate | done |
| 2 | #1347 | missing fonts, dictionaries and catalogs; ancestor-scoped theme | done |
| 3 | #1348 | silent read-only mode in the three editors | done |
| 4 | #1349 | the facade: runtime, probe, base class, passwords, factory | done |
| 5 | #1350 | the three embed widgets | done |
| 6 | #1351 | verification suite and CI gates | done |

Notes:
- #1346: a command whose dialog is not in the build logs a warning and does nothing; menus grey
  it out (`core/optional_modules.py`). A validation alert that cannot be shown takes the
  default button of its style.
- #1348: Quire's `refuses_edit()` refuses silently; the grid's protection guards do the same and
  `core/read_only.py` `@edits` guards the commands that had none. In Lectern, a double-click on
  text opens it for selecting and copying only.
- #1349: `core/editor_window.py` keeps the views from calling methods of the host's window that
  happen to have the name of an editor window's.
- #1350: found on the way: Ledger lost edits that changed a cell or a column in place when an
  opened `.xlsx` was saved, because the workbook was not marked as changed. Fixed for the
  standalone editor too, with `tests/modules/spreadsheet/test_edits_reach_the_saved_file.py`.
- The design spec named in the Epic is not in the repository; the issues were followed.
- The release tag `v1.9.0` is not part of this work.
