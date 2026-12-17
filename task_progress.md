# Epic #675 — MVC Refactor: Shared Core (mvc-common)

**Branch:** `agent/epic-675-mvc-common`  ·  **Base:** `main@87ed3ae`
**Mode:** Serial + Full-Epic Batch (single branch, single consolidated PR)
**Spec:** `docs/superpowers/specs/2026-12-17-mvc-refactor-epic-common.md`

## Execution Queue (topological)

| # | Task | Issue | Depends On | Status |
|---|------|-------|-----------|--------|
| 1 | C0 test(arch): zero-regression baseline + layer boundary skeleton | #676 | — | **done** |
| 2 | C1 feat(model): FormatAdapter, FormatRegistry, crypto pre-stage | #677 | #676 | **done** |
| 3 | C2 feat(control): DocumentSession, SessionManager, ChangeEvent | #678 | #677 | **done** |
| 4 | C3 feat(control): CommandSpec/Registry/Bus, errors, JSON Schema | #679 | #678 | **done** |
| 5 | C4 feat(core): ActionSpec -> CommandBus bridge | #680 | #679 | **done** |
| 6 | C5 feat(core/undo): session-owned UndoService + origin tagging | #681 | #678,#679 | **done** |
| 7 | C6 feat(runtime): headless QGuiApplication bootstrap | #682 | #677,#679 | **done** |
| 8 | C7 feat(mcp): atboffice-mcp stdio + opt-in localhost server | #683 | #679,#681,#682,(#691) | **done** |
| 9 | C8 feat(mcp/ui): show_document + live co-editing | #684 | #678,#681,#683 | **done** |
| 10 | C9 docs(arch): MVC guide + AGENTS.md rule | #685 | #680,#683 | **done** |
| 11 | C10 test(model): FormatAdapter entry-point plugin proof | #686 | #677,#685 | **done** |

## Outstanding within completed tasks
- None. #678's shell integration landed with the C4/C5 shell work, as planned, so the
  shared files were edited once.

## Carried to the editor epics (stated in the PR body)
- `BaseOfficeWindow.adopt_document_model` is implemented for Ledger, the pilot editor.
  Quire (#695) and Lectern (#705) refuse `show_document` with a clear reason until
  their own epics land; the refusal is covered by a test.
- No `ActionSpec.command` binding is migrated yet: the bridge keeps all 555
  `set_handler` bindings working, and each editor epic migrates its own actions.

## Notes
- #683 (C7) lists a cross-epic prerequisite on Ledger L4 (#691), which lives in Epic #687.
  Per the Full-Epic Batch override, C7 ships the **generic** MCP tool surface here; the
  `ledger.read.range` end-to-end leg is covered when Epic #687/#691 lands.

## Baseline (recorded at C0)
See `docs/testing/mvc-refactor-baseline.md`. At `main@87ed3ae`:
- `ruff check .` -> All checks passed
- `ruff format --check .` -> 1549 files already formatted
- `mypy src/atboffice/core` -> Success: no issues found in 17 source files
- `pytest -n auto` -> green (466 test files, 530 src modules)
- New gate: `tests/architecture/test_layer_boundaries.py` (25 tests)

## Verification after the epic
- Full suite after C1: `1 failed, 5017 passed, 29 skipped` — the failure was
  `tests/test_audit_tools.py::test_source_diff_auditor_clean` flagging
  `BaseFormatAdapter.read/write` as unimplemented stubs; fixed in `a8ab9a7` by
  refusing with the typed `UnsupportedFormatError` those adapters already advertise.
- New tests added by this epic: architecture 25, format registry 72, plugin
  entry point 16, document session 44, command bus 71, undo origin 25, headless
  runtime 26, action registry +12, session/window integration 16, MCP 68,
  options dialog +6.
- `mypy` now gates `src/atboffice/core`, `src/atboffice/model` and
  `src/atboffice/control` in CI, which also installs the `mcp` extra so the MCP
  end-to-end tests run rather than skip. `src/atboffice/mcp` type-checks clean
  locally but is left out of CI because it needs that optional SDK.
