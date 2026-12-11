# Phase 14: UI entry-point audit — issues to fix or improve

## Context
This is a systematic review of every UI entry point (menus, toolbar and ribbon buttons, context menus, shortcuts, mouse/key/drag events) across the Start Center, Quire, Ledger and Lectern, taken at commit `91020d7` (2026-12-11). It lists concrete defects and missing details, with mixed text/image layout as a focus area. The items are tracked as GitHub Epics and subtasks; see **§5 GitHub tracking** at the end.

Method: three parallel static audits (one per editor, plus the shared shell) read the code and cited file:line. The items marked ✔ were then checked directly in the source. Unmarked items are from the static read and should get a reproducing test before they are fixed. None of this was run in the live app.
Paths are relative to `src/atboffice/`. Severity: **P0** data loss, crash or security. **P1** a functional bug a user will hit. **P2** a missing feature compared with Office 2003. **P3** polish, i18n or theme.

---

## 0. Cross-cutting (all editors)

| # | Sev | Issue | Where |
|---|---|---|---|
| X1 | P1 ✔ | A file that fails to open still shows and registers an empty window, and the broken entry stays in Recent Files. | `core/window_manager.py:269-279` (+ ledger/lectern twins) |
| X2 | P1 | Opening a file that is already open makes a second window editing the same file; there is no "already open" check. | `core/window_manager.py`, `ui/shell/base_window.py` |
| X3 | P1 ✔ | Autosave runs on the UI thread. `_worker_thread` is never started, so large documents freeze on every autosave tick. | `core/recovery_service.py:61,126-129,185-200` |
| X4 | P1 | Ctrl+D is globally bound to Format > Font. That clashes with Excel Fill Down and PowerPoint Duplicate. Shift+F3 is bound to Ledger's insert_function inside Quire. | `ui/shell/mac_menu.py:446-451,475` |
| X5 | P1 | 198 silent `except …: pass` blocks break rule 6 (errors must be visible or logged). The worst are `docx_reader.py` (31), `xlsx_reader.py` (25), `xmlss_io.py` (14), `base_window.py` (10), `start_center.py` (4), `window_manager.py` (4), `calc/dag.py:625-629,693-697`. | grep `except.*:\n\s*pass` |
| X6 | P2 | Only the Start Center accepts drag-and-drop. Quire, Ledger and Lectern windows cannot take dropped files or images, and the Start Center routes any unknown type (images, folders) to Quire. | `start_center.py:993-998`, `window_manager.py:413` |
| X7 | P3 | Start Center > Open's filter leaves out types the window manager supports: pptm/ppsx/potx/pps/pot, xlsm/xltx, docm/dotx/md. | `start_center.py:829-836` vs `window_manager.py:30-51` |
| X8 | P3 | The default save format is one global value ("docx"), so Ledger and Lectern get no suggested extension. | `base_window.py:1068-1079` |
| X9 | P3 | A theme change only re-checks the menus of the current window. | `base_window.py:351-376` |
| X10 | P3 | User-facing strings that should not be shown: the "Open Failed" source is English, and a developer-only "run scripts/fetch_corpora.py" message is reachable. | `base_window.py:559-593` |
| X11 | P3 | Updater: repeated clicks start parallel checks and stack dialogs; there is no "skip this version"; a 404 is reported as a network error. | `core/updater.py:185-210` |
| X12 | P3 | Hard-coded colours and fonts in dialogs ignore ThemeTokens (rule 4): about, update, license, options, theme, templates, in-app save-as, the Start Center stylesheet, the Lectern master bar, the slides pane, Ledger's filter dropdown and editor highlight. | `ui/dialogs/*`, `start_center.py:60-210` |
| X13 | P3 | Format Painter double-click "sticky" mode is promised in the tooltips of all three editors, and none of them implements it. | quire `canvas_input.py:57-114`, ledger `ledger_formatting.py:491-544`, lectern `lectern_commands.py:1228-1295` |
| X14 | P3 | Font combos in all three editors are hard-coded 8-font lists, not the system fonts. | `quire_toolbars.py:516-576`, `ledger_toolbars.py:430-473`, `lectern_toolbars.py:600-611` |

---

## 1. Quire (word processor)

### 1A. Mixed text and image layout (focus area)
Wrap support today: Inline, Square, Top-Bottom, Behind and In-Front render. Tight and Through work only with a polygon imported from DOCX and otherwise act like Square. Through is identical to Tight. There is no "Edit Wrap Points".

