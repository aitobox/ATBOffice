#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
"""Capture document canvas screenshots using Microsoft Office 2010 COM automation.

Intended to run with Python 3.7+ that has pywin32 (win32com, win32gui, win32con,
win32process) and Pillow (PIL.ImageGrab) installed.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import pythoncom
import win32com.client
import win32con
import win32gui
import win32print
import win32process
import win32ui
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from show_files import editable_copy  # noqa: E402

APP_CLASSES = {
    "word": "OpusApp",
    "excel": "XLMAIN",
    "powerpoint": "PPTFrameClass",
}

CANVAS_CHILD_CLASSES = {
    "word": "_WwG",
    "excel": "EXCEL7",
    "powerpoint": "paneClassDC",
}

PROG_IDS = {
    "word": "Word.Application",
    "excel": "Excel.Application",
    "powerpoint": "PowerPoint.Application",
}

EXE_NAMES = {
    "word": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE",
}


def enable_dpi_awareness() -> None:
    """Enable per-monitor or system DPI awareness so screen rects match ImageGrab."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def get_dpi_scale() -> float:
    """Return primary monitor DPI scale factor relative to 96 DPI."""
    try:
        dc = win32gui.GetDC(0)
        logx = win32print.GetDeviceCaps(dc, win32con.LOGPIXELSX)
        win32gui.ReleaseDC(0, dc)
        if logx >= 96:
            return float(logx) / 96.0
    except Exception:
        pass
    return 1.0


def find_repo_root(start_path: Path | None = None) -> Path:
    p = (start_path or Path(__file__)).resolve()
    for parent in [p] + list(p.parents):
        if (parent / ".git").exists() or (parent / "pyproject.toml").exists():
            return parent
    return p.parents[2]


def load_supported_targets(
    repo_root: Path, app_filter: str | None = None, limit: int | None = None
) -> list[dict[str, Any]]:
    docs_root = repo_root / "tests" / "docs"
    exp_path = docs_root / "expectations.json"
    data = json.loads(exp_path.read_text(encoding="utf-8"))

    targets: list[dict[str, Any]] = []
    per_app_counts: dict[str, int] = {}

    for item in data:
        exp = item.get("expectations", {})
        if exp.get("expected_status") != "ok":
            continue
        app_name = item.get("app", "")
        if app_filter and app_name != app_filter:
            continue
        if limit is not None and limit > 0:
            cnt = per_app_counts.get(app_name, 0)
            if cnt >= limit:
                continue
            per_app_counts[app_name] = cnt + 1

        rel_path = item.get("path", "")
        file_name = item.get("file", "")
        fmt = item.get("format", "")
        if Path(rel_path).is_absolute():
            abs_path = Path(rel_path)
        elif (repo_root / rel_path).exists():
            abs_path = repo_root / rel_path
        elif (docs_root / rel_path).exists():
            abs_path = docs_root / rel_path
        else:
            abs_path = docs_root / app_name / fmt / file_name

        targets.append(
            {
                "file": file_name,
                "app": app_name,
                "format": fmt,
                "path": abs_path.resolve(),
            }
        )
    return targets


def load_targets_from_json(
    targets_json: Path,
    repo_root: Path,
    app_filter: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    data = json.loads(targets_json.read_text(encoding="utf-8"))
    targets: list[dict[str, Any]] = []
    per_app_counts: dict[str, int] = {}

    for item in data:
        app_name = item.get("app", "")
        if app_filter and app_name != app_filter:
            continue
        if limit is not None and limit > 0:
            cnt = per_app_counts.get(app_name, 0)
            if cnt >= limit:
                continue
            per_app_counts[app_name] = cnt + 1

        raw_path = Path(item.get("path", ""))
        abs_path = raw_path if raw_path.is_absolute() else (repo_root / raw_path)
        targets.append(
            {
                "file": item.get("file", abs_path.name),
                "app": app_name,
                "format": item.get("format", abs_path.suffix.lstrip(".").lower()),
                "path": abs_path.resolve(),
            }
        )
    return targets


def _list_pids_by_exe(exe_name: str) -> list[int]:
    """Return running PIDs matching exe_name using tasklist."""
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/FO", "CSV", "/NH"],
            stderr=subprocess.DEVNULL,
        ).decode("mbcs", errors="replace")
    except Exception:
        return []
    pids: list[int] = []
    for line in out.splitlines():
        line = line.strip()
        if not line or "INFO:" in line:
            continue
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() == exe_name.lower():
            try:
                pids.append(int(parts[1]))
            except ValueError:
                pass
    return pids


