# Task: ATBOffice 第十三期中文输入法（IME）全套件支持与 `.vibeoffice` 界面交互对标计划 (Phase 13 Roadmap)

> **对标基线**：`.vibeoffice/public/{quire,ledger,lectern,common}/` 及 `.vibeoffice/tests/ui/`（`smoke.test.mjs`、`drag.test.mjs`、`focus.test.mjs`、`gestures.test.mjs`、`painter.test.mjs`、`hyperlinks.test.mjs`）  
> **实施策略**：Phase 13.0 优先落地 **全套件原生 Qt IME 支持 + P0 阻塞级输入/焦点/编辑缺陷修复**；Phase 13.1（P1）与 Phase 13.2（P2）沉淀为可拆分的 Issue-Ready 交互增强路线图。

---

## 一、 根因诊断与基线对照总结

### 1.1 中文输入法（IME）失效根因

| 编辑器 | 原生状态与根因 | Phase 13.0 修复方案 |
|---|---|---|
| **Quire（Word）** | `WriterCanvasView`（`QAbstractScrollArea`）未启用 `WA_InputMethodEnabled`，且未实现 `inputMethodEvent` / `inputMethodQuery` 与 preedit 绘制，系统中文 IME 完全无法激活 | 开启 `WA_InputMethodEnabled`，实现 `inputMethodQuery`（含 `ImCursorRectangle`/`ImFont`/`ImSurroundingText`/`ImCursorPosition`）与 `inputMethodEvent`，画布实时内联绘制 preedit 组合串与候选从句下划线，上屏文字写入 Undo 栈；点击/失焦自动提交并停掉空闲光标闪烁定时器 |
| **Ledger（Excel）** | `GridViewport` 未实现 IME，选中单元格无法直接输入中文（必须先双击/F2）；同时在公式编辑栏输入首字时 `_on_formula_bar_text_changed` 调用 `begin_edit()` 抢焦点并 `selectAll()`，直接打断中文组词 | `GridViewport` 启用 `WA_InputMethodEnabled` 并接管 `inputMethodEvent`/`inputMethodQuery(ImCursorRectangle)`，选中格子直接打中文即可自动唤起 `InCellEditor` 承接组合；`begin_edit(..., focus_in_cell=False)` 修复公式编辑栏抢焦点与 `selectAll()` 覆盖问题 |
| **Lectern（PPT）** | 选中形状后无法直接键入或唤起 IME；程序化 `start_text_editing`/`start_cell_editing` 未聚焦 `SlideCanvasView` 导致视图 `WA_InputMethodEnabled == False` | `start_text_editing`/`start_cell_editing` 同步聚焦 `SlideCanvasView` 与编辑器；选中单文本形状支持直接打字/IME 自动进入编辑；修复点击 Ribbon 控件导致文本编辑器意外结束的问题 |

### 1.2 P0 阻塞级界面交互缺陷对照

