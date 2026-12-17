# Epic #675 — MVC Refactor: Shared Core (mvc-common)

**Branch:** `agent/epic-675-mvc-common`  ·  **Base:** `main@87ed3ae`
**Mode:** Serial + Full-Epic Batch (single branch, single consolidated PR)
**Spec:** `docs/superpowers/specs/2026-12-17-mvc-refactor-epic-common.md`

## Execution Queue (topological)

| # | Task | Issue | Depends On | Status |
|---|------|-------|-----------|--------|
| 1 | C0 test(arch): zero-regression baseline + layer boundary skeleton | #676 | — | **done** |
| 2 | C1 feat(model): FormatAdapter, FormatRegistry, crypto pre-stage | #677 | #676 | **done** |
| 3 | C2 feat(control): DocumentSession, SessionManager, ChangeEvent | #678 | #677 | pending |
| 4 | C3 feat(control): CommandSpec/Registry/Bus, errors, JSON Schema | #679 | #678 | pending |
| 5 | C4 feat(core): ActionSpec -> CommandBus bridge | #680 | #679 | pending |
| 6 | C5 feat(core/undo): session-owned UndoService + origin tagging | #681 | #678,#679 | pending |
| 7 | C6 feat(runtime): headless QGuiApplication bootstrap | #682 | #677,#679 | pending |
| 8 | C7 feat(mcp): atboffice-mcp stdio + opt-in localhost server | #683 | #679,#681,#682,(#691) | pending |
| 9 | C8 feat(mcp/ui): show_document + live co-editing | #684 | #678,#681,#683 | pending |
| 10 | C9 docs(arch): MVC guide + AGENTS.md rule | #685 | #680,#683 | pending |
| 11 | C10 test(model): FormatAdapter entry-point plugin proof | #686 | #677,#685 | pending |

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
