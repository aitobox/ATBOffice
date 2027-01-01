# ATBOffice 打包与自动发布指南 (Build & Release Guide)

本文档详细介绍了 ATBOffice 基于 **Nuitka** 的跨平台打包体系，包括本地单模块测试、各平台打包工具链使用以及基于 GitHub Actions 的自动化发布与手动触发流程。

---

## 一、架构概览

ATBOffice 采用模块化、脚本驱动的打包架构，核心逻辑收敛于 `scripts/build/` 目录下，解耦了 CI 环境与本地编译流程。

```
scripts/build/
├── __init__.py
├── common.py           # 共享工具库：版本检测、标准产物命名、Nuitka 基础参数、PYTHONPATH 注入
├── build_macos.py      # macOS 打包：Nuitka GUI Bundle、Keychain 证书导入、代码签名、DMG 制作、公证与装订
├── build_linux.py      # Linux 打包：Nuitka 独立目录、AppDir 结构组装、AppImage 封装
├── build_windows.py    # Windows 打包：Nuitka 独立目录、便携式 ZIP 与 Inno Setup 6 EXE 安装包
└── package.py          # 统一 CLI 调度器，支持指定平台或自动嗅探系统环境
```

### 产物规范与目标平台

| 平台 | 目标架构 | 打包格式 | 典型产物命名 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| **macOS** | ARM64 (Apple Silicon) | `.dmg` | `ATBOffice-0.8.0-macos-arm64.dmg` | 面向直接下载用户：包含 `/Applications` 软链接，支持 Hardened Runtime 签名与苹果公证 |
| **macOS (App Store)** | ARM64 (Apple Silicon) | `.pkg` | `ATBOffice-0.8.0-macos-arm64-mas.pkg` | **仅用于 Transporter 上传 App Store Connect 审核发布**（带 App Sandbox 沙盒权限与 MAS 签名，不适用于终端用户直接双击安装） |
| **Linux** | x86_64 (amd64) | `.AppImage` | `ATBOffice-0.8.0-linux-x86_64.AppImage` | 单一独立执行文件，内置 AppRun、图标与桌面元数据 |
| **Windows** | x64 | `.zip` (Portable) | `ATBOffice-0.8.0-windows-x64.zip` | 解压即用便携包，内置 `ATBOffice/atboffice.exe`，免安装运行；也是 `latest.json` 应用内自动更新目标 |
| **Windows (Installer)** | x64 | `.exe` (Inno Setup 6) | `ATBOffice-0.8.0-windows-x64-setup.exe` | 面向普通用户的安装向导（中英双语、桌面/开始菜单快捷方式、可选文件关联、默认当前用户安装支持自动更新，可选所有用户安装并提示手动更新） |

---

## 二、本地手工打包

开发者无需依赖 GitHub Actions，可以在本地开发机直接运行各平台的打包脚本进行测试与调试。

### 1. 环境准备

确保已激活 Python 3.12+ 开发环境并安装打包依赖：

```bash
conda activate ATBOffice
pip install nuitka zstandard pyside6 cryptography
# 拉取并校验内置开源中文字体（打包脚本也会自动检查并在缺失时拉取）
python scripts/fetch_fonts.py
python scripts/fetch_fonts.py --verify
# macOS 构建美化 DMG 还需安装:
pip install dmgbuild
```

### 2. 统一入口 (`package.py`)

可以通过 `scripts/build/package.py` 调度所有平台构建：

```bash
# 自动检测当前操作系统并构建对应安装包
python scripts/build/package.py auto

# 指定目标平台与版本号
python scripts/build/package.py windows --version test1.0.0
python scripts/build/package.py macos --skip-signing --skip-notarize
python scripts/build/package.py linux
```

### 3. 各平台独立打包脚本

每个平台脚本都可以独立执行，并支持平台专属配置：

