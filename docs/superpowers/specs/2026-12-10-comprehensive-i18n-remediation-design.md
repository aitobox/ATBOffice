# ATBOffice 全功能 i18n 排查与修复设计

**日期**: 2026-12-10
**状态**: 已批准（路线 1 / 范围 A）

## 1. 意图与动机
彻底修复 ATBOffice 中文版及主要支持语种界面中出现的英文残留与未翻译缺漏——涵盖标准弹窗按钮（`OK` / `Cancel` / `Apply` / `Save` / `Don't Save`）、工具栏下拉菜单（如 Ledger `Bottom Border` 等）、外观主题预览缩略图自绘文本、对话框与窗格硬编码字符串以及动态语言切换缺口——并从架构、打包配置和 CI 守门测试三层根治回归问题。

## 2. 范围定义

### Goals
1. **Qt 标准按钮双层本地化**：解决源码运行与 Nuitka 打包态（macOS DMG / MAS、Windows、Linux）下所有 `QMessageBox`、`QDialogButtonBox` 及文本输入右键菜单的本地化问题。
2. **`ActionRegistry` 注册即翻译**：在 `ActionSpec` 写入 `QAction` 时即时调用 `safe_tr()`，保留原始 key 于 `ActionSpec` 以便后续 `retranslate_ui()` 切换语种，消除菜单/工具栏/Ribbon 初始加载漏翻。
3. **全库硬编码 UI 文本清理**：扫描并清理全库面向用户的硬编码字符串（含 `theme_dialog.py` 布局缩略图 `File / Edit / View / Home / Insert`、`review_pane.py`、`format_shape.py`、`conditional_format_dialog.py`、`text_import_wizard.py`、`filter_dropdown.py`、标尺提示等），并对 OOXML 枚举类下拉框拆分“显示文案 + `userData` 内部值”。
4. **动态切换覆盖补齐**：为全库尚未实现 `retranslate_ui()` 的 25 个 `QDialog` 子类补齐动态语言切换。
5. **词库同步与补齐（范围 A）**：补齐 `zh-CN_to_en.json` 缺口与 7 个主语种（`zh-CN` / `zh-Hant` / `en` / `ja` / `ko` / `fr` / `de`）的缺失与漏翻词条；本次新增的所有 key 同步写入全部 9 个语种（含 `es` / `ru`）。
6. **CI 自动化审计防回归**：建立全库 AST、词库覆盖、占位符一致性、Qt 按钮无 `.qm` 兜底与 `retranslate_ui()` 覆盖测试。

### Non-Goals
- 不批量补翻 `es.json`（约 4,489 条）与 `ru.json`（约 4,485 条）的历史遗留未翻词条（仅同步本次新增 key）。
- 不翻译非自然语言或技术标识符：字体名（`Arial` / `宋体` 等）、公式函数名（`SUM` / `IF`）、快捷键（`Ctrl+S`）、日期/数字格式代码（`yyyy-MM-dd`）、品牌名（`ATBOffice` / `Quire` / `Ledger` / `Lectern`）及 CLI 诊断回放专用内部测试弹窗。

### Anti-Goals
- 不得把 `QMessageBox` / `QDialogButtonBox` 替换为自定义 `QPushButton`，以免破坏各平台原生按钮顺序与快捷键习惯。
- 不得将直接用于 OOXML 读写的枚举值（`dashDot`、`thickThin`、`nextPage`、`atLeast` 等）就地覆盖为翻译文本，必须用 `userData` 隔离内部值。

## 3. 备选方案与已选路线
- **路线 1（已选定）**：根因级双层兜底（`qtbase_*.qm` + Python `_BuiltinQtTranslator` + Nuitka/macOS 打包配置补齐）+ `ActionRegistry` 注册即翻译 + 全库清理与词库补齐 + CI 守门测试。
- **路线 2（已排除）**：仅修打包和窗口末尾补调 `retranslate_ui()`，不改 `ActionRegistry` 且无 Python 兜底。打包环境缺失 `.qm`、平台专有键（如 macOS `QCocoaTheme` `"Don't Save"`）或后续动态注册命令仍会复发。
- **路线 3（已排除）**：用自定义按钮替代全部 Qt 标准对话框，破坏原生平台交互一致性。

