# ATBOffice vs. Microsoft Office 2010 UI, Toolbar Actions & Key Items Diff Report

- **Original Applications**: Microsoft Office 2010 (`d:\backup\program\office2010\Office14\WINWORD.EXE`, `EXCEL.EXE`, `POWERPNT.EXE`)
- **Clone Application**: ATBOffice (`Quire`, `Ledger`, `Lectern` — Python 3.12 + PySide6)
- **Date**: 2026-12-16
- **Companion Report**: [2026-12-15-msoffice2010-clone.md](2026-12-15-msoffice2010-clone.md) (OOXML document-rendering parity across 272 files)
- **Machine-Readable Outputs**: [2026-12-16-msoffice2010-ui-actions-clone-summary.json](2026-12-16-msoffice2010-ui-actions-clone-summary.json) | [2026-12-16-msoffice2010-ui-actions-matrix.csv](2026-12-16-msoffice2010-ui-actions-matrix.csv)

---

## 1. Method, Environment & Reproducibility

### 1.1 Dual-Environment Extraction Pipeline
1. **Live MS Office 2010 Extraction (`MS_PY`)**: [`scripts/office_diff/extract_msoffice_ui.py`](../../scripts/office_diff/extract_msoffice_ui.py) + [`scripts/office_diff/uia_dump_office.ps1`](../../scripts/office_diff/uia_dump_office.ps1) launch isolated COM instances of `WINWORD.EXE`, `EXCEL.EXE`, and `POWERPNT.EXE` at `1600×900` (so Ribbon groups stay unfolded), insert/select real tables, images, shapes, and charts to surface contextual tabs, walk the Windows UI Automation (`System.Windows.Automation`) tree for every standard & contextual Ribbon tab, QAT, Backstage, Status Bar, and workspace chrome, then resize to `1280×800` and capture Win32 `PrintWindow` PNGs.
2. **ATBOffice Introspection (`ATB_PY`)**: [`scripts/office_diff/extract_atboffice_ui.py`](../../scripts/office_diff/extract_atboffice_ui.py) instantiates `QuireWindow`, `LedgerWindow`, and `LecternWindow` offscreen, dumps the Paper 2016 `RibbonSpec` (`*_ribbon.py`), Classic Office 2003 toolbars (`*_toolbars.py`), `MacMenuBar`, `ActionRegistry` (including aliases, `ActionSpec` inline handlers, AST stub/toast detection), `StatusBar`/`OfficeStatusBar`, `QShortcut`/widget `keyPressEvent` bindings, context-menu definitions, and `1280×800` screenshots in both Classic and Ribbon styles.
3. **Runtime Action Verification**: [`scripts/run_action_suites.py`](../../scripts/run_action_suites.py) executes end-to-end editing and round-trip verification suites across `.docx`, `.xlsx`, and `.pptx` (`docs/clone/evidence/msoffice2010_ui/action_suites_report.json`).
4. **Scoring & Gate**: [`scripts/office_diff/diff_msoffice_ui.py`](../../scripts/office_diff/diff_msoffice_ui.py) scores each extracted control with priority weights (`must=3`, `should=2`, `could=1`; `OUT_OF_SCOPE` excluded) and status credits (`MATCH=1.0`, `PARTIAL=0.5`, `CLASSIC_ONLY=0.5`, `STUB_OR_BROKEN=0.0`, `MISSING=0.0`). Any `MISSING` or `STUB_OR_BROKEN` `must` control (or score `< 80%`) triggers **`NOT SHIPPABLE`**.

### 1.2 Reproduction Commands

```powershell
# 1. Extract ATBOffice UI, ActionRegistry & screenshots (offscreen PySide6 env)
$env:QT_QPA_PLATFORM = "offscreen"
$env:PYTHONPATH = "d:\work\aitobox\ATBOffice\src"
& "C:\Users\Administrator\Anaconda3\envs\ATBOffice\python.exe" scripts/office_diff/extract_atboffice_ui.py

# 2. Run ATBOffice runtime editing action suites
$env:PYTHONPATH = "d:\work\aitobox\ATBOffice\src;d:\work\aitobox\ATBOffice\scripts"
& "C:\Users\Administrator\Anaconda3\envs\ATBOffice\python.exe" scripts/run_action_suites.py --report-json docs/clone/evidence/msoffice2010_ui/action_suites_report.json

# 3. Extract live MS Office 2010 UI & screenshots (base Anaconda env with pywin32 + PIL)
& "C:\Users\Administrator\Anaconda3\python.exe" scripts/office_diff/extract_msoffice_ui.py --apps word excel powerpoint

# 4. Score parity & regenerate tracked JSON/CSV matrices
& "C:\Users\Administrator\Anaconda3\envs\ATBOffice\python.exe" scripts/office_diff/diff_msoffice_ui.py

# 5. Run CI unit tests & lint checks
& "C:\Users\Administrator\Anaconda3\envs\ATBOffice\python.exe" -m pytest tests/test_msoffice_ui_diff.py -v
& "C:\Users\Administrator\Anaconda3\envs\ATBOffice\python.exe" -m ruff check .
& "C:\Users\Administrator\Anaconda3\envs\ATBOffice\python.exe" -m ruff format --check .
```

---

## 2. Executive Parity Scorecard

| Dimension | Word ↔ Quire | Excel ↔ Ledger | PowerPoint ↔ Lectern | Grand Total |
|---|---:|---:|---:|---:|
| **Extracted Office 2010 Items** | 341 | 366 | 316 | **1,023** |
| **Out of Scope (`OUT_OF_SCOPE`)** | 34 | 50 | 40 | **124** |
| **Scored Controls** | 307 | 316 | 276 | **899** |
| **`MATCH` (1.0)** | 164 (53.4%) | 145 (45.9%) | 144 (52.2%) | **453 (50.4%)** |
| **`CLASSIC_ONLY` (0.5)** | 22 (7.2%) | 10 (3.2%) | 6 (2.2%) | **38 (4.2%)** |
| **`PARTIAL` (0.5)** | 2 (0.7%) | 0 (0.0%) | 0 (0.0%) | **2 (0.2%)** |
| **`STUB_OR_BROKEN` (0.0)** | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | **0 (0.0%)** |
| **`MISSING` (0.0)** | 119 (38.8%) | 161 (50.9%) | 126 (45.7%) | **406 (45.2%)** |
| **Weighted Parity Score** | **61.20%** | **51.83%** | **57.10%** | **56.54%** |
| **P0 `must` Blockers (`MISSING`)** | 27 | 40 | 41 | **108** |
| **P0 Ribbon/StatusBar Gaps (`CLASSIC_ONLY`/`PARTIAL`)** | 11 | 7 | 2 | **20** |
| **Core Keyboard Shortcuts** | 19 / 20 (95.0%) | 14 / 16 (87.5%) | 14 / 14 (100.0%) | **47 / 50 (94.0%)** |
| **Runtime Action Suite (`run_action_suites.py`)** | 8/8 steps, 5/5 RT, 0 toasts | 8/8 steps, 4/4 RT, 0 toasts | 7/7 steps, 2/2 RT, 0 toasts | **23/23 steps, 11/11 RT, 0 errors** |
| **Shippability Verdict** | **`NOT SHIPPABLE`** | **`NOT SHIPPABLE`** | **`NOT SHIPPABLE`** | **`NOT SHIPPABLE`** |