def _kill_pids(pids: list[int]) -> None:
    for pid in pids:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
        except Exception:
            pass


def _find_main_hwnd(app_name: str, app_obj: Any, target_pids: list[int]) -> int | None:
    """Locate the main Office application HWND."""
    if app_name == "excel":
        try:
            hwnd = int(app_obj.Hwnd)
            if hwnd and win32gui.IsWindow(hwnd):
                return hwnd
        except Exception:
            pass

    target_cls = APP_CLASSES.get(app_name, "")
    found: list[int] = []

    def _cb(hwnd: int, _extra: Any) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        cls = win32gui.GetClassName(hwnd)
        if target_cls and cls != target_cls:
            return True
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if not target_pids or pid in target_pids:
            found.append(hwnd)
        return True

    win32gui.EnumWindows(_cb, None)
    return found[0] if found else None


def _position_window(hwnd: int, width: int, height: int) -> None:
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.MoveWindow(hwnd, 0, 0, width, height, True)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
    except Exception:
        pass


def _find_canvas_hwnd(main_hwnd: int, app_name: str) -> int:
    """Find the largest visible child window matching the app's document canvas class."""
    target_cls = CANVAS_CHILD_CLASSES.get(app_name, "")
    candidates: list[tuple[int, int]] = []

    def _child_cb(hwnd: int, _extra: Any) -> bool:
        if not win32gui.IsWindowVisible(hwnd):
            return True
        cls = win32gui.GetClassName(hwnd)
        if cls == target_cls:
            rect = win32gui.GetClientRect(hwnd)
            area = max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1])
            if area > 10000:
                candidates.append((area, hwnd))
        return True

    try:
        win32gui.EnumChildWindows(main_hwnd, _child_cb, None)
    except Exception:
        pass

    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return candidates[0][1]
    return main_hwnd


def _capture_hwnd_printwindow(hwnd: int) -> Image.Image:
    """Capture a window's client area via Win32 PrintWindow (works even if desktop is locked)."""
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    w = right - left
    h = bottom - top
    if w <= 10 or h <= 10:
        raise RuntimeError(f"Invalid client rect {(left, top, right, bottom)}")

    # Force a repaint before capture
    try:
        win32gui.RedrawWindow(
            hwnd,
            None,
            None,
            win32con.RDW_INVALIDATE | win32con.RDW_UPDATENOW | win32con.RDW_ALLCHILDREN,
        )
    except Exception:
        pass

    hdc_w = win32gui.GetDC(hwnd)
    if not hdc_w:
        raise RuntimeError(f"GetDC failed for hwnd {hwnd}")
    mfc_dc = None
    save_dc = None
    bmp = None
    try:
        mfc_dc = win32ui.CreateDCFromHandle(hdc_w)
        save_dc = mfc_dc.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(mfc_dc, w, h)
        save_dc.SelectObject(bmp)

        # Try PW_CLIENTONLY | PW_RENDERFULLCONTENT (3), then PW_RENDERFULLCONTENT (2), then 0
        res = 0
        for flag in (3, 2, 0):
            res = ctypes.windll.user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), flag)
            if res:
                break
        if not res:
            # Fallback to BitBlt from window client DC
            save_dc.BitBlt((0, 0), (w, h), mfc_dc, (0, 0), win32con.SRCCOPY)

        bmpinfo = bmp.GetInfo()
        bmpstr = bmp.GetBitmapBits(True)
        img = Image.frombuffer(
            "RGB",
            (bmpinfo["bmWidth"], bmpinfo["bmHeight"]),
            bmpstr,
            "raw",
            "BGRX",
            0,
            1,
        )
        return img.copy()
    finally:
        if bmp is not None:
            try:
                win32gui.DeleteObject(bmp.GetHandle())
            except Exception:
                pass
        if save_dc is not None:
            try:
                save_dc.DeleteDC()
            except Exception:
                pass
        if mfc_dc is not None:
            try:
                mfc_dc.DeleteDC()
            except Exception:
                pass
        win32gui.ReleaseDC(hwnd, hdc_w)


