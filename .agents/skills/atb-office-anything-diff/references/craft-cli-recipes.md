# `craft-anything-cli`, Dual-Python & Windows Recipes

## 1. Dual-Python Split (Never Mix!)
Configure local paths via environment variables (or rely on auto-detection in `scripts/office_diff/office_craft_diff.py`):

| Env Var / Role | Default / Example | Installed Capabilities |
|---|---|---|
| `ATB_PY` | `$env:ATB_PY` (defaults to `sys.executable`, e.g. `<conda-env>\ATBOffice\python.exe`) | PySide6 6.12.1, `atboffice`, `lxml`, `pytest`, `ruff` (NO `PIL`, `numpy`, `win32com`, `yaml`) |
| `BASE_PY` | `$env:BASE_PY` (auto-detects conda base `python.exe` or `PATH`) | `win32com.client`, `win32gui`, `win32process`, `PIL`, `numpy` |
| `CRAFT_CLI` | `$env:CRAFT_CLI` (auto-detects `craft-anything-cli` on `PATH`) | Standalone CLI v0.7.0 |
| `OFFICE_DIR` | `$env:OFFICE_DIR` (defaults to `C:\Program Files (x86)\Microsoft Office\Office14`) | `WINWORD.EXE`, `EXCEL.EXE`, `POWERPNT.EXE` |

## 2. Verified `craft-anything-cli` Commands (v0.7.0)
```powershell
$CRAFT = if ($env:CRAFT_CLI) { $env:CRAFT_CLI } else { "craft-anything-cli.exe" }
$ATB_PY = if ($env:ATB_PY) { $env:ATB_PY } else { "python" }
$CANY = "screenshots\excel_craft_diff\excel_diff.cany"

# 1. Live full-window screenshot + UIA tree (launch ATBOffice via python -m atboffice <arg>)
& $CRAFT --clean-room --allow-run --output-format json native-window-capture `
  --program $ATB_PY --args '["-m","atboffice","ledger","C:\path\to\file.xlsx"]' `
  --output "screenshots\excel_craft_diff\ui\ledger_ribbon.png" `
  --ui-tree "screenshots\excel_craft_diff\ui\ledger_ribbon.uia.json" `
  --wait-secs 12

# 2. Read live UIA accessibility tree for a spawned PID
& $CRAFT --clean-room --allow-run --output-format json runtime-ui-read `
  --pid <PID> --accessibility --max-nodes 1500

# 3. Record live tab/menu walkthrough (NO --output flag; use --duration-ms and save stdout)
& $CRAFT --clean-room --allow-run --output-format json runtime-ui-walkthrough-record `
  --pid <PID> --duration-ms 30000 --max-nodes 1500 `
  --steps '[{"action":"press","element":"Insert"}]' > "screenshots\excel_craft_diff\ui\walkthrough.json"

# 4. Archive diff — MUST OMIT --clean-room (v0.7.0 rejects clean-room archive compare!)
& $CRAFT --output-format json core-archives-compare `
  --left "source.xlsx" --right "roundtripped.xlsx" --max-rows 100

# 5. Native pixel + SSIM perceptual compare (pass JSON via stdin `--json -` in PowerShell 5.1)
'{"before":{"path":"C:\\a.png"},"after":{"path":"C:\\b.png"},"common_area":true,"tolerance":8}' | `
  & $CRAFT --clean-room --output-format json web-pixels-compare --json -

# 6. .cany project brief & multi-round ledger commands (brief uses --purpose and --question)
& $CRAFT --clean-room --output-format json --project $CANY `
  core-brief-write --purpose "<goal>" --question "<verdict & key metrics>"

'{"statement":"<settled finding>","confidence":"derived","evidence_ids":["ev_..."]}' | `
  & $CRAFT --clean-room --output-format json --project $CANY core-finding-record --json -

'{"question":"<open gap>","domain":"parity","severity":"high","probes":["<how to verify>"]}' | `
  & $CRAFT --clean-room --output-format json --project $CANY core-unknown-add --json -

'{"text":"<round status and next focus>"}' | `
  & $CRAFT --clean-room --output-format json --project $CANY core-handoff-write --json -

& $CRAFT --clean-room --output-format json --project $CANY `
  core-evidence-export --path "D:\abs\path\round_R1_evidence.json" --overwrite

& $CRAFT --clean-room --output-format json core-evidence-exports-compare `
  --older-bundle "D:\abs\path\round_R1_evidence.json" `
  --newer-bundle "D:\abs\path\round_R2_evidence.json"
```

## 3. Windows PowerShell 5.1 & Settings Rules
- Do **not** use `&&` or `||` — chain with `;` and check `$LASTEXITCODE`.
- Set `$env:PYTHONIOENCODING = "utf-8"` when reading or printing CJK filenames.
- Pipe JSON payloads to `craft-anything-cli` via stdin (`--json -`) to prevent PowerShell 5.1 double-quote stripping.
- Toggle ATBOffice UI mode via `QSettings("ATBOffice", "ATBOffice")` / `"theme/ui_style"` (`"ribbon"` / `"classic"`) and restore the original value in `finally`.
- Kill **only** PIDs spawned by your run: `taskkill /F /T /PID <pid>`. Never run `taskkill /IM EXCEL.EXE` (or `WINWORD.EXE`/`POWERPNT.EXE`).
- Launch ATBOffice via `ATB_PY -m atboffice quire|ledger|lectern` (not `.exe` shims) so `proc.pid` targets the real Qt process.

## 4. Interactive CRUD Worker Split & Canvas Capture
- **ATBOffice Qt GUI worker** (`scripts/office_diff/crud_atb_worker.py`) runs under **`ATB_PY`** (PySide6 `QTest` + `QPixmap.copy(QRect)` crops; NO `PIL`/`numpy`/`win32com`). Default `offscreen`; pass `--visible` to observe interactively.
- **Office 2010 COM worker** (`scripts/office_diff/crud_office_worker.py`) runs under **`BASE_PY`** (`win32com` + `PIL`). Uses `_find_canvas_hwnd` (falling back to `_find_main_hwnd`) + `_capture_hwnd_printwindow` to avoid Ribbon chrome skewing SSIM.
- **Asset URL helper** (`scripts/office_diff/asset_links.py`) is pure stdlib — safe under both `ATB_PY` and `BASE_PY`.
- **Paired edit-mode audit workers**:
  - `scripts/office_diff/edit_mode_office_worker.py` runs under **`BASE_PY`** (`win32com` + `win32gui` + `PIL`). Runs first to provide canvas `(w, h)` and also composes 2×2 4-panel PNGs via `--compose-4panel`. Excel uses `VK_F2` to enter edit mode, `PrintWindow` to capture, and `VK_ESCAPE` + COM ready polling to exit safely.
  - `scripts/office_diff/edit_mode_atb_worker.py` runs under **`ATB_PY`** (PySide6 `QTest` strict real-click mode; NO silent fallback to `start_text_editing()`; Qt `QImage`/`QPainter` renders 1×2 2-panel sheets in `--skip-ms-live`).
