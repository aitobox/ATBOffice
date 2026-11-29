# ATBOffice App Icon & Cross-Platform Packaging Branding Design

**Date:** 2026-11-29  
**Status:** Approved

## 1. Intent & Background

ATBOffice already ships cross-platform release packages via Nuitka (`ATBOffice-<ver>-windows-x64.zip`, `ATBOffice-<ver>-macos-arm64.dmg`, `ATBOffice-<ver>-linux-x86_64.AppImage`), but currently lacks a unified brand icon and macOS DMG visual presentation:

- `scripts/build/build_windows.py` and `scripts/build/build_macos.py` do not pass icon flags to Nuitka.
- `scripts/build/build_linux.py` embeds a blank placeholder PNG (`DEFAULT_PNG_BYTES`).
- `src/atboffice/core/app.py` (`ATBApplication`) does not set an application `windowIcon`, leaving the Windows taskbar/title bar and source-launched macOS Dock with default icons.
- `scripts/build/build_macos.py` creates a plain `hdiutil` DMG without a volume icon (`.VolumeIcon.icns`), drag-to-Applications background, or fixed Finder icon layout.

### Goals
1. Create a `1024×1024` master PNG icon (`atboffice-1024.png`) from a deterministic vector SVG source tailored to ATBOffice's Office 2003 Luna Blue identity and three-suite scope (Writer/Quire, Spreadsheet/Ledger, Presentation/Lectern) in a clean minimalist line-art (`简笔画`) style.
2. Derive and commit platform-specific assets: multi-resolution `.ico` (`16–256px`), Apple HIG padded `.icns` (`16–1024px`), PNGs (`1024/512/256px`), and `@1x`/`@2x` macOS DMG background images.
3. Wire the icon into `ATBApplication` at runtime (`setWindowIcon` + Windows `AppUserModelID`) and into Windows, macOS, Linux packaging scripts plus `.github/workflows/release.yml`.
4. Upgrade macOS DMG creation to a headless, CI-safe `dmgbuild` layout with Luna Blue drag-to-Applications artwork, fixed coordinates, large icons, and `.VolumeIcon.icns`.

### Non-Goals
- Do not modify the internal 16×16 editor toolbar icons in `src/atboffice/ui/icons.py`.
- Do not create separate app-bundle icons for Quire, Ledger, and Lectern windows (all windows share the unified ATBOffice suite icon).
- Do not use GUI/Finder AppleScript tools (`create-dmg` / `osascript`) that risk hanging on headless GitHub Actions runners.

### Anti-Goals (Failure Conditions)
- Lines blurring or becoming illegible when downscaled to `32×32` or `16×16`.
- macOS Dock icon appearing oversized compared to Apple HIG peers due to missing safe padding.
- Headless DMG packaging hanging in CI or corrupting internal relative symlinks inside `ATBOffice.app` created by `relocate_macos_bundle_resources()`.

---

## 2. Approaches Considered

- **Approach A (Selected): Hand-crafted Vector SVG Source → Deterministic Scripted Asset Pipeline**  
  Author minimalist line-art SVGs (`app_icon.svg` and `dmg_background.svg`) aligned with existing Luna 2003 and editor color tokens, and convert them via `scripts/build/generate_icons.py` (using `PySide6.QtSvg`, `Pillow`, and `/usr/bin/iconutil`) into all committed binary assets.  
  *Trade-offs:* Crisp geometry from `16×16` to `1024×1024`, exact color alignment, 100% reproducible edits; slightly more geometric than freehand raster art.
- **Approach B (Not Selected): AI-Generated `1024×1024` Raster Master → Scripted Platform Conversion**  
  Offers organic hand-drawn feel, but makes small-size stroke tuning and color consistency less deterministic.

---

## 3. Visual Design Specification

### 3.1 Master App Icon (`app_icon.svg` → `atboffice-1024.png`)
- **Theme & Palette:**
  - Background rounded tile (`x=32, y=32, width=960, height=960, rx=212`): vertical Luna Blue gradient (`#4D8BE8` → `#1D4F9E`), subtle inner highlight border (`#CFE0FB`).
  - Document silhouette: centered white folded-corner sheet (`#FFFFFF`) with bold round-capped deep navy outline (`#1D4F9E`, `stroke-width=38`) and `#CFE0FB` dog-ear fold.
  - Three-suite minimalist line-art glyphs (thick rounded strokes ≥ `32px` on `1024` canvas, ≥ `36px` spacing):
    - **Quire (Document):** Two bold blue horizontal lines (`#2B5FBF`) in the upper zone.
    - **Ledger (Spreadsheet):** Bold green rounded 2×2 grid (`#2F8F45`, subtle `#D8EEDC` header accent) in the bottom-left zone.
    - **Lectern (Presentation):** Bold orange rounded slide frame (`#D2602A`) with three ascending bars (`#D2602A` / `#F5C842`) in the bottom-right zone.
  - Zero visible text; readable across `1024`, `180`, `60`, `32`, and `16` px on both light and dark backgrounds.
