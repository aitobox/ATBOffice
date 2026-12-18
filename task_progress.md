# Epic #695 — MVC Refactor: Quire (Word Processor)

**Branch:** `agent/epic-695-mvc-quire`  ·  **Base:** `main@be366e5`
**Mode:** Serial + Full-Epic Batch (single branch, single consolidated PR)
**Spec:** `docs/superpowers/specs/2026-12-17-mvc-refactor-epic-quire.md`

## Execution Queue (topological)

| # | Task | Issue | Depends On | Status |
|---|------|-------|-----------|--------|
| 1 | Q1 refactor(writer/io): FormatAdapter plugins + QuireWindow open/save via registry | #696 | #677 | pending |
| 2 | Q2 refactor(writer/models): DocPos/Selection to models, mailmerge print out of models, QuireSession | #697 | #678,#681 | pending |
| 3 | Q3 feat(writer/views): CanvasView relayout + caret sync on QuireSession ChangeEvents | #698 | #697 | pending |
| 4 | Q4 refactor(writer/commands): Quire command groups in Control | #699 | #679,#680,#697,#698 | pending |
| 5 | Q5 refactor(writer/input): typing/IME through quire.text.insert | #700 | #697,#699 | pending |
| 6 | Q6 feat(writer/commands): quire.read.* commands | #701 | #679,#697 | pending |
| 7 | Q7 refactor(writer/dialogs): dialogs return command payloads | #702 | #699 | pending |
| 8 | Q8 test(writer): headless round-trip suite | #703 | #682,#696,#700,#701,#702 | pending |
| 9 | Q9 chore(writer): layer boundary gate + slim QuireWindow | #704 | #699,#702,#703 | pending |

Foundation issues #677–#682 (Epic #675) are merged on main.

## Notes
