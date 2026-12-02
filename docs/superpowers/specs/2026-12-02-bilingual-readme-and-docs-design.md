# Bilingual README & International Storefront Docs Design

**Date:** 2026-12-02  
**Status:** Approved  
**Scope Size:** Small, focused documentation & screenshot automation change

## 1. Intent & Why

ATBOffice already ships with 9 built-in UI locales (`en`, `zh-CN`, `zh-Hant`, `ja`, `ko`, `de`, `fr`, `es`, `ru`), cross-platform packaging (macOS, Linux, Windows), and English GitHub issue templates, yet its repository entry points (`README.md`, `CONTRIBUTING.md`, `LICENSE-COMMERCIAL.md`, and preview screenshots) are currently Chinese-only.

The goal is to position ATBOffice as an international open-source project by making English the default language across the repository's public-facing root documentation and preview screenshots, while keeping full Simplified Chinese documentation paired alongside it. Because `pyproject.toml` sets `readme = "README.md"`, making `README.md` English also aligns Python package metadata with the GitHub storefront.

## 2. Goals, Non-Goals & Anti-Goals

### Goals
- Provide paired English (default) and Simplified Chinese root documents with consistent top-of-page language switchers:
  - `README.md` (EN) ↔ `README.zh-CN.md` (ZH-CN)
  - `CONTRIBUTING.md` (EN) ↔ `CONTRIBUTING.zh-CN.md` (ZH-CN)
  - `LICENSE-COMMERCIAL.md` (EN) ↔ `LICENSE-COMMERCIAL.zh-CN.md` (ZH-CN)
- Upgrade `README.md` and `README.zh-CN.md` to international open-source project standards: badges, clear product positioning and highlights (Quire / Ledger / Lectern, Office 2003 Luna style, 9 built-in UI languages, lossless OOXML round-trip + legacy `.xls` + encrypted Office support), screenshots, GitHub Releases download + source install, all CLI entry points, complete CI/dev checks, project layout, packaging/release, and dual-licensing summary.
- Add a reproducible offscreen PySide6 script (`scripts/capture_readme_screens.py`) to generate 5 English UI screenshots under `docs/images/en/`, matching the 5 existing preview screens while leaving existing Chinese screenshots under `docs/images/` untouched for `README.zh-CN.md`.

### Non-Goals
- Translating internal or developer documentation under `docs/` (`docs/build.md`, `docs/guide/`, `docs/tasks/`, `docs/superpowers/`, `AGENTS.md`).
- Changing the application's default runtime locale or modifying editor behavior.
- Altering `LICENSE` (already English AGPLv3) or `.github/ISSUE_TEMPLATE/` (already English).
- Modifying any legal rights, obligations, or boundaries in the CLA or Commercial License policy.

### Anti-Goals
- Broken relative links or accidental cross-language links (e.g., English `README.md` pointing to a Chinese document or Chinese screenshot).
- Legal or policy drift when translating `CONTRIBUTING.md` and `LICENSE-COMMERCIAL.md` (such as changing SPDX identifiers, third-party dependency boundaries, or the PR CLA confirmation string).
- Outdated or inaccurate README claims (wrong CLI entry points, broken badge URLs, or missing CI commands).

## 3. Constraints

- `pyproject.toml` references `readme = "README.md"`; `README.md` must remain at repository root using clean GitHub-flavored Markdown.
- `scripts/capture_readme_screens.py` must include the repository SPDX header (`# Copyright (c) 2026 AiToBox` / `# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial`) and pass `ruff check .` and `ruff format --check .`.
- The screenshot script must run headlessly (`QT_QPA_PLATFORM=offscreen`) without mutating the developer's persisted user settings or adding test-only code paths in `src/atboffice/`.
- Legal/policy fidelity: keep `LicenseRef-ATBOffice-Commercial`, copyright holder `AiToBox`, contact email `aitobox@outlook.com`, all third-party dependency boundaries (`PySide6 / Qt 6`, `LibreOfficeKit`, `lxml`, `msoffcrypto-tool`, `packaging`, `xlrd`, Nuitka, bundled OFL-1.1 fonts, SCOWL/WordNet dictionaries), and the exact CLA confirmation phrase `I agree to the ATBOffice CLA in CONTRIBUTING.md`.

## 4. Approaches Considered

| Approach | Description | Trade-offs |
|---|---|---|
| **Approach 1 (Selected)** | **Root flat bilingual pairing + offscreen English screenshot script (`docs/images/en/`)**. Place `*.md` (EN) and `*.zh-CN.md` (ZH-CN) side by side at root; generate 5 English UI PNGs via `scripts/capture_readme_screens.py` into `docs/images/en/`; keep existing Chinese screenshots in `docs/images/`. | Matches standard GitHub bilingual repo conventions; identical relative paths in both languages; reproducible English screenshots; preserves existing Chinese screenshots. Minor trade-off: offscreen English PNGs omit macOS titlebar chrome, differing slightly in window border style from legacy Chinese screenshots. |
| **Approach 2** | **English-only root + `docs/i18n/zh-CN/` + regenerate both EN & ZH screenshots**. Keep root strictly English; move Chinese docs into `docs/i18n/zh-CN/`; regenerate both language screenshot sets with the same offscreen script. | Cleanest root and ready for 3+ README locales; uniform visual style across EN/ZH screenshots. Trade-off: requires `../../` relative links in Chinese docs and replaces existing manual macOS screenshots. |
| **Approach 3** | **Root flat bilingual pairing + native macOS desktop screenshots**. Same root layout as Approach 1, but capture English screenshots manually or via interactive desktop windows to preserve macOS window chrome. | Matches macOS titlebar look of legacy Chinese screenshots. Trade-off: not reproducible in headless/CI environments and harder to maintain as UI evolves. |

