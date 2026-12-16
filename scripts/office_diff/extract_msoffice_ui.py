#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E402, E501
"""Extract live Microsoft Office 2010 Ribbon, contextual tabs, Backstage, status bar, and screenshots."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pythoncom
import win32gui
from PIL import Image

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parent.parent
if str(THIS_DIR) not in sys.path:
    sys.path.insert(0, str(THIS_DIR))

from capture_msoffice import (
    ModalDialogWatchdog,
    _capture_hwnd_printwindow,
    _find_main_hwnd,
    _launch_office_app,
    _position_window,
    _quit_office_app,
    enable_dpi_awareness,
)

UIA_PS1 = Path(__file__).resolve().parent / "uia_dump_office.ps1"


def _create_fixture_png(tmp_dir: Path) -> Path:
    path = tmp_dir / "fixture_sample.png"
    img = Image.new("RGB", (120, 80), color=(68, 114, 196))
    img.save(path, "PNG")
    return path


def _run_uia_ps1(
    hwnd: int,
    mode: str,
    out_json: Path,
    tab_name: str = "",
    dropdown_names: list[str] | None = None,
    skip_tab_names: set[str] | None = None,
) -> dict[str, Any]:
    cmd = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(UIA_PS1),
        "-Hwnd",
        str(hwnd),
        "-Mode",
        mode,
        "-OutJson",
        str(out_json),
    ]
    if tab_name:
        cmd.extend(["-TabName", tab_name])
    if dropdown_names:
        cmd.extend(["-DropdownNamesCsv", ",".join(dropdown_names)])
    if skip_tab_names:
        cmd.extend(["-SkipTabNamesCsv", ",".join(sorted(skip_tab_names))])

    proc = subprocess.run(
        cmd, capture_output=True, text=True, timeout=90, encoding="utf-8", errors="replace"
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"uia_dump_office.ps1 failed ({mode}, rc={proc.returncode}): {proc.stderr.strip()} {proc.stdout.strip()}"
        )
    if not out_json.is_file():
        raise RuntimeError(f"UIA output file missing: {out_json}")
    return json.loads(out_json.read_text(encoding="utf-8-sig"))


def _activate_hwnd(hwnd: int, width: int, height: int) -> None:
    _position_window(hwnd, width, height)
    try:
        win32gui.SetForegroundWindow(hwnd)
    except Exception:
        pass
    time.sleep(0.45)


def _capture_screen(hwnd: int, out_path: Path) -> str:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    time.sleep(0.35)
    img = _capture_hwnd_printwindow(hwnd)
    img.save(out_path, "PNG")
    return out_path.name


def _select_tab_and_capture(
    hwnd: int,
    tmp_dir: Path,
    tab_candidates: list[str],
    out_path: Path,
) -> str | None:
    for cand in tab_candidates:
        probe = tmp_dir / f"_select_{out_path.stem}.json"
        try:
            _run_uia_ps1(hwnd, "active_tab", probe, tab_name=cand)
            return _capture_screen(hwnd, out_path)
        except Exception:
            continue
    return None


def _extract_contextual_tabs(
    hwnd: int,
    tmp_dir: Path,
    label: str,
    standard_tab_names: set[str],
) -> list[dict[str, Any]]:
    data = _run_uia_ps1(
        hwnd,
        "tabs",
        tmp_dir / f"_ctx_{label}.json",
        skip_tab_names=standard_tab_names,
    )
    ctx_tabs: list[dict[str, Any]] = []
    for t in data.get("tabs", []):
        name = str(t.get("name", ""))
        parent_name = str(t.get("parent_name", ""))
        if name:
            ctx_tabs.append(
                {
                    "context_label": parent_name or label,
                    "tab_name": name,
                    "access_key": t.get("access_key", ""),
                    "groups": t.get("groups", []),
                }
            )
    return ctx_tabs


def _extract_word(tmp_dir: Path, shots_dir: Path, fixture_png: Path) -> dict[str, Any]:
    app, pids = _launch_office_app("word")
    watchdog = ModalDialogWatchdog(pids)
    watchdog.start()
    doc = None
    try:
        doc = app.Documents.Add()
        hwnd = _find_main_hwnd("word", app, pids)
        if not hwnd:
            raise RuntimeError("Could not find WINWORD.EXE main HWND")
        _activate_hwnd(hwnd, 1600, 900)

        base_tabs = _run_uia_ps1(hwnd, "tabs", tmp_dir / "word_tabs.json")
        std_names = {str(t.get("name", "")) for t in base_tabs.get("tabs", [])}
        backstage = _run_uia_ps1(hwnd, "backstage", tmp_dir / "word_backstage.json")
        chrome = _run_uia_ps1(hwnd, "status_and_chrome", tmp_dir / "word_chrome.json")

        dropdowns: list[dict[str, Any]] = []
        _run_uia_ps1(hwnd, "active_tab", tmp_dir / "word_sel_home.json", tab_name="开始")
        dd_home = _run_uia_ps1(
            hwnd,
            "dropdown",
            tmp_dir / "word_dd_home.json",
            dropdown_names=["粘贴", "Paste", "边框", "Borders"],
        )
        dropdowns.extend(dd_home.get("dropdowns", []))

        _run_uia_ps1(hwnd, "active_tab", tmp_dir / "word_sel_ins.json", tab_name="插入")
        dd_ins = _run_uia_ps1(
            hwnd,
            "dropdown",
            tmp_dir / "word_dd_ins.json",
            dropdown_names=["表格", "Table", "形状", "Shapes"],
        )
        dropdowns.extend(dd_ins.get("dropdowns", []))

        contextual: list[dict[str, Any]] = []
        # 1. Table Tools
        try:
            tbl = doc.Tables.Add(doc.Range(0, 0), 2, 2)
            tbl.Select()
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "word_table", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"word_table_ctx: {exc}")

        # 2. Picture Tools
        try:
            doc.Range(doc.Content.End - 1, doc.Content.End - 1).Select()
            pic = doc.InlineShapes.AddPicture(str(fixture_png))
            pic.Select()
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "word_picture", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"word_picture_ctx: {exc}")

        # 3. Drawing Tools
        try:
            shp = doc.Shapes.AddShape(1, 100, 140, 120, 60)
            shp.Select()
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "word_drawing", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"word_drawing_ctx: {exc}")

        # 4. Header & Footer Tools
        try:
            doc.Range(0, 0).Select()
            app.ActiveWindow.ActivePane.View.SeekView = 9  # wdSeekCurrentPageHeader
            time.sleep(0.4)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "word_hf", std_names))
            app.ActiveWindow.ActivePane.View.SeekView = 0
        except Exception as exc:
            watchdog.warnings.append(f"word_hf_ctx: {exc}")

        # Screenshots at 1280x800
        _activate_hwnd(hwnd, 1280, 800)
        shots: list[str] = []
        for slug, cands in [
            ("home", ["开始", "Home"]),
            ("insert", ["插入", "Insert"]),
            ("layout", ["页面布局", "Page Layout"]),
            ("references", ["引用", "References"]),
            ("review", ["审阅", "Review"]),
            ("view", ["视图", "View"]),
        ]:
            s = _select_tab_and_capture(
                hwnd, tmp_dir, cands, shots_dir / f"word_{slug}_1280x800.png"
            )
            if s:
                shots.append(s)

        return {
            "app": "word",
            "exe": "WINWORD.EXE",
            "window_title": base_tabs.get("window_title", ""),
            "qat": base_tabs.get("qat", []),
            "tabs": base_tabs.get("tabs", []),
            "contextual": contextual,
            "dropdowns": dropdowns,
            "backstage": backstage.get("items", []),
            "status_bar": chrome.get("status_bar", []),
            "chrome_panes": chrome.get("chrome_panes", []),
            "screenshots": shots,
            "warnings": watchdog.warnings,
        }
    finally:
        watchdog.stop()
        if doc is not None:
            try:
                doc.Close(SaveChanges=0)
            except Exception:
                pass
        _quit_office_app("word", app, pids)


def _extract_excel(tmp_dir: Path, shots_dir: Path, fixture_png: Path) -> dict[str, Any]:
    app, pids = _launch_office_app("excel")
    watchdog = ModalDialogWatchdog(pids)
    watchdog.start()
    wb = None
    try:
        wb = app.Workbooks.Add()
        ws = wb.ActiveSheet
        ws.Range("A1:C1").Value = ["Item", "Q1", "Q2"]
        ws.Range("A2:C3").Value = [["Alpha", 10, 20], ["Beta", 30, 40]]
        hwnd = _find_main_hwnd("excel", app, pids)
        if not hwnd:
            raise RuntimeError("Could not find EXCEL.EXE main HWND")
        _activate_hwnd(hwnd, 1600, 900)

        base_tabs = _run_uia_ps1(hwnd, "tabs", tmp_dir / "excel_tabs.json")
        std_names = {str(t.get("name", "")) for t in base_tabs.get("tabs", [])}
        backstage = _run_uia_ps1(hwnd, "backstage", tmp_dir / "excel_backstage.json")
        chrome = _run_uia_ps1(hwnd, "status_and_chrome", tmp_dir / "excel_chrome.json")

        dropdowns: list[dict[str, Any]] = []
        _run_uia_ps1(hwnd, "active_tab", tmp_dir / "excel_sel_home.json", tab_name="开始")
        dd_home = _run_uia_ps1(
            hwnd,
            "dropdown",
            tmp_dir / "excel_dd_home.json",
            dropdown_names=[
                "粘贴",
                "Paste",
                "边框",
                "Borders",
                "条件格式",
                "Conditional Formatting",
                "插入",
                "Insert",
                "删除",
                "Delete",
                "清除",
                "Clear",
                "排序和筛选",
                "Sort & Filter",
            ],
        )
        dropdowns.extend(dd_home.get("dropdowns", []))

        contextual: list[dict[str, Any]] = []
        # 1. Table Tools
        try:
            ws.ListObjects.Add(1, ws.Range("A1:C3"))
            ws.Range("A1").Select()
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "excel_table", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"excel_table_ctx: {exc}")

        # 2. Picture Tools
        try:
            pic = ws.Shapes.AddPicture(str(fixture_png), False, True, 250, 20, 120, 80)
            pic.Select()
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "excel_picture", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"excel_picture_ctx: {exc}")

        # 3. Drawing Tools
        try:
            shp = ws.Shapes.AddShape(1, 250, 120, 120, 60)
            shp.Select()
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "excel_drawing", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"excel_drawing_ctx: {exc}")

        # 4. Chart Tools
        try:
            ch = ws.Shapes.AddChart(51, 50, 120, 280, 180)
            ch.Select()
            time.sleep(0.45)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "excel_chart", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"excel_chart_ctx: {exc}")

        try:
            ws.Range("A1").Select()
        except Exception:
            pass

        _activate_hwnd(hwnd, 1280, 800)
        shots: list[str] = []
        for slug, cands in [
            ("home", ["开始", "Home"]),
            ("insert", ["插入", "Insert"]),
            ("layout", ["页面布局", "Page Layout"]),
            ("formulas", ["公式", "Formulas"]),
            ("data", ["数据", "Data"]),
            ("review", ["审阅", "Review"]),
            ("view", ["视图", "View"]),
        ]:
            s = _select_tab_and_capture(
                hwnd, tmp_dir, cands, shots_dir / f"excel_{slug}_1280x800.png"
            )
            if s:
                shots.append(s)

        return {
            "app": "excel",
            "exe": "EXCEL.EXE",
            "window_title": base_tabs.get("window_title", ""),
            "qat": base_tabs.get("qat", []),
            "tabs": base_tabs.get("tabs", []),
            "contextual": contextual,
            "dropdowns": dropdowns,
            "backstage": backstage.get("items", []),
            "status_bar": chrome.get("status_bar", []),
            "chrome_panes": chrome.get("chrome_panes", []),
            "screenshots": shots,
            "warnings": watchdog.warnings,
        }
    finally:
        watchdog.stop()
        if wb is not None:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
        _quit_office_app("excel", app, pids)


def _extract_powerpoint(tmp_dir: Path, shots_dir: Path, fixture_png: Path) -> dict[str, Any]:
    app, pids = _launch_office_app("powerpoint")
    watchdog = ModalDialogWatchdog(pids)
    watchdog.start()
    pres = None
    try:
        pres = app.Presentations.Add(True)
        slide = pres.Slides.Add(1, 2)  # ppLayoutText
        hwnd = _find_main_hwnd("powerpoint", app, pids)
        if not hwnd:
            raise RuntimeError("Could not find POWERPNT.EXE main HWND")
        _activate_hwnd(hwnd, 1600, 900)

        base_tabs = _run_uia_ps1(hwnd, "tabs", tmp_dir / "ppt_tabs.json")
        std_names = {str(t.get("name", "")) for t in base_tabs.get("tabs", [])}
        backstage = _run_uia_ps1(hwnd, "backstage", tmp_dir / "ppt_backstage.json")
        chrome = _run_uia_ps1(hwnd, "status_and_chrome", tmp_dir / "ppt_chrome.json")

        dropdowns: list[dict[str, Any]] = []
        _run_uia_ps1(hwnd, "active_tab", tmp_dir / "ppt_sel_home.json", tab_name="开始")
        dd_home = _run_uia_ps1(
            hwnd,
            "dropdown",
            tmp_dir / "ppt_dd_home.json",
            dropdown_names=[
                "粘贴",
                "Paste",
                "新建幻灯片",
                "New Slide",
                "版式",
                "Layout",
                "形状",
                "Shapes",
                "排列",
                "Arrange",
            ],
        )
        dropdowns.extend(dd_home.get("dropdowns", []))

        contextual: list[dict[str, Any]] = []
        # 1. Table Tools
        try:
            tbl_shp = slide.Shapes.AddTable(2, 2, 60, 80, 260, 120)
            tbl_shp.Select()
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "ppt_table", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"ppt_table_ctx: {exc}")

        # 2. Picture Tools
        try:
            pic = slide.Shapes.AddPicture(str(fixture_png), False, True, 350, 80, 120, 80)
            pic.Select()
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "ppt_picture", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"ppt_picture_ctx: {exc}")

        # 3. Drawing Tools
        try:
            shp = slide.Shapes.AddShape(1, 350, 200, 120, 60)
            shp.Select()
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "ppt_drawing", std_names))
        except Exception as exc:
            watchdog.warnings.append(f"ppt_drawing_ctx: {exc}")

        # 4. Slide Master View
        try:
            app.ActiveWindow.ViewType = 2  # ppViewSlideMaster
            time.sleep(0.35)
            contextual.extend(_extract_contextual_tabs(hwnd, tmp_dir, "ppt_master", std_names))
            app.ActiveWindow.ViewType = 9  # ppViewNormal
        except Exception as exc:
            watchdog.warnings.append(f"ppt_master_ctx: {exc}")

        _activate_hwnd(hwnd, 1280, 800)
        shots: list[str] = []
        for slug, cands in [
            ("home", ["开始", "Home"]),
            ("insert", ["插入", "Insert"]),
            ("design", ["设计", "Design"]),
            ("transitions", ["切换", "Transitions"]),
            ("animations", ["动画", "Animations"]),
            ("slideshow", ["幻灯片放映", "Slide Show"]),
            ("view", ["视图", "View"]),
        ]:
            s = _select_tab_and_capture(
                hwnd, tmp_dir, cands, shots_dir / f"powerpoint_{slug}_1280x800.png"
            )
            if s:
                shots.append(s)

        return {
            "app": "powerpoint",
            "exe": "POWERPNT.EXE",
            "window_title": base_tabs.get("window_title", ""),
            "qat": base_tabs.get("qat", []),
            "tabs": base_tabs.get("tabs", []),
            "contextual": contextual,
            "dropdowns": dropdowns,
            "backstage": backstage.get("items", []),
            "status_bar": chrome.get("status_bar", []),
            "chrome_panes": chrome.get("chrome_panes", []),
            "screenshots": shots,
            "warnings": watchdog.warnings,
        }
    finally:
        watchdog.stop()
        if pres is not None:
            try:
                pres.Close()
            except Exception:
                pass
        _quit_office_app("powerpoint", app, pids)


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract live MS Office 2010 UI & screenshots")
    parser.add_argument(
        "--apps",
        nargs="+",
        choices=("word", "excel", "powerpoint"),
        default=["word", "excel", "powerpoint"],
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=REPO_ROOT / "docs" / "clone" / "evidence" / "msoffice2010_ui",
    )
    parser.add_argument(
        "--screenshots-dir",
        type=Path,
        default=REPO_ROOT / "screenshots" / "msoffice2010_ui" / "msoffice",
    )
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    args.screenshots_dir.mkdir(parents=True, exist_ok=True)

    enable_dpi_awareness()
    pythoncom.CoInitialize()
    try:
        with tempfile.TemporaryDirectory(prefix="msoffice_ui_") as td:
            tmp_dir = Path(td)
            fixture_png = _create_fixture_png(tmp_dir)
            extractors = {
                "word": _extract_word,
                "excel": _extract_excel,
                "powerpoint": _extract_powerpoint,
            }
            for app_name in args.apps:
                data = extractors[app_name](tmp_dir, args.screenshots_dir, fixture_png)
                out_path = args.out_dir / f"msoffice_{app_name}.json"
                out_path.write_text(
                    json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
                )
                print(
                    f"Wrote {out_path} ({len(data.get('tabs', []))} tabs, {len(data.get('contextual', []))} ctx tabs)"
                )
    finally:
        pythoncom.CoUninitialize()
    return 0


if __name__ == "__main__":
    sys.exit(main())
