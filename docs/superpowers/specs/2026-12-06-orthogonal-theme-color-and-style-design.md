# Design Spec: Orthogonal Theme Color Palette & UI Style

- **Issue**: #495
- **Date**: 2026-12-06
- **Status**: Approved

## 1. Intent & Why
Previously, `ThemeDialog` presented 6 theme options (`blue`, `silver`, `olive`, `classic`, `paper`, `paper2016`) as a single mutually exclusive choice stored in `theme/active_theme`. Users could not combine a color palette (e.g., `Luna 2003 Blue`) with a UI chrome/layout style (e.g., `Paper` modern flat or `Ribbon` tabbed layout). Moreover, `RibbonBar` hardcoded `paper2016` warm paper + teal colors.

Decoupling theme configuration into two orthogonal dimensions (**5 Color Themes × 3 UI Styles = 15 combinations**) gives users full combinatorial control while preserving backward compatibility with legacy single-key callers and saved preferences.

## 2. Goals, Non-Goals & Constraints
- **Goals**:
  - Separate `theme/active_theme` (color palette: `blue`, `silver`, `olive`, `classic`, `paper`) and `theme/ui_style` (layout & chrome: `classic`, `paper`, `ribbon`).
  - Parameterize QSS in `src/atboffice/ui/styles/luna_2003.py` so `classic` renders Office 2003 3-stop gradients and `paper`/`ribbon` render modern soft flat/rounded chrome using `theme_tokens(color)`.
  - Support dynamic `RibbonBar.apply_theme(color)` so changing colors in Ribbon mode updates all Ribbon colors live without rebuilding widgets.
  - Render `ThemeDialog` with two independent selection sections (5 color cards + 3 dynamically recolored style cards), live preview, and OK/Cancel dual-dimension persistence & revert.
  - Keep `View -> Themes` menu checkmarks synchronized for both color and style.
- **Non-Goals**:
  - No `QProxyStyle` subclassing engine.
  - No changes to `DocumentThemeDialog` (per-document formatting theme in Quire).
- **Constraints**:
  - Legacy `"paper2016"` saved settings and single-arg calls (`set_theme("paper2016")`, `apply_theme_globally("blue")`) must resolve cleanly via `resolve_theme_and_style()`.

## 3. Approaches Considered
1. **Dual settings (`theme/active_theme` + `theme/ui_style`) + parameterized QSS + dynamic `RibbonBar.apply_theme` (Selected)**:
   - Clean separation of concerns, zero string-parsing fragility, minimal regression risk, 100% backward compatible via `resolve_theme_and_style()`.
2. **Composite single-key encoding (`"blue:ribbon"`)**:
   - Avoided because custom string encoding leaks into every window, menu, and test assertion.
3. **Custom `QProxyStyle` painting engine**:
   - Avoided due to higher maintenance cost and cross-platform offscreen regression risk.

## 4. Module Design
- `src/atboffice/core/settings.py`: Add `theme/ui_style` default (`"classic"`), `AppSettings.has_key()`, and startup restoration via `read_saved_theme_and_style()`.
- `src/atboffice/ui/styles/luna_2003.py`: Add `COLOR_THEMES`, `UI_STYLE_KEYS`, `COLOR_THEME_ITEMS`, `normalize_color_theme()`, `normalize_ui_style()`, `resolve_theme_and_style()`, `read_saved_theme_and_style()`, parameterized `get_luna_stylesheet(theme, style)`, `apply_luna_theme(widget, theme, style)`, and `apply_theme_globally(theme, style)`.
- `src/atboffice/ui/components/ribbon_bar.py`: Extract `_FoldPopup.apply_theme(theme)` and `RibbonBar.apply_theme(theme)` using `theme_tokens(color)`.
- `src/atboffice/ui/shell/base_window.py`, `mac_menu.py`, `start_center.py`, editor windows: Track `current_theme` + `current_style`, switch `is_ribbon_mode()` to `self.current_style == "ribbon"`, add `set_color_theme()` / `set_ui_style()`, and split `View -> Themes` submenu into 5 colors + 3 styles + dialog trigger.
- `src/atboffice/ui/dialogs/theme_dialog.py` & `options_dialog.py`: Two-section `ThemeDialog` (`color_cards` + `style_cards`) with live color-synced style preview canvases.
