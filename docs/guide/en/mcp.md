[Home](index.md) · [Download & Install](download.md) · [1. First 5 Minutes](01-first-5-minutes.md) · [2. Quire](02-quire-writer.md) · [3. Ledger](03-ledger-spreadsheet.md) · [4. Lectern](04-lectern-presentations.md) · [5. Highlights & Shortcuts](05-highlights-and-tips.md) · **AI & MCP** · [6. Privacy Policy](privacy_policy.md)

---

# Using ATBOffice with AI Assistants (MCP)

ATBOffice includes a built-in **Model Context Protocol (MCP) Server** that lets external AI assistants — such as **Claude Desktop**, **Cursor**, **Antigravity**, and **Claude Code** — read, edit, format, and convert your local Office documents (`.docx`, `.xlsx`, `.pptx`, and more) directly on your machine.

Every AI edit flows through the **same Control layer and undo stack** as menu items and toolbar buttons:
- **100% local & private** — your files stay on your computer, and the local server is off until you turn it on.
- **Lossless compatibility** — saves run through ATBOffice's in-place OOXML writers so untouched parts of your files survive intact.
- **Instant `Ctrl+Z` undo** — every AI edit is tagged (`origin: "agent"`) and lands directly in the document's undo history.

> **Availability note:** The core MCP server (`atboffice-mcp`, loopback HTTP endpoint in **Options**, 11 generic tools, and 271 editor commands) is available today when installed with `pip install "atboffice[mcp]"`. Features marked *(Epic #1064)* — including the unified `atboffice --mcp` smart bridge, the dedicated **MCP Console** & history log viewer, 4 additional tools (`create_document`, `export_document`, `read_document_overview`, `get_runtime_status`), and bundled Nuitka release runtimes — are part of the [MCP Productization roadmap](https://github.com/aitobox/ATBOffice/issues/1064).

---

## Two Operating Modes

ATBOffice supports two complementary ways to work with AI assistants:

| Mode | Best For | How It Works |
|---|---|---|
| **1. Headless Batch CLI** | Automated pipelines, bulk file processing, data extraction, format conversion | Your AI client spawns ATBOffice in headless stdio mode (`atboffice --mcp --headless` *(Epic #1064)* or `atboffice-mcp`) with no GUI windows, reading and writing files directly on disk. |
| **2. Live UI Co-Editing** | Interactive "AI copilot" editing while you review a document on screen | Your AI client connects to your running ATBOffice desktop window. Edits repaint the canvas in real time in **Quire**, **Ledger**, or **Lectern**, and you can press `Ctrl+Z` at any time to undo them. |

### Unified Smart Routing *(Epic #1064)*

You only need to configure your AI client **once** with `atboffice --mcp`:
- **Desktop GUI running with MCP enabled:** `atboffice --mcp` detects the active desktop session via a private (`0600`) runtime discovery file and transparently bridges stdio requests to your open windows (**Live UI mode**).
- **No desktop MCP server running (or `--headless` passed):** `atboffice --mcp` automatically runs locally in **Headless Batch mode** without opening any windows.

---

## Quick Start (GUI-First)

Because ATBOffice is a desktop application first, you do not need to remember CLI flags or manually copy tokens to use Live UI mode.

### Starting & Stopping MCP in the App

- **Current release (v1.6.0):**
  1. Install the optional MCP runtime if running from source:
     ```bash
     pip install "atboffice[mcp]"
     ```
  2. Open **Tools → Options → General → AI Assistant (MCP)**.
  3. Check **Allow AI assistants to edit open documents on this machine**, choose a port (default `7345`), and click **OK**.
  4. Click **Copy connection info** to copy the endpoint URL and bearer token.
- **MCP Console & Status Bar *(Epic #1064)*:**
  - Click the **MCP status indicator** in the bottom-right status bar of **Start Center**, **Quire**, **Ledger**, or **Lectern** — or open **Tools → AI Assistant (MCP) Console...** — to launch the non-modal **MCP Console**.
  - **Start / Stop MCP** with one click, toggle **Auto-start when ATBOffice launches**, and optionally enable **Restrict to currently open documents only**.
  - Watch live traffic directly in the status bar:
    - `○ MCP Stopped` — server is off.
    - `● MCP Running (7345)` — listening locally, waiting for a client.
    - `● MCP Connected (1)` — an AI client is connected.
    - `● MCP: quire.format.run` — an AI tool or command is currently executing, followed briefly by completion latency (e.g. `✓ quire.format.run (15ms)`) or an error badge.
  - Switch between three tabs inside the console:
    1. **Communication Log** — live and historical call stream (loaded from rotating JSONL history, including past headless CLI runs), filterable by status, transport, or keyword, with redacted parameter/result inspection, log export, and a one-click **Undo this step** button for the latest AI edit.
    2. **Client Setup** — auto-detects your installed ATBOffice binary path, generates ready-to-paste JSON snippets for **Claude Desktop**, **Cursor**, **Antigravity**, **Claude Code**, or **Streamable HTTP** (in either Smart Live or Pure Headless mode), and runs a local connection self-test.
    3. **Open Sessions** — lists every open document session (windowed or headless), letting you focus an open window or open a headless session in a window (`show_document`).

> **Mac App Store note:** Mac App Store builds run under Apple App Sandbox restrictions and disable local MCP services. To use MCP Live UI or CLI workflows on macOS, download the notarized direct DMG release from [Download & Install](download.md).

---

## Connecting External AI Clients

### Option A: Stdio Configuration *(Recommended — Works Across Clients)*

Add ATBOffice to your AI client's MCP server configuration file (for example, `claude_desktop_config.json`, Cursor's `.cursor/mcp.json`, Antigravity's MCP config, or Claude Code):

#### Current v1.6.0 (Headless `atboffice-mcp`)

```json
{
  "mcpServers": {
    "atboffice": {
      "command": "atboffice-mcp",
      "args": []
    }
  }
}
```

You can also pre-open documents on startup:

```bash
atboffice-mcp report.docx financials.xlsx
```

#### Unified Smart Entry (`atboffice --mcp`, *Epic #1064*)

- **Smart Live + Automatic Headless Fallback (default):**
  ```json
  {
    "mcpServers": {
      "atboffice": {
        "command": "/Applications/ATBOffice.app/Contents/MacOS/ATBOffice",
        "args": ["--mcp"]
      }
    }
  }
  ```
- **Pure Headless Batch Mode (never bridges to GUI):**
  ```json
  {
    "mcpServers": {
      "atboffice-headless": {
        "command": "/Applications/ATBOffice.app/Contents/MacOS/ATBOffice",
        "args": ["--mcp", "--headless"]
      }
    }
  }
  ```

*(On Windows, use the path to `ATBOffice.exe` or `atboffice-mcp.exe`; on Linux or source installs, use `atboffice`. The **Client Setup** tab in the MCP Console fills in the exact executable path for your machine automatically.)*

### Option B: Direct Loopback Streamable HTTP

For MCP clients that connect over Streamable HTTP directly to the running ATBOffice desktop app:

- **Endpoint:** `http://127.0.0.1:7345/mcp` (or the port you configured)
- **Header:** `Authorization: Bearer <per-run-token>`

```json
{
  "mcpServers": {
    "atboffice-live": {
      "url": "http://127.0.0.1:7345/mcp",
      "headers": {
        "Authorization": "Bearer <paste-token-from-ATBOffice>"
      }
    }
  }
}
```

---

## Tools, Resources & Command Discovery

Instead of flooding an AI model's context window with 271 separate tool schemas, ATBOffice exposes a **small, generic tool surface**. An AI assistant discovers editor capabilities on demand:

```text
open_document / list_sessions  →  list_commands  →  describe_command  →  execute_command
```

Currently **271 Control-layer commands** are registered across the three editors (**Quire:** 94 · **Ledger:** 93 · **Lectern:** 84), covering text formatting, tables, styles, citations, formulas, charts, AutoFilter, slides, shapes, animations, and more.

### Core Tools (Available Now)

| Tool | Purpose |
|---|---|
| `list_sessions` | List all open documents (headless or windowed) with `session_id`, `kind`, `path`, `revision`, `dirty`, `has_window`, and undo/redo state. |
| `open_document` | Open a document from disk (with optional `password` and `read_only`). If the file is already open in a window, returns that live session. |
| `show_document` | Attach a GUI window to an open headless session so you can watch and co-edit live. |
| `save_document` | Save a document to its current path or a new path (preserving encryption and unmodeled OOXML parts). |
| `close_document` | Close a headless session. Refuses to close unsaved documents unless `discard=true`, and refuses to close windowed documents. |
| `list_commands` | List available command names, optionally filtered by `session_id` or document `kind` (`writer`, `spreadsheet`, `presentation`). |
| `describe_command` | Return a command's description and parameter JSON Schema. |
| `execute_command` | Run any registered editor command (`origin="agent"`). Accepts `expected_revision` to prevent overwriting concurrent user edits. |
| `undo` / `redo` | Undo or redo `steps` actions in the document's shared history. |
| `history` | Inspect undo/redo stacks with each step's `origin` (`"ui"`, `"agent"`, or `"script"`). |

### Extended Tools & Read-Only Resources *(Epic #1064)*

| Name | Type | Purpose |
|---|---|---|
| `create_document` | Tool | Create a blank `writer`, `spreadsheet`, or `presentation` document (optionally binding a save path or opening a window with `show=true`). |
| `export_document` | Tool | Convert or export an open session to PDF, PNG pages/slides, or any supported format (`.docx`, `.rtf`, `.html`, `.md`, `.txt`, `.xlsx`, `.csv`, `.tsv`, `.xml`, `.pptx`). |
| `read_document_overview` | Tool | Fetch a one-shot structural summary (headings/tables, sheets/used ranges, or slide titles/shapes) plus the current editor selection. |
| `get_runtime_status` | Tool | Report whether the server is running in `live_gui` or `headless` mode, version, redacted listener state, and active policy settings. |
| `atboffice://sessions` | Resource | Read-only JSON listing of open sessions. |
| `atboffice://session/{session_id}/overview` | Resource | Read-only JSON structural overview for one session. |

---

## Example Workflows

### 1. Live UI Copilot ("Highlight Paragraph 3 in Red & Insert a Summary Table")

1. Open `Q4-Financial-Report.docx` in **Quire** and enable MCP in ATBOffice.
2. In your AI assistant, ask: *"In my open financial report, highlight the 3rd paragraph in red and add a summary table at the end."*
3. Behind the scenes, the assistant calls:
   - `list_sessions()` → locates `Q4-Financial-Report.docx` (`has_window: true`, `revision: 0`).
   - `execute_command(..., "quire.read.text")` → reads paragraph ranges.
   - `execute_command(..., "quire.format.run", {"range": ..., "color": "#CC0000"}, expected_revision=0)` → colors paragraph 3 red.
   - `execute_command(..., "quire.table.insert", ...)` and `execute_command(..., "quire.table.set_cells", ...)` → builds the summary table.
4. Quire repaints immediately as each command runs. If you dislike a change, press **`Ctrl+Z`** (or **`Cmd+Z`** on macOS) — or click **Undo this step** in the MCP Console — to revert it cleanly.

### 2. Headless Batch Processing & Conversion

1. With your AI client configured for `atboffice-mcp` (or `atboffice --mcp --headless`), ask: *"Read all `.xlsx` files in `./reports/`, extract the totals from Sheet1, and generate a clean summary report."*
2. ATBOffice processes every workbook offscreen without popping up windows, recalculates formulas automatically after edits, and saves lossless `.xlsx` / `.docx` / `.pptx` (or exports PDF/CSV/Markdown via `export_document` *(Epic #1064)*).

---

## Security & Privacy Controls

ATBOffice is designed to keep you in full control of local AI access:

- **Opt-in only:** The in-app server is disabled by default and never listens until you explicitly enable it.
- **Loopback only:** The server binds exclusively to `127.0.0.1` — other machines on your network cannot reach it.
- **Per-run Bearer Token:** A fresh 32-byte cryptographically random token is generated on every start and verified with constant-time comparison (`secrets.compare_digest`); unauthenticated requests receive `401 Unauthorized`.
- **Private local state (`0600`):** Runtime discovery files (`mcp-runtime.json`) and rotating history logs (`mcp-history.jsonl`) are created with owner-only permissions.
- **Automatic credential redaction:** Keys matching `password`, `passcode`, `token`, `secret`, or `authorization` are scrubbed to `"***"` in logs, and large base64 payloads are truncated to byte-size summaries.
- **Concurrent-edit safety:** Passing `expected_revision` causes `execute_command` to reject stale writes with `stale_revision` instead of silently clobbering edits you just typed.
- **Disk safety guards:** Unsaved documents cannot be closed without `discard=true`, and saving/exporting over an unrelated existing file requires `overwrite=true` *(Epic #1064)*.
- **Restrict to open documents *(Epic #1064)*:** Enable **Restrict to currently open documents only** in the MCP Console or Options to block live-GUI agents from opening new disk paths, creating files, saving elsewhere, or exporting to arbitrary paths (headless CLI batch runs remain unaffected).

---

## Troubleshooting

| Symptom / Error Code | Cause & Fix |
|---|---|
| `未安装 MCP 组件` / `McpUnavailableError` | The optional `mcp` SDK is not installed in your Python environment. Run `pip install "atboffice[mcp]"` (bundled automatically in desktop releases after Epic #1064). |
| Port `7345` already in use | Another process is bound to that port. Pick a different port in **MCP Console** or **Options** (1024–65535) and restart the MCP server. |
| `stale_revision` | You edited the document while the AI was preparing its command. The AI should re-read the document and retry with the latest `revision`. |
| `password_required` | The file is encrypted. Pass `password` to `open_document`, or unlock and open it in the ATBOffice desktop window first. |
| `no_gui` on `show_document` | The MCP server is running in pure headless mode with no desktop GUI. Launch the ATBOffice desktop app and enable Live UI MCP instead. |
| `permission_denied` *(Epic #1064)* | **Restrict to currently open documents only** is enabled. Open the target document in ATBOffice first, or turn off that restriction in the MCP Console. |
| `file_exists` *(Epic #1064)* | `save_document` or `export_document` refused to overwrite an existing file. Pass `overwrite=true` explicitly if overwriting is intended. |
| Bridge error after closing ATBOffice *(Epic #1064)* | If you stop MCP or close ATBOffice mid-session, the stdio bridge returns an explicit disconnect error rather than silently switching to headless mode (preventing dual-write conflicts). Restart MCP and reconnect, or run with `--headless`. |

---

Back to: **[Home](index.md)** · Related: **[Download & Install](download.md)** · **[Privacy Policy](privacy_policy.md)**