class ModalDialogWatchdog:
    """Background watcher that dismisses unexpected Office modal dialogs during batch capture."""

    DIALOG_CLASSES = ("#32770", "NUIDialog")

    def __init__(self, pids: list[int]) -> None:
        self._pids = set(pids)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.warnings: list[str] = []

    def update_pids(self, pids: list[int]) -> None:
        self._pids = set(pids)

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._scan_once()
            except Exception:
                pass
            self._stop.wait(0.35)

    def _scan_once(self) -> None:
        if not self._pids:
            return

        def _cb(hwnd: int, _extra: Any) -> bool:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid not in self._pids:
                return True
            cls = win32gui.GetClassName(hwnd)
            if cls in self.DIALOG_CLASSES or cls.startswith("bosa_sdm_"):
                title = win32gui.GetWindowText(hwnd) or cls
                self.warnings.append(f"Dismissed dialog: {title} ({cls})")
                try:
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                except Exception:
                    pass
                try:
                    win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, win32con.VK_ESCAPE, 0)
                    win32gui.PostMessage(hwnd, win32con.WM_KEYUP, win32con.VK_ESCAPE, 0)
                except Exception:
                    pass
            return True

        win32gui.EnumWindows(_cb, None)


def _launch_office_app(app_name: str) -> tuple[Any, list[int]]:
    """Launch an isolated Office COM server instance and return (app_obj, new_pids)."""
    exe = EXE_NAMES[app_name]
    before = set(_list_pids_by_exe(exe))
    app_obj = win32com.client.DispatchEx(PROG_IDS[app_name])
    after = set(_list_pids_by_exe(exe))
    new_pids = sorted(after - before)
    if not new_pids:
        new_pids = sorted(after)

    if app_name == "word":
        app_obj.Visible = True
        app_obj.DisplayAlerts = 0  # wdAlertsNone
        try:
            app_obj.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
        except Exception:
            pass
        try:
            app_obj.Options.SaveNormalPrompt = False
        except Exception:
            pass
    elif app_name == "excel":
        app_obj.Visible = True
        app_obj.DisplayAlerts = False
        try:
            app_obj.EnableEvents = False
            app_obj.AskToUpdateLinks = False
            app_obj.AutomationSecurity = 3
        except Exception:
            pass
    elif app_name == "powerpoint":
        app_obj.Visible = 1  # msoTrue
        app_obj.DisplayAlerts = 1  # ppAlertsNone
        try:
            app_obj.AutomationSecurity = 3
        except Exception:
            pass

    return app_obj, new_pids


def _quit_office_app(app_name: str, app_obj: Any, pids: list[int]) -> None:
    if app_obj is not None:
        try:
            if app_name == "word":
                app_obj.Quit(SaveChanges=0)
            else:
                app_obj.Quit()
        except Exception:
            pass
    time.sleep(0.6)
    remaining = [p for p in pids if p in _list_pids_by_exe(EXE_NAMES[app_name])]
    if remaining:
        _kill_pids(remaining)