- **macOS HIG Variant (`atboffice.icns`):**
  - Master icon scaled into `824×824` centered inside a transparent `1024×1024` canvas (`xy=(100, 100)`) with a soft bottom drop shadow (`GaussianBlur(radius=18)`, `+14px` Y-offset, `#0D254C` ~24% alpha) rendered via Pillow.

### 3.2 macOS DMG Drag Background (`dmg_background.svg`)
- Logical `600×400` (`@1x`) and `1200×800` (`@2x` Retina) PNGs.
- Light Luna Blue gradient (`#F5F9FF` → `#DCE9FC`), `ATBOffice` wordmark at top (`#1D4F9E`, bundled `Carlito-Bold.ttf`), subtle placement guides at `(165, 200)` and `(435, 200)`, and a minimalist right arrow guiding `ATBOffice.app` → `Applications`. No locale-specific instructional sentences.

---

## 4. Architecture & Integration

### 4.1 Asset Layout
- `src/atboffice/resources/icons/` (included in wheel/Nuitka package data via `pyproject.toml`):
  - `__init__.py` (`get_app_icon()`, `get_app_icon_path()`)
  - `app_icon.svg`
  - `atboffice-1024.png`, `atboffice-512.png`, `atboffice-256.png`
  - `atboffice.ico` (`16, 24, 32, 48, 64, 128, 256` embedded sizes)
  - `atboffice.icns` (Apple HIG padded iconset via `iconutil`)
- `scripts/build/assets/` (build-time only):
  - `dmg_background.svg`, `dmg_background.png`, `dmg_background@2x.png`
- `scripts/build/generate_icons.py`: deterministic generator + optional `--preview` multi-scale sheet writer.

### 4.2 Runtime & Packaging Wiring
1. **Runtime (`src/atboffice/core/app.py`):**
   - Set Windows `SetCurrentProcessExplicitAppUserModelID("com.aitobox.atboffice")` safely via `getattr(ctypes, "windll", None)` on `win32`.
   - Call `self.setWindowIcon(get_app_icon())` in `ATBApplication.__init__()` when non-null.
2. **Shared Build Helpers (`scripts/build/common.py`):**
   - `get_icon_path(filename)` and `get_build_asset_path(filename)`.
3. **Windows (`scripts/build/build_windows.py`):**
   - Pass `--windows-icon-from-ico=<atboffice.ico>` and `--windows-product-name=ATBOffice` / `--windows-company-name=ATBOffice` / `--windows-file-description=ATBOffice Suite` to Nuitka.
4. **Linux (`scripts/build/build_linux.py`):**
   - Remove `DEFAULT_PNG_BYTES`; copy `atboffice-256.png` to `AppDir/atboffice.png`, `AppDir/.DirIcon`, and `AppDir/usr/share/icons/hicolor/256x256/apps/atboffice.png`.
5. **macOS (`scripts/build/build_macos.py` & `.github/workflows/release.yml`):**
   - Pass `--macos-app-icon=<atboffice.icns>` to Nuitka.
   - Use lazy-imported `dmgbuild.build_dmg(..., lookForHiDPI=True)` in `create_dmg()` with `icon=atboffice.icns`, `background=dmg_background.png`, `window_rect=((200, 120), (600, 400))`, `icon_size=128`, `icon_locations={app_path.name: (165, 200), "Applications": (435, 200)}`.
   - Guard against `dmgbuild` silent copy failure by asserting the generated `.dmg` exists and is non-empty, and verify symlink preservation inside mounted DMGs.
   - Install `dmgbuild` in `.github/workflows/release.yml` `build-macos` job and document it in `docs/build.md`.

---

## 5. Verification Plan
- Visual inspection of `atboffice-1024.png`, multi-scale `1024/180/60/32/16` light/dark preview, and `dmg_background@2x.png`.
- Automated tests: `tests/test_app_icon.py` plus expanded assertions in `tests/test_build_windows.py`, `tests/test_build_linux.py`, and `tests/test_build_macos.py` (including real macOS `create_dmg` + `hdiutil attach` verification when `dmgbuild` is available).
- Full CI gates: `ruff check .`, `ruff format --check .`, `mypy src/atboffice/core`, `QT_QPA_PLATFORM=offscreen pytest -n auto`.