#### macOS (`build_macos.py`)
```bash
# 本地免证书测试编译（默认仅生成 DMG，跳过代码签名与公证）
python scripts/build/build_macos.py --skip-signing --skip-notarize

# 一次编译同时生成 DMG 与 MAS PKG（免签名本地调试）
python scripts/build/build_macos.py --target all --skip-signing --skip-notarize --build-number 42

# 仅构建 Mac App Store .pkg 并指定版本与构建号
python scripts/build/build_macos.py --target mas-pkg --output-dir dist/ --version 0.8.0 --build-number 42

# 严格模式（若环境变量中缺少 Developer ID / MAS 证书、Profile 或公证凭证则报错退出）
python scripts/build/build_macos.py --target all --strict-signing --build-number 42
```

#### Linux (`build_linux.py`)
```bash
# 标准构建（若系统未安装 appimagetool，脚本会自动下载到 build/tools/）
python scripts/build/build_linux.py

# 手动指定本地 appimagetool 路径
python scripts/build/build_linux.py --appimagetool /usr/local/bin/appimagetool
```

#### Windows (`build_windows.py`)
```bash
# 构建 Windows 便携式 ZIP 压缩包（默认）
python scripts/build/build_windows.py --version test1.0.0

# 仅构建 Inno Setup 6 安装包（需先安装 Inno Setup 6：winget install JRSoftware.InnoSetup）
python scripts/build/build_windows.py --target exe --version test1.0.0

# 单次 Nuitka 编译同时生成便携式 ZIP 与 -setup.exe 安装包
python scripts/build/build_windows.py --target all --version test1.0.0

# 通过统一入口并自定义 ISCC.exe 路径
python scripts/build/package.py windows --target all --iscc "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
```

- 安装包脚本与兜底简体中文语言文件位于 `packaging/windows/atboffice.iss` 与 `packaging/windows/ChineseSimplified.isl`（UTF-8 with BOM + CRLF；当本机 Inno Setup 自带 `Languages\ChineseSimplified.isl` 时优先使用自带版本）。
- 安装向导默认以**当前用户模式**安装到 `%LocalAppData%\Programs\ATBOffice`（无需管理员权限，支持应用内自动更新）；若用户切换为**所有用户模式**（`C:\Program Files\ATBOffice`），向导会明确提示应用内自动更新不可用，后续需手动下载新版安装包更新。
- 可选 Authenticode 代码签名：同时设置 `WINDOWS_CERT_PFX_BASE64` 和 `WINDOWS_CERT_PASSWORD`（可选 `WINDOWS_TIMESTAMP_URL`）时会自动调用 `signtool.exe` 签名 `atboffice.exe` 与 `-setup.exe`；未配置时自动跳过。

---

## 三、GitHub Actions 自动发布工作流

仓库集成了 `.github/workflows/release.yml`，提供了**标签触发自动发布**与**手动触发定向打包**两种模式。

### 1. 模式 A：Git Tag 触发自动发布

向远程仓库推送符合规则的 Git Tag 时，将全自动触发三平台矩阵并行编译并发布 GitHub Release：

- **正式版本 Tag 模式**：
  - `0.1.0`、`1.0.0`
  - `v0.1.0`、`v1.0.0`
  - 自动创建标准的 GitHub 正式发布（Release）。
- **测试/预发布 Tag 模式**：
  - `test0.1.0`、`test1.0.0-rc1`、`test-20261101`
  - 任何以 `test` 开头的标签，工作流都会自动标记为 **Pre-release（预发布）**。

```bash
# 发布测试版并触发 CI 打包
git tag test1.0.0
git push origin test1.0.0

# 发布正式版并触发 CI 打包
git tag v1.0.0
git push origin v1.0.0
```

### 2. 模式 B：手动触发与定向平台打包 (`workflow_dispatch`)

如果不想新建 Git Tag，或者只想单独验证某一个平台的安装包（例如单独打包 Windows 便携包），可以使用 GitHub Actions 的手动触发机制。

