# App Profiles: Word, Excel & PowerPoint

Reference table for `scripts/office_diff/office_craft_diff.py --app {word,excel,powerpoint}`.

## 1. Executables, Corpora & Adapters

| Field | Word (`--app word`) | Excel (`--app excel`) | PowerPoint (`--app powerpoint`) |
|---|---|---|---|
| ATBOffice Editor | Quire (`-m atboffice quire`) | Ledger (`-m atboffice ledger`) | Lectern (`-m atboffice lectern`) |
| Origin Executable | `WINWORD.EXE` | `EXCEL.EXE` | `POWERPNT.EXE` |
| COM ProgID | `Word.Application` | `Excel.Application` | `PowerPoint.Application` |
| Main Window / Canvas Class | `OpusApp` / `_WwG` | `XLMAIN` / `EXCEL7` | `PPTFrameClass` / `paneClassDC` |
| Corpus Directory | `tests/docs/full_corpus/word/` (2,906 files) | `tests/docs/full_corpus/excel/` (954 files) | `tests/docs/full_corpus/powerpoint/` (844 files) |
| All Extensions | `.docx`, `.dotx`, `.docm`, `.dotm`, `.doc`, `.dot` | `.xlsx`, `.xltx`, `.xlsm`, `.xltm` | `.pptx`, `.potx`, `.ppsx`, `.pptm`, `.ppsm`, `.potm` |
| OOXML Extensions | `.docx`, `.dotx`, `.docm`, `.dotm` | `.xlsx`, `.xltx`, `.xlsm`, `.xltm` | `.pptx`, `.potx`, `.ppsx`, `.pptm`, `.ppsm`, `.potm` |
| Prior Failure Section | `2026-12-15-msoffice2010-clone.md` §4.1 (`W-01`–`W-19`) | `2026-12-15-msoffice2010-clone.md` §4.2 (`X-01`–`X-15`) | `2026-12-15-msoffice2010-clone.md` §4.3 (`P-01`–`P-18`) |
| Runtime Edit Suite | `scripts/edit_actions_docx.py` | `scripts/edit_actions_xlsx.py` | `scripts/edit_actions_pptx.py` |
| Format Adapter Module | `atboffice.modules.writer.io.adapters` | `atboffice.modules.spreadsheet.io.adapters` | `atboffice.modules.presentation.io.adapters` |
| Round-Trip Write Call | `write_document(doc, dst, WriteOptions(preserve_unknown=True))` | `write_workbook(wb, dst, WriteOptions(preserve_unknown=True, extras={"source_opc": src}))` | `wadapter.write(pres, dst, WriteOptions(extras={"format": ext}))` |
| Control Layer Edits | `quire.text.insert` | `ledger.cell.set_values`, `ledger.cell.set_formulas`, `ledger.comment.set` | `lectern.shape.insert`, `lectern.notes.set`, `lectern.comment.add` |

## 2. Critical OOXML Part Prefixes (`core-archives-compare`)
- **Word (`word/`)**: `word/media/`, `word/charts/`, `word/diagrams/`, `word/embeddings/`, `word/activeX/`, `word/vbaProject.bin`, `word/document.xml`, `word/styles.xml`, `word/numbering.xml`, `word/header`, `word/footer`, `word/comments.xml`, `word/footnotes.xml`, `word/endnotes.xml`, `word/theme/`
- **Excel (`xl/`)**: `xl/media/`, `xl/charts/`, `xl/drawings/`, `xl/diagrams/`, `xl/embeddings/`, `xl/activeX/`, `xl/vbaProject.bin`, `xl/workbook.xml`, `xl/worksheets/sheet`, `xl/styles.xml`, `xl/sharedStrings.xml`, `xl/pivotTables/`, `xl/pivotCache/`, `xl/tables/`, `xl/slicers/`, `xl/timelines/`, `xl/comments`, `xl/theme/`
- **PowerPoint (`ppt/`)**: `ppt/media/`, `ppt/charts/`, `ppt/diagrams/`, `ppt/embeddings/`, `ppt/activeX/`, `ppt/vbaProject.bin`, `ppt/slides/slide`, `ppt/slideMasters/`, `ppt/slideLayouts/`, `ppt/theme/`, `ppt/comments/`, `ppt/notesSlides/`