**Key Findings Summary:**
1. **Runtime Reliability Is Strong (`0` Stubs/Toasts on Matched Controls)**: Every ATBOffice action mapped to an Office 2010 control has a real, non-stub handler (`0` AST stubs, `0` fallback toasts, and `0` exceptions across all 23 editing steps and 11 round-trip checks in `run_action_suites.py`).
2. **Primary Gaps Are Missing Ribbon Exposure (`38 CLASSIC_ONLY`) and Missing Office 2010 Capabilities (`406 MISSING`)**:
   - **Quire** has **no *References* (`引用`) Ribbon tab** even though Footnote (`footnote`), Caption (`caption`), Cross-reference (`crossReference`), Index & Tables (`indexTables`), and Update TOC (`updateTOC`) already exist in Classic menus/toolbars.
   - **Ledger** is missing **Home > Alignment** direct vertical-alignment/orientation/wrap-text buttons, the **Home > Number** format dropdown combo on Ribbon, the entire **Home > Cells** (`单元格`) group, **Chart Tools / Layout** contextual tab, and **Page Layout** (`页面布局`) workbook view.
   - **Lectern** is missing **Home > Slides** *Layout* (`版式`), *Reset* (`重设`), and *Section* (`节`), **Font/Paragraph** polish (`Strikethrough`, `Change Case`, `Clear Formatting`, `Line Spacing`, `Columns`, `Text Direction`), **Transitions/Animations** timing & effect-options controls, and **Reading View**.
3. **Cross-App Shell & Chrome Gaps**:
   - In Ribbon mode (`set_theme(..., "ribbon")`), ATBOffice leaves the **Classic 9-item `MacMenuBar` visible above the Ribbon** (observed directly in all 3 `1280×800` Ribbon screenshots), creating duplicate chrome and reducing canvas height.
   - **Quire** and **Ledger** Status Bars use Office 2003 sunken text fields and completely lack Office 2010's **Status Bar View Switcher buttons** and **Zoom Slider (`- [slider] +` & clickable `%`)**; **Lectern** includes 4 View Switcher buttons on its Status Bar, but still lacks the **Zoom Slider** and clickable zoom percentage.

---

## 3. Cross-App Shell, Chrome, Context Menus & Keyboard Shortcuts Diff

### 3.1 Shell & Ribbon Chrome Comparison

| Area | MS Office 2010 (`Office14`) | ATBOffice (`Ribbon` & `Classic`) | Classification / Notes |
|---|---|---|---|
| **Default Startup UI Style** | Ribbon UI | Classic Office 2003 (`apple` + `classic`); Ribbon is opt-in (`ribbon`) | `Keep Modernized` / User preference (`ThemeDialog` exposes 3 styles × 6 palettes) |
| **Top Menu Bar in Ribbon Mode** | Hidden (`File` button + QAT + Tabs only) | Classic `MacMenuBar` (`文件 编辑 视图 ... 帮助`) remains visible above `RibbonBar` | **`Fix`** — Duplicates Ribbon commands & eats vertical space; keep `CommandSearchBox` in a Ribbon-top strip instead |
| **File Menu vs. Backstage** | Full-screen Backstage (`Info`, `Recent`, `New`, `Print`, `Save & Send`, `Help`, `Options`, `Exit`) | Compact 14-item `File` dropdown (`new`, `open`, `save`, `save_as`, `pageSetup`, `printPreview`, `print`, `export_pdf`, `security_options`, `properties`, `tools_options`, `help`, `about`, `close`) | `Keep Modernized` for compact dropdown chrome; **`Fix`** missing `Exit` (`退出`) and recent-files submenu inside File dropdown |
| **Quick Access Toolbar (QAT)** | Customizable QAT in title bar (`Save`, `New`, `Print Preview`, `Undo`, `Redo`, `Open`, etc.) | Fixed QAT on left of `RibbonBar`: `save`, `undo`, `redo` (+ `start_slideshow` in Lectern) — `6/7` Word, `6/6` Excel, `7/7` PPT core items matched | `PARTIAL` — Add `New`, `Open`, `Print Preview`, and QAT customize dropdown |
| **Ribbon Ergonomics & KeyTips** | Full `Alt` KeyTips, Dialog Launchers (`↘`), group folding at narrow widths, `Ctrl+F1` collapse | `RibbonBar` implements `Alt`/`F10` KeyTips, `↗` Dialog Launchers, right-to-left group folding (`fit_groups`), and `Ctrl+F1` collapse | `MATCH` (excellent parity in `ribbon_bar.py`) |
| **Command Search ("Tell Me")** | Absent in Office 2010 | `CommandSearchBox` in top-right corner (`请告诉我您想要做什么...`) across all 3 apps | `Keep Modernized` (superior modern discoverability) |
| **Status Bar** | View mode icons + interactive `Zoom Slider` + clickable `Zoom %` + live counters (`Word Count`, `Language`, `AutoCalc`) | **Quire**: `OfficeStatusBar` text fields (`page`, `section`, `page_of`, `at`, `col`, `trk`) — **no view buttons, no zoom slider, no word count button**<br>**Ledger**: `StatusBar` (`lbl_mode`, `lbl_calc` w/ menu, `CAPS/NUM/SCRL`) — **no view buttons, no zoom slider**<br>**Lectern**: `OfficeStatusBar` (`slide`, `design`, 4 view buttons) — **no zoom slider or clickable `%`** | **`Fix`** — Add unified Status Bar Zoom Slider + clickable `%` across all 3 apps, and View Switcher buttons to Quire & Ledger |
| **Window Management (`View > Window`)** | `New Window`, `Arrange All`, `Split`, `View Side by Side`, `Synchronous Scrolling`, `Reset Window Position`, `Switch Windows` | Only `windowSplit` in Ledger (and `window_bring_all`/`window_minimize`/`window_zoom` in Mac Menu); missing `Arrange All`, `View Side by Side`, `Switch Windows` on Ribbon | **`Fix`** (P1/P2 multi-window ergonomics) |

### 3.2 Primary Object Context Menus Comparison

| App & Context | MS Office 2010 Key Items | ATBOffice Implementation | Gap / Finding |
|---|---|---|---|
| **Word ↔ Quire** (`canvas_input.py`) | Cut/Copy/Paste, Font, Paragraph, Bullets/Numbering, Hyperlink, Synonyms, Translate; Table context (Insert/Delete Rows/Cols, Merge/Split, Table Properties, Borders & Shading); Picture context (Wrap Text, Size & Position, Format Picture) | `canvas_input.py` exposes Cut/Copy/Paste, Select All, Spelling suggestions/Ignore All/Add to Dictionary, plus contextual table/object actions when positioned on a table or floating item | **Gap**: `Font...` and `Paragraph...` quick access + Mini Toolbar on text selection are absent from right-click menu (`Fix`) |
| **Excel ↔ Ledger** (`grid_menus.py`, `sheet_tab_bar.py`, `object_layer.py`) | Cell menu (Cut/Copy/Paste/Paste Special, Insert/Delete, Clear Contents, Filter/Sort, Insert Comment, Format Cells, Pick From Drop-down List, Hyperlink); Row/Col header (Width/Height, Hide/Unhide); Sheet Tab (Insert, Delete, Rename, Move or Copy, Protect Sheet, Tab Color, Hide/Unhide, Select All Sheets); Object/Chart menu | `grid_menus.py` implements Cell, Row/Col, Hyperlink, Comment, Create List, Pick From Drop-down List; `sheet_tab_bar.py` implements all 11 sheet tab items (Insert, Delete, Rename, Move/Copy, View Code, Protect, Tab Color, Hide/Unhide, Select All); `object_layer.py` implements Chart Type, Chart Options, Source Data, Z-Order, Cut/Copy/Paste/Delete | **Gap**: `Paste Special...` in cell context menu maps to a simplified path and `Sort` / `Filter` quick submenu is less prominent than Excel 2010 (`Fix`) |
| **PowerPoint ↔ Lectern** (`slide_canvas.py`, `text_editor.py`, `sorter_view.py`, `workspace.py`) | Slide canvas (Cut/Copy/Paste, Layout, Reset Slide, Format Background, Grid & Guides); Text editor (Font/Paragraph, Bullets, Increase/Decrease Level, Hyperlink); Shape/Object (Group/Ungroup, Order, Size & Position, Format Shape, Edit Text); Thumbnail/Sorter (New/Duplicate/Delete Slide, Hide Slide, Layout) | `slide_canvas.py` has Edit Text, Group/Ungroup, Insert Comment, Background, Delete; `text_editor.py` has Cut/Copy/Paste, B/I/U, Grow/Shrink Font, Increase/Decrease Indent, Reset Formatting; `workspace.py` & `sorter_view.py` have New/Duplicate/Delete/Hide Slide, Layout/Design | **Gap**: `Slide Layout` (`版式`) & `Reset` missing from canvas right-click menu; `Format Shape/Object` & `Z-Order` missing in `slide_canvas.py` right-click when a shape is selected (`Fix`) |