def _open_and_configure(app_name: str, app_obj: Any, file_path: Path) -> Any:
    """Open document read-only and configure clean view for canvas capture."""
    abs_str = str(file_path)
    if app_name == "word":
        doc = app_obj.Documents.Open(
            abs_str,
            ConfirmConversions=False,
            ReadOnly=True,
            AddToRecentFiles=False,
            Visible=True,
            OpenAndRepair=False,
            NoEncodingDialog=True,
        )
        try:
            win = app_obj.ActiveWindow
            win.View.Type = 3  # wdPrintView
            win.DisplayRulers = False
            win.View.Zoom.PageColumns = 1
            win.View.Zoom.Percentage = 100
            win.ActivePane.View.ShowAll = False
        except Exception:
            pass
        return doc

    if app_name == "excel":
        wb = app_obj.Workbooks.Open(
            abs_str,
            UpdateLinks=0,
            ReadOnly=True,
            IgnoreReadOnlyRecommended=True,
            CorruptLoad=0,
        )
        try:
            app_obj.ActiveWindow.Zoom = 100
        except Exception:
            pass
        return wb

    if app_name == "powerpoint":
        pres = app_obj.Presentations.Open(
            abs_str,
            ReadOnly=1,
            Untitled=0,
            WithWindow=1,
        )
        try:
            win = app_obj.ActiveWindow
            win.ViewType = 1  # ppViewNormal
            win.View.GotoSlide(1)
        except Exception:
            pass
        return pres

    raise ValueError(f"Unsupported app: {app_name}")


def _configure_after_resize(app_name: str, app_obj: Any) -> None:
    """Re-apply zoom/fit settings after resizing the Office main window."""
    try:
        if app_name == "word":
            win = app_obj.ActiveWindow
            win.View.Type = 3  # wdPrintView
            win.DisplayRulers = False
            win.View.Zoom.PageColumns = 1
            win.View.Zoom.Percentage = 100
            win.ActivePane.View.ShowAll = False
            win.ActivePane.VerticalPercentScrolled = 0
            win.ActivePane.HorizontalPercentScrolled = 0
        elif app_name == "excel":
            app_obj.ActiveWindow.Zoom = 100
        elif app_name == "powerpoint":
            win = app_obj.ActiveWindow
            win.ViewType = 1  # ppViewSlide
            win.View.GotoSlide(1)
            win.View.ZoomToFit = -1
    except Exception:
        pass


def _close_document(app_name: str, doc_obj: Any) -> None:
    if doc_obj is None:
        return
    try:
        if app_name == "word":
            doc_obj.Close(SaveChanges=0)
        elif app_name == "excel":
            doc_obj.Close(SaveChanges=False)
        elif app_name == "powerpoint":
            doc_obj.Close()
    except Exception:
        pass