| 模块 | 已发现 P0 缺陷 | Phase 13.0 修复状态 |
|---|---|---|
| **公共壳层与焦点** | 工具栏/Ribbon `QComboBox`（字体/字号/样式/缩放）选后焦点锁死、输入逐字触发；`FindReplaceDialog` 回车双触发；新编辑器窗口硬编码 `"blue"` 忽略已保存 Ribbon/主题；隐藏 `RibbonBar` 泄漏 `Alt`/`F10` KeyTips | 已修复（`wire_toolbar_combo`、`RibbonBar.eventFilter`、`BaseOfficeWindow` 读取 `theme/active_theme`、`FindReplaceDialog` 按钮 `autoDefault(False)` + 关闭回焦） |
| **Quire（Word）** | 菜单/工具栏 `Cmd+X/C/V` 空操作；粘贴仅纯文本且 `\n` 不拆段；`Tab`/`Shift+Enter`/`Ctrl+Enter` 缺失；表格点击恒跳段首 0 偏移、选区不绘、回车/退格破坏 `doc.main.blocks`；打开文件后查找替换绑定旧空文档且不可撤销；无选区格式切换改写整段；`select_word_at` 双击中文选中整句 | 已修复（`cut/copy/paste` 路由 + HTML/图片/多行拆段粘贴、`Tab`/`Shift+Tab`/`Shift+Enter`/`Ctrl+Enter`、容器安全表内编辑 + 精确点击定位 + 表格选区绘制、`pending_r_pr` + 词内格式化、CJK 分词、跨平台词/行导航、`WriterSearchAdapter` 动态取文档+滚屏+Undo） |
| **Ledger（Excel）** | 编辑中左键点击其他单元格/表头不提交；`Delete`/`Backspace` 绕过撤销/保护/重算且整行整列卡死；数据验证下拉调用不存在的 `set_cell_value` 崩溃；`Shift+Tab`(`Key_Backtab`) 与 `Shift+Enter` 行为错误；Commit `.strip()` 破坏首尾空格且不触发重算 | 已修复（点击其他格子/表头自动提交、`Key_Delete` 走稀疏撤销 `clear_contents()` + 重算、`Key_Backspace` 进入编辑、`Key_Backtab` 左移、`Shift+Enter` 上移、`_commit` 保留空格并触发 `recalculate` + `mark_dirty`、数据验证改调 `set_text()`） |
| **Lectern（PPT）** | 编辑文本按 `Esc` 丢弃全部已输入内容；W/N/NW/SW/NE 缩放手柄坐标二次叠加拉飞形状；`Cmd+X/C/V` 无效；`add_new_slide()` 不刷新缩略图与大纲；放大后 `ScrollBarAlwaysOff` 永久裁切；对齐/项目符号参数名错配；图片裁剪把 `dict` 覆盖为 `bool`；编辑器右键菜单被画布遮蔽 | 已修复（`Esc` 提交并保持选中、基于初始未移动局部坐标系的精确缩放与 `Shift+Alt` 中心缩放、`cut/copy/paste`、`add_new_slide` 刷新缩略图/大纲、`ScrollBarAsNeeded`、对齐/项目符号枚举兼容与切换、`dict \| None` 安全裁剪、编辑态右键菜单透传） |

---

## 二、 Phase 13.0（P0 — 本期已落地）

- **代码落地清单**：
  - Quire IME 与编辑修复：`src/atboffice/modules/writer/views/{canvas_view.py,canvas_input.py,canvas_paint.py,caret_controller.py,canvas_editing.py}`、`src/atboffice/modules/writer/view.py`、`src/atboffice/modules/writer/io/clipboard_html.py`、`src/atboffice/core/search.py`、`src/atboffice/ui/shell/quire_window.py`
  - Ledger IME 与编辑修复：`src/atboffice/modules/spreadsheet/views/{grid_viewport.py,editor_controller.py,grid_mouse.py,grid_data_commands.py}`
  - Lectern IME 与画布修复：`src/atboffice/modules/presentation/views/{shape_item.py,text_editor.py,slide_canvas.py}`、`src/atboffice/modules/presentation/view.py`、`src/atboffice/ui/shell/lectern_window.py`
  - 公共壳层与焦点回流：`src/atboffice/ui/components/{toolbar_buttons.py,ribbon_bar.py}`、`src/atboffice/ui/shell/{base_window.py,ledger_window.py}`、`src/atboffice/ui/dialogs/find_replace_dialog.py`
- **回归测试落地**：
  - `tests/modules/writer/test_ime_and_p0_interactions.py`
  - `tests/modules/spreadsheet/test_ime_and_p0_interactions.py`
  - `tests/modules/presentation/test_ime_and_p0_interactions.py`
  - `tests/ui/test_interaction_smoke.py`

---

## 三、 Phase 13.1（P1 — 核心交互体验对标，Issue-Ready 拆解）

以下条目按独立可交付原则拆解，可直接逐条转为 GitHub Issues 推进：

### Issue P1-1: `[Shell] 统一焦点回流纪律、快捷键冲突清理与 macOS 原生按键提示`
- **对标基准**：`.vibeoffice/public/common/ui.js` (`keyText`, `refocus`), `ribbon.js`, `.vibeoffice/tests/ui/focus.test.mjs`
- **范围与验收**：
  1. macOS 提示符动态化：工具栏/Ribbon Tooltip 自动渲染 `⌘` / `⇧` / `⌥`（而非硬编码 `(Ctrl+...)`），并补齐 `⌘Y` 辅助重做绑定、`Ctrl+H` 替换说明一致性及帮助键冲突处理。
  2. 解决快捷键冲突：`Ctrl+F1` 仅在 Ribbon 模式下触发折叠、清理 `Alt+Q` 与 Ledger `Ctrl+0` 冲突。
  3. 统一模态对话框关闭后焦点回流（`focus_document()`），修复 `CommandSearchBox` 弹窗抢焦点与关闭不回焦问题、支持 macOS 原生菜单栏外可用命令搜索入口，以及 `CloseFullScreenBar` 支持 `Esc` 且接入 Lectern 全屏。
  4. 为 Quire/Ledger/Lectern 主窗口接入文件/图片拖拽打开与插入（`setAcceptDrops(True)` + 拖拽提示遮罩）。