### 3.3 Core Keyboard Shortcuts Diff (`47 / 50` Present = `94.0%`)

| App | Score | Verified Present Shortcuts (`ActionRegistry` / `QShortcut` / `keyPressEvent`) | Missing Shortcuts (`Fix`) |
|---|---:|---|---|
| **Word ↔ Quire** | **19 / 20** | `Ctrl+B/I/U`, `Ctrl+L/E/R/J`, `Ctrl+Z/Y`, `Ctrl+F/H/G`, `Ctrl+K`, `Ctrl+Enter` (`insert_page_break`), `Ctrl+Shift+C/V` (`wsCopyFormat`/`wsPasteFormat`), `Ctrl+Space` (`wsClearCharFormat`), `F7` (`spelling`), `Ctrl+Shift+E` (`trackChanges`) | **`Alt+Ctrl+M`** (Insert Comment — `insertComment` has `shortcut=""` in `quire_window.py`) |
| **Excel ↔ Ledger** | **14 / 16** | `F2` (`grid_viewport.py` / `editor_controller.py`), `Ctrl+1` (`format_cells`), `Alt+=` (`grid_navigation.py`), `Ctrl+;` & `Ctrl+Shift+:` (`editor_controller.py`), `Alt+Enter` (cell newline in `editor_controller.py`), `F4` (abs ref in `editor_controller.py` / redo in `grid_navigation.py`), `Ctrl+D`/`Ctrl+R` (`grid_viewport.py`), `Ctrl+K/F/H/B/Z` | **`Ctrl+Shift+L`** (Toggle AutoFilter — `data_filter` has no shortcut), **`Shift+F11`** (Insert New Worksheet — `grid_navigation.py` binds `F11` to `chartWizard` only) |
| **PowerPoint ↔ Lectern** | **14 / 14** | `Ctrl+M` (`newSlide`), `Ctrl+D` (`workspace.py` `duplicate_requested`), `F5` (`start_slideshow`), `Shift+F5` (`start_slideshow_current`), `Ctrl+G`/`Ctrl+Shift+G` (`group`/`ungroup`), `Ctrl+K/F/H/B/Z`, `F7` (`spelling`), `Alt+Shift+Left/Right` (`promote`/`demote`) | *None in curated core set* |

---

## 4. Per-App Deep Diff

### 4.1 Word (`WINWORD.EXE`) ↔ Quire (`61.20%` | `NOT SHIPPABLE`)

**Visual Chrome Observations** ([word_home_1280x800.png](../../screenshots/msoffice2010_ui/msoffice/word_home_1280x800.png) vs. [quire_ribbon_home_1280x800.png](../../screenshots/msoffice2010_ui/atboffice/quire_ribbon_home_1280x800.png) and [word_references_1280x800.png](../../screenshots/msoffice2010_ui/msoffice/word_references_1280x800.png)):
- Word 2010 opens with 8 tabs (`开始`, `插入`, `页面布局`, `引用`, `邮件`, `审阅`, `视图`, plus `开发工具` OOS) and optional Navigation pane on the left. Quire Ribbon exposes 6 tabs (`home`, `insert`, `layout`, `mailings`, `review`, `view`) — **the entire `References` (`引用`) tab is missing** from `quire_ribbon.py`.
- Above Quire's Ribbon, the Classic menu bar (`文件 编辑 视图 插入 格式 工具 表格 窗口 帮助`) stays visible alongside QAT (`Save/Undo/Redo`).
- Quire's rulers (top + left), blue-grey desk, and crop marks match Office 2003/2010 layout ergonomics cleanly, but the bottom `OfficeStatusBar` lacks Word 2010's clickable `字数统计`, `语言`, 5 view buttons, and `10%–500%` Zoom Slider.

| Section / Tab | Scored | `MATCH` | `CLASSIC_ONLY` | `PARTIAL` | `MISSING` | Key Missing / Classic-Only Items |
|---|---:|---:|---:|---:|---:|---|
| **QAT** | 7 | 7 | 0 | 0 | 0 | — |
| **Home (`开始`)** | 45 | 29 | 6 | 0 | 10 | **Classic-only**: `wsFontLarger`, `wsFontSmaller`, `changeCase`, `clearFormats`, `wsSubscript`, `tbl_shade_yellow` shading.<br>**Missing**: `Strikethrough` (`删除线`), `Superscript` (`上标`), `Text Effects` (`文本效果`), `Multilevel List` (`多级列表`), `Distributed` (`分散对齐`), `Sort` (`排序`), `Quick Styles` gallery, `Char Border/Shading`, `Asian Layout`. |
| **Insert (`插入`)** | 26 | 15 | 3 | 0 | 8 | **Classic-only**: `bookmark`, `crossReference`, `dropCap`.<br>**Missing**: `Cover Page` (`封面`), `Blank Page` (`空白页`), `Chart...` (`图表...` — `insertChart` disabled in Quire), `Screenshot`, `Quick Parts`, `Signature Line`, `Object...`. |
| **Page Layout (`页面布局`)** | 28 | 20 | 3 | 0 | 5 | **Classic-only**: `theme_selector`, `hyphenation`, `watermark`.<br>**Missing**: `Line Numbers` (`行号`), `Page Color` (`页面颜色`), `Selection Pane`, `Colors/Fonts/Effects` sub-pickers. |
| **References (`引用`)** | 21 | 3 | 6 | 0 | 12 | **Entire tab missing in `quire_ribbon.py`!** `footnote` (footnote/endnote), `caption`, `crossReference`, `indexTables` exist in Classic/Menu (`CLASSIC_ONLY`), while `TOC` gallery, `Insert Citation`, `Bibliography`, `Table of Authorities`, `Mark Entry` are `MISSING`. |
| **Mailings (`邮件`)** | 21 | 12 | 2 | 0 | 7 | **Classic-only**: `envelopes` (Envelopes/Labels).<br>**Missing**: `Highlight Merge Fields`, `Rules`, `Match Fields`, `Update Labels`, `Find Recipient`, `Check for Errors`. |
| **Review (`审阅`)** | 22 | 17 | 0 | 0 | 5 | **Missing**: `Translate`, `Chinese Trad/Simp` (`中文简繁转换`), `Compare` (`比较` — P2), `Accept/Reject & Move to Next`. |
| **View (`视图`)** | 20 | 8 | 0 | 0 | 12 | **Missing**: `Gridlines` (`网格线`), `100%`, `One Page`, `Two Pages`, `Page Width` quick zoom buttons, `New Window`, `Arrange All`, `Split` (`windowSplit`), `View Side by Side`, `Synchronous Scrolling`, `Switch Windows`. |
| **Contextual: Table Tools (`设计`/`布局`)** | 44 | 17 | 2 | 0 | 25 | Quire provides `tableDesign` + `tableLayout` (`17 MATCH`); **Missing**: `Table Style Options` checkboxes (Header/Total/Banded Rows/Cols), `Table Styles` gallery, `Autofit`, `Text Direction` per-cell button on Ribbon, `Repeat Header Rows`, `Convert to Text` on Ribbon (`CLASSIC_ONLY` in Classic), `Formula` button on Ribbon. |
| **Contextual: Picture & Drawing Tools** | 47 | 21 | 0 | 0 | 26 | Quire provides `pictureFormat` + `drawingFormat` (`21 MATCH`); **Missing**: `Remove Background`, `Corrections`, `Artistic Effects`, `Compress Pictures`, `Change Picture`, `Picture/Shape Effects`, `WordArt Styles` on shapes, `Shape Height/Width` numeric spinboxes on Ribbon. |
| **Backstage (`File`)** | 15 | 9 | 0 | 0 | 6 | Compact File menu covers core open/save/print/export/options (`9 MATCH`); missing `Exit` (`退出`) and `Recent` submenu. |
| **Status Bar (`StatusBar`)** | 11 | 6 | 0 | 2 | 3 | **Partial**: `Word Count` (Ribbon-only), `OVR/TRK`. **Missing**: `Language` indicator, interactive `Zoom Slider`, clickable `Zoom %`, 5 View Switcher icons. |