## 4. 架构与模块设计

### 4.1 Qt 标准按钮双层本地化与打包
1. **`src/atboffice/core/i18n.py`**：
   - 新增 `_BuiltinQtTranslator(QTranslator)`，在非 `en` 语种下翻译 `QPlatformTheme`、`QCocoaTheme`、`QDialogButtonBox`、`QMessageBox` 的标准按钮（含 `Don't Save` / `Close without Saving` 与带 `&` 助记符键）以及 `QWidgetTextControl` / `QLineEdit` / `QTextControl` 右键菜单项。
   - `_qt_translator()` 依次从 `QLibraryInfo.path(TranslationsPath)`、打包目录 `<exe_dir>/PySide6/Qt/translations`、`resources/qt_translations` 查找 `qtbase_<name>.qm`。
   - `I18nManager._install_qt_translator()` 按 LIFO 顺序先装 `_BuiltinQtTranslator`（兜底层）再装官方 `qtbase_*.qm`（优先层），并提供 `ensure_qt_translator()`；切换至 `en` 时卸载两层翻译器。
2. **`src/atboffice/core/app.py`**：在 `ATBApplication.__init__` 末尾调用 `get_i18n_manager().ensure_qt_translator()`。
3. **`scripts/build/common.py` & `scripts/build/build_macos.py`**：
   - `get_base_nuitka_args()` 纳入 8 个非英语 `qtbase_*.qm` 至 `PySide6/Qt/translations/`。
   - macOS DMG 与 MAS 两种构建的 `Contents/Info.plist` 统一补入 `CFBundleDevelopmentRegion = "zh_CN"` 与 `CFBundleLocalizations`（9 语种列表）。

### 4.2 `ActionRegistry` 注册即翻译
- `ActionRegistry._apply_spec_to_action()` 写入 `QAction` 时对 `spec.label` 与 `spec.tip` 调用 `safe_tr()`，并保留原始 `ActionSpec` 字段以支持 `retranslate_ui()` 重新翻译；`_show_fallback_toast()` 同样翻译并清理 `&` 助记符。

### 4.3 全库硬编码 UI 文本清理与 `userData` 拆分
- 覆盖 `theme_dialog.py`（含布局预览缩略图 `File/Edit/View/Home/Insert` 本地化与重绘）、`format_shape.py`、`review_pane.py`、`conditional_format_dialog.py`、`text_import_wizard.py`、`text_to_columns_wizard.py`、`filter_dropdown.py`、`function_wizard.py`、`data_validation_dialog.py`、`format_object_dialog.py`、`hyperlink_dialog.py`、`grid_paint_overlays.py`、`object_layer.py`、`tab_alignment.py`、`tab_font.py`、`borders_shading.py`、`page_formatting_dialogs.py`、`page_setup.py`、`paragraph_dialog.py`、`table_properties.py`、`reference_dialogs.py`、`tools_dialogs.py`、`horizontal_ruler.py`、`vertical_ruler.py`、`styles_pane.py`、`photo_album_dialog.py` 及全库扫描命中的其余用户可见字符串。

### 4.4 补齐 25 个对话框 `retranslate_ui()`
- 为全部未实现 `retranslate_ui()` 的 25 个 `QDialog` 子类补齐 `retranslate_ui()` 方法。

### 4.5 词库同步与 CI 守门测试
- 同步 `zh-CN_to_en.json`、`zh-CN.json`、`zh-Hant.json`、`en.json`、`ja.json`、`ko.json`、`fr.json`、`de.json`，新增 key 同步写入 `es.json` 与 `ru.json`，并校验占位符一致性。
- 新增 `tests/core/test_i18n_audit.py` 并在 CI 中执行 `ruff check .`、`ruff format --check .`、`mypy src/atboffice/core` 与 `pytest -n auto`。