| # | Sev | Issue | Where |
|---|---|---|---|
| Q1 | P0 | Floating pictures and shapes anchored inside **table cells** are never laid out or drawn, and neither are those in header/footer tables. Letterhead logos disappear. | `layout/pagination.py:2262-2287,656-673`, `table_layout.py` |
| Q2 | P1 | Square-wrapped header/footer floats do not push body text aside. | `pagination.py:695-737` |
| Q3 | P1 | Clicking text that sits over a **behind-text** image selects the image, so the caret cannot be placed there (watermarks, backgrounds). | `float_edit.py:119-131`, `canvas_input.py:315` |
| Q4 | P1 | Objects in table cells and headers/footers cannot be selected, resized, cropped or deleted, because hit-testing skips them. | `float_edit.py:88-89`, `float_at` |
| Q5 | P1 | Dragging a float across a page boundary jumps, because the page index is dropped. | `canvas_input.py:361-365,443-447`, `float_edit.py:226-248` |
| Q6 | P1 | Dragging an **inline** picture moves nothing but records an undo step and marks the document dirty. Word reflows it to the drop point. | `float_edit.py:203-211,226-248` |
| Q7 | P2 | Switching to Tight/Through builds no wrap outline, so the result looks like Square. | `canvas_object_commands.py:157-164`, `layout/wrap.py:323-327` |
| Q8 | P1 | Converting inline to floating places the object at margin + 72 pt and paragraph + 12 pt, so it jumps away. | `canvas_object_commands.py:112-119` |
| Q9 | P1 | Inserted pictures are capped only to the page text width: not the column or cell width, and no height cap. `0.75×px` assumes 96 DPI, so 300-DPI scans come in huge. | `quire_commands.py:492-498` |
| Q10 | P1 ✔ | Every pasted image is named `media/clipboard.png` or `media/pasted.<ext>`, and that name is the pixmap cache key, so a second, different pasted image shows as the first. Also check part-name collisions on save. | `quire_commands.py:499-506`, `canvas_input.py:1190,1269`, `canvas_paint_objects.py:129` |
| Q11 | P3 | The wrap box ignores rotation and effectExtent. inside/outside alignment ignores odd/even pages. Inline width/height ignore rotation. | `wrap.py:173-254`, `portions.py:1603-1619` |
| Q12 | P3 | With exact line spacing, a tall inline picture overflows into the next lines instead of being clipped. | `portions.py:2094-2097` |
| Q13 | P2 | With an object selected: no arrow-key nudge, Ctrl+C/X/V acts on text, there is no multi-select or rubber band, and Align/Distribute works on one object only. | `canvas_input.py:681-703`, `quire_commands.py:722-748`, `canvas_editing.py:958` |
| Q14 | P1 | IME input with a text box selected deselects the box and types into the body, while plain typing goes into the box. | `canvas_input.py:863-864` vs `689-701` |
| Q15 | P3 | A rotate handle is shown on inline pictures, and the selection frame is not rotated. Resize preview ignores Shift aspect-lock. | `float_edit.py:164-200`, `canvas_paint_objects.py:839` |
| Q16 | P2 | Format Object has no aspect lock, scale %, crop values, alt text, brightness/contrast, or "relative to" options. | `format_object_dialog.py:101-139` |
| Q17 | P2 | AutoShapes insert at a fixed size and spot; there is no click-drag drawing. Default colours are hard-coded. | `canvas_editing.py:860-920` |

### 1B. DOCX round-trip and paste
| # | Sev | Issue | Where |
|---|---|---|---|
| Q18 | P0 ✔ | `_parse_vml_style` converts only pt/in/px. cm, mm and emu stay **strings** and reach arithmetic in layout, likely a TypeError or a missing picture. | `io/docx_reader.py:3941-3970` → `wrap.py:205`, `portions.py:1603` |
| Q19 | P1 | VML pictures ignore `w10:wrap` and `mso-position-*`, so they all become Square (or Behind when z<0). | `docx_reader.py:3886-3902` |
| Q20 | P0 | A crop made in Quire on an imported picture saves the original `srcRect` at the new size, so the picture comes out squashed and uncropped. | `float_edit.py:250-278`, `io/drawing_patch.py:79-116` |
| Q21 | P0 | Move, resize or rotate of VML (`w:pict`) objects is lost on save. | `drawing_patch.py:118-124` |
| Q22 | P0 | Wrap, colour and line commands, or just pressing OK in Format Object, drop the verbatim XML. Glow, 3D and gradient are lost, and the fill is forced to solid. | `canvas_object_commands.py:65-70,612` |
| Q23 | P0 | Copy and cut keep text only (HTML has no images or tables, and plain text has U+FFFC), so **cut then paste loses pictures and tables**. | `io/clipboard_html.py:52-73`, `canvas_input.py:1109-1124,1244-1248` |
| Q24 | P2 | Pasted HTML keeps run formatting only (alignment, indent, list and style are lost). There is no Paste Special or "keep text only". There is no drag-and-drop of text or image files. | `canvas_input.py:1159-1184` |
| Q25 | P2 | Not read or written: layoutInCell, allowOverlap, locked, simplePos, wp14:sizeRelH/V, effectExtent (the writer hard-codes them). | `docx_reader.py:3669-3797`, `docx_writer.py:1855-1898` |
| Q26 | P1 | .txt files open as UTF-8 with replace, so GBK/GB18030 files open garbled. | `quire_window.py:1593-1609` |
| Q27 | P3 | Insert Picture: the filter has no emf/wmf/svg/tif, and an image that cannot be decoded fails silently. | `quire_commands.py:386-395,488-490` |

### 1C. Formatting, lists, sections
| # | Sev | Issue | Where |
|---|---|---|---|
| Q28 | P1 ✔ | Bullets and Numbering toggle hard-coded `numId` "1"/"2". A blank document has no numbering definitions, so it likely shows nothing. Imported documents get whatever list 1/2 is. | `views/canvas_editing.py:119-137`, `portions.py:438-442` |
| Q29 | P1 | The Font dialog is seeded from the caret run, then writes all ~27 fields to the whole selection, so mixed formatting is overwritten. | `quire_window.py:733-777` |
| Q30 | P1 | The Paragraph dialog copies the first paragraph's tabs, indents and spacing to every selected paragraph, and drops the `*_explicit` and `*_auto` flags. | `quire_window.py:788-803`, `dialogs/paragraph_dialog.py:394,401` |
| Q31 | P2 | The Paragraph dialog has no Asian Typography (中文版式) tab, no character-unit indents, no snap-to-grid and no contextual spacing. | `paragraph_dialog.py:232-252` |
| Q32 | P1 | Columns and the 1/2/3-column buttons always change the final section; there is no "Apply to". | `quire_window.py:940-951`, `doc_actions.py:1420-1437` |
| Q33 | P1 | Page Setup "Different odd and even" and "Gutter position" are shown but never initialized or applied. There are no mirror margins and no document-grid tab. | `dialogs/page_setup.py:146-149,228,424-443` |
| Q34 | P1 | Toolbar B/I/U/alignment/font/size states read direct formatting only (B is off inside a bold heading). The style combo is never synced. | `quire_window.py:2461-2488,2525` |
| Q35 | P1 | Checkable buttons are never synced (showMarks, painter, picCrop, hfShowText, hfLinkPrev, reviewingPane, rev_show_*…). rev_show_* start unchecked while the canvas shows them. | `quire_window.py:2448-2600`, `quire_toolbars.py:160-162` |
| Q36 | P1 | Tables toolbar line style and weight are stored but unused. The Border button and Draw Table pen always use single 0.5 pt. | `quire_commands.py:398-415`, `canvas_table_tool.py:283-299` |
| Q37 | P2 | Draw Table horizontal split is always 50/50. Shading offers only none/gray, and the borders split button offers only "All". | `canvas_table_tool.py:282-285`, `quire_toolbars.py:142-143` |
| Q38 | P3 | Drop-down main buttons apply one fixed preset (gray, 0.75 pt, square), and the Drawing drops hold one item. | `quire_commands.py:629-647,707`, `quire_toolbars.py:862-865` |
| Q39 | P3 | The zoom combo is not updated by Ctrl+wheel or zoom in/out. Page width and Whole page are one-shot. | `quire_window.py:1807-1830`, `canvas_view.py:391-401` |
| Q40 | P3 | Tab leaders are drawn as 1-device-px grey lines; heavy and middle-dot leaders are ignored. | `canvas_paint.py:811-822` |