#### Web 界面操作
1. 打开 GitHub 仓库，进入 **Actions** 标签页。
2. 在左侧列表中选择 **Release** 工作流。
3. 点击右侧的 **Run workflow** 下拉按钮：
   - **`Version string`**：输入目标版本号（例如 `test1.0.0` 或 `v0.2.0`）。若包含 `test` 前缀将自动设为 Pre-release。
   - **`Platform to build`**：下拉选择构建平台：
     - `all`：并行打包 macOS（同时产出 DMG 与 MAS `.pkg`）、Linux、Windows。
     - `windows`：仅启动 Windows runner，打包并发布 Windows ZIP。
     - `macos`：仅启动 macOS (ARM64) runner，执行一次 Nuitka 编译并产出对应安装包。
     - `linux`：仅启动 Ubuntu runner，打包并发布 AppImage。
   - **`macOS packaging target`**（`macos_target`）：当平台包含 `macos` 时生效，可选 `all`（默认，同时产出 DMG 与 `-mas.pkg`）、`dmg` 或 `mas-pkg`。
   - **`macOS CFBundleVersion override`**（`macos_build_number`）：可选，留空时自动使用 `${{ github.run_number }}` 作为递增构建号。
   - **`Windows packaging target`**（`windows_target`）：当平台包含 `windows` 时生效，可选 `all`（默认，同时产出便携 `.zip` 与 `-setup.exe`）、`zip` 或 `exe`。
   - **`Publish as GitHub Release`**：
     - `true`（默认）：自动在 GitHub Releases 创建发布条目并上传产物（包含 `.dmg` 与 `-mas.pkg`）。
     - `false`：仅在 Actions 执行详情中生成构件（Artifacts）供下载，不推送到 Releases 页面。

#### GitHub CLI (`gh`) 命令行触发
```bash
# 场景 1：仅为 Windows 平台构建并发布 test1.0.0 便携包
gh workflow run release.yml -f platform=windows -f version=test1.0.0

# 场景 2：构建全平台发布，但不生成正式 GitHub Release（仅在 Actions 产物中测试）
gh workflow run release.yml -f platform=all -f version=test1.0.0 -f publish_release=false

# 场景 3：仅为 macOS 重新构建并公证发布
gh workflow run release.yml -f platform=macos -f version=v1.0.1
```

---

## 四、macOS 证书、公证与 Mac App Store (`.pkg`) 机制

CI 构建环境中通过 GitHub Secrets 同时支持面向直接分发的 **Developer ID DMG** 与面向 Mac App Store 的 **MAS `.pkg`**（单次 Nuitka 编译，按目标拷贝独立签名打包）：

### 1. 所需环境变量 / GitHub Secrets
- `APPLE_ID`：Apple 开发者账号邮箱。
- `APPLE_PASSWORD`：Apple ID 的 App 专用密码（App-Specific Password）。
- `APPLE_TEAM_ID`：10 位的 Apple Team ID。
- `MAC_CERTS_P12_BASE64`：Base64 编码的合并 `.p12` 证书包（含私钥），需同时包含：
  - `Developer ID Application`（用于签直接分发的 `.app` 与 `.dmg`）
  - `Apple Distribution`（或 `3rd Party Mac Developer Application`，用于签 MAS 沙盒 `.app`）
  - `3rd Party Mac Developer Installer`（或 `Mac Installer Distribution`，用于 `productbuild` 签 `.pkg`）
- `MAC_CERTS_PASSWORD`：`.p12` 导出证书的解密密码。
- `MAC_PROVISION_PROFILE_BASE64`：`com.aitobox.atboffice` 的 Mac App Store Provisioning Profile（Base64 编码），构建 MAS `.pkg` 时自动写入 `Contents/embedded.provisionprofile`。