def capture_app_batch(
    app_name: str,
    targets: list[dict[str, Any]],
    out_dir: Path,
    width: int,
    height: int,
    wait_sec: float,
    dpi_scale: float = 1.0,
    skip_existing: bool = False,
) -> list[dict[str, Any]]:
    """Capture all targets for a single Office application."""
    results: list[dict[str, Any]] = []
    app_out = out_dir / app_name
    app_out.mkdir(parents=True, exist_ok=True)
    phys_w = int(round(width * dpi_scale))
    phys_h = int(round(height * dpi_scale))

    pending_targets: list[dict[str, Any]] = []
    for t in targets:
        fname = t["file"]
        out_png = app_out / f"{fname}.png"
        if skip_existing and out_png.is_file() and out_png.stat().st_size > 0:
            try:
                with Image.open(str(out_png)) as im:
                    w, h = im.size
                print(f"[{app_name}] {fname} ... SKIPPED (existing {w}x{h})")
                results.append(
                    {
                        "file": fname,
                        "app": app_name,
                        "status": "captured",
                        "screenshot_path": str(out_png),
                        "width": w,
                        "height": h,
                        "error": None,
                        "dialog_warning": None,
                        "region": "canvas",
                    }
                )
                continue
            except Exception:
                pass
        pending_targets.append(t)

    if not pending_targets:
        return results

    app_obj = None
    pids: list[int] = []
    watchdog = ModalDialogWatchdog([])
    watchdog.start()
    tmp_dir = Path(tempfile.mkdtemp(prefix="office_capture_"))

    try:
        app_obj, pids = _launch_office_app(app_name)
        watchdog.update_pids(pids)
        time.sleep(0.8)
        main_hwnd = _find_main_hwnd(app_name, app_obj, pids)
        if main_hwnd:
            _position_window(main_hwnd, phys_w, phys_h)
            time.sleep(0.3)

        for idx, t in enumerate(pending_targets, start=1):
            fname = t["file"]
            fpath = t["path"]
            out_png = app_out / f"{fname}.png"
            print(f"[{app_name} {idx}/{len(pending_targets)}] {fname} ...", end=" ", flush=True)

            if not fpath.exists():
                print("MISSING")
                results.append(
                    {
                        "file": fname,
                        "app": app_name,
                        "status": "missing_file",
                        "screenshot_path": None,
                        "width": 0,
                        "height": 0,
                        "error": f"File not found: {fpath}",
                        "dialog_warning": None,
                        "region": "canvas",
                    }
                )
                continue

            watchdog.warnings.clear()
            doc_obj = None
            try:
                doc_obj = _open_and_configure(app_name, app_obj, editable_copy(fpath, tmp_dir))
                main_hwnd = _find_main_hwnd(app_name, app_obj, pids)
                if main_hwnd:
                    _position_window(main_hwnd, phys_w, phys_h)
                _configure_after_resize(app_name, app_obj)
                time.sleep(wait_sec)

                if not main_hwnd:
                    raise RuntimeError(f"Could not locate {app_name} main window HWND")

                canvas_hwnd = _find_canvas_hwnd(main_hwnd, app_name)
                if app_name == "powerpoint" and canvas_hwnd == main_hwnd:
                    raise RuntimeError("PowerPoint shows no document window")
                img = _capture_hwnd_printwindow(canvas_hwnd)
                if dpi_scale > 1.01:
                    norm_w = max(1, int(round(img.width / dpi_scale)))
                    norm_h = max(1, int(round(img.height / dpi_scale)))
                    img = img.resize((norm_w, norm_h), Image.LANCZOS)
                img.save(str(out_png), "PNG")
                warn_str = "; ".join(watchdog.warnings) if watchdog.warnings else None
                status = "dialog_warning" if warn_str else "captured"
                print(f"{status} ({img.width}x{img.height})")
                results.append(
                    {
                        "file": fname,
                        "app": app_name,
                        "status": status,
                        "screenshot_path": str(out_png),
                        "width": img.width,
                        "height": img.height,
                        "error": None,
                        "dialog_warning": warn_str,
                        "region": "canvas",
                    }
                )
            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
                print(f"ERROR ({err_msg[:80]})")
                warn_str = "; ".join(watchdog.warnings) if watchdog.warnings else None
                results.append(
                    {
                        "file": fname,
                        "app": app_name,
                        "status": "exception",
                        "screenshot_path": None,
                        "width": 0,
                        "height": 0,
                        "error": err_msg,
                        "dialog_warning": warn_str,
                        "region": "canvas",
                    }
                )
                # Restart Office COM server if RPC died or window vanished
                try:
                    _close_document(app_name, doc_obj)
                    doc_obj = None
                except Exception:
                    pass
                cur_hwnd = _find_main_hwnd(app_name, app_obj, pids)
                if not cur_hwnd:
                    _quit_office_app(app_name, app_obj, pids)
                    app_obj, pids = _launch_office_app(app_name)
                    watchdog.update_pids(pids)
                    time.sleep(0.8)
                    mh = _find_main_hwnd(app_name, app_obj, pids)
                    if mh:
                        _position_window(mh, phys_w, phys_h)
            finally:
                _close_document(app_name, doc_obj)
                time.sleep(0.15)
    finally:
        watchdog.stop()
        _quit_office_app(app_name, app_obj, pids)
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return results


