[English](mcp.md) | **简体中文**

# 与 AI 助手协作（MCP）

ATBOffice 内置 [Model Context Protocol](https://modelcontextprotocol.io)（MCP）服务器。Claude
Desktop、Claude Code、Cursor、Antigravity 等助手可以通过它新建、读取、编辑、导出和保存文档，
方式有两种：

| | 实时模式 | 无界面模式 |
|---|---|---|
| 命令 | `atboffice --mcp` | `atboffice --mcp --headless` |
| 处理对象 | ATBOffice 中打开的文档 | 文件，不显示窗口 |
| 你会看到 | 每次更改立即出现，可用 `Ctrl+Z` 撤销 | 处理完成的文件 |

`atboffice --mcp` 会自动选择：如果 ATBOffice 正在运行且服务器已开启，就加入其中；否则直接处理
文件。如果对话进行到一半时 ATBOffice 被关闭，助手会收到错误并需要重新连接，绝不会在你不知情
的情况下继续编辑同一个文件。

Windows、macOS 和 Linux 安装包已包含所需的全部组件。从源码运行时，请先安装附加项：
`python -m pip install -e ".[mcp]"`。Mac App Store 版本的沙盒不允许此功能，因此不含 MCP 服务器。

## 设置

1. 打开**工具 > AI 助手（MCP）控制台**，或单击状态栏中的 **MCP** 字段。
2. 选择**启动 MCP 服务器**。勾选**启动 ATBOffice 时自动开启**可让它每次都开启。仅使用无界面
   模式时可跳过此步。
3. 在**客户端设置**选项卡中选择客户端和模式，点击**复制**，然后按提示粘贴到相应位置。
   **测试连接**可以检验设置是否有效。
4. 重启客户端，让它列出 ATBOffice 中打开的文档。

控制台会自动填入你电脑上的正确路径。设置内容如下：

**Claude Desktop**（`claude_desktop_config.json`）、**Cursor**（`~/.cursor/mcp.json`）和
**Antigravity**（`~/.gemini/antigravity/mcp_config.json`）：

```json
{
  "mcpServers": {
    "atboffice": {
      "command": "/path/to/ATBOffice",
      "args": ["--mcp"]
    }
  }
}
```

**Claude Code**：

```bash
claude mcp add --scope user atboffice -- /path/to/ATBOffice --mcp
```

支持 Streamable HTTP 的客户端也可以直接连接正在运行的应用。由于令牌在服务器每次启动时都会
更换，如果客户端两种方式都支持，建议使用上面的命令。

## 可以让助手做什么

实时模式，Quire 中已打开一份报告：

> 把第三段标成红色，并在后面加一个汇总数据的表格。

无界面模式，没有打开任何文档：

> 把 ~/reports 中的所有 .docx 转换为 PDF。

> 读取 budget.xlsx，据此制作五张幻灯片，保存为 budget.pptx。

助手可以使用十五个工具：

| 工具 | 作用 |
|---|---|
| `create_document`、`open_document`、`show_document` | 新建或打开文档，在窗口中显示 |
| `read_document_overview`、`list_sessions` | 标题、工作表或幻灯片及当前选区；已打开的文档 |
| `list_commands`、`describe_command`、`execute_command` | 查找并运行 Quire、Ledger 和 Lectern 的编辑命令 |
| `undo`、`redo`、`history` | 在文档的历史记录中前后移动 |
| `save_document`、`export_document`、`close_document` | 保存、写成其他格式、关闭 |
| `get_runtime_status` | 实时还是无界面，以及你允许的范围 |

`export_document` 可以写出 PDF、PNG（每页或每张幻灯片一张图片）以及编辑器能保存的所有格式：
`.docx`、`.rtf`、`.html`、`.md`、`.txt`；`.xlsx`、`.csv`、`.tsv`、`.xml`、`.html`；`.pptx`。
打开的文档保持不变。

请使用绝对路径：助手和 ATBOffice 可能在不同的文件夹中运行。

## 查看和撤销助手的操作

状态栏中的 **MCP** 字段显示服务器是否开启、是否有助手连接，以及正在执行的命令。

控制台的**通信记录**选项卡列出每次调用的时间、内容、文档、耗时和结果。你可以筛选记录、查看
单次调用的详细信息、导出列表，也可以**载入历史记录**查看以前的会话，包括无界面模式的会话。
**撤消此步骤**会撤销助手最近的一次操作，与在文档中按 `Ctrl+Z` 相同。

## 安全

- **默认关闭。** 在你开启之前，不会监听任何端口。
- **仅限本机。** 服务器只接受来自 `127.0.0.1` 的连接，并且必须携带每次启动时重新生成的令牌。
- **仅限你的帐户。** 服务器运行期间，`~/.atboffice/mcp-runtime.json` 会告诉 `atboffice --mcp`
  服务器的位置。只有你的帐户可以读取该文件，服务器停止时会将其删除。
- **可限制为打开的文档。** 勾选**仅限当前打开的文档**后，助手不能打开、新建或写入其他文件。
  此设置对正在运行的应用生效；无界面进程的文件访问权限与启动它的客户端相同。
- **不会意外丢失文件。** 助手必须明确说明，才能替换已有文件或关闭有未保存更改的文档。受密码
  保护的文档由助手保存后仍受保护。
- **记录只保存在本机。** 记录位于 `~/.atboffice/logs/mcp-history.jsonl`，只有你的帐户可以读取，
  总大小约以 15 MB 为限。密码和令牌在写入之前就会被去除，但简短的文档内容会保留。

ATBOffice 不会为此向互联网发送任何内容。但助手读取的内容会发送给该助手，并适用其提供商的条款。

## 疑难解答

| 问题 | 解决方法 |
|---|---|
| 状态栏显示“MCP 启动失败” | 端口被其他程序占用。在控制台中换一个端口，然后重新启动。 |
| 提示“The ATBOffice desktop MCP server is no longer reachable” | 在控制台中启动服务器，然后在客户端中重新连接。 |
| 助手看不到你的窗口 | 客户端连接时 ATBOffice 尚未运行。请重新连接。 |
| `permission_denied` | 你已将助手限制为打开的文档。请打开该文档，或取消该设置。 |
| `file_exists` | 助手试图替换文件。让它换一个名称，或明确告诉它覆盖。 |
| 以上均无效 | 在终端中运行 `atboffice --mcp --log-level DEBUG`，消息会输出到标准错误。 |