### Issue P1-2: `[Shell/All] 统一拖拽生命周期（阈值、Esc/右键/失焦取消与光标锁定）`
- **对标基准**：`.vibeoffice/tests/lib/gestures.mjs`, `tests/ui/drag.test.mjs`, `tests/ui/gestures.test.mjs`
- **范围与验收**：
  1. Quire 表格列宽/行高拖拽、标尺拖拽、浮动对象拖拽及 Draw Table 均引入移动阈值（原位点击不产生脏数据/Undo 记录）。
  2. 拖拽进行中按 `Esc`、右键（且不弹出 stray 右键菜单）或窗口失焦时回滚预览态，零 Undo 记录。
  3. Quire 表格列宽/行高拖拽改为可撤销，并平衡相邻列宽。

### Issue P1-3: `[Quire] 页眉页脚真内联编辑、选区手势与上下文菜单补全`
- **对标基准**：`.vibeoffice/public/quire/js/{editor.js,app.js,tables.js}`, `tests/ui/quire.test.mjs`
- **范围与验收**：
  1. 真页眉/页脚内联编辑：双击页眉/页脚区域后，光标进入对应 `doc.hf[...]` story 支持直接输入与选中；点击变暗正文区域被拦截；`Esc` 或双击正文退出并恢复正文光标。
  2. 三击选段（接入已有 `select_paragraph_at`）、左侧页边距选区栏（单击选行、拖拽选多行、双击选段、三击/Ctrl+点击全选）、拖拽越界自动滚屏、`Ctrl+Click` 安全打开外部/书签超链接。
  3. 多单元格矩形框选高亮、跨表行拖选删除，以及上下文敏感右键菜单（表格操作、图片/形状环绕与格式、超链接编辑/打开/移除、修订接收/拒绝、批注操作）。

### Issue P1-4: `[Ledger] 多行编辑器、公式引用编辑/F4/跨表点选与工作表标签交互`
- **对标基准**：`.vibeoffice/public/ledger/js/{grid.js,editor.js,app.js}`, `tests/ui/ledger.test.mjs`
- **范围与验收**：
  1. `InCellEditor` 升级为支持自动换行与 `Alt+Enter` 软换行的多行编辑器（`QPlainTextEdit`/自适应高度），编辑栏支持双击展开多行并与单元格共用完整快捷键（`F4` 绝对引用 `$` 循环、`Ctrl+Enter` 批量填充、`Tab`/`Enter` 在多选区内循环）。
  2. 补齐公式点选：支持 `EDIT` 模式操作符后点选、点击行列头插入 `A:A`/`1:1`、`Shift+Click` 扩展、`Ctrl+Click` 逗号追加、跨工作表切换不取消编辑（自动插入 `Sheet2!B2`）以及实现 `point_cancel()`。
  3. 补齐 `SelectionModel` `anchor` vs `extent` 分离（`Shift+方向键` 不移动 `active_cell`、粗黑框包裹完整选区）、合并单元格自动扩选、`Ctrl+方向键` / `Home` / `End` / `PageUp` / `PageDown` / `Ctrl+Space` / `Shift+Space`、冻结窗格拖拽偏移修正。
  4. 补齐 `GridViewport.wheelEvent`（`Ctrl/Cmd+滚轮` 缩放、`Shift+滚轮` 水平滚动）、行高双击自适应 + 多列/多行批量自适应入 Undo 栈、工作表标签拖拽重排与 `Ctrl+拖拽` 复制 / `Ctrl+Shift+点击` 多表分组 / 修复“隐藏工作表”菜单项，以及名称框支持定义名称/跨表跳转与 `Enter`/`Esc` 回焦。