def merge_manifest(out_dir: Path, new_entries: list[dict[str, Any]]) -> Path:
    manifest_path = out_dir / "capture_manifest.json"
    existing: list[dict[str, Any]] = []
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = loaded
        except Exception:
            existing = []

    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for item in existing:
        by_key[(item.get("app", ""), item.get("file", ""))] = item
    for item in new_entries:
        by_key[(item.get("app", ""), item.get("file", ""))] = item

    merged = sorted(by_key.values(), key=lambda x: (x.get("app", ""), x.get("file", "")))
    manifest_path.write_text(json.dumps(merged, indent=2), encoding="utf-8")
    return manifest_path


def main() -> int:
    enable_dpi_awareness()
    pythoncom.CoInitialize()
    try:
        parser = argparse.ArgumentParser(
            description="Capture document canvas snapshots from MS Office 2010"
        )
        parser.add_argument(
            "--app", choices=["word", "excel", "powerpoint"], default=None, help="Filter by app"
        )
        parser.add_argument(
            "--limit", type=int, default=None, help="Max documents per app (for pilot tests)"
        )
        parser.add_argument(
            "--out",
            default=None,
            help="Output directory (default: screenshots/msoffice2010_audit/msoffice)",
        )
        parser.add_argument("--width", type=int, default=1440, help="Office window width")
        parser.add_argument("--height", type=int, default=900, help="Office window height")
        parser.add_argument(
            "--wait", type=float, default=1.5, help="Render settle delay in seconds"
        )
        parser.add_argument(
            "--targets-json",
            default=None,
            help="Optional JSON file containing target dicts [{file, app, format, path}]",
        )
        parser.add_argument(
            "--skip-existing",
            action="store_true",
            help="Skip targets whose output PNG already exists",
        )
        parser.add_argument(
            "--reset-manifest",
            action="store_true",
            help="Overwrite existing capture_manifest.json instead of merging",
        )
        args = parser.parse_args()

        repo_root = find_repo_root(Path(__file__))
        out_dir = (
            Path(args.out).resolve()
            if args.out
            else (repo_root / "screenshots" / "msoffice2010_audit" / "msoffice")
        )
        out_dir.mkdir(parents=True, exist_ok=True)

        dpi_scale = get_dpi_scale()
        if args.targets_json:
            targets = load_targets_from_json(
                Path(args.targets_json).resolve(),
                repo_root,
                app_filter=args.app,
                limit=args.limit,
            )
        else:
            targets = load_supported_targets(repo_root, app_filter=args.app, limit=args.limit)
        print(
            f"MS Office 2010 Capture: {len(targets)} target(s) -> {out_dir} "
            f"(logical={args.width}x{args.height}, dpi_scale={dpi_scale:.2f})"
        )

        all_results: list[dict[str, Any]] = []
        apps = [args.app] if args.app else ["word", "excel", "powerpoint"]
        for app_name in apps:
            app_targets = [t for t in targets if t["app"] == app_name]
            if not app_targets:
                continue
            res = capture_app_batch(
                app_name=app_name,
                targets=app_targets,
                out_dir=out_dir,
                width=args.width,
                height=args.height,
                wait_sec=args.wait,
                dpi_scale=dpi_scale,
                skip_existing=args.skip_existing,
            )
            all_results.extend(res)

        if args.reset_manifest:
            manifest_path = out_dir / "capture_manifest.json"
            manifest_path.write_text(json.dumps(all_results, indent=2), encoding="utf-8")
        else:
            manifest_path = merge_manifest(out_dir, all_results)

        ok = sum(1 for r in all_results if r["status"] in ("captured", "dialog_warning"))
        print(f"Done: {ok}/{len(all_results)} captured. Manifest: {manifest_path}")
        return 0
    finally:
        pythoncom.CoUninitialize()


if __name__ == "__main__":
    sys.exit(main())
