# Epic #695 — MVC Refactor: Quire (Word Processor)

**Branch:** `agent/epic-695-mvc-quire`  ·  **Base:** `main@be366e5`
**Mode:** Serial + Full-Epic Batch (single branch, single consolidated PR)
**Spec:** `docs/superpowers/specs/2026-12-17-mvc-refactor-epic-quire.md`

## Execution Queue (topological)

| # | Task | Issue | Depends On | Status |
|---|------|-------|-----------|--------|
| 1 | Q1 refactor(writer/io): FormatAdapter plugins + QuireWindow open/save via registry | #696 | #677 | done |
| 2 | Q2 refactor(writer/models): DocPos/Selection to models, mailmerge print out of models, QuireSession | #697 | #678,#681 | done |
| 3 | Q3 feat(writer/views): CanvasView relayout + caret sync on QuireSession ChangeEvents | #698 | #697 | done |
| 4 | Q4 refactor(writer/commands): Quire command groups in Control | #699 | #679,#680,#697,#698 | done |
| 5 | Q5 refactor(writer/input): typing/IME through quire.text.insert | #700 | #697,#699 | done |
| 6 | Q6 feat(writer/commands): quire.read.* commands | #701 | #679,#697 | done |
| 7 | Q7 refactor(writer/dialogs): dialogs return command payloads | #702 | #699 | done |
| 8 | Q8 test(writer): headless round-trip suite | #703 | #682,#696,#700,#701,#702 | done — tests/writer/test_quire_headless_e2e.py: open .docx, outline/find, edit, table/bookmark/field, undo/redo, save, reopen, custom part kept, no widgets |
| 9 | Q9 chore(writer): layer boundary gate + slim QuireWindow | #704 | #699,#702,#703 | done — writer models, io and commands gated; shape text layout moved to layout/shape_text.py and picture adjustments to models/picture_style.py (views re-export); io uses models.editing; dead doc_actions wrappers removed. imgdiff/run_action_suites not run here |

Foundation issues #677–#682 (Epic #675) are merged on main.

## Notes
- Q1: six writer adapters (`writer/io/adapters.py`) registered through
  `EDITOR_ADAPTER_PROVIDERS`; `QuireWindow.do_open/do_save` go through `read_document` /
  `writer_for`. The lossy TXT warning is returned in `ReadResult.warnings` and the window
  shows it; the `.docx` compatibility prompt stays in the window. `.zip` Markdown bundles
  are saved but not claimed on open (as before).
- Q2: `models/position.py` (DocPos, Selection, DocRange; re-exported by caret_controller),
  `models/snapshot.py` (SNAPSHOT_PARTS, snapshot/restore). Mail-merge PDF drawing moved to
  `layout/merge_pdf.py`; `models/` has no PySide6 imports. `TextEditRecorder` moved to
  `writer/commands/text_history.py` and works on a `TextEditHost` (canvas or session);
  `views/text_history.py` re-exports. `QuireSession` (`writer/commands/session.py`,
  registered for kind "writer") with `text_edit`, `run_undoable`, caret clamping and a
  `LayoutService` (`pagination`, `page_of`, `pages_of`).
- Q3: `QuireSession.bind_view(canvas)` — while bound, caret/selection are the canvas's,
  `text_edit` uses the canvas's recorder and `run_undoable` runs through
  `canvas.run_undoable`; the layout service reads the live pagination. `QuireWindow`
  binds in `ensure_session`; agent ChangeEvents call `canvas.sync_after_external_edit()`
  (clamps both selection ends, relayout) unless the event says the canvas already showed it.
- Q4: 20 commands in `writer/commands/{format,insert,tables,review,sections}.py`, listed by
  `quire_commands()` and added to `COMMAND_PROVIDERS`. Ranges are `TextRange` (story +
  `[paragraph, offset]` pairs; the selection when left out). Bodies record through
  `QuireSession.edit` (one step inside the bus macro; the bus commits). Shared model edits
  moved to `models/editing.py`; `views/doc_actions.py` insert/bookmark/hyperlink helpers now
  call the command-layer functions. Not done here: footnotes, captions, TOC, cross-refs,
  watermark, columns and the other dialog-only actions stay view-side (Q7 covers dialogs).
  A command that changes nothing still leaves an empty undo step (core bus behaviour,
  also true for Ledger).
- Q5: `quire.text.insert` (`writer/commands/text.py`, `undoable=False` so the bus adds no
  macro and the "键入" steps still merge by word). Keyboard typing and IME commits go through
  `CaretController.type_text` → `text_sink`, which the canvas points at the bus while a
  session is bound (`attach_session`); the command calls back `canvas.type_text`, so smart
  quotes, AutoCorrect and overtype are unchanged. Headless it types at the caret with the
  caret formatting. Measured about 2.2 ms vs 2.0 ms per key offscreen; the test allows 50%
  or 2 ms. `QuireSession.record_text` records quietly for command bodies.
- Q6: `quire.read.outline` (headings, sections, bookmarks, tables, comments, stories),
  `quire.read.text` (paragraphs of a story, a range, or a table's cells), `quire.read.find`
  (text/regex, case, whole word; offsets mapped across tabs and objects) and
  `quire.read.selection`, all `read_only`; every reported range feeds the Q4 commands.
- Q7: the only dialogs that edited the document themselves now call model helpers
  (`models/editing.replace_in_paragraph` / `replace_word_everywhere` for Spelling,
  `models/table.apply_table_properties` for Table Properties); a test bars in-place text
  edits under `dialogs/`. `QuireWindow.run_command` sends dialog results through the bus:
  Hyperlink → `quire.insert.hyperlink`, Bookmark → `quire.insert.bookmark` /
  `.delete_bookmark` in one undo macro. Not moved to the bus (no matching command or a
  different insertion point): Font, Paragraph, Insert Table, Page Setup (writer_view),
  Bullets, Footnote, Cross-reference, Find & Replace; they still return data and apply
  through `_apply_dialog`.
