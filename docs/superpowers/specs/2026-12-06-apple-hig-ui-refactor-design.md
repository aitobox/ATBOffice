# ATBOffice Apple HIG UI Beautification & Layout Refactor Design

**Date:** 2026-12-06
**Scope:** Visual styling, typography, HiDPI icon rendering, and anti-overflow layout refactoring (UI layer only — zero functional or document-model changes).

---

## 1. Intent, Goals, and Non-Goals

### Goals
1. **New Default "Apple Modern" Appearance (`apple` + `ribbon`)**: Introduce a clean, restrained macOS-inspired light visual theme (`apple`) paired with the Ribbon layout (`ribbon`) as the default look for new users.
2. **Harmonize All Legacy Themes (`blue`, `silver`, `olive`, `classic`, `paper`)**: Apply the same typography legibility improvements, Retina HiDPI vector icons, macOS-compliant 28 pt minimum control hit areas, and anti-overflow layout fixes across all existing color themes and UI styles (`classic`, `paper`, `ribbon`).
3. **Eliminate Layout Clipping & Default Overflow**:
   - Prevent global `QToolBar QToolButton` QSS rules from cascading into `QToolBar#RibbonHostBar` and clipping Ribbon buttons.
   - Replace cramped fixed heights in `RibbonBar` with font-metric-aware sizing so "粘贴" (Paste), "格式刷" (Format Painter), "全选" (Select All), QAT buttons, and contextual tabs never clip or overlap.
   - Ensure zero Ribbon groups fold by default across Quire, Ledger, and Lectern at the default window size (`1240×780`).
   - Fix `ColorPickerButton` double color-bar overlap, `CommandSearchBox` magnifier crowding, and `StartCenterWindow` small icons / truncated paths.

### Non-Goals
- No changes to document models, OOXML parsers/serializers, `ActionRegistry` command routing, keyboard shortcuts, Undo/Redo stacks, or business logic.
- No per-dialog form re-layout across dozens of legacy editor sub-dialogs (they inherit the improved global font stack, readable point size, and refined QSS automatically).
- Light appearance only for this milestone (matching ATBOffice's existing forced-light palette architecture).

---

## 2. Design Thesis & Apple HIG Alignment

ATBOffice is a desktop productivity suite where **the user's document is the hero**. Following Apple HIG (`branding.md`, `color.md`, `typography.md`, `icons.md`, `toolbars.md`, `accessibility.md`):
- **Color Restraint**: Neutral elevated surfaces (`#F5F5F7` window chrome, `#FFFFFF` active Ribbon/cards, `#F2F2F7` sidebar) with a single accessible system blue accent (`#0066CC`), keeping signature product color in the three editor identities (Quire blue, Ledger green, Lectern orange) and document content.
- **WCAG AA Contrast Verification**:
  - Primary text `#1D1D1F` on `#F5F5F7`: **15.46:1**; on `#FFFFFF`: **16.83:1**
  - Secondary label `#5A5A60` on `#F5F5F7`: **6.29:1**; on `#FFFFFF`: **6.85:1**
  - Accent `#0066CC` on `#FFFFFF`: **5.57:1**; white `#FFFFFF` on `#0066CC`: **5.57:1**
  - Accent `#0066CC` on selected tint `#E6F0FA`: **4.83:1**
  - Primary text `#1D1D1F` on hover `#E8E8ED`: **13.78:1**
  - Destructive `#C81E1E` on hover `#FDECEC`: **5.02:1**

---

## 3. Typography & HiDPI Icon Scale

- **Platform-Native Font Stack**:
  - macOS (`darwin`): `.AppleSystemUIFont`, `PingFang SC`, `Helvetica Neue`, `Noto Sans CJK SC`, `DejaVu Sans` (removes missing `Segoe UI` lookup overhead).
  - Windows (`win32`): `Segoe UI`, `Microsoft YaHei UI`, `Tahoma`, `Noto Sans CJK SC`, `DejaVu Sans`.
  - Linux/Other: `Noto Sans CJK SC`, `Noto Sans`, `DejaVu Sans`.
- **Desktop Type Scale** (`UI_FONT_POINT_SIZE = 13.0` on macOS, `10.0` on 96-DPI platforms):
  - `large_title`: `22.0 pt` / `16.5 pt` (bold)
  - `title`: `17.0 pt` / `13.0 pt` (bold)
  - `headline`: `13.5 pt` / `10.5 pt` (bold)
  - `body`: `13.0 pt` / `10.0 pt` (regular)
  - `callout`: `12.5 pt` / `9.5 pt` (regular)
  - `subheadline`: `12.0 pt` / `9.0 pt` (regular)
  - `caption`: `11.0 pt` / `8.5 pt` (regular)
- **HiDPI Vector Icons** (`icons.py`):
  - `get_office_pixmap(..., dpr=...)` supports Retina `@2x` rasterization with `setDevicePixelRatio(dpr)`.
  - `get_office_icon` registers both `@1x` and `@2x` pixmaps across `16, 20, 24, 32` logical sizes when `size in (16, 20)`.

---

## 4. Layout & Geometry Budgets

1. **Ribbon Bar (`ribbon_bar.py`)**:
   - Top strip minimum height `38px` (expands cleanly when contextual tab banners appear).
   - QAT icon buttons `28×28` with `18×18` icons; tab buttons `min-height: 28px`, `13px` text.
   - Panel container `min-height: 118px` (computed with `QFontMetrics` so 3 stacked rows + group footer + margins never clip).
   - Row height `max(26, fm.height() + 6)`, large button `min-height: row_h * 3 + 4`, small icon buttons `28×28`.
   - Default editor window size `1240×780` ensures all default groups fit without folding.
2. **Classic / Paper / Apple Toolbars (`toolbar.py`, `toolbar_buttons.py`, `color_picker.py`)**:
   - Scoped via `QToolBar[officeToolBar="true"] QToolButton` and explicit `QToolBar#RibbonHostBar` isolation.
   - Default toolbar icon size `20×20`, standard button min-height `26–28px`, `OfficeSplitButton` & `ColorPickerButton` size `40×28`.
   - `ColorPickerButton` delegates swatch rendering to SVG `swatch_color` for `font`/`fill`/`line` modes to eliminate double-bar overlap.
3. **Auxiliary Chrome**:
   - `CommandSearchBox`: `252×28`, centered `16×16` icon, `13px` input and popup list.
   - `StartCenterWindow`: `1080×720` default, `252px` sidebar, `20×20` sidebar icons, `36×36` recent doc icons with `ElideMiddle` path truncation, `186×164` template cards.
   - `OfficeStatusBar`: `min-height: 26px`; `TaskPaneHeader`: `34px` height with vector icons replacing raw Unicode glyphs.
