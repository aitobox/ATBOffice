# ATBOffice Commercial License Notice

**English** | [简体中文](LICENSE-COMMERCIAL.zh-CN.md)

**ATBOffice** is released under a **dual-license** model: the open-source **GNU Affero General Public License v3.0 (AGPLv3)** (see [LICENSE](../LICENSE)) and the **ATBOffice Commercial License (`LicenseRef-ATBOffice-Commercial`)**.

---

## 1. Dual-Licensing Overview

| Edition | Intended Audience & Use Cases | Core Rights & Obligations |
|---|---|---|
| **Open Source (GNU AGPLv3)** | Personal study/research, internal non-distributed use without external network service, and AGPLv3-compatible open-source projects | Free to use and modify. If you distribute ATBOffice (including binaries) or **provide remote network interaction to users (AGPLv3 Section 13)**, you must release the complete corresponding source code under AGPLv3 to all recipients and network users. |
| **Commercial License** | Closed-source commercial integration, app store distribution, commercial SaaS / online office services, enterprise customization, and SLA support | Granted via a separate written Commercial License Agreement signed with copyright holder **AiToBox**, waiving AGPLv3 copyleft and Section 13 network source-disclosure obligations for ATBOffice's own code (third-party dependencies remain subject to Section 3). |

---

## 2. When You Need a Commercial License

You or your organization must obtain a commercial license from **AiToBox** if you plan to use ATBOffice for any of the following:

1. **Closed-Source Integration & OEM Embedding**: Embedding ATBOffice source code, core components, or compiled artifacts into proprietary desktop software, enterprise suites, or hardware/appliance products without complying with AGPLv3 open-source obligations.
2. **Closed App Store Distribution**: Publishing ATBOffice or derivative products on channels such as the **macOS App Store** or Microsoft Store where store distribution terms, DRM/sandbox signing, or redistribution constraints conflict with AGPLv3.
3. **Commercial SaaS / Online Office Services & Private Commercial Delivery**: Operating ATBOffice to provide online document, spreadsheet, or presentation editing, collaborative cloud services, or rendering APIs to external customers or the public — or delivering closed-source private deployments — without releasing the complete corresponding server-side source code under AGPLv3 Section 13.
4. **Enterprise Support & Legal Assurance**: Requiring official commercial technical support, SLA response guarantees, custom feature development, intellectual property warranties, or formal commercial procurement contracts and invoices.

---

## 3. Scope & Third-Party Dependency Boundaries

> **Important Notice**: **The ATBOffice Commercial License covers only the ATBOffice codebase authored and copyrighted by AiToBox.** It does not alter, replace, or sublicense the original licenses of any third-party open-source components or external assets. Commercial licensees distributing or operating derivative products remain independently responsible for complying with the respective open-source or commercial licenses of all third-party dependencies listed below.

### 3.1 Core Framework & Planned Engine Boundaries

- **PySide6 / Qt 6 (`LGPLv3` / `Qt Commercial License`)**
  - ATBOffice currently builds its cross-platform native desktop interface on PySide6 (Qt for Python).
  - **Boundary**: The ATBOffice Commercial License does not include a Qt commercial license. When distributing a closed-source commercial product (including publishing to the **macOS App Store** or shipping standalone binary installers), the distributor must independently satisfy **LGPLv3** compliance obligations (such as keeping Qt dynamic libraries replaceable/relinkable by end users, supplying the required notices and LGPLv3 copy, and meeting app store LGPLv3 rules) or purchase a **Qt Commercial License** separately from The Qt Company.
- **LibreOfficeKit (LOK, planned core document engine, `MPL-2.0`)**
  - ATBOffice plans to integrate **LibreOfficeKit (LOK)** as an underlying document parsing, layout, and rendering engine. LOK is licensed under the **Mozilla Public License 2.0 (MPL-2.0)**.
  - **Boundary**: MPL-2.0 is a **file-level weak copyleft** license that permits combination with proprietary software, but modifications made directly to MPL-2.0-covered source files must still satisfy MPL-2.0 source-disclosure and notice obligations. The ATBOffice Commercial License does not sublicense LibreOfficeKit.

### 3.2 Other Bundled Open-Source Dependencies & Assets

ATBOffice also relies on or bundles the following third-party libraries and assets (full attributions are also available inside the app under *About → Open Source Licenses & Acknowledgments*):

- **Runtime & File Format Dependencies**: `lxml` (BSD-3-Clause), `msoffcrypto-tool` (MIT), `packaging` (Apache-2.0 / BSD-2-Clause), and `xlrd` (BSD), as well as layout and compatibility modules inspired by Apache OpenOffice / VibeOffice (Apache-2.0).
- **Build & Packaging Toolchain**: Nuitka (Apache-2.0) and related build tools used to produce platform release packages.
- **Bundled Fonts & Dictionaries**: Bundled fonts `Carlito`, `Caladea`, and `Tinos` are licensed under **SIL Open Font License 1.1 (OFL-1.1)**; English spelling and thesaurus dictionaries (SCOWL / WordNet, etc.) are governed by their respective permissive licenses (see `src/atboffice/resources/fonts/OFL.txt` and `src/atboffice/resources/dict/LICENSES.txt`).

When operating under a commercial license, you must retain all copyright notices, license texts, and attributions required by each third-party component's original license.

---

## 4. Contact for Commercial Licensing

- **Copyright Holder**: AiToBox
- **Commercial Contact Email**: `aitobox@outlook.com`
- **Repository**: <https://github.com/aitobox/ATBOffice>

When inquiring about a commercial license, please include the following information to help us prepare a tailored quote and licensing proposal:

1. Company or organization name and legal entity details;
2. Target use case (commercial desktop distribution / macOS App Store publication / OEM integration / commercial SaaS / private on-premises deployment);
3. Estimated number of endpoints, concurrent server nodes, or user seats;
4. Whether custom development or enterprise technical support (SLA) is needed.

> **Legal Notice**: This document summarizes ATBOffice's dual-licensing policy and boundaries for informational purposes. Exact commercial licensing scope, fees, term, and the rights and obligations of both parties are governed solely by the formally executed written *ATBOffice Commercial License Agreement* between **AiToBox** and the licensee.
