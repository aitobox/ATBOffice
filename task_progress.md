# Task Progress: Epic #721 - Lectern PowerPoint parity & save-compat

Branch: agent/epic-721-ppt-craft-diff

## Status Overview
- Total Chunks: 14
- Completed Chunks: 14
- Current Chunk: Full-suite verification and review

## Roadmap & Milestones
- [x] #722: fix(lectern/io): give synthesized notesMaster1.xml its own theme part and fix CT_Presentation element ordering
- [x] #723: fix(lectern/render): fix Bug571679_Brownbag.pptx master/slide dark background resolution (P-04)
- [x] #724: fix(lectern/text): render text run gradient fills (gradFill) and decorative CJK font fallback/outline scaling (P-05)
- [x] #725: feat(lectern/io): support .ppsm and .potm macro-enabled PresentationML extensions
- [x] #726: fix(lectern/ui): align English Ribbon/menu labels, fix 8514oem font combo default, remove default black placeholder borders, and add resetSlide alias
- [x] #727: feat(lectern/ribbon): close highest-impact P0 MISSING PowerPoint 2010 Ribbon & Status Bar controls
- [x] #728: fix(lectern/connectors): fix orthogonal bent connector routing and actionButtonInformation preset glyph (NEW-01, NEW-03)
- [x] #729: fix(lectern/text): fix defTabSz default tab stops, duplicate bullets, oval centering, and placeholder positioning (NEW-02, P-03, P-07, P-13)
- [x] #730: fix(lectern/cjk): fix East-Asian vertical text (eaVert) clipping, punctuation rotation, and panel gradient angle (P-05, P-09)
- [x] #731: fix(lectern/drawing): fix ActiveX ComboBox background color, prstTxWarp WordArt, 3D scene/extrusion, and SmartArt RTL 2x2+1 (P-01, P-10, P-11, P-12)
- [x] #732: fix(lectern/footer): restore footer horizontal divider line and fix stray glyph beside slide number (P-15, P-14, P-17)
- [x] #733: fix(lectern/chart): align scatter chart X-axis step, ticks, and diamond legend marker (P-02, P-16)
- [x] #734: fix(lectern/text): support thickThin compound underline and tune outer shadow blur (P-18)
- [x] #735: feat(ui/a11y): expose Ribbon tabs as UIA TabItem with semantic AutomationIds and refine comment badge offset

## Execution Log

### #722 notes master theme / CT_Presentation / data URI
- Executed: per-master theme parts, data: URI decoding (io/data_uri.py)
- Verification: test_notes_master_ooxml.py 7/7; presentation suites green
- Files: io/pptx_writer.py, io/data_uri.py, tests/modules/presentation/test_notes_master_ooxml.py
- Commit: 55bf5f0. Live POWERPNT.EXE check not possible on macOS.
- Status: Completed

### #723 Brownbag dark background
- Executed: background fills resolve via designs.resolve_color + slide clrMapOvr
- Verification: 3 new tests (fail before, pass after)
- Commit: f1c2bff. Status: Completed

### #724 picture-filled text / outline / nested groups
- Executed: io/text_picture_fill.py, TextRun.outline end to end, recursive _map_into_group
- Verification: 5 new tests; rendered both decks and inspected
- Commit: 8991761. Note: missing decorative font still causes slight glyph overlap
- Status: Completed

### #725 .ppsm / .potm
- Executed: extensions + macro content types across adapter, registry, runtime, filters
- Verification: test_presentation_adapters.py 9/9 (incl. 3 corpus files)
- Commit: a517984. Status: Completed

### #726: English labels, font default, borderless album text
- Executed: zh-CN_to_en maps 切换/动画/审阅/格式/段落 to PowerPoint 2010 names; "Review" in every locale; resetSlide alias in the UI diff tool; `default_toolbar_font()` for the font combo; photo album title/caption have no fill or line.
- Verification: test_i18n tab-label test, test_msoffice_ui_diff alias test, tests/ui/test_lectern_ui_defaults.py.
- Commit: 8b3019e. Status: Completed