### 2. 执行机制与安全性
- **隔离 Keychain**：在 runner 运行期间通过 `security create-keychain` 动态创建临时钥匙串，并在流程结束（`finally`）立即删除销毁，不污染 runner 环境。
- **DMG 分支（Developer ID + 公证）**：`codesign` 携带 `--options runtime --timestamp` 与 `scripts/build/entitlements.plist`，满足 macOS Gatekeeper 与公证要求；调用 `xcrun notarytool submit --wait` 公证并通过 `xcrun stapler staple` 将票据装订入 `.dmg`。
- **MAS `.pkg` 分支（App Sandbox + Store 签名）**：
  - 自动补齐 `Info.plist`：`LSApplicationCategoryType = public.app-category.productivity`、递增 `CFBundleVersion`（CI 默认 `${{ github.run_number }}`，需符合 Apple 1–3 段纯数字规则）、并依据 `.app` 内 Mach-O 二进制的 `minos` 自动对齐 `LSMinimumSystemVersion`（CI 固定 `PySide6>=6.6,<6.11` 以保证兼容主流 macOS 版本）。
  - 使用 `scripts/build/entitlements_mas.plist`（开启 `app-sandbox`、用户选定文件读写与打印权限）与 `scripts/build/entitlements_mas_inherit.plist` 由内向外重签，再由 `productbuild` 打包并通过 `pkgutil --check-signature` 验证签名。
  - **MAS 运行时行为差异**：MAS 构建自动屏蔽所有指向 GitHub Releases 的更新检查入口，并将 `QSettings` 域名对齐到 `com.aitobox.atboffice` 以在 App Sandbox 下正常持久化设置。
- **严格校验**：CI 中使用 `--strict-signing` 参数；在进入 Nuitka 编译前即校验所有必需证书、Profile 与公证凭据，缺失会立即中止构建。

### 3. 使用 Transporter 上传到 App Store Connect
1. 从 GitHub Releases（或 Actions `macos-mas-pkg` 产物）下载 `ATBOffice-<version>-macos-arm64-mas.pkg`（注意：不要下载错为面向普通用户的 `.dmg`）。
2. 在 Mac 上打开 Apple 官方 **Transporter** 应用并登录开发者账号，拖入该 `-mas.pkg` 提交验证与上传。
3. 在 App Store Connect 后台为新版本填写合规信息（因项目包含 `msoffcrypto-tool` 用于加解密 Office 文档，请在后台如实勾选加密合规说明，未在 `Info.plist` 硬编码 `ITSAppUsesNonExemptEncryption`）。

---

## 五、打包常见排错与注意事项

1. **多语言与词典资源打包丢失**：
   - 项目使用 `src/` 源码布局，`scripts/build/common.py` 会在执行 Nuitka 前主动将 `<root>/src` 注入 `PYTHONPATH`，配合 `--include-package-data=atboffice`，确保 `src/atboffice/resources/locale/*.json` 与 `dict/` 完整打包进二进制。
2. **Linux AppImage FUSE 报错**：
   - 现代 Linux 系统或容器未安装 `libfuse.so.2` 时运行 `appimagetool` 可能失败，构建脚本内部已内置 `APPIMAGE_EXTRACT_AND_RUN=1` 环境变量自动降级解包运行。
3. **Windows 终端黑框隐匿**：
   - `build_windows.py` 配置了 `--windows-console-mode=disable`，双击运行 exe 时直接呈现 Qt 界面，不会弹出多余的命令行黑框。
4. **编译加速**：
   - Nuitka 支持 `ccache` 缓存。在本地开发机安装 `ccache`（如 `brew install ccache` 或 `apt install ccache`）可将重复打包时间从数分钟缩短至数十秒。
5. **应用图标与 DMG 美化资产**：
   - 主图标源码 `src/atboffice/resources/icons/app_icon.svg` 与 DMG 背景源码 `scripts/build/assets/dmg_background.svg` 已连同预生成的 `.png` / `.ico` / `.icns` 资产一并提交入库。
   - 如需调整矢量稿并重新派生全平台图标，可执行：
     ```bash
     python scripts/build/generate_icons.py
     ```
