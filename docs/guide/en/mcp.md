# Using ATBOffice with AI Assistants (MCP)

ATBOffice has a built-in local bridge called **MCP** (*Model Context Protocol*). Once you turn it on, AI apps you already use — such as **Claude Desktop**, **Cursor**, **Antigravity**, or **Claude Code** — can read, write, format, and export your Word (`.docx`), Excel (`.xlsx`), and PowerPoint (`.pptx`) files right on your computer, like a helpful coworker sitting next to you.

- **Off until you turn it on** — nothing runs in the background unless you click **Start**.
- **Watch every change live & undo anytime** — edits appear right on screen in **Quire**, **Ledger**, or **Lectern**, and pressing `Ctrl+Z` (`Cmd+Z` on macOS) undoes them just like your own typing.
- **Nothing extra to install** — it is already built into the standard **macOS (DMG)**, **Windows**, and **Linux** downloads.

> [!NOTE]
> The **Mac App Store** version runs inside Apple's App Sandbox and cannot include local MCP. On macOS, download the notarized direct DMG release from [Download & Install](download.md) to use this feature. *(If you run ATBOffice from Python source, install the optional extra once with `python -m pip install -e ".[mcp]"`.)*

---

## Two Everyday Ways to Use It

| Way | Best For | What You See |
| :--- | :--- | :--- |
| **1. Edit Together Live** *(Recommended for beginners)* | Polishing a document, adding a table, or styling slides while watching | Every change shows up right inside your open ATBOffice window — press `Ctrl+Z` / `Cmd+Z` if you don't like it. |
| **2. Background Batch Work** | Converting a whole folder to PDF or summarizing several spreadsheets at once | Works quietly in the background without popping up windows, then saves the finished files. |

