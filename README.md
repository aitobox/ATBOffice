# ATBOffice

**English** | [简体中文](docs/README.zh-CN.md)

[![CI](https://github.com/aitobox/ATBOffice/actions/workflows/ci.yml/badge.svg)](https://github.com/aitobox/ATBOffice/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/aitobox/ATBOffice?include_prereleases)](https://github.com/aitobox/ATBOffice/releases)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](https://github.com/aitobox/ATBOffice/releases)
[![License: AGPLv3 / Commercial](https://img.shields.io/badge/license-AGPLv3%20%2F%20Commercial-green.svg)](LICENSE)

**ATBOffice** is a cross-platform desktop office suite built with Python 3.12+ and PySide6 (Qt 6), featuring the classic look and feel of Office 2003 across Windows, macOS, and Linux.

## Applications & Highlights

| App | Category | Primary Formats | CLI Command |
|---|---|---|---|
| **Quire** | Word Processor | `.docx`, Markdown, PDF export | `atboffice-quire` |
| **Ledger** | Spreadsheet | `.xlsx`, legacy `.xls` | `atboffice-ledger` |
| **Lectern** | Presentations | `.pptx`, PDF export | `atboffice-lectern` |

- **Classic Office 2003 Luna Interface**: Native desktop menus, dockable toolbars, a unified Start Center with built-in templates, and switchable Luna themes.
- **9 Built-in UI Languages**: English (`en`), Simplified Chinese (`简体中文`), Traditional Chinese (`繁體中文`), Japanese (`日本語`), Korean (`한국어`), French (`Français`), German (`Deutsch`), Spanish (`Español`), and Russian (`Русский`), switchable dynamically at runtime.
- **Lossless OOXML Round-Trip**: Reads and edits `.docx`, `.xlsx`, and `.pptx` XML packages in place via `lxml` so unmodeled document parts survive round trips; supports legacy `.xls` (`xlrd`) and encrypted Office files (`msoffcrypto-tool`).
- **Cross-Platform Standalone Releases**: Native Qt 6 desktop experience on Windows, macOS, and Linux, packaged with Nuitka for zero-setup installation.

## Screenshots

### Start Center — Recent Documents

![ATBOffice Start Center - Recent Documents](docs/images/en/start-center-recent.png)

### Start Center — Template Gallery

![ATBOffice Start Center - Template Gallery](docs/images/en/start-center-templates.png)

### Quire — Word Processor

![ATBOffice Quire Word Processor](docs/images/en/quire.png)

### Ledger — Spreadsheet

![ATBOffice Ledger Spreadsheet](docs/images/en/ledger.png)

### Lectern — Presentations

![ATBOffice Lectern Presentations](docs/images/en/lectern.png)

## Installation & Quick Start

### Prebuilt Packages

Download the latest installers and portable bundles from [GitHub Releases](https://github.com/aitobox/ATBOffice/releases):

- **macOS (Apple Silicon ARM64)**: `ATBOffice-<version>-macos-arm64.dmg`
- **Linux (x86_64)**: `ATBOffice-<version>-linux-x86_64.AppImage`
- **Windows (x64)**: `ATBOffice-<version>-windows-x64.zip`

### From Source

**Requirements:**
- Python 3.12 or higher
- Windows, macOS, or Linux

Create and activate a virtual environment, then install ATBOffice and its development dependencies:

```bash
python -m venv .venv
# Activate your virtual environment, then:
python -m pip install -e ".[dev]"
```

Launch the Start Center or any standalone editor:

```bash
# Start Center
python -m atboffice
atboffice

# Individual applications
atboffice-quire
atboffice-ledger
atboffice-lectern
```

### Editing documents from an AI agent (optional)

ATBOffice has a built-in [Model Context Protocol](https://modelcontextprotocol.io)
server, so an assistant such as Claude, Cursor or Antigravity can create, read,
edit, undo, export and save documents: live in the windows you are looking at, or
on files with no window at all. The packaged applications contain everything it
needs. From source, install the optional extra:

```bash
python -m pip install -e ".[mcp]"
atboffice --mcp               # edit what is on screen, or files when ATBOffice is closed
atboffice --mcp --headless    # always work on files, with no window
```

`atboffice-mcp` is a shorter name for `atboffice --mcp`.

Inside the app the server is **off by default**. Turn it on under **Tools > AI
Assistant (MCP) Console**, which also shows what an assistant did and has the
settings to paste into your client. The server listens on `127.0.0.1` only, with a
bearer token minted for that run. See the [MCP guide](docs/guide/mcp.md) for setup
and security, and [docs/guide/mvc-architecture.md](docs/guide/mvc-architecture.md)
for how to add a command.

## Development

Run the full CI check suite locally before opening a Pull Request:

```bash
ruff check .
ruff format --check .
mypy src/atboffice/core
QT_QPA_PLATFORM=offscreen pytest -n auto
```

Optional document corpus audit:

```bash
python scripts/run_corpus_audit.py --corpus-dir tests/docs/full_corpus --workers 4 --output audit_report.jsonl
```

ATBOffice uses a `src/` layout: core services live in `src/atboffice/core/`, the three editors live under `src/atboffice/modules/`, shared shell windows and Luna styles live in `src/atboffice/ui/`, and localization catalogs, fonts, and dictionaries live in `src/atboffice/resources/`.

## Project Structure

```text
.
├── .github/workflows/
│   ├── ci.yml
│   └── release.yml
├── scripts/
│   └── build/
├── src/atboffice/
│   ├── core/
│   ├── drawing/
│   ├── modules/
│   │   ├── common/
│   │   ├── presentation/
│   │   ├── spreadsheet/
│   │   └── writer/
│   ├── resources/
│   └── ui/
├── tests/
└── pyproject.toml
```

Qt handles platform window systems and native desktop widget integration across operating systems.

## Packaging & Release

### 1. Local Packaging Commands

Standalone per-platform packaging scripts and a unified dispatcher live under `scripts/build/` for local Nuitka builds and installer testing:

```bash
# Unified entry point (auto-detect current OS or specify a target)
python scripts/build/package.py auto
python scripts/build/package.py macos [--skip-signing] [--skip-notarize]
python scripts/build/package.py linux
python scripts/build/package.py windows

# Platform-specific scripts
python scripts/build/build_macos.py [--skip-signing] [--skip-notarize]
python scripts/build/build_linux.py
python scripts/build/build_windows.py
```

- **macOS**: Produces `ATBOffice-<version>-macos-arm64.dmg`. Pass `--skip-signing --skip-notarize` for unsigned local test builds.
- **Linux**: Produces a self-contained `ATBOffice-<version>-linux-x86_64.AppImage`.
- **Windows**: Produces a portable `ATBOffice-<version>-windows-x64.zip` archive containing `atboffice.exe` and all dependencies.

### 2. Automated GitHub Actions Releases

Pushing a matching Git tag triggers `.github/workflows/release.yml`:

- **Tag patterns**: Supports `x.x.x`, `vx.x.x` (stable releases), and `test*` (for example `test0.1.0` test builds).
- **Pre-release flag**: Tags starting with `test` are automatically published as GitHub **Pre-releases**; other version tags publish as full Releases.
- **Build matrix**: Builds macOS (ARM64 Apple Silicon), Linux (x86_64), and Windows (x64) in parallel.
- **macOS signing & notarization**: Uses configured GitHub Secrets (`APPLE_*`, `MAC_*`) for code signing, DMG creation, and Apple Notary Service notarization and stapling.

## License & Commercial Licensing

ATBOffice is distributed under a **Dual-License** model:

- **Open Source — GNU Affero General Public License v3.0 (AGPLv3)**: Free to use, modify, and distribute for personal use and AGPLv3-compatible open-source projects. If you distribute ATBOffice or provide interactive network services over a network (AGPLv3 Section 13), you must disclose the complete corresponding source code under AGPLv3. See [LICENSE](LICENSE).
- **Commercial — Commercial License (`LicenseRef-ATBOffice-Commercial`)**: Required for **closed-source integration / OEM embedding**, **app store publication (such as the macOS App Store)**, or **commercial distribution and SaaS services without AGPLv3 source-disclosure obligations**. Contact copyright holder **AiToBox** at `office@aitobox.com` and see [docs/LICENSE-COMMERCIAL.md](docs/LICENSE-COMMERCIAL.md).

### Third-Party Dependency Boundaries

The ATBOffice Commercial License **covers only the ATBOffice codebase authored by AiToBox** and does not include or replace third-party component licenses:

- **PySide6 / Qt 6 (`LGPLv3` / `Qt Commercial License`)**: Commercial distribution or publication on restricted channels such as the macOS App Store requires independent LGPLv3 compliance or a separate Qt Commercial License from The Qt Company.
- **LibreOfficeKit (LOK, planned core document engine, `MPL-2.0`)**: May be combined with commercial products, while modifications to MPL-2.0 source files remain subject to MPL-2.0 disclosure and notice obligations.
- Other bundled open-source libraries, fonts (SIL OFL 1.1), and dictionaries remain governed by their original licenses; see [docs/LICENSE-COMMERCIAL.md](docs/LICENSE-COMMERCIAL.md) for details.

### Contributing & CLA

Contributions are welcome! Submitting a Pull Request requires agreeing to the Contributor License Agreement (CLA) in [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) so the project can continue evolving under both open-source and commercial licenses.
