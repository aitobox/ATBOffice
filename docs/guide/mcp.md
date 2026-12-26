**English** | [简体中文](mcp.zh-CN.md)

# Working with AI assistants (MCP)

ATBOffice has a built-in server for the [Model Context Protocol](https://modelcontextprotocol.io)
(MCP). An assistant such as Claude Desktop, Claude Code, Cursor or Antigravity can
use it to create, read, edit, export and save documents, in two ways:

| | Live | Headless |
|---|---|---|
| Command | `atboffice --mcp` | `atboffice --mcp --headless` |
| Works on | the documents open in ATBOffice | files, with no window |
| You see | every change at once, and undo it with `Ctrl+Z` | the finished files |

`atboffice --mcp` chooses by itself: it joins the ATBOffice that is running if its
server is on, and works on files otherwise. If ATBOffice closes in the middle of a
conversation, the assistant gets an error and must reconnect. It never goes on
editing the same file behind your back.

The downloads for Windows, macOS and Linux contain everything needed. When you run
from source, install the extra first: `python -m pip install -e ".[mcp]"`. The Mac
App Store version has no MCP server, because that sandbox does not allow it.

## Set it up

1. Open **Tools > AI Assistant (MCP) Console**, or click the **MCP** field in the
   status bar.
2. Choose **Start MCP Server**. Tick **Start automatically with ATBOffice** to have
   it on every time. You can skip this step for headless use.
3. On the **Client Setup** tab pick your client and mode, then **Copy**, and paste
   the text where the tab says. **Test Connection** tries it out.
4. Restart the client, and ask it to list the documents open in ATBOffice.

The console fills in the right path for your computer. The settings look like this:

**Claude Desktop** (`claude_desktop_config.json`), **Cursor** (`~/.cursor/mcp.json`)
and **Antigravity** (`~/.gemini/antigravity/mcp_config.json`):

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

**Claude Code**:

```bash
claude mcp add --scope user atboffice -- /path/to/ATBOffice --mcp
```

A client that speaks Streamable HTTP can also connect to the running application
directly. Its token changes each time the server starts, so the command above is
the better choice where a client offers both.

## What to ask for

Live, with a report open in Quire:

> Colour the third paragraph red and add a table after it that sums up the figures.

Headless, with nothing open:

> Convert every .docx in ~/reports to PDF.

> Read budget.xlsx and make a five-slide deck of it as budget.pptx.

An assistant works with fifteen tools:

| Tools | What they do |
|---|---|
| `create_document`, `open_document`, `show_document` | start or open a document, show it in a window |
| `read_document_overview`, `list_sessions` | headings, sheets or slides, and the selection; what is open |
| `list_commands`, `describe_command`, `execute_command` | find and run the editing commands of Quire, Ledger and Lectern |
| `undo`, `redo`, `history` | move through a document's history |
| `save_document`, `export_document`, `close_document` | save, write another format, close |
| `get_runtime_status` | live or headless, and what you allow |

`export_document` writes PDF, PNG (one picture per page or slide) and every format
the editor saves: `.docx`, `.rtf`, `.html`, `.md`, `.txt`; `.xlsx`, `.csv`, `.tsv`,
`.xml`, `.html`; `.pptx`. The open document stays as it is.

Paths should be absolute: the assistant and ATBOffice may run in different folders.

## See and undo what an assistant did

The **MCP** field in the status bar shows whether the server is on, whether an
assistant is connected, and the command it is running.

The console's **Communication Log** tab lists every call: when, what, on which
document, how long it took and how it ended. You can filter it, look at one call in
detail, export the list, and **Load History** for earlier sessions, headless ones
included. **Undo This Step** takes back the latest thing an assistant did, as
`Ctrl+Z` in the document does.

## Security

- **Off until you turn it on.** Nothing listens before that.
- **This computer only.** The server accepts connections on `127.0.0.1` and nowhere
  else, and only with a token made anew each time it starts.
- **Your account only.** While the server runs, `~/.atboffice/mcp-runtime.json`
  tells `atboffice --mcp` where it is. Only your account can read that file, and it
  is deleted when the server stops.
- **Open documents only, if you like.** Tick **Restrict to currently open documents
  only** and an assistant cannot open, create or write any other file. The setting
  applies to the running application. A headless process has the same access to
  files as the client that starts it.
- **No file is lost by accident.** An assistant must say so explicitly to replace an
  existing file or to close a document with unsaved changes. A password-protected
  document stays protected when an assistant saves it.
- **The log stays here.** It is kept in `~/.atboffice/logs/mcp-history.jsonl`, where
  only your account can read it, and is limited to about 15 MB. Passwords and tokens
  are removed before anything is written; short pieces of document text are not.

ATBOffice sends nothing to the internet for this. What an assistant reads does go to
that assistant, and its provider's terms apply.

## Troubleshooting

| Problem | What to do |
|---|---|
| "MCP did not start" in the status bar | Another program uses the port. Choose another one in the console and start again. |
| "The ATBOffice desktop MCP server is no longer reachable" | Start the server in the console, then reconnect the MCP server in your client. |
| The assistant does not see your window | The client connected before ATBOffice was running. Reconnect it. |
| `permission_denied` | You restricted assistants to open documents. Open the document, or untick the setting. |
| `file_exists` | The assistant tried to replace a file. Let it choose another name, or tell it to overwrite. |
| Nothing helps | Run `atboffice --mcp --log-level DEBUG` in a terminal; messages go to standard error. |
