# ATBOffice

[English](../README.md) | **简体中文**

[![CI](https://github.com/aitobox/ATBOffice/actions/workflows/ci.yml/badge.svg)](https://github.com/aitobox/ATBOffice/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/aitobox/ATBOffice?include_prereleases)](https://github.com/aitobox/ATBOffice/releases)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)](https://github.com/aitobox/ATBOffice/releases)
[![License: AGPLv3 / Commercial](https://img.shields.io/badge/license-AGPLv3%20%2F%20Commercial-green.svg)](../LICENSE)

**ATBOffice** 是一个基于 Python 3.12+ 与 PySide6（Qt 6）开发的跨平台桌面办公套件，复刻经典的 Office 2003 交互与视觉体验，支持 Windows、macOS 和 Linux。

## 应用组件与核心特性

| 应用 | 类型 | 主要格式 | 独立启动命令 |
|---|---|---|---|
| **Quire** | 文字处理 | `.docx`、Markdown、PDF 导出 | `atboffice-quire` |
| **Ledger** | 电子表格 | `.xlsx`、传统 `.xls` | `atboffice-ledger` |
| **Lectern** | 演示文稿 | `.pptx`、PDF 导出 | `atboffice-lectern` |

- **经典 Office 2003 Luna 界面**：原生菜单栏、可停靠工具栏、统一启动中心与内置模板库，并支持多套 Luna 主题切换。
- **内置 9 种界面语言**：支持 English（`en`）、简体中文（`zh-CN`）、繁體中文（`zh-Hant`）、日本語（`ja`）、한국어（`ko`）、Français（`fr`）、Deutsch（`de`）、Español（`es`）与 Русский（`ru`），运行时可即时切换。
- **OOXML 无损回写与传统格式兼容**：通过 `lxml` 在原包 XML 上直接修改 `.docx` / `.xlsx` / `.pptx`，确保未建模内容在保存回写时不丢失；同时支持传统 `.xls`（`xlrd`）与加密 Office 文档（`msoffcrypto-tool`）。
- **跨平台原生独立发布**：基于 Qt 6 提供原生桌面体验，并通过 Nuitka 构建三平台免配置安装包。

## 界面预览

### 启动中心（最近文档）

![ATBOffice 启动中心 - 最近文档](images/start-center-recent.png)

### 启动中心（模板库）

![ATBOffice 启动中心 - 模板库](images/start-center-templates.png)

### Quire — 文字处理

![ATBOffice Quire 文字处理](images/quire.png)

### Ledger — 电子表格

![ATBOffice Ledger 电子表格](images/ledger.jpg)

### Lectern — 演示文稿

![ATBOffice Lectern 演示文稿](images/lectern.png)

## 安装与快速开始

### 下载预编译安装包

前往 [GitHub Releases](https://github.com/aitobox/ATBOffice/releases) 获取最新正式版或测试版安装包：

- **macOS（Apple Silicon ARM64）**：`ATBOffice-<version>-macos-arm64.dmg`
- **Linux（x86_64）**：`ATBOffice-<version>-linux-x86_64.AppImage`
- **Windows（x64）**：`ATBOffice-<version>-windows-x64.zip`

### 从源码安装

**环境要求：**
- Python 3.12 或更高版本
- Windows、macOS 或 Linux

创建并激活虚拟环境后，安装项目及开发依赖：

```bash
python -m venv .venv
# 激活虚拟环境后执行：
python -m pip install -e ".[dev]"
```

启动统一启动中心或任意独立应用：

```bash
# 启动中心
python -m atboffice
atboffice

# 独立启动各应用模块
atboffice-quire
atboffice-ledger
atboffice-lectern
```

### 通过 AI 助手编辑文档（可选）

ATBOffice 内置 [Model Context Protocol](https://modelcontextprotocol.io) 服务器，Claude、
Cursor、Antigravity 等助手可以新建、读取、编辑、撤销、导出和保存文档：既可以在你正在查看的
窗口中实时协作，也可以在没有窗口的情况下直接处理文件。安装包已包含所需的全部组件；从源码
运行时请安装可选附加项：

```bash
python -m pip install -e ".[mcp]"
atboffice --mcp               # 编辑屏幕上的文档；ATBOffice 未运行时直接处理文件
atboffice --mcp --headless    # 始终直接处理文件，不显示窗口
```

`atboffice-mcp` 是 `atboffice --mcp` 的简短写法。

应用内的服务器**默认关闭**。可在**工具 > AI 助手（MCP）控制台**中开启，控制台还会显示助手的
操作记录，并提供可直接粘贴到客户端的设置。服务器仅监听 `127.0.0.1`，并为每次运行生成专用
令牌。安装与安全说明参见 [MCP 使用指南](guide/mcp.zh-CN.md)，命令编写方式参见
[docs/guide/mvc-architecture.md](guide/mvc-architecture.md)。

## 开发

提交 Pull Request 前，请在本地运行与 CI 一致的完整检查：

```bash
ruff check .
ruff format --check .
mypy src/atboffice/core
QT_QPA_PLATFORM=offscreen pytest -n auto
```

可选文档语料库审计：

```bash
python scripts/run_corpus_audit.py --corpus-dir tests/docs/full_corpus --workers 4 --output audit_report.jsonl
```

项目采用 `src/` 布局：核心服务位于 `src/atboffice/core/`，三个办公模块位于 `src/atboffice/modules/`，共享外壳窗口与 Luna 样式位于 `src/atboffice/ui/`，多语言词库、内置字体与词典位于 `src/atboffice/resources/`。

## 项目结构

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

Qt 负责处理不同操作系统的窗口系统与原生控件适配。

## 打包与发布

### 1. 本地手工打包命令

项目在 `scripts/build/` 下提供了各平台的独立打包入口与统一调度命令，方便在本地测试 Nuitka 编译与安装包生成：

```bash
# 统一入口（自动识别当前系统或指定平台）
python scripts/build/package.py auto
python scripts/build/package.py macos [--skip-signing] [--skip-notarize]
python scripts/build/package.py linux
python scripts/build/package.py windows

# 各平台独立脚本
python scripts/build/build_macos.py [--skip-signing] [--skip-notarize]
python scripts/build/build_linux.py
python scripts/build/build_windows.py
```

- **macOS**：生成 `ATBOffice-<version>-macos-arm64.dmg`。本地测试时若无证书可加 `--skip-signing --skip-notarize`。
- **Linux**：生成免安装的独立 `ATBOffice-<version>-linux-x86_64.AppImage`。
- **Windows**：生成解压即用的便携包 `ATBOffice-<version>-windows-x64.zip`（包含 `atboffice.exe` 及全量依赖）。

### 2. GitHub Actions 自动发布

向仓库推送指定格式的 Git Tag 时，将自动触发 `.github/workflows/release.yml` 发布流程：

- **触发规则**：支持 `x.x.x`、`vx.x.x`（正式发布）以及 `test*`（如 `test0.1.0` 测试版本）。
- **预发布标记**：以 `test` 开头的 Tag 自动发布为 GitHub **Pre-release**，其余为正式 Release。
- **构建矩阵**：macOS（ARM64 Apple Silicon）、Linux（x86_64）、Windows（x64）三平台并行打包。
- **macOS 公证**：自动接入 GitHub Secrets（`APPLE_*`、`MAC_*`），完成代码签名、DMG 制作与 Apple Notary Service 自动公证装订。

## 许可证与商业授权

ATBOffice 采用 **双协议（Dual-License）** 模式发布：

- **开源版 — GNU Affero General Public License v3.0 (AGPLv3)**：个人与遵循 AGPLv3 的开源项目可免费使用、修改与分发。一旦进行分发或通过网络提供在线交互服务（AGPLv3 第 13 条），须按 AGPLv3 开源对应完整源代码。详见 [LICENSE](../LICENSE)。
- **商业版 — Commercial License (`LicenseRef-ATBOffice-Commercial`)**：如需将 ATBOffice 用于**闭源集成 / OEM 嵌入**、**上架应用商店（如 macOS App Store）**，或在**不遵守 AGPLv3 开源义务的前提下用于商业分发与 SaaS 在线服务**，须向版权方 **AiToBox** 购买商业授权。详见 [LICENSE-COMMERCIAL.zh-CN.md](LICENSE-COMMERCIAL.zh-CN.md)，商务联系：`office@aitobox.com`。

### 第三方依赖边界说明

ATBOffice 商业授权**仅覆盖 AiToBox 编写的 ATBOffice 本体代码**，不包含或替代第三方组件的许可：

- **PySide6 / Qt 6（`LGPLv3` / `Qt Commercial License`）**：商业分发或上架 macOS App Store 等受限渠道时，须自行遵守 LGPLv3 合规要求或另行向 The Qt Company 购买 Qt 商业授权。
- **LibreOfficeKit（LOK，计划引入的核心引擎，`MPL-2.0`）**：可在商业产品中组合使用，但对受 MPL-2.0 覆盖的源文件本身的修改仍须遵循 MPL-2.0 的开源与声明义务。
- 其余随附开源库、字体（SIL OFL 1.1）与词典仍受各自原始协议约束，详见 [LICENSE-COMMERCIAL.zh-CN.md](LICENSE-COMMERCIAL.zh-CN.md)。

### 贡献与 CLA

欢迎参与贡献！提交 Pull Request 需同意 [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md) 中的贡献者许可协议（CLA），以支持项目在开源与商业双协议下的持续演进。