## 3. Known Format Gaps to Watch For
- **Word**: Binary `.doc`/`.dot` and `.dotm` handling — check `DOCX_EXTENSIONS` in `src/atboffice/modules/writer/io/adapters.py`.
- **Excel**: `.xltm` macro-enabled template support — check `XLSX_EXTENSIONS` in `src/atboffice/modules/spreadsheet/io/adapters.py`. Always pass `source_opc` on write or unknown OOXML parts will be dropped!
- **PowerPoint**: `.ppsm`/`.potm` macro-enabled extensions and synthesized `notesMaster1.xml` theme/ordering checks.

## 4. Live Office 2010 COM Reopen Settings (`BASE_PY`)
- **Always** isolate via `DispatchEx` / `_launch_office_app(app_key)` and wrap with `ModalDialogWatchdog(pids)`.
- **Word**: `DisplayAlerts = 0`, `AutomationSecurity = 3`, `Documents.Open(path, ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False)`.
- **Excel**: `DisplayAlerts = False`, `AskToUpdateLinks = False`, `AutomationSecurity = 3`, `Workbooks.Open(path, UpdateLinks=0, ReadOnly=True, IgnoreReadOnlyRecommended=True, CorruptLoad=0)`.
- **PowerPoint**: `AutomationSecurity = 3`, `Presentations.Open(path, ReadOnly=True, Untitled=False, WithWindow=True)`.
- On any `com_error` or `repair_dialog_detected`, bisect minimal single-feature fixtures to isolate the exact offending XML part/relationship/XSD order before drafting `docs/clone/YYYY-MM-DD-<app>-todo.md`.

## 5. Existing Baseline Screenshots to Reuse
- `screenshots/msoffice2010_audit/msoffice/<app>/`
- `screenshots/msoffice2010_big_files/msoffice/<app>/`
- `screenshots/msoffice2010_full_corpus/msoffice/<app>/`
- UI evidence JSON seeds: `docs/clone/evidence/msoffice2010_ui/`

## 6. Interactive CRUD Scratch Layout & Edit-Mode Rules
- Output root: `screenshots/<app>_craft_diff/interactive_crud/<scenario_id>/`
  - `work/work_copy.<ext>` & `work/office_work.<ext>` — isolated writable copies (originals in `tests/docs/` are never modified)
  - `saves/` — `step_00_source.<ext>`, `step_XX_atb.<ext>`, `step_XX_office.<ext>`
  - `shots/` — `step_00_idle_atb.png`, `step_XX_edit_crop_{idle,active}.png`, `step_XX_after_atb.png`, `step_XX_reload_atb.png`, `step_XX_office.png`, `step_XX_atb_in_office.png`
- Edit-mode distortion rules:
  - **Lectern**: 4px inset crop inside shape bbox (`min_ssim=0.90`, `min_layout=0.92`).
  - **Ledger**: pixel crop on plain cells; `geometry_bounds` check on formula/formatted cells.
  - **Quire**: modal edit-mode checks on textboxes/table cells; caret/reflow checks on live paragraphs.

## 7. Paired Edit-Mode Audit Scratch Layout (`edit_mode_audit/`)
- Output root: `screenshots/<app>_craft_diff/edit_mode_audit/<file_slug>/`
  - `work/atb_copy.<ext>` & `work/office_copy.<ext>` — isolated writable copies (originals in `tests/docs/` are never touched)
  - `shots/el_XX_{office,atb}_{idle,edit}_{full,crop,inner}.png` — raw captures & crops
  - `shots/el_XX_4panel_{full,crop}.png` — labeled 2×2 contact sheets (`BASE_PY` Pillow)
  - `shots/el_XX_2panel_atb.png` — labeled 1×2 contact sheets (`ATB_PY` Qt `QPainter` in `--skip-ms-live`)
- Dual-engine identity verification: Office verifies `Selection.Type == 3` + shape name (PPTX), `ActiveCell.Address` + `VK_F2`/`VK_ESCAPE` poll (Excel), or `SeekView`/`Information(12)`/paragraph text (Word); ATBOffice verifies live editor ownership strictly after real `QTest` clicks (`CLICK_FAILED` if not entered).
