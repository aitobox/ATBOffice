# Epic #705 — MVC Refactor: Lectern (Presentations)

**Branch:** `agent/epic-705-mvc-lectern`  ·  **Base:** `main@d2b63ef`

| # | Subtask | Issue | Depends on | Status |
|---|---|---|---|---|
| 1 | P1 refactor(presentation/io): FormatAdapter plugins + window/DesignFileReader | #706 | #677 | done: PptxFormatAdapter registered; window save/open/recovery/design reader use registry |
| 2 | P2 feat(presentation/control): LecternSession + synchronous diff undo | #707 | #678,#681 | done: LecternSession + DeckRecorder, window history shares the recorder, refresh_after_external_change |
| 3 | P3 fix(presentation): unique Shape IDs, flush inline editors, scene sync | #708 | #707 | done: ensure_unique_shape_ids in reader, canvas and session edits (slide shapes keep their ids; only inherited placeholder copies are renamed); flush_pending_edits commits open text editors. Audit: the inline editor text and load-time id renames were the only view-only state |
| 4 | P4 refactor(presentation/commands): command groups | #709 | #679,#680,#707,#708 | done: 45 lectern.* commands in 7 groups (slides, shapes, text, tables, chart/smartart, transition/animation, notes/comments), registered in COMMAND_PROVIDERS; UI z-order/group/ungroup share tools/arrange.py. Partial: most toolbar/ribbon handlers still edit the model directly and record through the diff history |
| 5 | P5 feat(presentation/commands): read tools | #710 | #679,#707,#708 | done: lectern.read.list_slides/get_slide/render_slide_png; the renderer is looked up by dotted path (views stay out of commands) and drawing needs a QApplication |
| 6 | P6 refactor(presentation/dialogs): dialogs/panes emit commands | #711 | #709 | done (partial): LecternWindow.run_command; layout pane (workspace.command_runner) and chart Datasheet run lectern.* commands. Still direct: background dialog (sets design background and omit-master), transition/animation panes, format shape, SmartArt pane |
| 7 | P7 test(presentation): headless round trip | #712 | #682,#706,#710,#711 | done: tests/presentation/test_lectern_headless_e2e.py (open, read, 8 edits, undo/redo, save, reopen; customXml and untouched slide1.xml byte-identical). A .pptx stores numeric shape ids, so session ids become the file's ids on save |
| 8 | P8 chore(presentation): layer gate + slim LecternWindow | #713 | #709,#711,#712 | done (partial): layer gate on for presentation models, io (new rule) and commands, with zero violations. LecternWindow not slimmed further: the remaining direct-edit handlers are still in use (see P4/P6) |

Rules: one branch, one PR; issue-scoped commits; no per-subtask PR.