### 1D. Header/footer, mail merge, navigation
| # | Sev | Issue | Where |
|---|---|---|---|
| Q41 | P1 | Page number, page count, date, time and AutoText are appended to the final section's default header, not at the caret or in the story being edited. | `quire_commands.py:193-207`, `doc_actions.py:991-1004` |
| Q42 | P1 | Merge to Printer swaps the document, so the **undo history is wiped** even when printing is cancelled. | `quire_commands.py:457-469`, `canvas_view.py:200-223` |
| Q43 | P1 | Merge fields inserted from the wizard skip undo and relayout. | `dialogs/mailmerge_wizard.py:753-757` |
| Q44 | P1 | The navigation dock (Document Map and Thumbnails) keeps the previous document after New or after opening an empty file. | `quire_window.py:1455-1465,1548-1554` |
| Q45 | P3 | Dates are hard-coded M/d/yyyy. The "only one section" message is misleading. The record combo is stale. Three mail-merge buttons open the same wizard. | `quire_commands.py:186-229,471-476`, `quire_window.py:426-428` |

### 1E. Keyboard, mouse and menus
| # | Sev | Issue | Where |
|---|---|---|---|
| Q46 | P1 | PageUp/PageDown do not move the caret (Shift+PgDn cannot select). Ctrl+Up/Down paragraph jump is missing on Windows and Linux. | `views/caret_controller.py:1945-2038` |
| Q47 | P1 | Internal links (TOC, cross-references) jump on a plain click, so you cannot click into them to edit. | `canvas_input.py:336-338` |
| Q48 | P2 | Missing Word shortcuts: Ctrl+[ ], Ctrl+=, Ctrl+Space, Ctrl+Q, Ctrl+1/2/5, Ctrl+Shift+L/N/C/V, F4, F8, Insert (overtype), F9/Shift+F9. The Outlining tooltips advertise shortcuts that are not bound. | `quire_toolbars.py:726-741` |
| Q49 | P2 | No triple-click, no margin selection bar, no Alt+drag block select, no auto-scroll while drag-selecting. | `canvas_input.py:293-346` |
| Q50 | P2 | The context menu offers only spelling, clipboard and Select All: no Font, Paragraph, Bullets, Hyperlink, table or picture items. Right-click does not move the caret. | `canvas_input.py:1014-1083` |
| Q51 | P2 | Menu items hidden for lack of a handler: Edit > Clear, Format > Background and AutoFormat, Insert > Chart, Window > Split, Tools > Protection. Never registered: Paste Special, Go To (Ctrl+G), Insert File/Object/Text Box, Convert Text↔Table, AutoFit, Compare and Merge, New Window and Arrange All, line numbering. | `mac_menu.py:280-587`, `quire_window.py:225` |
| Q52 | P3 | Status messages show raw IDs ("front", "rect") and claim success with nothing selected. | `quire_window.py:2285-2436` |
| Q53 | P3 | `mouseDoubleClickEvent` lacks `@guard_qt_event`. Sniff and rollback errors are swallowed. | `canvas_input.py:454`, `quire_window.py:1570,1634` |
| Q54 | P1 | i18n: retranslation does not update the style, zoom and outline combo items, but the handlers compare against the newly translated text, so **the style and zoom-fit entries break after a language switch**. | `quire_toolbars.py:952-977`, `quire_window.py:1792-1811` |

---

## 2. Ledger (spreadsheet)

