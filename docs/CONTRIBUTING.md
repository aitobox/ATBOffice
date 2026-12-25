# Contributing Guide & Contributor License Agreement (CLA)

**English** | [简体中文](CONTRIBUTING.zh-CN.md)

Thank you for your interest in contributing to **ATBOffice**! Before opening an Issue or Pull Request, please read this guide and the **Contributor License Agreement (CLA)** below carefully.

---

## 1. Development Environment & Submission Workflow

ATBOffice is built with Python 3.12+ and PySide6 (Qt 6). Set up your local development environment as follows:

```bash
# Activate the dedicated Conda environment (or use a Python virtual environment)
conda init && conda activate ATBOffice
python -m pip install -e ".[dev]"
# Optional but recommended: fetch bundled SIL OFL 1.1 CJK fonts (~62 MB, gitignored)
python scripts/fetch_fonts.py
python scripts/fetch_fonts.py --verify
```

Before opening a Pull Request, ensure all checks matching CI (`.github/workflows/ci.yml`) pass locally:

```bash
ruff check .
ruff format --check .
mypy src/atboffice/core
QT_QPA_PLATFORM=offscreen pytest -n auto
```

Please also follow the core project conventions:
- Route all user-visible strings through `safe_tr()` for localization, and implement `retranslate_ui()` in every window and dialog.
- Register and bind commands through `ActionRegistry`, and route document mutations through the `core/undo.py` undo stack.
- Follow `ThemeTokens` / Luna 2003 palette tokens for colors and `ui_font()` for fonts instead of hard-coding styles.
- Add automated tests for every new feature, bug fix, or file-format round-trip change.

---

## 2. Source Header Convention

Every Python source file maintained by AiToBox in this repository must include the standard copyright and dual-license SPDX header at the top of the file:

```python
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
```

- If a file starts with a shebang (for example `#!/usr/bin/env python3`), keep the shebang on line 1 and place these two lines immediately after it.
- When incorporating or referencing compatible third-party open-source snippets, preserve their original copyright and license attribution in the module docstring or comments.

---

## 3. Contributor License Agreement (CLA)

### 3.1 Why a CLA?

**ATBOffice** is distributed under a dual-license model combining **GNU AGPLv3** and a **Commercial License (`LicenseRef-ATBOffice-Commercial`)** (see [LICENSE](../LICENSE) and [LICENSE-COMMERCIAL.md](LICENSE-COMMERCIAL.md)). To ensure that **AiToBox** can continue releasing the open-source edition under AGPLv3 while also granting commercial licenses for closed-source integration, app store distribution (such as the macOS App Store), and commercial SaaS deployments without infringing any contributor's rights, all external contributions merged into this repository are governed by this CLA.

### 3.2 Core CLA Terms

By submitting any code, documentation, assets, or other copyrightable work (collectively, a "**Contribution**") to the **ATBOffice** repository, you (the "**Contributor**") represent and agree to the following terms:

1. **Ownership & Authority to Grant**
   - You represent that you are the original author of the Contribution, or that you have lawfully obtained all rights and permissions necessary to submit it under this CLA.
   - If your Contribution is a work made for hire or otherwise subject to rights held by an employer or institution, you warrant that you have obtained written permission from your employer or relevant rights holder to grant the licenses in this CLA.

2. **Grant of Copyright License & Relicensing**
   - You retain ownership of the copyright and attribution rights in your Contribution.
   - Subject to the terms of this CLA, you grant **AiToBox** and its successors and assigns a **perpetual, worldwide, non-exclusive, no-charge, royalty-free, irrevocable** copyright license to reproduce, prepare derivative works of, publicly display, publicly perform, distribute (in both source and binary form), and **sublicense** your Contribution, including without limitation:
     - Releasing and distributing it under **GNU AGPLv3** or another open-source license chosen by **AiToBox** in the future;
     - Releasing, distributing, and sublicensing it under the **ATBOffice Commercial License (`LicenseRef-ATBOffice-Commercial`)** for closed-source distribution, OEM integration, app store publication (such as the macOS App Store), commercial SaaS services, and other commercial uses, without additional compensation or further consent.

3. **Grant of Patent License**
   - For any patent claims that you own or have the right to license and that are necessarily infringed by your Contribution alone or by the combination of your Contribution with ATBOffice, you grant **AiToBox** and any recipient who lawfully receives ATBOffice through **AiToBox** a **perpetual, worldwide, non-exclusive, no-charge, royalty-free, irrevocable** patent license to make, have made, use, offer to sell, sell, import, and otherwise transfer your Contribution and ATBOffice products incorporating it.

4. **No Incompatible Third-Party Code**
   - Without prior written approval from **AiToBox**, you must not include third-party code governed by incompatible licenses (especially copyleft-only code or code prohibiting commercial relicensing). Whenever compatible permissive third-party open-source code is referenced or included, you must clearly state its source, copyright notice, and original license.

5. **Disclaimer of Warranty**
   - Unless required by applicable law or agreed to in writing, you provide your Contribution on an **"AS IS"** basis, without warranties or conditions of any kind, either express or implied.

### 3.3 How to Sign & Confirm the CLA

- **Individual Contributors**: Include the following confirmation line verbatim in your Pull Request description:
  > `I agree to the ATBOffice CLA in CONTRIBUTING.md`
- **Corporate / Organizational Contributors**: If you are contributing on behalf of a company or organization and require a formal Corporate CLA (CCLA), please contact `office@aitobox.com`.

> If you have any questions regarding this CLA, please open an Issue or email `office@aitobox.com` before submitting a Pull Request.