### #727: Ribbon and status-bar parity controls
- Executed: Control commands `lectern.text.set_body` (anchor/columns), `lectern.smartart.convert_text`, `lectern.show.set_options` (use timings, presenter view); `ui/shell/lectern_ribbon_actions.py` registers Action Settings, Shape Effects, Arrange, Columns, Align Text, Distributed, Convert to SmartArt, Format Background, Use Timings, Presenter View, Arrange All, Cascade, Switch Windows; status-bar Fit button.
- Deferred (follow-up): Sections, Custom Slide Show, Theme Effects, New Window.
- Verification: tests/ui/test_lectern_ribbon.py, tests/ui/test_status_bar_controls.py, tests/presentation/test_lectern_commands_parity727.py, tests/architecture.
- Status: Completed

### #728: Connector routes and the Information action button
- Executed: bent/curved connector presets follow adj1..adj3 per ECMA-376 (values outside 0..100000 route around shapes); new `drawing/preset_geometries/action_buttons.py` draws the Information icon in darken/lightenLess shades of the fill.
- Verification: tests/test_msoffice2010_r2_lectern.py (3 new tests), connector/preset test files (267 passed), connector adj round trip.
- Status: Completed

### #729: Tab stops, bullets, unwrapped alignment
- Executed: `defTabSz` parsed, inherited, written and used as the text layout's default tab distance (72 pt default, not Qt's 80 px); only the first `buChar` character is drawn (file text kept); non-wrapping text wider than its box stays centred/right-aligned on the box like PowerPoint.
- Not changed: tdf143129's subtitle bullet comes from the master bodyStyle via PowerPoint's own inheritance (the LibreOffice-written layout has no buNone).
- Verification: tests/test_msoffice2010_r2_lectern.py (5 new tests); 94 text/bullet/placeholder test files (only environmental print-preview failures and segfaults, same on main).
- Status: Completed

### #730: Vertical CJK, wide glyphs, gradient angles
- Executed: `paint_fill_rect` used 90° as left-to-right; it now uses DrawingML angles (`linear_gradient_line`). New `views/vertical_text.py` maps brackets, quotes and punctuation to vertical forms in eaVert text (rotates when the font lacks them). Wrapped text no longer clips glyphs wider than a narrow box at the sides; centred/right-aligned overflowing lines stay centred/flush.
- Verification: 6 new tests in tests/test_msoffice2010_r2_lectern.py; 147 text/gradient files (only environment failures also seen on main).
- Status: Completed

### #731: WMF opaque text, text warps, 3D pictures, theme gradients, RTL SmartArt
- Executed: ETO_OPAQUE fill in WMF/EMF ExtTextOut; TextBody.warp/warp_adj parsed, written, drawn via
  views/text_warp.py; picture scene3d + perspective camera projection (drawing/scene3d.py);
  bgPr gradients resolved with the master theme; SmartArt dir="rev" mirroring, "default" ->
  blockList, ATBOffice URN, no empty r:blip.
- Verification: tests/presentation/test_lectern_render_parity731.py (12 passed); smartart unit tests pass.
- Status: Completed (670d5bd)

### #732: Footer divider, stray glyph, plain table grid, cyan strip
- Executed: cxnSp master/layout decorations; otherStyle for dt/ftr/sldNum/hdr; black plain table grid;
  picture a:fillRect insets (model, parser, painter, writer).
- Verification: tests/presentation/test_lectern_render_parity732.py passed.
- Status: Completed (0e839c7)

### #733: Scatter axes and legend
- Executed: horizontal axis tick spacing, c:majorTickMark parse + draw, marker legend keys.
- Verification: tests/presentation/test_lectern_scatter_axes733.py (5 passed); chart test files pass.
- Status: Completed (35e531e)

### #734: Compound underlines and softer text shadows
- Executed: TextRun.u_style/u_cmpd (parse/write); views/text_underline.py paints heavy, double and
  compound underlines after layout, unclipped; Gaussian-weighted shadow stamps over the full blur radius.
- Verification: tests/presentation/test_lectern_text_decoration734.py (5 passed); text/shadow suites pass.
- Status: Completed

### #735: Ribbon accessibility and comment badge offset
- Executed: ui/components/ribbon_accessibility.py (RibbonTabButton, PageTab role, Identifier,
  button names); comment badge drawn up-left of its anchor.
- Verification: tests/ui/test_ribbon_accessibility735.py (4 passed); ribbon/comment suites pass.
- Status: Completed