### 2A. Data correctness and performance
| # | Sev | Issue | Where |
|---|---|---|---|
| L1 | P0 ✔ | Toolbar formatting and Format Cells loop over every cell r1..r2×c1..c2 with `ensure_cell`. Selecting a whole column or Select All, then Bold, hangs the app or runs out of memory. This needs row/column-level styles or clamping to the used range. | `ledger_formatting.py:25-34,100-449`, `dialogs/format_cells.py:191-200` |
| L2 | P0 | Quick Sort, the Sort dialog and AutoFilter with a single cell selected use the bounding box of **all** data on the sheet, so two separate tables get sorted together. `_current_region` already exists and should be reused. | `ledger_data.py:94-126` ✔, `grid_data_commands.py:236-259,564-626` |
| L3 | P0 | Replace on a formula cell changes the value but not the formula, so the next recalculation reverts it while the count claims success. It also turns numbers into text and ignores protection. | `core/search.py:313-450` |
| L4 | P0 ✔ | The xlsx writer emits `t="e"` for any formula string result starting with "#" (#CYCLE!, `="#tag"`). Excel shows a repair prompt. Use the whitelist the non-formula branch already uses. | `io/xlsx_writer.py:1056-1058` vs `1073-1083` |
| L5 | P1 | Clear Contents (menu and context menu) does not recalculate, so dependents are stale. It also clones the whole sheet and leaves spill metadata behind. | `ledger_commands.py:148-151`, `grid_clipboard.py:611-639` |
| L6 | P1 | A formula that now evaluates to an error still shows the value cached from the file, and exceptions are swallowed. | `calc/dag.py:620-629,688-697` |
| L7 | P1 | Every edit rebuilds the dependency graph and recalculates the whole workbook on the UI thread; `recalculate_cell` is unused. | `models/workbook_model.py:237-247` |
| L8 | P1 | Format Cells drops the inside horizontal and vertical borders. "No Color" and the "None" border preset cannot clear anything, because `clear_fill`/`clear_borders` are never set ✔. | `dialogs/format_cells.py:141-180`, `tab_patterns.py:290-295`, `sheet_model.py:667,689-710` |
| L9 | P1 | Unchecking Merge in Format Cells unmerges every cell (needs verification of the initial checkbox state). | `format_cells.py:197-200` |
| L10 | P1 | PivotTables created in Ledger are never saved. | `models/pivot_model.py:818-837`, `calc/pivots.py:733-745` |
| L11 | P1 | CSV export starts at the first used cell, not A1 (C3 data reopens at A1). It is UTF-8 without a BOM, so Chinese is garbled in Excel on Windows. | `io/csv_io.py:344-383` |
| L12 | P1 | XML Spreadsheet 2003 drops hyperlinks, names, conditional formatting, validation, filter, protection, print setup and drawings, and the loss report does not warn. | `io/xmlss_io.py`, `core/compat.py:142-184` |
| L13 | P2 | xlsx: no quotePrefix, threaded comments, sparklines or external links. calcPr and outlinePr are not read, and `fullCalcOnLoad` is always written, so manual calculation mode is never saved. The .xls reader imports no comments, hyperlinks, names or freeze panes. | `xlsx_writer.py:2403`, `io/xls_reader.py` |

### 2B. Undo bypass (the snapshot leaves out drawings, tables, filter, freeze, breaks, protection, print setup)
L14 P1 — No undo for: Page Setup `ledger_window.py:1049-1069`; page breaks `ledger_commands.py:174-187`; header/footer (centre section only) `:236-251`; drawing Ungroup `:348-389`; outline group/ungroup/clear `:424-458`; freeze panes `grid_viewport.py:284-290`; AutoFilter toggle (dirty even on cancel) `ledger_data.py:184-192`; Create PivotTable `:205-233`; duplicate/copy sheet (copy also skips `structure_locked`) `sheet_tab_bar.py:777-855`. Snapshot: `grid_viewport.py:1375-1475`.

### 2C. Commands, menus and shortcuts
| # | Sev | Issue | Where |
|---|---|---|---|
| L15 | P1 | Ctrl+R is Align Right (Excel: Fill Right). Ctrl+L is Align Left, while the context menu advertises Ctrl+L as Create List. Ctrl+D is Font. | `ledger_toolbars.py:483-485`, `grid_menus.py:303`, `mac_menu.py:475` |
| L16 | P2 | Grid keys are missing: Ctrl+Arrow and Ctrl+Shift+Arrow (`move_to_edge` exists), Home, Ctrl+Home/End, PgUp/PgDn, Ctrl+PgUp/PgDn, Shift/Ctrl+Space, Ctrl+; and Ctrl+Shift+:, Ctrl+D/R, Ctrl+Enter, F4/F5/F9/F11, Alt+=, Ctrl+9/0, Ctrl+-/+. | `grid_viewport.py:1077-1218,1523` |
| L17 | P1 | Context menus display shortcuts that do nothing (Ctrl+0/9, Ctrl+Shift+(, Ctrl+-, Ctrl+Shift++, Shift+F2, Ctrl+L, Alt+Down). | `grid_menus.py` |
| L18 | P2 | Enter and Tab do not cycle inside a multi-cell selection, and Tab then Enter does not return to the starting column. | `grid_viewport.py` |
| L19 | P2 | Ledger reuses Word's Format menu (Paragraph, Bullets, Tabs). It lacks Format > Row, Column and Sheet; Edit > Fill (Down, Right, Series), Go To and Go To Special, Delete and Move/Copy Sheet; Insert > Rows, Columns, Worksheet, Cells; and Set/Clear Print Area. | `mac_menu.py:440-560` |
| L20 | P2 | The Drawing Group command is missing (only Ungroup exists). Draw Border and Erase Border are fake presets. The Borders toolbar has no line style or colour. The Chart toolbar lacks Legend, Data Table, By Row/Col and the object selector. | `ledger_toolbars.py:551-557,654`, `ledger_commands.py:344-346` |

### 2D. Editing, clipboard and grid
| # | Sev | Issue | Where |
|---|---|---|---|
| L21 | P1 | Input parsing does not handle %, currency, thousands separators, dates, times or fractions, and has no leading-apostrophe text. "1_000" becomes 1000 and "1e999" becomes inf. | `views/editor_controller.py:599-614` |
| L22 | P1 | A malformed formula is accepted silently as #VALUE! (no syntax-error dialog), and the formula is evaluated twice. | `editor_controller.py:567-596` |
| L23 | P1 | The formula bar and editor show Python `str(value)`: True/False, raw floats, date serials. | `editor_controller.py:407-411,955-958` |
| L24 | P1 | Switching sheets during an edit cancels it (typed text is lost) and blocks cross-sheet pointing. Reference highlighting ignores sheet names. | `views/view.py:369-377`, `editor_controller.py:782-830` |
| L25 | P1 | Copy puts raw values (serials, unformatted) on the OS clipboard. The internal clipboard always wins over newer external text. Paste does not tile. External TSV parsing knows int/float only ("007" becomes 7, quoted multi-line breaks). Pasting an image from the OS clipboard is not supported. | `grid_clipboard.py:53-288` |
| L26 | P1 | Paste Special Formats and Format Painter skip wrap, indent, strike, rotation, pattern, shrink and protection. Format Painter uses only the top-left source cell, with no tiling, and clones the sheet twice. | `grid_clipboard.py:482-497`, `ledger_formatting.py:491-544` |
| L27 | P1 | Font size uses `int()`, so 10.5 is ignored. Toggle states read r1,c1 instead of the active cell. Combos do not refresh for falsy values. Border colour recolours existing borders. | `ledger_formatting.py:81-90,115-119,178,406-421` |
| L28 | P1 | Clear All keeps hyperlinks. Clear Formats drops rich text and spill info and does not unmerge. Conditional Formatting duplicates a rule unless the ranges match exactly. Freeze Panes at A1 does nothing and ignores scroll. | `ledger_commands.py:123-146,297,497-504` |
| L29 | P1 | Column and row size dialogs use pixels, not characters and points. Standard Width sets explicit widths with a wrong seed (72 vs 64). AutoFit scans 500 rows with the widget font and `str(value)`, caps at 500, and the double-click path is O(all cells). | `grid_cell_commands.py:274-421`, `grid_viewport.py:842-868` |
| L30 | P2 | No drop target anywhere in the grid (files, text, images). | `modules/spreadsheet/views` |

### 2E. Sheets, objects, data tools, auditing
| # | Sev | Issue | Where |
|---|---|---|---|
| L31 | P1 ✔ | The sheet-tab Hide action has no handler. Unhide and Protect are always disabled. **Hidden sheets show as visible tabs**, although the I/O keeps visibility. | `sheet_tab_bar.py:812-828,483-485` |
| L32 | P2 | Tabs: no drag reorder, no Ctrl/Shift multi-select (grouping is display-only), no confirmation on Delete Sheet, and new sheets are appended at the end. | `sheet_tab_bar.py:265-279,512-520,736-775` |
| L33 | P1 | Split view: horizontal only. The split pane is not rebound on sheet change or file open, so it still edits the old workbook. | `views/view.py:173-206,294-390` |
| L34 | P1 | Convert to Range does not remove the table. AutoSum works on the active cell only, commits instantly and can insert an empty `SUM()`. The Sort dialog has no left-to-right or custom order. | `ledger_data.py:26-92,194-203` |
| L35 | P2 | Drawing objects: hit-testing ignores rotation, no arrow nudge, no multi-select, text boxes ignore bold/italic/alignment, fixed 2×3-cell insert size with no drag to draw. Context-menu Cut differs from Ctrl+X (adds an offset and "(Copy)"). | `object_layer.py:662-680,928-942,1133-1232`, `ledger_objects.py:116-191` |
| L36 | P1 | Insert Hyperlink links the top-left cell only, records undo twice and hard-codes #0000FF; Remove Hyperlink relies on that colour. Open Hyperlink launches any URL or local file with no warning. | `ledger_objects.py:521-629`, `grid_cell_commands.py:554-567` |
| L37 | P2 | Chart Wizard lacks stock, surface, bubble, cone/cylinder/pyramid and combo/secondary-axis charts. Smoothed and lined scatter both map to plain scatter. | `charts/chart_builder.py:36-38` |
| L38 | P1 | The Options dialog saves calculation mode, iteration, show formulas/zeros/headers/page breaks, edit-in-cell, drag-drop, new-workbook sheets and font, user name, error checking and custom lists, but **nothing reads them**. | `ledger_window.py:919-932`, `dialogs/options_dialog.py:478-502` |
| L39 | P2 | Circular references show a non-Excel "#CYCLE!" with no warning dialog or status indicator. | `calc/errors.py:47` |
| L40 | P1 | Circle Invalid Data expands whole-column rules (freezes), picks a random 255 cells, and validates without the workbook, so cross-sheet list rules mark valid cells as invalid. | `ledger_auditing.py:256-304` |
| L41 | P3 | Trace Error treats any "#…" text as an error, and arrows pile up. Comments use a hard-coded "Ledger User", go through a plain input box, are always pinned, and an empty edit leaves an empty comment. | `ledger_auditing.py:19-161`, `grid_cell_commands.py:471-511` |
| L42 | P3 | The Currency button is always "$". Merge and Center gives no data-loss warning. The Name Box shows "3R x 2C" persistently. The spelling message says the whole sheet was checked when only a selection was. | `ledger_formatting.py:263-283`, `editor_controller.py:936-945`, `ledger_commands.py:408-411` |
| L43 | P3 | About 74 English source strings are missing zh-CN translations: validation 15, conditional format 6, text import 26, custom filter 1, hyperlink 14, sort 6, format object 6. | `resources/locale/source/zh-CN_to_en.json` |

---

## 3. Lectern (presentations)

| # | Sev | Issue | Where |
|---|---|---|---|
| P1 | P1 ✔ | View > Zoom In/Out/Actual Size (Ctrl+=, -, 0) do nothing, because `PresentationView` has no zoom methods and the workspace's are never reached. | `base_window.py:828-844`, `modules/presentation/view.py` |
| P2 | P1 | Cut/Copy/Paste always target the hidden slide canvas, even in Slide Sorter or the Slides pane, and the sorter's own Ctrl+C/X/V is shadowed. Insert commands also target the hidden canvas in Sorter. | `presentation/view.py:105-115`, `sorter_view.py:667-688`, `workspace.py:1681-1736` |
| P3 | P0 ✔ | Options stores the **open/modify passwords in plaintext** in QSettings and in deck props, and never encrypts the file. It should route to the existing save-with-password flow (`base_window.py:1601`) or remove the fields. | `lectern_window.py:2540-2556`, `presentation/dialogs/options_dialog.py:286-287` |
| P4 | P1 | Most Lectern options are never read (startup pane, popup menu, end with black slide, smart quotes, autocorrect, recent count, spelling) and are not re-applied at startup. Max undos is ignored once the stack has entries. | `lectern_window.py:2526-2559`, `slideshow_view.py:429` |
| P5 | P0 | Outline view: deleting a "[n]" header merges that slide's bullets into the previous slide. Tab inserts a tab character that is never parsed as a level. Typing a header does not create a slide. Each keystroke rewrites every slide. The title fallback can be a picture or create a bare shape at 0,0. | `views/workspace.py:460-612` |
| P6 | P2 | No Insert > New/Duplicate Slide, Edit > Delete Slide, View > Slide Sorter/Notes Page/Slide Show, Format > Slide Design/Layout, or Draw menu. Delete and Duplicate exist only in the sorter context menu. | `mac_menu.py:225-607` |
| P7 | P1 | New Slide (Ctrl+M) appends at the end (not after the current slide), uses a fixed design and layout, and emits no `content_edited`. | `lectern_window.py:3555-3565` |
| P8 | P1 | Right-clicking a shape does not select it, so the menu acts on the old selection. The menu is the same for every target: Ungroup is always enabled, and there is no Cut/Copy/Paste, Format Shape, Hyperlink, Edit Text or background Layout/Design. | `slide_canvas.py:1466-1530` |
| P9 | P1 | Align, distribute and arrow nudge do not update connectors. Distribute with 2 shapes does nothing, and rotation is ignored. | `slide_canvas.py:893-964,1627-1633` |
| P10 | P1 | Group moves the result to the top of the z-order, its bounds include rotation, and placeholders can be grouped. Select All includes group children and non-shape items. | `slide_canvas.py:969-1000`, `lectern_window.py:2613-2624` |
| P11 | P1 | Delete or Backspace with nothing selected still records an edit. Each arrow nudge is its own undo step. No Tab to cycle shapes, no Esc to deselect. | `slide_canvas.py:1045-1050,1586-1664` |
| P12 | P1 | The shape clipboard belongs to one window. Paste always offsets by 12 (also on another slide). OS clipboard images are not pasted. Pasted text becomes a fixed 320×60 box. | `slide_canvas.py:1338-1461` |
| P13 | P1 | Mouse-edit undo only sees x/y/w/h/rotation/adjustments; `geometryChanged` is never connected. Double-clicking a chart edits it with no undo and no dirty flag. | `slide_canvas.py:685-828`, `shape_item.py:299,1604-1629` |
| P14 | P0 | Line colour crashes when the shape has no `line`. Fill and line colour, z-order, align and rotate mark the document dirty with nothing selected. WordArt raises KeyError without a "style" key. | `lectern_window.py:676-742,1532-1542,2821-2859`, `lectern_commands.py:613-621` |
| P15 | P1 | Reset Picture resets every selected shape and fits it to the slide instead of restoring its original size. Diagram commands fall back to the first diagram on the slide. | `lectern_window.py:744-760,1589-1628` |
| P16 | P2 | No aspect lock (only Shift while dragging). Insert Table is always 2×2 with no dialog. Toolbar actions are enabled with no matching selection. | `shape_item.py:2009-2217`, `lectern_window.py:1201-1238,2912-2927` |
| P17 | P1 | Promote/Demote do nothing unless you are editing text, yet mark the document dirty. Set Language sets one language for the whole deck. The default-font option writes attributes the model does not have. | `lectern_window.py:106-126,1108-1136`, `lectern_commands.py:962-980` |
| P18 | P1 | Text copy puts U+2029 on the clipboard and paste is plain text only. Reset Formatting hard-codes Tahoma and black. Tab always demotes, even in titles. Autofit resize skips `prepareGeometryChange`, so selection handles go stale. | `text_editor.py:1574-1664,1798-1833,2005-2061` |
| P19 | P2 | The text context menu has no Font, Paragraph, Bullets or Hyperlink. Format > Paragraph asks only for line spacing. Speaker notes are edited in a one-line input dialog. | `text_editor.py:2100-2137`, `lectern_commands.py:897-913,1030-1044` |
| P20 | P2 | Slides pane: single selection only, no context menu, no Delete key, and an unreliable drag-reorder index. The sorter menu lacks Cut/Copy/Paste, New Slide, Transition and Layout, and new slide ids use `id(obj)`. | `workspace.py:349-411`, `sorter_view.py:576-708` |
| P21 | P1 | Changing slide from the Notes page does not load that slide. | `workspace.py:1745-1749` |
| P22 | P1 | Slide show: Home/End land on hidden slides. Previous during a transition steps back twice. Animation schemes animate footers, and appear_dim equals appear. | `slideshow_view.py:451-500`, `lectern_window.py:2245-2316` |
| P23 | P1 | Browse for a design applies it to all slides, overwrites designs that share an id, uses only the first design, and runs `read_pptx` on the UI thread. Fill Effects `read_bytes` has no error handling. | `lectern_window.py:2140-2172,2598` |
| P24 | P1 | Save as .ppt/.pps/.pot fails with a generic error. .pptm is written as plain pptx. | `lectern_window.py:3344-3345` |
| P25 | P1 | i18n: toolbar actions store already-translated labels, so **they stop switching language at runtime**. View-button tooltips mix languages, and the table borders dialog has an empty `retranslate_ui`. | `lectern_toolbars.py:319-332`, `lectern_window.py:389-390,3741-3747`, `lectern_commands.py:57-61` |
| P26 | P3 | The View > Normal check never syncs ("viewNormal" vs "view_normal"). The Ruler starts checked. There are no Grow/Shrink Font shortcuts. Duplicate dead handlers in the window. Duplicate label keys. Spreadsheet wording in Lectern tooltips. The status bar design name never updates. Raw mode codes appear in status messages. | `lectern_window.py:247,3582-3592`, `mac_menu.py:368-373,798-801,1156-1160`, `lectern_toolbars.py:261-263,668-669` |

---

## 4. Suggested fix order (after approval, each as its own issue or PR)
1. **P0 data and safety:** Q1, Q18, Q20-Q23, L1-L4, P3, P5, P14; X1 and X3 (P1, but frequent and cheap).
2. **Undo and dirty correctness:** L14, Q6, Q42-Q43, P11, P13, plus the "dirty with nothing selected" cluster.
3. **Text and image layout:** Q2-Q17, Q19, Q25.
4. **Broken entry points and shortcuts:** P1, P2, L15-L17, L31, Q46-Q47, Q54, P25, X4.
5. **Options that are saved but never applied:** L38, P4.
6. **Missing Office 2003 features** (P2 rows), then polish and theme (P3 rows, X12).

Each fix should add a reproducing test first (AGENTS.md rule 8). Format fixes need a round-trip test. GUI behaviour is proven with the `verify-atboffice` skill.

## Verification (when fixing)
- `ruff check . && ruff format --check . && mypy src/atboffice/core && QT_QPA_PLATFORM=offscreen pytest -n auto`
- For UI items: drive the real app offscreen with the `verify-atboffice` skill and capture screenshots and saved files.
- For round-trip items: reopen the saved docx/xlsx/pptx and diff the XML parts.

---

## 5. GitHub tracking

Each Epic groups subtasks by area; every subtask lists the audit IDs it covers.

### #554 [Epic] Phase 14 · Shell: window lifecycle, autosave, shortcuts and cross-cutting hygiene (`priority:high`)

| Issue | Subtask | Type | Priority | Audit items |
|---|---|---|---|---|
| #555 | Fix blank windows after a failed open and duplicate windows for an already-open file | `bug` | `priority:high` | X1, X2 |
| #556 | Run autosave serialization off the UI thread | `bug` | `priority:high` | X3 |
| #557 | Resolve keyboard shortcut conflicts and remove advertised shortcuts that do nothing | `bug` | `priority:medium` | X4, L15, L17 |
| #558 | Replace silent `except: pass` blocks with logging or a visible error | `enhancement` | `priority:medium` | X5 |
| #559 | Accept file and image drops in editor windows; tighten Start Center open and drop routing | `feature` | `priority:medium` | X6, X7 |
| #560 | Theme and string hygiene: theme tokens in dialogs, cross-window theme sync, per-app default save format, user-facing errors | `enhancement` | `priority:low` | X8, X9, X10, X12 |
| #561 | Harden update checks: one check at a time, skip this version, 404 handling | `enhancement` | `priority:low` | X11 |
| #562 | Shared Format Painter sticky mode and system font lists in every editor | `feature` | `priority:low` | X13, X14 |

### #563 [Epic] Phase 14 · Quire: mixed text-and-image layout and object interaction (`priority:high`)

| Issue | Subtask | Type | Priority | Audit items |
|---|---|---|---|---|
| #564 | Lay out, draw and hit-test floating objects in table cells and headers/footers | `bug` | `priority:high` | Q1, Q2, Q4 |
| #565 | Fix object hit-testing and dragging: behind-text click-through, cross-page drag, inline picture drag | `bug` | `priority:high` | Q3, Q5, Q6 |
| #566 | Size inserted pictures to the column or cell and give pasted images unique media parts | `bug` | `priority:high` | Q9, Q10, Q27 |
| #567 | Complete wrap modes: Tight/Through outlines, inline-to-floating position, rotation-aware wrap, exact-spacing clipping | `enhancement` | `priority:medium` | Q7, Q8, Q11, Q12 |
| #568 | Selected-object keyboard, clipboard and multi-select; route IME to the selected text box | `feature` | `priority:medium` | Q13, Q14, Q15 |
| #569 | Complete the Format Object dialog and drag-to-draw AutoShapes | `feature` | `priority:low` | Q16, Q17 |

### #570 [Epic] Phase 14 · Quire: DOCX drawing fidelity and rich clipboard (`priority:high`)

| Issue | Subtask | Type | Priority | Audit items |
|---|---|---|---|---|
| #571 | Parse VML lengths in every unit and honour VML wrap and position | `bug` | `priority:high` | Q18, Q19 |
| #572 | Preserve drawing edits on save: crop srcRect, VML geometry and unmodelled effects | `bug` | `priority:high` | Q20, Q21, Q22 |
| #573 | Keep pictures, tables and paragraph formatting through copy, cut and paste; add Paste Special and text drag-and-drop | `bug` | `priority:high` | Q23, Q24 |
| #574 | Round-trip anchor attributes: layoutInCell, allowOverlap, locked, simplePos, sizeRel, effectExtent | `enhancement` | `priority:medium` | Q25 |
| #575 | Detect legacy encodings when opening .txt files | `bug` | `priority:medium` | Q26 |

### #576 [Epic] Phase 14 · Quire: formatting commands, toolbar state and navigation (`priority:medium`)

| Issue | Subtask | Type | Priority | Audit items |
|---|---|---|---|---|
| #577 | Create real numbering definitions for the Bullets and Numbering buttons | `bug` | `priority:high` | Q28 |
| #578 | Apply only changed fields from the Font and Paragraph dialogs | `bug` | `priority:high` | Q29, Q30 |
| #579 | Make Columns and Page Setup section-aware; apply odd/even and gutter settings | `bug` | `priority:medium` | Q32, Q33 |
| #580 | Sync toolbar state with inherited formatting, checkable buttons, zoom and language switches | `bug` | `priority:medium` | Q34, Q35, Q39, Q54 |
| #581 | Honour Tables toolbar line style, weight, shading and border choices | `bug` | `priority:medium` | Q36, Q37, Q38 |
| #582 | Insert header/footer fields at the caret; keep undo through mail merge; refresh the navigation dock | `bug` | `priority:medium` | Q41, Q42, Q43, Q44, Q45 |
| #583 | Caret and mouse navigation: PageUp/PageDown, Ctrl+click links, triple-click, selection bar, Word shortcuts | `feature` | `priority:medium` | Q46, Q47, Q48, Q49 |
| #584 | Context-aware right-click menu and missing Word 2003 menu commands | `feature` | `priority:low` | Q50, Q51 |
| #585 | Paragraph Asian typography, tab leaders and status/diagnostic polish | `enhancement` | `priority:low` | Q31, Q40, Q52, Q53 |

### #586 [Epic] Phase 14 · Ledger: data correctness, undo and file round-trip (`priority:high`)

| Issue | Subtask | Type | Priority | Audit items |
|---|---|---|---|---|
| #587 | Bound formatting commands to the used range so whole-column and Select All formatting cannot hang | `bug` | `priority:high` | L1 |
| #588 | Use the current region for Quick Sort, the Sort dialog and AutoFilter | `bug` | `priority:high` | L2 |
| #589 | Make Find and Replace correct on formula cells | `bug` | `priority:high` | L3 |
| #590 | Write only standard error codes to .xlsx | `bug` | `priority:high` | L4 |
| #591 | Recalculate after Clear Contents, surface new formula errors, and recalculate incrementally | `bug` | `priority:high` | L5, L6, L7 |
| #592 | Cover page setup, breaks, outlines, freeze panes, AutoFilter, pivots and sheet copy in undo | `bug` | `priority:high` | L14 |
| #593 | Fix Format Cells inside borders, clearing fill and borders, and merge handling | `bug` | `priority:medium` | L8, L9 |
| #594 | Save new PivotTables, fix CSV export origin and encoding, report XML 2003 losses | `bug` | `priority:medium` | L10, L11, L12 |
| #595 | Round-trip calculation settings, quotePrefix and more legacy .xls content | `enhancement` | `priority:low` | L13 |

### #596 [Epic] Phase 14 · Ledger: editing, navigation, sheets and commands (`priority:medium`)

| Issue | Subtask | Type | Priority | Audit items |
|---|---|---|---|---|
| #597 | Excel grid navigation and shortcuts; Enter/Tab cycling within a selection | `feature` | `priority:medium` | L16, L18 |
| #598 | Parse typed input like Excel, flag formula syntax errors, display formatted values | `bug` | `priority:medium` | L21, L22, L23 |
| #599 | Keep edits across sheet switches and rebind the split pane | `bug` | `priority:medium` | L24, L33 |
| #600 | Clipboard fidelity: displayed text, external priority, tiling, TSV parsing, image paste, full format copy | `bug` | `priority:medium` | L25, L26 |
| #601 | Fix formatting toolbar state, decimal font sizes, border colour, Clear and Freeze Panes commands | `bug` | `priority:medium` | L27, L28 |
| #602 | Sheet tabs: hide/unhide, drag reorder, multi-select, delete confirmation | `bug` | `priority:medium` | L31, L32 |
| #603 | Apply every saved Ledger option | `bug` | `priority:medium` | L38 |
| #604 | Data tools and auditing: Convert to Range, AutoSum, sort options, circular references, Circle Invalid Data, comments | `bug` | `priority:medium` | L34, L39, L40, L41 |
| #605 | Row and column sizing in Excel units with accurate AutoFit | `bug` | `priority:low` | L29 |
| #606 | Excel-shaped menus: Format Row/Column/Sheet, Fill, Go To, print area, drawing Group, border tools, chart toolbar | `feature` | `priority:low` | L19, L20 |
| #607 | Drawing objects, hyperlinks, charts and grid drag-and-drop | `feature` | `priority:low` | L30, L35, L36, L37 |
| #608 | Ledger polish and missing zh-CN translations | `enhancement` | `priority:low` | L42, L43 |

### #609 [Epic] Phase 14 · Lectern: data safety, view routing and command correctness (`priority:high`)

| Issue | Subtask | Type | Priority | Audit items |
|---|---|---|---|---|
| #610 | Remove plaintext password storage from Lectern Options | `bug` | `priority:high` | P3 |
| #611 | Rebuild the Outline view so editing cannot move or lose slide content | `bug` | `priority:high` | P5 |
| #612 | Fix command crashes and stop marking the deck modified when nothing changed | `bug` | `priority:high` | P14 |
| #613 | Route Zoom, clipboard and Insert commands to the active view; load slides from the Notes page | `bug` | `priority:high` | P1, P2, P21 |
| #614 | Undo and dirty tracking for canvas edits: geometry signals, chart edits, nudge coalescing, empty deletes | `bug` | `priority:medium` | P11, P13 |
| #615 | Apply every saved Lectern option | `bug` | `priority:medium` | P4 |
| #616 | Fix legacy save formats and design-template import | `bug` | `priority:medium` | P23, P24 |
| #617 | Retranslate Lectern toolbars, tooltips and dialogs at runtime | `bug` | `priority:medium` | P25 |

### #618 [Epic] Phase 14 · Lectern: slide, shape and text editing parity (`priority:medium`)

| Issue | Subtask | Type | Priority | Audit items |
|---|---|---|---|---|
| #619 | Slide commands in menus: New Slide after current, Duplicate, Delete, view switching | `feature` | `priority:medium` | P6, P7 |
| #620 | Shape arrangement: right-click selection, context menu, align/distribute with connectors, grouping | `bug` | `priority:medium` | P8, P9, P10 |
| #621 | Shape clipboard across windows and slides, with image paste | `bug` | `priority:medium` | P12 |
| #622 | Text editing: clipboard, theme-aware reset, Tab behaviour, autofit, context menu, paragraph and notes dialogs | `bug` | `priority:medium` | P17, P18, P19 |
| #623 | Slides pane and Slide Sorter: multi-select, context menu, keyboard, reliable reorder | `feature` | `priority:medium` | P20 |
| #624 | Slide show navigation and animation-scheme fixes | `bug` | `priority:medium` | P22 |
| #625 | Picture and diagram commands, aspect lock, Insert Table dialog, toolbar enablement | `bug` | `priority:low` | P15, P16 |
| #626 | Lectern polish: view check states, ruler, font shortcuts, dead handlers, wording | `enhancement` | `priority:low` | P26 |