### Issue P1-5: `[Lectern] 单击占位符/框编辑、表格单元格手势、多选变换与放映交互`
- **对标基准**：`.vibeoffice/public/lectern/js/{editor.js,textedit.js,panes.js,slideshow.js,app.js}`, `tests/ui/lectern.test.mjs`
- **范围与验收**：
  1. 修复静态渲染（`* 0.75`）与 `ShapeTextEditorItem`（`1.0x`）之间 33% 字体跳变及硬编码 `"Tahoma"` 回退。
  2. 支持单击空占位符/已选中文本框进入编辑、拖拽绘制文本框后立即进入空文本编辑（不注入硬编码占位文字）、`Enter`/`F2` 进入编辑、`Tab`/`Shift+Tab` 画布形状切换、点击编辑框斜纹边线退出编辑选中形状。
  3. `TableCellEditorItem` 覆盖 `Tab`/`Shift+Tab` 跳格与末格自动加行；表格支持拖拽框选多单元格、选区格式设置（加粗/字号/对齐）及 `Delete` 仅清空选中单元格内容。
  4. 修复多选形状拖拽吸附与自身互斥及多选缩放/旋转同步；左侧缩略图栏支持 `Shift`/`Ctrl` 多选、`Delete`/`Enter`/`Ctrl+D` 与右键菜单；大纲编辑加 700ms 防抖；清理 `SlideScene.selectionChangedCustom` 死信号。
  5. 幻灯片放映修复：去除重复 `_draw_popbar`、支持超链接与动作设置点击跳转、画笔模式下 `Esc` 先切回箭头指针再退出放映、上一页回退显示动画终态、修复荧光笔默认黄色。

---

## 四、 Phase 13.2（P2 — 视觉细节与高阶交互打磨，Issue-Ready 拆解）

### Issue P2-1: `[Shell/Galleries] 可视化下拉画廊与主题菜单统一`
- 实现 Quire 插入表格 M×N 动态悬浮网格选择器、Quire/Ledger 可视化边框图标网格选择器、颜色选择器增加“最近使用颜色”与主题配色行，并统一主题菜单入口（支持编辑器内直接切换 `paper` / `paper2016` Ribbon 且全局同步）。

### Issue P2-2: `[Quire] 标尺实时游标、对象高阶交互与状态栏可交互控件`
- 标尺拖动期间实时重绘缩进游标与列标记（支持拖拽表列标记）、内联图片 8 手柄选中缩放、浮动对象旋转手柄（15° 吸附）与箭头微调、形状交互式拖框绘制虚影、文本框内直接点击编辑、格式刷双击锁定与单字点击刷、查找全部高亮与“定位”标签页、失焦选区置灰，以及状态栏 `Ln`/`OVR`/`EXT`/`TRK`/拼写开关可点击/双击切换。

### Issue P2-3: `[Ledger] 自动补全、函数提示、复制蚂蚁线与状态栏完善`
- 单元格输入列内文本自动补全、输入公式时浮动显示函数签名与高亮当前参数、复制/剪切选区动画蚂蚁线虚框（`Esc` 清除）、超链接悬停手型光标与长按选格、状态栏实时 `CAPS`/`NUM`/`SCRL`/`END` 状态及自动计算排除筛选隐藏行。

### Issue P2-4: `[Lectern] 绘制约束预览、格式刷锁定与底部缩放滑块`
- 形状/线条绘制实时虚影（支持 `Shift` 等比/15° 与 `Ctrl` 中心绘制）、内容占位符 6 图标快速插入面板、格式刷双击锁定与文本片段刷、Fit 模式下滚轮翻页，以及状态栏集成缩放滑块。

---

## 五、 门禁与验收标准

1. **自动化门禁**（在 `ATBOffice` conda 环境中全部通过）：
   - `ruff check .`
   - `ruff format --check .`
   - `mypy src/atboffice/core`
   - `QT_QPA_PLATFORM=offscreen pytest -n auto`
2. **真机 IME 手测核对**（macOS 拼音/五笔等中文输入法）：
   - Quire 正文及表格内直接拼音组词，验证内联 preedit 下划线、候选窗紧跟光标、空格/数字上屏、中途鼠标点击提交不丢字。
   - Ledger 选中单元格直接中文输入（不双击/按 F2）、点击公式编辑栏直接输入中文长词不跳回/不全选覆盖、编辑态点击他格自动提交。
   - Lectern 选中文本框直接打中文进编辑态、按 `Esc` 提交文本并保留形状选中。
