# 贡献指南与贡献者许可协议 (Contributing & CLA)

[English](CONTRIBUTING.md) | **简体中文**

感谢你关注并参与 **ATBOffice** 的开发！在提交 Issue 或 Pull Request 之前，请仔细阅读本指南及底部的**贡献者许可协议（CLA）**。

---

## 1. 开发环境与提交流程

ATBOffice 使用 Python 3.12+ 与 PySide6（Qt 6）开发。请先按以下步骤准备本地开发环境：

```bash
# 激活专用 Conda 开发环境（或在虚拟环境中安装）
conda init && conda activate ATBOffice
python -m pip install -e ".[dev]"
# 可选但推荐：拉取并校验内置开源中文字体（约 62 MB，已被 gitignore 忽略）
python scripts/fetch_fonts.py
python scripts/fetch_fonts.py --verify
```

提交 Pull Request 前，请确保本地通过与 CI（`.github/workflows/ci.yml`）一致的全部检查：

```bash
ruff check .
ruff format --check .
mypy src/atboffice/core
QT_QPA_PLATFORM=offscreen pytest -n auto
```

同时请遵守项目基础开发规范：
- 所有界面可见字符串通过 `safe_tr()` 国际化，窗口/对话框实现 `retranslate_ui()`；
- 命令通过 `ActionRegistry` 注册与绑定，文档修改接入 `core/undo.py` 撤销栈；
- 颜色与字体遵循 `ThemeTokens` / Luna 2003 调色板与 `ui_font()`；
- 为新增功能或文件格式兼容修复补充对应的自动化测试。

---

## 2. 源码头部版权声明规范 (Source Header Convention)

仓库内所有由 AiToBox 维护的 Python 源文件顶部均应包含标准版权与双协议 SPDX 声明：

```python
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
```

- 如文件包含 shebang（如 `#!/usr/bin/env python3`），shebang 保留在第 1 行，上述两行紧随其后；
- 如引入或引用了兼容的第三方开源片段，请在模块 docstring 或注释中保留其原始版权与许可证归属说明。

---

## 3. 贡献者许可协议 (Contributor License Agreement, CLA)

### 3.1 为什么需要 CLA？

**ATBOffice** 采用 **GNU AGPLv3 + 商业授权（`LicenseRef-ATBOffice-Commercial`）** 双协议模式运营（详见 [LICENSE](../LICENSE) 与 [LICENSE-COMMERCIAL.zh-CN.md](LICENSE-COMMERCIAL.zh-CN.md)）。为了确保 **AiToBox** 能够在不侵犯任何贡献者权益的前提下，持续以 AGPLv3 发布开源版本，同时向商业客户授予闭源集成、应用商店（如 macOS App Store）分发及商业 SaaS 授权，所有合入本仓库的外部贡献均需受本 CLA 约束。

### 3.2 CLA 核心条款

当你向 **ATBOffice** 仓库提交任何代码、文档、资源或其他受版权保护的作品（统称“**贡献**”）时，即表示你（“**贡献者**”）声明并同意以下条款：

1. **权属与授权资格保证**
   - 你声明自己是所提交贡献的原始作者，或已合法取得提交该贡献所需的全部权限与授权；
   - 若你的贡献系受雇期间的职务作品或受雇主/机构约束，你保证已获得雇主或相关权利人的书面许可，有权依据本 CLA 进行授权。

2. **版权许可与商业再授权授予（Grant of Copyright License & Relicensing）**
   - 你保留对你所提交贡献的原始版权与署名权；
   - 在此基础上，你授予 **AiToBox** 及其继承者与受让人一项**永久的、全球范围的、非排他性的、免版税的、不可撤销的**版权许可，允许 **AiToBox** 复制、修改、演绎、公开展示、公开运行、分发（包括二进制与源码形式）以及**再许可（Sublicense）**你的贡献，包括但不限于：
     - 依据 **GNU AGPLv3** 或未来其他由 **AiToBox** 选择的开源许可证进行发布与分发；
     - 依据 **ATBOffice 商业授权（`LicenseRef-ATBOffice-Commercial`）** 进行闭源分发、OEM 集成、应用商店（如 macOS App Store）上架、商业 SaaS 服务及其他商业化再授权，且无须额外向你支付费用或征得二次同意。

3. **专利许可授予（Grant of Patent License）**
   - 就你拥有或有权许可、且你的贡献或该贡献与 ATBOffice 的结合必然侵犯的任何专利权利要求，你授予 **AiToBox** 及任何通过 **AiToBox** 合法获得 ATBOffice 的接收方一项**永久的、全球范围的、非排他性的、免版税的、不可撤销的**专利许可，以制造、委托制造、使用、销售、许诺销售、进口或以其他方式转移你的贡献及包含该贡献的 ATBOffice 产品。

4. **禁止混入不兼容第三方代码**
   - 未经 **AiToBox** 事先书面同意，贡献者不得在提交中包含受不兼容协议（尤其是仅限强传染协议或禁止商业再授权的第三方代码）约束的内容；如引用兼容的第三方宽松开源代码，必须明确标注其来源、版权与原始许可证。

5. **无额外担保声明**
   - 除非适用法律强制要求或另有书面约定，你的贡献按“**按原样（AS IS）**”提供，不附带任何明示或暗示的担保。

### 3.3 如何签署与确认 CLA

- **个人贡献者**：请在提交 Pull Request 的描述中明确附上以下确认声明：
  > `I agree to the ATBOffice CLA in CONTRIBUTING.md`
- **企业 / 组织贡献者**：如代表公司或机构贡献代码并需要签署正式的企业贡献者许可协议（CCLA），请联系 `office@aitobox.com`。

> 如对本 CLA 条款有疑问，请在提交 PR 前通过 Issue 或邮件 `office@aitobox.com` 与我们联系。