*(Note: Word's `Header & Footer Tools` contextual tab (`页眉和页脚工具`) was not isolated in the Word UIA pass due to floating shape selection persistence, while Quire implements `headerFooter` (`hfDesign`) with 13 wired actions.)*

---

### 4.2 Excel (`EXCEL.EXE`) ↔ Ledger (`51.83%` | `NOT SHIPPABLE`)

**Visual Chrome Observations** ([excel_home_1280x800.png](../../screenshots/msoffice2010_ui/msoffice/excel_home_1280x800.png) vs. [ledger_ribbon_home_1280x800.png](../../screenshots/msoffice2010_ui/atboffice/ledger_ribbon_home_1280x800.png)):
- Excel 2010 opens with 7 core tabs (`开始`, `插入`, `页面布局`, `公式`, `数据`, `审阅`, `视图`, plus `开发工具` & VS `团队` add-in OOS). Ledger matches all 7 tab IDs (`home`, `insert`, `pageLayout`, `formulas`, `data`, `review`, `view`).
- Visual diff on `Home`: Ledger omits the **Font Size grow/shrink buttons (`A^`/`Av`)**, **Fill Color bucket**, **Top/Middle/Bottom vertical alignment**, **Orientation (`ab`)**, **Wrap Text**, **Number Format ComboBox (`常规`)**, **Cell Styles**, and the entire **`Cells` (`单元格`: Insert / Delete / Format)** group from the Home Ribbon!
- Formula Bar, Name Box (`A1`), and Sheet Tab Bar (`Sheet1`) align closely with Excel 2010; Status Bar has `就绪` and `CAPS NUM SCRL`, but lacks Excel 2010's 3 bottom-right View buttons (`普通`, `页面布局`, `分页预览`) and `Zoom Slider`.

| Section / Tab | Scored | `MATCH` | `CLASSIC_ONLY` | `MISSING` | Key Missing / Classic-Only Items |
|---|---:|---:|---:|---:|---|
| **QAT** | 6 | 6 | 0 | 0 | — |
| **Home (`开始`)** | 51 | 37 | 3 | 11 | **Classic-only**: `insertCellsMenu` (`插入`/`插入单元格`), `fillDown` (`填充`).<br>**Missing**: `Grow/Shrink Font` (`增大字号`/`减小字号`), `Fill Color` (`底纹`), `Top/Middle/Bottom Align`, `Orientation` (`方向`), `Wrap Text` (`自动换行` — exists as `wrapText` but absent from Home Ribbon), `Cell Styles`, `Delete Cells...` (`删除单元格...`). |
| **Insert (`插入`)** | 26 | 17 | 0 | 9 | **Missing**: `Table` (`表格` — `list_menu` exists on `list` toolbar / context menu, not on Insert Ribbon), `Screenshot`, `Other Charts` (`其他图表` / `All Chart Types`), `Sparklines` (`迷你图` — P2), `Slicer` (`切片器` — P2), `Signature Line`, `Object...`, `Equation`. |
| **Page Layout (`页面布局`)** | 21 | 9 | 2 | 10 | **Classic-only**: `theme_selector`, `setPrintArea` (`打印区域`).<br>**Missing**: `Background...` (`背景...`), `Print Titles` (`打印标题`), `Scale to Fit` (`调整为合适大小` Width/Height/Scale combos), `Gridlines/Headings View & Print` checkboxes on Ribbon, `Selection Pane`. |
| **Formulas (`公式`)** | 25 | 12 | 0 | 13 | **Missing**: Category dropdowns (`Recently Used`, `Financial`, `Logical`, `Text`, `Date & Time`, `Lookup & Reference`, `Math & Trig`, `More Functions`), `Create from Selection`, `Use in Formula`, `Watch Window` (`监视窗口`), `Calculation Options` / `Calculate Now` / `Calculate Sheet`. |
| **Data (`数据`)** | 22 | 17 | 1 | 4 | **Classic-only**: `removeDuplicates`.<br>**Missing**: `Clear Filter` (`清除`), `Ungroup`/`Group` split options, `Outline Settings` dialog launcher, `Connections` / `Refresh All` (partially OOS). |
| **Review (`审阅`)** | 20 | 9 | 0 | 11 | **Missing**: `Previous/Next Comment`, `Translate`, `Chinese Trad/Simp`, `Share Workbook`, `Protect and Share`, `Allow Users to Edit Ranges`, `Track Changes` (`修订`). |
| **View (`视图`)** | 23 | 6 | 2 | 15 | **Classic-only**: `rowHide`/`rowUnhide` (`隐藏`/`取消隐藏` window vs row).<br>**Missing**: **`Page Layout` view (`页面布局`)**, `Custom Views`, **`Gridlines` (`网格线`)**, **`Formula Bar` (`编辑栏`)**, **`Headings` (`标题`)** toggles on Ribbon, `100%`, `Zoom to Selection`, `New Window`, `Arrange All`, `View Side by Side`, `Save Workspace`. |
| **Contextual: Table / Picture / Drawing / Chart Tools** | 100 | 18 | 2 | 80 | Ledger has `chartDesign`, `chartFormat`, `pictureFormat`, `drawingFormat`, `listDesign`, **but is completely missing the `Chart Tools / Layout` (`图表工具 / 布局`) tab** (Titles, Axes, Gridlines, Data Labels, Trendline, Error Bars) as well as `Picture Effects/Adjustments`, `Shape Effects/Size spinboxes`, and `Table Style Options` checkboxes. |
| **Backstage (`File`)** | 15 | 10 | 0 | 5 | Compact File menu covers open/save/print/export/options; missing `Exit` (`退出`) and `Recent`. |
| **Status Bar (`StatusBar`)** | 6 | 2 | 0 | 4 | **Missing**: View Switcher buttons (`Normal`, `Page Layout`, `Page Break Preview`) and `Zoom Slider` / clickable `100%`. |

---

### 4.3 PowerPoint (`POWERPNT.EXE`) ↔ Lectern (`57.10%` | `NOT SHIPPABLE`)

**Visual Chrome Observations** ([powerpoint_home_1280x800.png](../../screenshots/msoffice2010_ui/msoffice/powerpoint_home_1280x800.png) vs. [lectern_ribbon_home_1280x800.png](../../screenshots/msoffice2010_ui/atboffice/lectern_ribbon_home_1280x800.png)):
- PowerPoint 2010 opens with 8 core tabs (`开始`, `插入`, `设计`, `切换`, `动画`, `幻灯片放映`, `审阅`, `视图`, plus `开发工具` & VS `情节提要` OOS). Lectern matches all 8 tab IDs (`home`, `insert`, `design`, `transitions`, `animations`, `slideShow`, `review`, `view`) plus 8 contextual sets (`master`, `handout_master`, `notes_master`, `smartart`, `drawing`, `picture`, `table`, `wordart`)!
- Visual diff on `Home`: Lectern shows Slide + Outline left tabs (`幻灯片 | 大纲`), slide canvas, Notes pane, and bottom-right Status Bar View Switcher buttons (`普通`, `幻灯片浏览`, `备注页`, `幻灯片放映`), **but** its `Home > Slides` group omits `Layout` (`版式`), `Reset` (`重设`), and `Section` (`节`); `Home > Paragraph` omits `Line Spacing`, `Justify`, `Columns`, `Text Direction`, `Align Text`, and `Convert to SmartArt`; and Status Bar lacks `Zoom Slider` & `Fit Slide`.

| Section / Tab | Scored | `MATCH` | `CLASSIC_ONLY` | `MISSING` | Key Missing / Classic-Only Items |
|---|---:|---:|---:|---:|---|
| **QAT** | 7 | 7 | 0 | 0 | — |
| **Home (`开始`)** | 47 | 29 | 2 | 16 | **Classic-only**: `wa_spacing_normal` (`字符间距`), `wa_align_justify` (`两端对齐`).<br>**Missing**: `Layout` (`版式` — on Home), `Reset` (`重设`), `Section` (`节`), `Clear All Formatting`, `Strikethrough`, `Change Case`, `Line Spacing`, `Distributed`, `Columns`, `Text Direction`, `Align Text`, `Convert to SmartArt`, `Arrange` dropdown, `Shape Effects`. |
| **Insert (`插入`)** | 24 | 18 | 0 | 6 | **Missing**: `Screenshot`, `Photo Album` (`相册...`), `Action` (`动作`), `Equation` (`公式`), `Object...`, `Header & Footer` split parity (`Slide Number` is `MATCH`). |
| **Design (`设计`)** | 9 | 5 | 0 | 4 | **Missing**: `Slide Orientation` (`幻灯片方向`), `Theme Colors/Fonts/Effects` pickers, `Hide Background Graphics` checkbox (`隐藏背景图形` — exists inside Background dialog, not on Design Ribbon). |
| **Transitions (`切换`)** | 9 | 2 | 0 | 7 | **Missing**: `Preview` button on Transitions tab, `Effect Options`, `Timing` (`Sound`, `Duration`, `Apply To All`, `On Mouse Click`, `After` auto-advance). |
| **Animations (`动画`)** | 13 | 3 | 0 | 10 | **Missing**: `Effect Options`, `Add Animation`, `Trigger`, `Animation Painter`, `Timing` (`Start`, `Duration`, `Delay`, `Move Earlier/Later`). |
| **Slide Show (`幻灯片放映`)** | 14 | 5 | 0 | 9 | **Missing**: `Custom Slide Show`, `Record Slide Show`, `Play Narrations`, `Use Timings`, `Show Media Controls`, `Monitor` group (`Resolution`, `Show On`, `Use Presenter View`). |
| **Review (`审阅`)** | 21 | 6 | 0 | 15 | **Missing**: `Translate`, `Chinese Trad/Simp`, `Edit Comment`, `Show Markup`, `Compare` (`比较` — Accept/Reject/Reviewing Pane/End Review). |
| **View (`视图`)** | 21 | 13 | 0 | 8 | **Missing**: `Reading View` (`阅读视图`), `Grid Settings...` (`网格设置...`), `Fit to Window` (`适应窗口大小`), `New Window`, `Arrange All`, `Cascade`, `Move Split`, `Switch Windows`. |
| **Contextual: Table / Picture / Drawing / Master** | 85 | 42 | 4 | 39 | Lectern excels in **Slide Master** (`11/20 MATCH`, plus Handout & Notes Master) and **Table Layout** (`16/21 MATCH`); **Missing**: `Table Tools / Design` contextual tab (has `tableDesign`? No, Lectern has `tableDesign` & `tableLayout` in `lectern_ribbon.py`, wait — UIA captured `表格工具 / 布局` for PPT), `Picture/Shape Adjustments & Effects`, `Insert Placeholder` types on Master (`Content`, `Title`, `Picture`, etc.), `Size` spinboxes. |
| **Backstage (`File`)** | 15 | 9 | 0 | 6 | Compact File menu covers open/save/print/export/options; missing `Exit` (`退出`) and `Recent`. |
| **Status Bar (`StatusBar`)** | 11 | 5 | 0 | 6 | Has `Slide X/Y`, `Design Name`, and 4 View buttons; **Missing**: `Reading View` button, `Spellcheck` icon, `Language` indicator, `Zoom %`, `Zoom Slider`, `Fit Slide to Current Window`. |

---

## 5. Behavioral & UX Divergences (`Fix` vs. `Keep Modernized`)

| Area | Office 2010 Behavior | ATBOffice Behavior | Decision | Rationale |
|---|---|---|---|---|
| **File Menu vs. Full-Screen Backstage** | Full-screen Backstage canvas (`Info`, `Recent`, `Save & Send`) | Compact 14-item `File` dropdown (`RibbonBar.build_file_menu`) | **`Keep Modernized`** (chrome) / **`Fix`** (`Exit` + `Recent`) | Compact dropdown avoids jarring full-screen context switches while preserving fast document workflows; still needs `Exit` and `Recent Files` entries. |
| **Command Search Box** | None in Office 2010 | `CommandSearchBox` in top-right corner (`请告诉我您想要做什么...`) | **`Keep Modernized`** | Modern "Tell Me" search bar dramatically improves command discoverability without cluttering the Ribbon. |
| **Theme & Style Switcher + Start Center** | Fixed Silver/Blue/Black 2010 Ribbon | 6 color themes × 3 UI styles (`Classic 2003`, `Paper`, `Ribbon`) + unified `StartCenter` | **`Keep Modernized`** | Preserves user choice between classic Office 2003 toolbars and Ribbon without imposing legacy rigidity. |
| **Classic `MacMenuBar` Visible in Ribbon Mode** | Hidden in Ribbon mode | `MacMenuBar` (`文件 编辑 视图 ... 帮助`) remains visible above `RibbonBar` in `ribbon` style | **`Fix`** | Showing both a full 9-menu bar and the Ribbon duplicates every top-level command and wastes ~28px of vertical workspace height. |
| **Missing Word *References* Ribbon Tab** | Dedicated `引用` tab (`TOC`, `Footnotes`, `Citations`, `Captions`, `Index`) | `quire_ribbon.py` omits `References` tab completely; features buried in Classic menus | **`Fix`** | Core academic/business Word workflow; `footnote`, `caption`, `crossReference`, `indexTables`, `updateTOC` handlers already exist and only need Ribbon exposure. |
| **Missing Excel *Chart Tools / Layout* Tab & Home *Cells* Group** | Full `Cells` group (`Insert/Delete/Format`) on Home + `Chart Tools / Layout` tab | `ledger_ribbon.py` omits `Cells` group on Home and `Chart Tools / Layout` contextual tab | **`Fix`** | Row/column/cell insertion & deletion and chart titles/axes/data labels are high-frequency spreadsheet tasks. |
| **Missing Status Bar Zoom Slider & View Buttons** | All 3 apps have interactive Zoom Slider + clickable `%` + View Switcher icons | Quire & Ledger have neither View Switcher buttons nor Zoom Slider; Lectern has View buttons but no Zoom Slider | **`Fix`** | Status Bar zoom & view switching are muscle-memory hot paths in every Office 2007+ suite. |
| **38 `CLASSIC_ONLY` Commands Absent from Ribbon** | Exposed directly on Ribbon tabs | Implemented in `*_toolbars.py` / `MacMenuBar` / `quire_shortcuts.py`, absent from `*_ribbon.py` | **`Fix`** | Commands like `changeCase`, `clearFormats`, `wsFontLarger/Smaller`, `bookmark`, `watermark`, `hyphenation`, `setPrintArea`, `removeDuplicates`, `bringForward/sendBackward` already work and just need Ribbon wiring. |
| **3 Core Keyboard Shortcuts Missing** | `Alt+Ctrl+M` (Word Comment), `Ctrl+Shift+L` (Excel AutoFilter), `Shift+F11` (Excel New Sheet) | `47/50` core shortcuts work, but those 3 are unbound | **`Fix`** | Trivial 1-line `ActionSpec.shortcut` / `GridNavigationMixin` additions with high power-user impact. |

---

## 6. Prioritized Remediation Action Plan (Issue-Ready Task Cards)

### [TASK-01] fix(ui/shell): Hide redundant Classic menu bar in Ribbon mode and add File Exit / Recent submenu
- **Parent Epic**: Remediation Epic: Cross-App Shell & Chrome Alignment
- **Step**: Step 1 of 10 (Remediation DAG Sequence)
- **Labels**: `enhancement`, `priority:high`
- **Depends On**: None
- **Blocks**: `[TASK-02]`
- **Target Files**:
  - `src/atboffice/ui/shell/base_window.py`
  - `src/atboffice/ui/components/ribbon_bar.py`
  - `src/atboffice/ui/shell/quire_ribbon.py`
  - `src/atboffice/ui/shell/ledger_ribbon.py`
  - `src/atboffice/ui/shell/lectern_ribbon.py`
  - `tests/ui/test_ribbon_chrome.py`
- **Scope & Specification**:
  - In `BaseOfficeWindow._sync_theme_chrome()`, hide the Classic `menu_bar` on Windows/Linux when `ui_style == "ribbon"` (restoring it on `"classic"`/`"paper"`), while relocating `CommandSearchBox` into the right end of `RibbonBar._top_bar` so command search stays accessible without the redundant menu strip.
  - Add `file_exit` and a `Recent Files` submenu (`recent_files`) to `RibbonSpec.file_actions` across Quire, Ledger, and Lectern, plus expand QAT defaults (`new`, `open`, `save`, `printPreview`, `undo`, `redo`).
- **Acceptance Criteria**:
  - [ ] 1. Switching to `ribbon` style hides `menu_bar` while keeping `CommandSearchBox` visible in `RibbonTopBar`; switching back to `classic` restores `menu_bar`.
  - [ ] 2. `RibbonBar.build_file_menu()` contains `Recent` and `Exit` entries, and QAT includes `new`, `open`, `save`, `printPreview`, `undo`, `redo`.
  - [ ] 3. `QT_QPA_PLATFORM=offscreen pytest tests/ui/test_ribbon_chrome.py -v` passes.

### [TASK-02] feat(ui/status_bar): Add unified interactive Zoom Slider and View Mode switcher buttons to Quire, Ledger, and Lectern
- **Parent Epic**: Remediation Epic: Cross-App Shell & Chrome Alignment
- **Step**: Step 2 of 10 (Remediation DAG Sequence)
- **Labels**: `feature`, `priority:high`
- **Depends On**: `[TASK-01]`
- **Blocks**: None
- **Target Files**:
  - `src/atboffice/ui/components/office_status_bar.py`
  - `src/atboffice/ui/components/status_bar.py`
  - `src/atboffice/ui/shell/quire_window.py`
  - `src/atboffice/ui/shell/ledger_window.py`
  - `src/atboffice/ui/shell/lectern_window.py`
  - `tests/ui/test_status_bar_controls.py`
- **Scope & Specification**:
  - Add a reusable zoom control widget (`-` button, `QSlider` 10%–400%, `+` button, clickable zoom `%` button opening Zoom dialog) to `OfficeStatusBar` and `StatusBar`.
  - Add View Switcher buttons to **Quire** (`view_print`, `view_reading`, `view_web`, `view_outline`, `view_normal`) and **Ledger** (`view_normal`, `view_page_layout`, `view_page_break`) matching Lectern's existing 4-button switcher (`_setup_status_bar_view_buttons`), plus clickable Word Count and Language labels in Quire.
- **Acceptance Criteria**:
  - [ ] 1. Dragging the Status Bar zoom slider or clicking `+`/`-` updates active viewport zoom (`writer_view`, `spreadsheet_view`, `presentation_view`) and the `%` label synchronously.
  - [ ] 2. Quire and Ledger Status Bars display active View Mode toggle buttons synced with `ActionRegistry` view actions.
  - [ ] 3. `QT_QPA_PLATFORM=offscreen pytest tests/ui/test_status_bar_controls.py -v` passes.

### [TASK-03] feat(quire/ribbon): Add missing References (`引用`) Ribbon tab and expose all 22 `CLASSIC_ONLY` Quire actions
- **Parent Epic**: Remediation Epic: Word / Quire Ribbon Parity
- **Step**: Step 3 of 10 (Remediation DAG Sequence)
- **Labels**: `feature`, `priority:high`
- **Depends On**: None
- **Blocks**: `[TASK-04]`
- **Target Files**:
  - `src/atboffice/ui/shell/quire_ribbon.py`
  - `src/atboffice/ui/shell/quire_window.py`
  - `tests/ui/test_quire_ribbon.py`
- **Scope & Specification**:
  - Add a `references` (`引用`) `RibbonTabSpec` to `build_quire_ribbon_spec()` with groups: **Table of Contents** (`indexTables`, `updateTOC`, `gotoTOC`), **Footnotes** (`footnote`), **Captions** (`caption`, `crossReference`), and **Index** (`indexTables`).
  - Expose all `CLASSIC_ONLY` Quire commands directly on their matching Ribbon tabs: Home (`wsFontLarger`, `wsFontSmaller`, `changeCase`, `clearFormats`, `wsSubscript`, shading color picker), Insert (`bookmark`, `crossReference`, `dropCap`), Page Layout (`document_theme`/`theme_selector`, `hyphenation`, `watermark`), Mailings (`envelopes`), and Table Layout (`insertCells`).
- **Acceptance Criteria**:
  - [ ] 1. `build_quire_ribbon_spec(win).tabs` includes `tab_id == "references"` between `layout` and `mailings`.
  - [ ] 2. All 22 `CLASSIC_ONLY` Quire actions listed in `2026-12-16-msoffice2010-ui-actions-matrix.csv` resolve inside `RibbonSpec` with live handlers and icons.
  - [ ] 3. `QT_QPA_PLATFORM=offscreen pytest tests/ui/test_quire_ribbon.py -v` passes.

### [TASK-04] feat(quire/commands): Add Home Font/Paragraph/View essentials (`Strikethrough`, `Superscript`, `Blank Page`, `Gridlines`, `Zoom` presets)
- **Parent Epic**: Remediation Epic: Word / Quire Ribbon Parity
- **Step**: Step 4 of 10 (Remediation DAG Sequence)
- **Labels**: `feature`, `priority:medium`
- **Depends On**: `[TASK-03]`
- **Blocks**: None
- **Target Files**:
  - `src/atboffice/ui/shell/quire_commands.py`
  - `src/atboffice/ui/shell/quire_ribbon.py`
  - `src/atboffice/ui/shell/quire_shortcuts.py`
  - `tests/modules/writer/test_quire_formatting_actions.py`
- **Scope & Specification**:
  - Register Ribbon-bound `ActionSpec` commands for `strikethrough`, `superscript` (`Ctrl+Shift+=`), `insert_blank_page`, `view_gridlines`, and View Zoom presets (`zoom100`, `zoomOnePage`, `zoomTwoPages`, `zoomPageWidth`).
  - Add `Alt+Ctrl+M` shortcut to `insertComment` in `quire_window.py` / `quire_shortcuts.py`.
- **Acceptance Criteria**:
  - [ ] 1. Triggering `strikethrough`, `superscript`, `insert_blank_page`, and `zoom100` updates the document model/viewport undoably.
  - [ ] 2. Pressing `Alt+Ctrl+M` inserts a comment at the current caret/selection.
  - [ ] 3. `QT_QPA_PLATFORM=offscreen pytest tests/modules/writer/test_quire_formatting_actions.py -v` passes.

### [TASK-05] feat(ledger/ribbon): Expose Home Alignment/Number/Cells groups and all 10 `CLASSIC_ONLY` Ledger actions on Ribbon
- **Parent Epic**: Remediation Epic: Excel / Ledger Ribbon & Grid Parity
- **Step**: Step 5 of 10 (Remediation DAG Sequence)
- **Labels**: `feature`, `priority:high`
- **Depends On**: None
- **Blocks**: `[TASK-06]`
- **Target Files**:
  - `src/atboffice/ui/shell/ledger_ribbon.py`
  - `src/atboffice/ui/shell/ledger_formatting.py`
  - `src/atboffice/ui/shell/ledger_window.py`
  - `tests/ui/test_ledger_ribbon.py`
- **Scope & Specification**:
  - Add missing Home Ribbon controls backed by existing/new Ledger handlers: Font (`increaseFont`, `decreaseFont`, `fillColor` bucket), Alignment (`alignTop`, `alignMiddle`, `alignBottom`, `wrapText`), Number (`Ledger_NumberFormatCombo` mirrored on Ribbon), and a **Cells (`单元格`)** group (`insertCellsMenu`, `deleteCellsMenu`, `format_cells` / row-col size menu).
  - Expose remaining `CLASSIC_ONLY` Ledger actions (`fillDown`, `theme_selector`, `setPrintArea`, `removeDuplicates`, `rowHide`/`rowUnhide`, `chart_legend`) on their corresponding Ribbon tabs.
- **Acceptance Criteria**:
  - [ ] 1. `build_ledger_ribbon_spec(win)` Home tab includes Font grow/shrink, Fill Color, Top/Middle/Bottom align, Wrap Text, Number Format combo, and Cells group.
  - [ ] 2. All 10 `CLASSIC_ONLY` Ledger actions appear on the Ribbon with working handlers.
  - [ ] 3. `QT_QPA_PLATFORM=offscreen pytest tests/ui/test_ledger_ribbon.py -v` passes.

### [TASK-06] feat(ledger/views): Implement Excel Page Layout view, Ribbon View toggles (`Gridlines`, `Formula Bar`, `Headings`), and missing shortcuts (`Ctrl+Shift+L`, `Shift+F11`)
- **Parent Epic**: Remediation Epic: Excel / Ledger Ribbon & Grid Parity
- **Step**: Step 6 of 10 (Remediation DAG Sequence)
- **Labels**: `feature`, `priority:high`
- **Depends On**: `[TASK-05]`
- **Blocks**: `[TASK-07]`
- **Target Files**:
  - `src/atboffice/ui/shell/ledger_window.py`
  - `src/atboffice/ui/shell/ledger_ribbon.py`
  - `src/atboffice/modules/spreadsheet/views/grid_navigation.py`
  - `src/atboffice/modules/spreadsheet/views/grid_viewport.py`
  - `tests/modules/spreadsheet/test_ledger_views_and_shortcuts.py`
- **Scope & Specification**:
  - Add `view_gridlines`, `view_formula_bar`, `view_headers`, `zoom100`, `zoomSelection`, and `view_page_layout` (`页面布局` view matching `2026-12-15-msoffice2010-clone.md` X-07) to `LedgerWindow` and `ledger_ribbon.py`.
  - Bind `Ctrl+Shift+L` to `data_filter` (`AutoFilter` toggle) and `Shift+F11` to `insertWorksheet` in `LedgerWindow` / `GridNavigationMixin`.
- **Acceptance Criteria**:
  - [ ] 1. Toggling `view_gridlines`, `view_formula_bar`, and `view_headers` hides/shows gridlines, `formula_bar`, and row/column headers in `SpreadsheetView`.
  - [ ] 2. Pressing `Ctrl+Shift+L` toggles AutoFilter on the active range and `Shift+F11` inserts a new worksheet.
  - [ ] 3. `QT_QPA_PLATFORM=offscreen pytest tests/modules/spreadsheet/test_ledger_views_and_shortcuts.py -v` passes.

### [TASK-07] feat(ledger/charts): Add contextual `Chart Tools / Layout` (`图表工具 / 布局`) tab and Formula Library category menus
- **Parent Epic**: Remediation Epic: Excel / Ledger Ribbon & Grid Parity
- **Step**: Step 7 of 10 (Remediation DAG Sequence)
- **Labels**: `feature`, `priority:medium`
- **Depends On**: `[TASK-06]`
- **Blocks**: None
- **Target Files**:
  - `src/atboffice/ui/shell/ledger_ribbon.py`
  - `src/atboffice/ui/shell/ledger_objects.py`
  - `src/atboffice/ui/shell/ledger_auditing.py`
  - `tests/modules/spreadsheet/test_chart_layout_and_formulas.py`
- **Scope & Specification**:
  - Add `chartLayout` (`布局`) tab to `Ledger`'s `chart` contextual tab set (`chartDesign`, `chartLayout`, `chartFormat`) with Chart Title, Axis Titles, Legend (`chart_legend`), Data Labels, Data Table (`chart_data_table`), and Gridlines controls.
  - Add categorized function dropdowns (`Financial`, `Logical`, `Text`, `Date & Time`, `Lookup & Reference`, `Math & Trig`) to `Formulas > Function Library` backed by Ledger's existing function catalog.
- **Acceptance Criteria**:
  - [ ] 1. Selecting a chart activates `图表工具` with 3 tabs (`设计`, `布局`, `格式`) matching Excel 2010.
  - [ ] 2. Formula Library category dropdowns insert valid `=FUNC(...)` templates or open Function Arguments dialog.
  - [ ] 3. `QT_QPA_PLATFORM=offscreen pytest tests/modules/spreadsheet/test_chart_layout_and_formulas.py -v` passes.

### [TASK-08] feat(lectern/ribbon): Expose Home Slides (`Layout`, `Reset`, `Section`), Font/Paragraph formatting, and `CLASSIC_ONLY` Lectern controls on Ribbon
- **Parent Epic**: Remediation Epic: PowerPoint / Lectern Ribbon & Authoring Parity
- **Step**: Step 8 of 10 (Remediation DAG Sequence)
- **Labels**: `feature`, `priority:high`
- **Depends On**: None
- **Blocks**: `[TASK-09]`
- **Target Files**:
  - `src/atboffice/ui/shell/lectern_ribbon.py`
  - `src/atboffice/ui/shell/lectern_commands.py`
  - `src/atboffice/ui/shell/lectern_window.py`
  - `tests/ui/test_lectern_ribbon.py`
- **Scope & Specification**:
  - Add `slideLayout` (`版式`), `resetSlide` (`重设`), and slide section support to Home > Slides group; expose `strikethrough`, `changeCase`, `clearFormats`, `lineSpacing`, `justify`, `textDirection`, and `alignText` on Home > Font/Paragraph.
  - Expose all 6 `CLASSIC_ONLY` Lectern items (`wa_spacing_normal`, `wa_align_justify`, `bringForward`, `sendBackward`) on the Home/Picture/Drawing Ribbon tabs, and add `slideLayout` & `formatObject` / Z-Order items to `slide_canvas.py` context menus.
- **Acceptance Criteria**:
  - [ ] 1. Home tab in `lectern_ribbon.py` exposes `slideLayout`, `resetSlide`, `strikethrough`, `changeCase`, `lineSpacing`, `justify`, and `bringForward`/`sendBackward`.
  - [ ] 2. Right-clicking a slide or shape in `SlideCanvasView` exposes `Layout` and `Format Shape`/`Z-Order`.
  - [ ] 3. `QT_QPA_PLATFORM=offscreen pytest tests/ui/test_lectern_ribbon.py -v` passes.

### [TASK-09] feat(lectern/animations): Add Transitions & Animations Timing / Effect Options and Slide Show / Reading View controls
- **Parent Epic**: Remediation Epic: PowerPoint / Lectern Ribbon & Authoring Parity
- **Step**: Step 9 of 10 (Remediation DAG Sequence)
- **Labels**: `feature`, `priority:medium`
- **Depends On**: `[TASK-08]`
- **Blocks**: `[TASK-10]`
- **Target Files**:
  - `src/atboffice/ui/shell/lectern_ribbon.py`
  - `src/atboffice/ui/shell/lectern_window.py`
  - `src/atboffice/modules/presentation/views/workspace.py`
  - `tests/modules/presentation/test_lectern_transitions_and_views.py`
- **Scope & Specification**:
  - Add `Preview`, `Duration`, `Apply to All`, `On Mouse Click`, and `Advance After` controls to the `Transitions` tab; add `Effect Options`, `Start` trigger (`On Click`/`With Previous`/`After Previous`), `Duration`, and `Delay` controls to `Animations` tab.
  - Add `Reading View` (`viewReading`), `Zoom to Fit` (`zoomFit`), and `Slide Orientation` (`Design > Page Setup`) to `lectern_ribbon.py`.
- **Acceptance Criteria**:
  - [ ] 1. Transition duration/advance-after and animation trigger/timing values round-trip cleanly into `.pptx` XML.
  - [ ] 2. `Reading View` and `Zoom to Fit` work from both View Ribbon and Status Bar.
  - [ ] 3. `QT_QPA_PLATFORM=offscreen pytest tests/modules/presentation/test_lectern_transitions_and_views.py -v` passes.

### [TASK-10] test(office_diff): Add UI parity regression gate using `diff_msoffice_ui.py` and re-verify against Office 2010
- **Parent Epic**: Remediation Epic: Cross-App Shell & Chrome Alignment
- **Step**: Step 10 of 10 (Remediation DAG Sequence)
- **Labels**: `enhancement`, `priority:medium`
- **Depends On**: `[TASK-02]`, `[TASK-04]`, `[TASK-07]`, `[TASK-09]`
- **Blocks**: None
- **Target Files**:
  - `scripts/office_diff/extract_atboffice_ui.py`
  - `scripts/office_diff/diff_msoffice_ui.py`
  - `tests/test_msoffice_ui_diff.py`
  - `docs/clone/2026-12-16-msoffice2010-ui-actions-clone.md`
- **Scope & Specification**:
  - Re-run `extract_atboffice_ui.py`, `run_action_suites.py`, and `diff_msoffice_ui.py` after `[TASK-01]`–`[TASK-09]` land.
  - Confirm `CLASSIC_ONLY` count drops to `0` for `must` items, Status Bar zoom/view items achieve `MATCH`, and overall parity score crosses the `>= 80%` threshold with `0` P0 `must` blockers on core UI actions.
- **Acceptance Criteria**:
  - [ ] 1. `diff_msoffice_ui.py` reports `0` `CLASSIC_ONLY` `must` items and `0` `STUB_OR_BROKEN` items.
  - [ ] 2. `QT_QPA_PLATFORM=offscreen pytest tests/test_msoffice_ui_diff.py -v` and `ruff check .` pass with exit code `0`.
  - [ ] 3. `docs/clone/2026-12-16-msoffice2010-ui-actions-clone.md` scorecard updated to `SHIPPABLE`.

## 7. Post-Remediation Verification (Epic #659)

Re-running `scripts/office_diff/extract_atboffice_ui.py` and `scripts/office_diff/diff_msoffice_ui.py` after completing `#660`–`#668`:

| App | Before Parity | After Parity | Before Status Breakdown | After Status Breakdown |
|-----|---------------|--------------|-------------------------|------------------------|
| Word / Quire | 61.20% | 70.60% | `MATCH`: 164, `CLASSIC_ONLY`: 22, `PARTIAL`: 2, `MISSING`: 119 | `MATCH`: 199, `CLASSIC_ONLY`: 0, `PARTIAL`: 1, `MISSING`: 107 |
| Excel / Ledger | 51.83% | 64.13% | `MATCH`: 145, `CLASSIC_ONLY`: 10, `MISSING`: 161 | `MATCH`: 182, `CLASSIC_ONLY`: 0, `MISSING`: 134 |
| PowerPoint / Lectern | 57.10% | 66.93% | `MATCH`: 144, `CLASSIC_ONLY`: 6, `MISSING`: 126 | `MATCH`: 172, `CLASSIC_ONLY`: 0, `MISSING`: 104 |
| **Overall (899 scored)** | **56.54%** | **67.12%** | `MATCH`: 453, `CLASSIC_ONLY`: 38, `PARTIAL`: 2, `MISSING`: 406 | `MATCH`: 553, `CLASSIC_ONLY`: 0, `PARTIAL`: 1, `MISSING`: 345 |

Key milestones verified:
- `CLASSIC_ONLY` reduced from **38 to 0** across all three editors.
- `STUB_OR_BROKEN` stands at **0** across all matched controls.
- Remaining `MISSING` items reflect specialized Office 2010 controls outside Epic #659 scope (e.g., Text Effects, Borders/Shading variants on runs, Compress Pictures, Remove Background, Equation/Ink galleries).
- `QT_QPA_PLATFORM=offscreen pytest tests/test_msoffice_ui_diff.py -v` passes (`7 passed`).
