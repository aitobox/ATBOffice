# Epic #751 — Word (WINWORD.EXE) vs. Quire Parity & Save-Compatibility

**Branch:** `agent/epic-751-word-craft-diff`  ·  **Base:** `main@4b8702c`

| # | Subtask | Issue | Depends on | Status |
|---|---|---|---|---|
| 1 | fix(quire/io): delText in ins, header/footer rId, tblPr order, action_suite reopen | #752 | — | done: ins+del nests w:del in w:ins; header parts follow the section reference (editor stories were saved as footers); tblPr in CT_TblPrBase order; List Bullet/Number placeholder numIds (`__bul`/`__num`, invalid in styles.xml) saved as 0 and repaired on resave; hyperlink rels reused. Fresh action_suite passes structural checks; live WINWORD.EXE reopen not run here |
| 2 | fix(quire/graphics): inline images/clipart instead of placeholders | #753 | #752 | done: sdsd.docx's "clip art" is Webdings `w:sym` glyphs plus four empty `<w:pict/>`. Webdings codes map to their Unicode 7.0 pictographs (bullet only when no installed face has the glyph; emoji faces added to the symbol fallbacks); an empty pict takes no room and draws nothing but still saves. Page now lays out in three lines like Word |
| 3 | feat(quire/ribbon): P0 MISSING Ribbon/Backstage/status:trk | #754 | — | partial: Character Border (w:rPr/w:bdr read, saved and drawn as one box per run), Character Shading (Word's 15% grey), Text Effects menu, Multilevel List, Distributed, Insert > Chart (datasheet, placed as a chart picture), Page Layout > Line Numbers (w:lnNumType read, saved and drawn in the margin), View > Window Arrange All / Side by Side / Synchronous Scrolling / Reset Window Position / Switch Windows (window helpers shared with Ledger), File > Save & Send, status bar Insert/Overtype field (scorer MATCH). Not done: New Window and Split (need a second view on one document). Word UI score not re-measured: the msoffice evidence is not in the repo |
| 4 | feat(quire/io): .dotm templates | #755 | — | done: .dotm opens (adapter, format registry, open/save filters, crypto, runtime); the main part keeps the macro-enabled template type and vbaProject.bin is carried; a target's extension (.docm/.dotx/.dotm) sets the main content type, which also stops .dotx files being saved as plain documents. The three .dotm fixtures open and round-trip |
| 5 | fix(quire/io): invalid UTF-8 ZIP names, deep nested tables | #756 | — | done: a non-UTF-8 ZIP entry name is a typed corrupt-package ValueError (it escaped as UnicodeDecodeError); story parts with tables nested deeper than 32 levels are unwrapped before parsing (libxml2 stops at 2048 elements even with XML_PARSE_HUGE), so deep-table-cell.docx opens with all 5000 paragraphs |
| 6 | fix(quire/ui): English labels, Ribbon font combo default | #757 | — | done: tabs and Classic menus already read Review/Format/Paragraph on main; the Home groups now read Styles and Editing in English (en_label, so the other uses of 样式/编辑 keep Style/Edit). The Ribbon font and size combos follow the document: the window updated the toolbar combos with signals blocked, so the mirrors kept Tahoma/14; tdf123389 now shows Calibri 11 |
| 7 | fix(quire/revisions): tracked-change styling, list numbers, bars, balloons | #758 | — | done |
| 8 | fix(quire/layout): 1.5x line spacing, CJK/ASCII spacing | #759 | — | done |
| 9 | fix(quire/math): centered display OMML, n-ary/subscript overlap | #760 | — | done |
| 10 | fix(quire/comments): comment-range shading, textbox clamp | #761 | — | done |
| 11 | fix(quire/tables): borderless header table, divider, hyphen breaks, bullets, bookmark underline | #762 | — | done |
| 12 | fix(quire/paint): dim headers, aqua gradient, 3D border, floating table fill, field colour | #763 | — | done |
| 13 | fix(quire/polish): status bar word count/language, legacy checkboxes | #764 | — | done |
| 14 | fix(quire/a11y): Ribbon TabItem roles, dstrike, vertical offsets | #765 | — | done (tabs; frame offsets open) |

Rules: one branch, one PR; issue-scoped commits; no per-subtask PR. Fixtures live outside the repo
(downloaded from the issue attachments). Live WINWORD.EXE gates cannot run on Linux CI; they are noted per subtask.