**Why Approach 1 was chosen:** It aligns with GitHub conventions, avoids cross-directory relative link churn, automates English screenshots cleanly, and keeps existing Chinese screenshots intact.

## 5. Decided Design

### 5.1 File Map & Language Switching
- Root pairs:
  - `README.md` ↔ `README.zh-CN.md`
  - `CONTRIBUTING.md` ↔ `CONTRIBUTING.zh-CN.md`
  - `LICENSE-COMMERCIAL.md` ↔ `LICENSE-COMMERCIAL.zh-CN.md`
- Consistent switcher near the top of every file:
  - English files: `**English** | [简体中文](<FILE>.zh-CN.md)`
  - Chinese files: `[English](<FILE>.md) | **简体中文**`
- Internal links stay within the same language (`LICENSE` is shared by both).

### 5.2 Mirrored README Structure (`README.md` & `README.zh-CN.md`)
1. **Header**: Project name, concise tagline, language switcher, and status/metadata badges (CI workflow, latest GitHub Release, Python 3.12+, Platforms macOS/Windows/Linux, Dual License).
2. **Overview & Highlights**: Application suite table (`Quire`, `Ledger`, `Lectern`), classic Office 2003 Luna look-and-feel, 9 built-in UI languages, lossless OOXML round-trip editing + legacy `.xls` + encrypted file support, native cross-platform Qt 6 desktop app.
3. **Screenshots**: 5 previews matching existing views:
   - Start Center (Recent Documents) → `docs/images/en/start-center-recent.png` (ZH: `docs/images/start-center-recent.png`)
   - Start Center (Templates) → `docs/images/en/start-center-templates.png` (ZH: `docs/images/start-center-templates.png`)
   - Quire — Word Processor → `docs/images/en/quire.png` (ZH: `docs/images/quire.png`)
   - Ledger — Spreadsheet → `docs/images/en/ledger.png` (ZH: `docs/images/ledger.jpg`)
   - Lectern — Presentations → `docs/images/en/lectern.png` (ZH: `docs/images/lectern.png`)
4. **Installation & Quick Start**: Prebuilt downloads via GitHub Releases (macOS DMG, Linux AppImage, Windows portable ZIP) plus source setup (`venv` + `pip install -e ".[dev]"`) and all launch commands (`atboffice`, `python -m atboffice`, `atboffice-quire`, `atboffice-ledger`, `atboffice-lectern`).
5. **Development**: Full CI command parity (`ruff check .`, `ruff format --check .`, `mypy src/atboffice/core`, `QT_QPA_PLATFORM=offscreen pytest -n auto`, and corpus audit command).
6. **Project Structure**: Concise directory tree reflecting current `src/atboffice/` layout.
7. **Packaging & Release**: Local `scripts/build/package.py` / per-platform scripts and `.github/workflows/release.yml` tag-triggered releases.
8. **License, Third-Party Boundaries & Contributing**: Dual-license summary (`AGPLv3` + `LicenseRef-ATBOffice-Commercial`), third-party boundaries, and CLA contribution link.

### 5.3 English Screenshot Automation (`scripts/capture_readme_screens.py`)
- Launches a headless Qt application (`QT_QPA_PLATFORM=offscreen`), activates the `"en"` locale cleanly without overwriting persisted user config, and captures the 5 views as PNGs into `docs/images/en/`:
  1. `StartCenterWindow` on Recent Documents view
  2. `StartCenterWindow` on Templates view
  3. `QuireWindow` loaded with the built-in `agenda` (`Meeting Agenda`) template
  4. `LedgerWindow` loaded with the built-in `loan` (`Loan Amortization`) template
  5. `LecternWindow` loaded with the built-in `meeting` (`Team Meeting`) template
- Supports `--locale` (default `en`) and `--output-dir` (default `docs/images/en`) for future re-runs.
- Every generated image will be visually inspected after capture to confirm English UI labels, clean layout, and no clipping.

### 5.4 Bilingual Policy Docs (`CONTRIBUTING` & `LICENSE-COMMERCIAL`)
- Existing Chinese content is moved to `CONTRIBUTING.zh-CN.md` and `LICENSE-COMMERCIAL.zh-CN.md`, adding only the top language switcher and updating internal doc links to `.zh-CN.md`.
- `CONTRIBUTING.md` and `LICENSE-COMMERCIAL.md` become faithful, idiomatic English translations covering every section, clause, table, SPDX header example, third-party dependency notice, and contact detail, keeping `I agree to the ATBOffice CLA in CONTRIBUTING.md` verbatim.

## 6. Left to the Builder (Default Calls)

- Exact English prose, badge styling (`shields.io` + GitHub Actions CI badge), and Markdown formatting polish.
- Exact window geometry (e.g., `1280x800`) and Qt event-loop settling inside `scripts/capture_readme_screens.py` to produce crisp, uncluttered screenshots.
- Adding a focused verification test in `tests/` (or doc integrity check) confirming all 6 root bilingual docs exist, contain mutual language switchers, and have valid relative links/image paths with no cross-language leaks.