You only need to set it up **once** using **Smart mode** — ATBOffice automatically picks the right one for you (edits your open windows when ATBOffice is running with MCP turned on, or handles files directly when it isn't).

---

## Step-by-Step Setup (3 Easy Steps)

You don't need to memorize commands or edit complicated settings from scratch — ATBOffice's built-in **MCP Console** generates the exact text to copy and paste.

### Step 1: Turn On the MCP Server in ATBOffice

1. Open ATBOffice and click **Tools → AI Assistant (MCP) Console…** (or click the small **MCP** indicator in the bottom-right corner of any window).
2. Click **Start MCP Server** in the top-right corner.
3. Check the top-left status line — once you see the blue dot and `Listening on http://127.0.0.1:7345/mcp`, the server is ready.

*(Tip: There are two optional checkboxes right below the status line.)*

- **Start automatically with ATBOffice** — tick this if you use AI assistants often and don't want to click **Start** every time you open the app.
- **Restrict to currently open documents only** — tick this for extra peace of mind. Your AI app will only be allowed to touch documents you already have open on screen, and cannot open, create, or overwrite any other files on your computer.

---

### Step 2: Connect Your AI App (Pick Method 1 or Method 2)

Most people should use **Method 1**. Only use **Method 2** if your AI app specifically asks for a local web URL.

#### Method 1: Standard App Setup *(Recommended — Works for Claude Desktop, Cursor, Antigravity & Claude Code)*

1. In the **AI Assistant (MCP) Console**, click the **Client Setup** tab.
2. In the **Client** dropdown, pick your AI app (for example, **Claude Desktop**).
3. Keep the first option selected: **Smart mode: edit the documents open on screen, or work on files directly when ATBOffice is not running**.
4. Click **Test Connection** at the bottom — confirm it says **`Connected. Tools available: 15`**.
5. Click **Copy** at the bottom-left.
6. Look at the line right above the text box — it tells you exactly which file to open (for example, on macOS for Claude Desktop: `~/Library/Application Support/Claude/claude_desktop_config.json`). Open that file in any text editor, paste the copied text inside, and save it.

![ATBOffice AI Assistant (MCP) Console showing Claude Desktop stdio client setup](images/mcp-console-client-claude.png)
*Follow the console top to bottom: confirm the blue `Listening on...` dot (1), select **Claude Desktop** and **Smart mode** (2), check **`Connected. Tools available: 15`** with **Test Connection** (3), then click **Copy** (4).*

For reference, here is what the copied text looks like on macOS:

```json
{
  "mcpServers": {
    "atboffice": {
      "command": "/Applications/ATBOffice.app/Contents/MacOS/atboffice_launcher",
      "args": [
        "--mcp"
      ]
    }
  }
}
```

And if you use **Claude Code**, you can add it with one line in your terminal:

```bash
claude mcp add --scope user atboffice -- /Applications/ATBOffice.app/Contents/MacOS/atboffice_launcher --mcp
```

> [!TIP]
> **Already have something in your config file?** Don't delete your other tools — just paste the `"atboffice": { ... }` block inside the existing `"mcpServers": { ... }` section (remember a comma `,` between entries). On **Windows**, the console fills in `atboffice.exe` automatically; on **Linux**, it fills in `atboffice`.

> [!IMPORTANT]
> **macOS executable path:** Clicking **Copy** in the console always fills in the right path automatically. If you ever type it by hand on macOS, always use `/Applications/ATBOffice.app/Contents/MacOS/atboffice_launcher` (the app's real `CFBundleExecutable`). Do **not** use `.../Contents/MacOS/ATBOffice` — on case-insensitive APFS, it resolves to the `../Resources/atboffice` data directory symlink and fails with `PermissionError: [Errno 13] Permission denied`.

---

#### Method 2: Local URL Setup (`Streamable HTTP`)

Use this option **only** if your AI app asks for an HTTP URL and token instead of a desktop app command.

1. Keep the MCP server running (from Step 1).
2. On the **Client Setup** tab, change the **Client** dropdown to **Streamable HTTP**.
3. Click **Copy** and paste the settings into your AI app's HTTP MCP configuration.
4. Click **Test Connection** to verify it reads **`Connected. Tools available: 15`**.

![ATBOffice AI Assistant (MCP) Console showing Streamable HTTP client setup](images/mcp-console-client-http.png)
*Choosing **Streamable HTTP** generates a local address (`http://127.0.0.1:7345/mcp`) and a one-time security token. Notice the reminder right above the box: **copy these settings again whenever you restart the MCP server**.*

For reference, the generated configuration looks like this:

```json
{
  "mcpServers": {
    "atboffice": {
      "type": "http",
      "url": "http://127.0.0.1:7345/mcp",
      "headers": {
        "Authorization": "Bearer <paste-token-from-ATBOffice>"
      }
    }
  }
}
```

Because ATBOffice creates a **brand-new security token every time the MCP server starts** for your safety, **Method 1** is much easier for everyday use (you never have to re-paste after restarting).

---

### Step 3: Restart Your AI App & Try Your First Request

1. **Fully quit and reopen** your AI app (so it reads the new configuration file).
2. Open any `.docx`, `.xlsx`, or `.pptx` file in ATBOffice.
3. Send a simple message in your AI app to test it out — try one of these:

- **Check the connection:** *"What documents do I currently have open in ATBOffice?"*
- **Edit a report live (Quire):** *"In my open report, color the 3rd paragraph red and add a summary table at the end."*
- **Convert files in the background:** *"Convert every `.docx` file in `/Users/me/Desktop/reports` to PDF."*

> [!TIP]
> Whenever you ask the AI to open, convert, or save a file that isn't already open, include the **full folder path** (for example, `/Users/me/Desktop/reports` on macOS or `C:\Users\me\Desktop\reports` on Windows), because your AI app may look in a different default folder than ATBOffice.

---

## How to Watch & Undo What the AI Does

You are always in control of what happens to your documents:

- **Bottom-right status bar** — glance at the corner of any ATBOffice window anytime:
  - `MCP is off` — turned off (click to open the console).
  - Running with port (e.g., `7345`) — on and waiting for your AI app.
  - `AI assistant connected` — your AI app is connected.
  - `AI assistant is editing` / `The AI assistant is running: <command>` — shows the exact action running right now.
- **Undo like normal** — don't like what the AI changed? Just press **`Ctrl+Z`** (or **`Cmd+Z`** on macOS) right inside the document.
- **Inside the MCP Console (3 tabs)**:
  - **Communication Log** — a plain list of every action your AI took, with time and result. Click **Load History** to check earlier sessions (even background ones), or click **Undo This Step** to roll back the AI's latest edit with one click.
  - **Client Setup** — come back here anytime to copy config snippets or click **Test Connection**.
  - **Open Documents** — see every document the AI can access and jump straight to its window (or open a background file on screen).

---

## Your Safety & Privacy

- **Off by default:** Nothing listens until you click **Start MCP Server**.
- **This computer only:** The server only accepts connections from your own machine (`127.0.0.1`) with a fresh random security token generated every time it starts — other computers on your Wi-Fi cannot connect.
- **Optional "open documents only" lock:** Tick **Restrict to currently open documents only** if you never want the AI opening, creating, or writing other files on disk.
- **No accidental overwrites or lost drafts:** The AI cannot close a document with unsaved edits or replace an existing file unless explicitly told to, and password-protected files stay password-protected when saved.
- **Private local log:** Action logs stay inside `~/.atboffice/logs/mcp-history.jsonl` (readable only by your account, capped at ~15 MB). Passwords and tokens are automatically scrubbed to `"***"`.
- **No ATBOffice cloud:** ATBOffice itself sends zero data to the internet. Keep in mind that text your AI assistant reads is sent to that AI provider under its own privacy policy.

---

## Common Questions & Quick Fixes

| Problem / Message | Simple Fix |
| :--- | :--- |
| `PermissionError: [Errno 13] Permission denied` on macOS | Your config points to `.../Contents/MacOS/ATBOffice` instead of the real launcher. Change `command` to `/Applications/ATBOffice.app/Contents/MacOS/atboffice_launcher` (or click **Copy** in **Client Setup**). |
| AI says it can't see my open window | Make sure you clicked **Start MCP Server** in ATBOffice *before* connecting, then fully restart or reconnect your AI app. |
| Streamable HTTP stopped working after restarting ATBOffice | The security token refreshes on every start. Click **Copy** again on the **Client Setup** tab and update your AI app — or switch to **Method 1** so you don't have to re-copy. |
| `The ATBOffice desktop MCP server is no longer reachable` | ATBOffice was closed (or MCP was stopped) mid-chat. For safety, the AI stops instead of editing behind your back. Start MCP again and reconnect your AI app. |
| `MCP did not start` / Port `7345` already in use | Another app is using port `7345`. Pick another number in the **Port** box (e.g., `7346`) and click **Start MCP Server** again. |
| `permission_denied` | **Restrict to currently open documents only** is turned on. Open the file in ATBOffice first, or untick that checkbox. |
| `file_exists` | The AI tried to overwrite an existing file. Ask it to use a new filename or explicitly confirm overwriting. |
| `password_required` | The file is locked with a password. Open and unlock it in ATBOffice first (or give the AI the password to pass to `open_document`). |
| `stale_revision` | You typed in the document at the same time as the AI. Simply ask the AI to re-read the document and try again. |
| `no_gui` on `show_document` | The AI is running in background-only mode with no window. Launch the ATBOffice desktop app and turn on MCP first. |
| `The MCP component is not installed` / `McpUnavailableError` | Only happens when running from Python source without the extra installed. Run `python -m pip install -e ".[mcp]"`. |
| Still stuck? | Run `atboffice --mcp --log-level DEBUG` in a terminal to see detailed error messages. |

---

## Advanced Reference *(For Power Users & Developers)*

Everything above is all you need for everyday use. This section lists technical details if you build scripts, automation pipelines, or custom MCP clients.

### Pure Headless Mode & CLI Alias

To guarantee an AI client never bridges to an open desktop window (for automated batch scripts), pass `--headless`:

```json
{
  "mcpServers": {
    "atboffice-headless": {
      "command": "/Applications/ATBOffice.app/Contents/MacOS/atboffice_launcher",
      "args": ["--mcp", "--headless"]
    }
  }
}
```

You can also run the `atboffice-mcp` CLI alias directly and pre-open files on startup:

```bash
atboffice-mcp report.docx financials.xlsx
```

### Tools, Resources & Command Discovery

Instead of loading 271 separate tool schemas into an AI model's context, ATBOffice exposes **15 generic tools** and **2 read-only resources**. An assistant discovers editor commands on demand:

```text
open_document / list_sessions  →  list_commands  →  describe_command  →  execute_command
```

Currently **271 Control-layer commands** are registered across the three editors (**Quire:** 94 · **Ledger:** 93 · **Lectern:** 84).

| Tool | Purpose |
| :--- | :--- |
| `list_sessions` | List all open documents (headless or windowed) with `session_id`, `kind`, `path`, `revision`, `dirty`, `has_window`, and undo/redo state. |
| `open_document` | Open a document from disk (with optional `password` and `read_only`). Returns the live session if already open in a window. |
| `create_document` | Create a blank `writer`, `spreadsheet`, or `presentation` document (optionally binding a save path or opening a window with `show=true`). |
| `show_document` | Attach a GUI window to an open headless session for live viewing and co-editing. |
| `read_document_overview` | Fetch a structural summary (headings/tables, sheets/used ranges, or slide titles/shapes) plus the current editor selection. |
| `save_document` | Save a document to its current path or a new path (preserving encryption and unmodeled OOXML parts). |
| `export_document` | Convert or export an open session to PDF, PNG pages/slides, or any supported format (`.docx`, `.rtf`, `.html`, `.md`, `.txt`, `.xlsx`, `.csv`, `.tsv`, `.xml`, `.pptx`) without modifying the open document. |
| `close_document` | Close a headless session (requires `discard=true` if unsaved; refuses to close windowed documents). |
| `list_commands` | List available command names, optionally filtered by `session_id` or `kind` (`writer`, `spreadsheet`, `presentation`). |
| `describe_command` | Return a command's description and parameter JSON Schema. |
| `execute_command` | Run any registered editor command (`origin="agent"`), with optional `expected_revision` optimistic concurrency check. |
| `undo` | Undo `steps` actions in the document's shared history. |
| `redo` | Redo `steps` actions in the document's shared history. |
| `history` | Inspect undo/redo stacks with each step's `origin` (`"ui"`, `"agent"`, or `"script"`). |
| `get_runtime_status` | Report runtime mode (`live_gui` or `headless`), version, redacted listener state, and active policy settings. |

| Read-Only Resource URI | Purpose |
| :--- | :--- |
| `atboffice://sessions` | Read-only JSON listing of open sessions. |
| `atboffice://session/{session_id}/overview` | Read-only JSON structural overview for one session. |

### Under the Hood Security Details

- **Runtime discovery file:** `~/.atboffice/mcp-runtime.json` (`0600` owner-only permissions; deleted automatically when the desktop MCP server stops).
- **Token verification:** Fresh 32-byte cryptographically random bearer token compared with constant-time `secrets.compare_digest`; unauthenticated requests receive `401 Unauthorized`.
- **Log redaction:** Keys matching `password`, `passcode`, `token`, `secret`, or `authorization` are scrubbed to `"***"`, and large base64 payloads are summarized by byte size.
