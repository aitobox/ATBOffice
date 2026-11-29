# ATBOffice App Icon & Cross-Platform Packaging Branding Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Design and generate a `1024×1024` Office 2003 Luna Blue minimalist line-art icon for ATBOffice, derive multi-platform icon and macOS DMG assets, wire the icon into runtime `ATBApplication`, and integrate icons plus a beautified `dmgbuild` DMG into Windows, macOS, Linux build scripts and CI.

**Architecture:** Hand-crafted SVG sources (`app_icon.svg`, `dmg_background.svg`) are rasterized deterministically by `scripts/build/generate_icons.py` (PySide6 QtSvg + Pillow + macOS `iconutil`) into `src/atboffice/resources/icons/` and `scripts/build/assets/`. Runtime loads `get_app_icon()` in `ATBApplication`, while Nuitka/AppImage/`dmgbuild` packaging scripts consume the pre-generated assets directly.

**Tech Stack:** Python 3.12+ (conda env `ATBOffice`), PySide6 (`QtSvg`, `QtGui`), Pillow, macOS `iconutil` & `hdiutil`, `dmgbuild`, Nuitka, pytest, ruff, mypy.

**Spec:** `docs/superpowers/specs/2026-11-29-app-icon-and-packaging-branding-design.md`

---

## File Map

- Create: `src/atboffice/resources/icons/app_icon.svg` — master Luna Blue line-art vector icon
- Create: `src/atboffice/resources/icons/__init__.py` — `get_app_icon_path()`, `get_app_icon()`
- Create: `scripts/build/assets/dmg_background.svg` — macOS DMG drag-to-Applications vector background
- Create: `scripts/build/generate_icons.py` — deterministic SVG → PNG/ICO/ICNS/DMG background generator
- Generated assets: `src/atboffice/resources/icons/{atboffice-1024.png,atboffice-512.png,atboffice-256.png,atboffice.ico,atboffice.icns}`, `scripts/build/assets/{dmg_background.png,dmg_background@2x.png}`
- Modify: `src/atboffice/core/app.py` — set Windows `AppUserModelID` and `ATBApplication.setWindowIcon(get_app_icon())`
- Modify: `scripts/build/common.py` — `get_icon_path()`, `get_build_asset_path()`
- Modify: `scripts/build/build_windows.py` — Nuitka `--windows-icon-from-ico` and product metadata flags
- Modify: `scripts/build/build_linux.py` — replace `DEFAULT_PNG_BYTES` with `atboffice-256.png` in AppDir & hicolor tree
- Modify: `scripts/build/build_macos.py` — Nuitka `--macos-app-icon` and `dmgbuild` `create_dmg()`
- Modify: `.github/workflows/release.yml` — install `dmgbuild` in `build-macos` job
- Modify: `docs/build.md` — document icon generator and `dmgbuild` dependency
- Create: `tests/test_app_icon.py` — validate icon assets, ICO/ICNS formats, and runtime `ATBApplication` icon
- Modify: `tests/test_build_windows.py`, `tests/test_build_linux.py`, `tests/test_build_macos.py` — verify icon flags, AppDir icons, and `dmgbuild` DMG creation

---

## Tasks

- [ ] **Task 1:** Author `app_icon.svg` and `dmg_background.svg` (no `<filter>` tags; bold >=32px line-art strokes; Luna Blue palette).
- [ ] **Task 2:** Implement `scripts/build/generate_icons.py`, generate all assets + `--preview` sheet, and inspect rasters visually at 1024/180/60/32/16px and `dmg_background@2x.png`.
- [ ] **Task 3:** Implement `src/atboffice/resources/icons/__init__.py`, wire `ATBApplication` in `src/atboffice/core/app.py`, and pass `tests/test_app_icon.py`.
- [ ] **Task 4:** Add `get_icon_path` / `get_build_asset_path` to `scripts/build/common.py`, update `build_windows.py`, `build_linux.py`, `build_macos.py`, `.github/workflows/release.yml`, `docs/build.md`, and packaging tests (including real macOS DMG verification with `dmgbuild` + `hdiutil`).
- [ ] **Task 5:** Run full CI verification (`ruff check .`, `ruff format --check .`, `mypy src/atboffice/core`, `QT_QPA_PLATFORM=offscreen pytest -n auto`).
