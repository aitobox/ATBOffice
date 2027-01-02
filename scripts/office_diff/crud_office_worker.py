#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E501
"""Isolated Office 2010 COM worker for step-by-step interactive CRUD comparison.

Runs under ``BASE_PY`` (``win32com.client``, ``PIL``).
- Session 1 opens ``office_work.<ext>`` in one isolated Office 2010 instance, executes
  matching COM edits for mutating steps using semantic locators, saves ``step_XX_office.<ext>``,
  and captures the canvas HWND (falling back to main HWND).
- Session 2 reopens every ``step_XX_atb.<ext>`` read-only with ``ModalDialogWatchdog`` to
  verify ``clean_open`` and capture ``step_XX_atb_in_office.png``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Office 2010 COM interactive CRUD worker")
    p.add_argument("--app", required=True, choices=("word", "excel", "powerpoint"))
    p.add_argument("--spec", required=True, help="Path to Office worker spec JSON")
    p.add_argument("--out", required=True, help="Path to output JSON")
    return p.parse_args()


def _capture_canvas(
    app_key: str,
    app_obj: Any,
    pids: list[int],
    out_png: Path,
    find_main_hwnd: Any,
    find_canvas_hwnd: Any,
    capture_printwindow: Any,
) -> str:
    main_hwnd = find_main_hwnd(app_key, app_obj, pids)
    if not main_hwnd:
        return ""
    hwnd = find_canvas_hwnd(main_hwnd, app_key) or main_hwnd
    try:
        img = capture_printwindow(hwnd)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_png, "PNG")
        return str(out_png)
    except Exception:
        try:
            img = capture_printwindow(main_hwnd)
            out_png.parent.mkdir(parents=True, exist_ok=True)
            img.save(out_png, "PNG")
            return str(out_png)
        except Exception:
            return ""


def _ppt_find_shape(sl: Any, step: dict[str, Any]) -> Any:
    loc = step.get("locator") or {}
    name = loc.get("shape_name") or step.get("shape_name")
    text_sub = loc.get("text_contains") or step.get("text_contains")
    s_idx = loc.get("shape_index", step.get("shape_index"))
    count = int(sl.Shapes.Count)
    if name:
        for i in range(1, count + 1):
            shp = sl.Shapes(i)
            if str(getattr(shp, "Name", "")) == str(name):
                return shp
    if text_sub:
        needle = str(text_sub).lower()
        for i in range(1, count + 1):
            shp = sl.Shapes(i)
            try:
                if shp.HasTextFrame and shp.TextFrame.HasText:
                    txt = str(shp.TextFrame.TextRange.Text or "")
                    if needle in txt.lower():
                        return shp
            except Exception:
                continue
    if s_idx is not None:
        i0 = int(s_idx)
        if i0 < 0:
            i0 = count + i0
        if 0 <= i0 < count:
            return sl.Shapes(i0 + 1)
    return None


def _wd_find_paragraph(doc: Any, step: dict[str, Any]) -> Any:
    loc = step.get("locator") or {}
    needle = loc.get("paragraph_text_contains") or step.get("paragraph_text_contains")
    count = int(doc.Paragraphs.Count)
    if needle:
        low = str(needle).lower()
        for i in range(1, count + 1):
            p = doc.Paragraphs(i)
            try:
                if low in str(p.Range.Text or "").lower():
                    return p
            except Exception:
                continue
    p_idx = loc.get("paragraph_index", step.get("paragraph_index"))
    if p_idx is not None:
        non_empty = []
        for i in range(1, count + 1):
            p = doc.Paragraphs(i)
            try:
                if str(p.Range.Text or "").strip():
                    non_empty.append(p)
            except Exception:
                continue
        i0 = int(p_idx)
        if i0 < 0:
            i0 = len(non_empty) + i0
        if 0 <= i0 < len(non_empty):
            return non_empty[i0]
    return doc.Paragraphs(1) if count >= 1 else None


def main() -> int:
    import pythoncom
    from capture_msoffice import (
        ModalDialogWatchdog,
        _capture_hwnd_printwindow,
        _find_canvas_hwnd,
        _find_main_hwnd,
        _launch_office_app,
        _quit_office_app,
        enable_dpi_awareness,
    )

    args = _parse_args()
    enable_dpi_awareness()
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    app_key = args.app
    office_work = Path(spec["office_work"])
    saves_dir = Path(spec["saves_dir"])
    shots_dir = Path(spec["shots_dir"])
    steps: list[dict[str, Any]] = list(spec.get("steps") or [])
    atb_snapshots: list[dict[str, Any]] = list(spec.get("atb_snapshots") or [])
    saves_dir.mkdir(parents=True, exist_ok=True)
    shots_dir.mkdir(parents=True, exist_ok=True)

    result: dict[str, Any] = {
        "app": app_key,
        "office_steps": [],
        "reopen_steps": [],
    }

    def _with_office(fn: Any) -> Any:
        pythoncom.CoInitialize()
        app_obj = None
        pids: list[int] = []
        wd = None
        try:
            app_obj, pids = _launch_office_app(app_key)
            wd = ModalDialogWatchdog(pids)
            wd.start()
            try:
                app_obj.AutomationSecurity = 3
            except Exception:
                pass
            if app_key == "word":
                try:
                    app_obj.DisplayAlerts = 0
                except Exception:
                    pass
            elif app_key == "excel":
                try:
                    app_obj.DisplayAlerts = False
                    app_obj.AskToUpdateLinks = False
                except Exception:
                    pass
            return fn(app_obj, pids, wd)
        finally:
            if wd is not None:
                try:
                    wd.stop()
                except Exception:
                    pass
            try:
                _quit_office_app(app_key, app_obj, pids)
            except Exception:
                pass
            pythoncom.CoUninitialize()

    def _save_copy(doc: Any, dst: Path) -> None:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            dst.unlink()
        if app_key in ("excel", "powerpoint") and hasattr(doc, "SaveCopyAs"):
            try:
                doc.SaveCopyAs(str(dst))
                return
            except Exception:
                pass
        doc.SaveAs(str(dst))

    def _session_edit(app_obj: Any, pids: list[int], wd: Any) -> None:
        doc = None
        try:
            if app_key == "word":
                doc = app_obj.Documents.Open(
                    str(office_work),
                    ConfirmConversions=False,
                    ReadOnly=False,
                    AddToRecentFiles=False,
                )
            elif app_key == "excel":
                doc = app_obj.Workbooks.Open(
                    str(office_work),
                    UpdateLinks=0,
                    ReadOnly=False,
                    IgnoreReadOnlyRecommended=True,
                    CorruptLoad=0,
                )
            else:
                doc = app_obj.Presentations.Open(
                    str(office_work), ReadOnly=False, Untitled=False, WithWindow=True
                )

            time.sleep(0.5)
            base_png = _capture_canvas(
                app_key,
                app_obj,
                pids,
                shots_dir / "step_00_office.png",
                _find_main_hwnd,
                _find_canvas_hwnd,
                _capture_hwnd_printwindow,
            )
            result["step_00_office_png"] = base_png

            for idx, step in enumerate(steps, start=1):
                op = str(step["op"])
                rec: dict[str, Any] = {
                    "step_index": idx,
                    "step_id": str(step.get("step_id", f"step-{idx:02d}")),
                    "op": op,
                    "ok": False,
                    "status": "pending",
                    "saved_path": "",
                    "png": "",
                }
                if op.startswith("click_edit_"):
                    try:
                        from edit_mode_office_worker import enter_and_capture_office_edit_mode

                        em_res = enter_and_capture_office_edit_mode(
                            app_key,
                            app_obj,
                            doc,
                            pids,
                            step,
                            shots_dir,
                            prefix=f"step_{idx:02d}",
                        )
                        rec["status"] = (
                            "ok" if em_res.get("identity_verified") else "skipped_non_mutating"
                        )
                        rec["identity_verified"] = bool(em_res.get("identity_verified"))
                        rec["office_idle_png"] = em_res.get("idle_full_png", "")
                        rec["office_edit_png"] = em_res.get("edit_full_png", "")
                        rec["png"] = em_res.get("edit_full_png", "")
                        rec["ok"] = True
                    except Exception:
                        rec["status"] = "skipped_non_mutating"
                        rec["ok"] = True
                    result["office_steps"].append(rec)
                    continue
                if op in ("undo", "redo"):
                    rec["status"] = "mapped_to_snapshot"
                    rec["mapped_to_step"] = step.get("mapped_to_step", 0)
                    rec["ok"] = True
                    result["office_steps"].append(rec)
                    continue

                try:
                    if app_key == "powerpoint":
                        slide_i = int(step.get("slide", 0)) + 1
                        if op == "add_slide":
                            new_i = int(doc.Slides.Count) + 1
                            if "after_slide" in step:
                                # 0-based index of the slide before the new one
                                new_i = max(1, min(int(step["after_slide"]) + 2, new_i))
                            doc.Slides.Add(new_i, 12)
                            doc.Windows(1).View.GotoSlide(new_i)
                        elif op == "delete_slide":
                            del_i = min(slide_i, int(doc.Slides.Count))
                            if del_i >= 1:
                                doc.Slides(del_i).Delete()
                        else:
                            sl = doc.Slides(min(slide_i, int(doc.Slides.Count)))
                            doc.Windows(1).View.GotoSlide(sl.SlideIndex)
                            if op == "update_shape_text":
                                shp = _ppt_find_shape(sl, step)
                                if shp is None:
                                    rec["status"] = "office_locator_unmatched"
                                    result["office_steps"].append(rec)
                                    continue
                                txt = str(step.get("text", " [CRUD]"))
                                if str(step.get("mode", "append")) == "replace":
                                    shp.TextFrame.TextRange.Text = txt
                                else:
                                    shp.TextFrame.TextRange.InsertAfter(txt)
                            elif op == "format_shape_text":
                                shp = _ppt_find_shape(sl, step)
                                if shp is None:
                                    rec["status"] = "office_locator_unmatched"
                                    result["office_steps"].append(rec)
                                    continue
                                fmt = str(step.get("format", "bold"))
                                if fmt == "bold":
                                    shp.TextFrame.TextRange.Font.Bold = -1
                                elif fmt == "italic":
                                    shp.TextFrame.TextRange.Font.Italic = -1
                            elif op == "move_shape":
                                shp = _ppt_find_shape(sl, step)
                                if shp is None:
                                    rec["status"] = "office_locator_unmatched"
                                    result["office_steps"].append(rec)
                                    continue
                                shp.Left = float(shp.Left) + float(step.get("dx", 24.0))
                                shp.Top = float(shp.Top) + float(step.get("dy", 18.0))
                            elif op == "add_textbox":
                                shp = sl.Shapes.AddTextbox(
                                    1,
                                    float(step.get("x", 48.0)),
                                    float(step.get("y", 48.0)),
                                    float(step.get("w", 200.0)),
                                    float(step.get("h", 44.0)),
                                )
                                shp.TextFrame.TextRange.Text = str(step.get("text", "ATB CRUD Box"))
                                if step.get("shape_name"):
                                    shp.Name = str(step["shape_name"])
                            elif op == "delete_shape":
                                shp = _ppt_find_shape(sl, step)
                                if shp is None:
                                    rec["status"] = "office_locator_unmatched"
                                    result["office_steps"].append(rec)
                                    continue
                                shp.Delete()
                            elif op == "update_notes":
                                sl.NotesPage.Shapes.Placeholders(2).TextFrame.TextRange.Text = str(
                                    step.get("text", "ATB CRUD note")
                                )
                            else:
                                rec["status"] = f"unsupported_office_op:{op}"
                                result["office_steps"].append(rec)
                                continue

                    elif app_key == "word":
                        if op == "update_text":
                            p = _wd_find_paragraph(doc, step)
                            if p is None:
                                rec["status"] = "office_locator_unmatched"
                                result["office_steps"].append(rec)
                                continue
                            rng = p.Range
                            rng.MoveEnd(1, -1)
                            rng.InsertAfter(str(step.get("text", " [CRUD]")))
                        elif op == "format_text":
                            p = _wd_find_paragraph(doc, step)
                            if p is None:
                                rec["status"] = "office_locator_unmatched"
                                result["office_steps"].append(rec)
                                continue
                            fmt = str(step.get("format", "bold"))
                            if fmt == "bold":
                                p.Range.Font.Bold = True
                            elif fmt == "italic":
                                p.Range.Font.Italic = True
                        elif op == "insert_paragraph":
                            doc.Content.InsertAfter(
                                "\r" + str(step.get("text", "ATB CRUD Paragraph"))
                            )
                        elif op == "delete_text":
                            p = _wd_find_paragraph(doc, step)
                            if p is None:
                                rec["status"] = "office_locator_unmatched"
                                result["office_steps"].append(rec)
                                continue
                            txt = str(p.Range.Text or "").rstrip("\r\n")
                            chars = min(int(step.get("chars", 5)), len(txt))
                            if chars > 0:
                                rng = p.Range
                                rng.SetRange(rng.End - 1 - chars, rng.End - 1)
                                rng.Delete()
                        elif op == "table_insert_row":
                            loc = step.get("locator") or {}
                            t_i = int(loc.get("table_index", step.get("table_index", 0))) + 1
                            if t_i > int(doc.Tables.Count):
                                rec["status"] = "office_locator_unmatched"
                                result["office_steps"].append(rec)
                                continue
                            doc.Tables(t_i).Rows.Add()
                        elif op == "table_delete_row":
                            loc = step.get("locator") or {}
                            t_i = int(loc.get("table_index", step.get("table_index", 0))) + 1
                            if t_i > int(doc.Tables.Count):
                                rec["status"] = "office_locator_unmatched"
                                result["office_steps"].append(rec)
                                continue
                            tbl = doc.Tables(t_i)
                            if int(tbl.Rows.Count) > 1:
                                tbl.Rows(tbl.Rows.Count).Delete()
                        elif op == "add_comment":
                            p = _wd_find_paragraph(doc, step)
                            if p is not None:
                                doc.Comments.Add(p.Range, str(step.get("text", "ATB CRUD comment")))
                        else:
                            rec["status"] = f"unsupported_office_op:{op}"
                            result["office_steps"].append(rec)
                            continue

                    else:  # excel
                        loc = step.get("locator") or {}
                        sheet_name = loc.get("sheet") or step.get("sheet")
                        ws = doc.Worksheets(str(sheet_name)) if sheet_name else doc.Worksheets(1)
                        ws.Activate()
                        cell_ref = str(loc.get("cell") or step.get("cell") or "A1")
                        if op == "update_cell_value":
                            ws.Range(cell_ref).Value = step.get("value", "")
                        elif op == "update_cell_formula":
                            ws.Range(cell_ref).Formula = str(step.get("formula", ""))
                        elif op == "format_cell":
                            fmt = str(step.get("format", "bold"))
                            if fmt == "bold":
                                ws.Range(cell_ref).Font.Bold = True
                            elif fmt == "italic":
                                ws.Range(cell_ref).Font.Italic = True
                        elif op == "insert_row":
                            ws.Range(cell_ref).EntireRow.Insert()
                        elif op == "delete_row":
                            ws.Range(cell_ref).EntireRow.Delete()
                        elif op == "clear_cell":
                            ws.Range(cell_ref).ClearContents()
                        elif op == "add_comment":
                            rng = ws.Range(cell_ref)
                            if rng.Comment is not None:
                                rng.Comment.Delete()
                            rng.AddComment(str(step.get("text", "ATB CRUD comment")))
                        elif op == "add_sheet":
                            sh = doc.Worksheets.Add(After=doc.Worksheets(doc.Worksheets.Count))
                            sh.Name = str(step.get("name", "CRUD_Sheet"))
                        elif op == "delete_sheet":
                            if int(doc.Worksheets.Count) > 1:
                                doc.Worksheets(doc.Worksheets.Count).Delete()
                        else:
                            rec["status"] = f"unsupported_office_op:{op}"
                            result["office_steps"].append(rec)
                            continue

                    snap = saves_dir / f"step_{idx:02d}_office{office_work.suffix}"
                    _save_copy(doc, snap)
                    if app_key == "word" and snap.is_file():
                        shutil.copy2(snap, office_work)
                    time.sleep(0.4)
                    png = _capture_canvas(
                        app_key,
                        app_obj,
                        pids,
                        shots_dir / f"step_{idx:02d}_office.png",
                        _find_main_hwnd,
                        _find_canvas_hwnd,
                        _capture_hwnd_printwindow,
                    )
                    rec["ok"] = snap.is_file()
                    rec["status"] = "ok" if rec["ok"] else "save_failed"
                    rec["saved_path"] = str(snap)
                    rec["png"] = png
                except Exception as exc:
                    rec["ok"] = False
                    rec["status"] = "com_error"
                    rec["error"] = str(exc)[:300]
                result["office_steps"].append(rec)
        except Exception as exc:
            result["office_session_error"] = str(exc)[:400]
        finally:
            if doc is not None:
                try:
                    doc.Close(SaveChanges=False) if app_key in ("word", "excel") else doc.Close()
                except Exception:
                    pass

    def _session_reopen(app_obj: Any, pids: list[int], wd: Any) -> None:
        for item in atb_snapshots:
            idx = int(item["step_index"])
            snap = Path(item["saved_path"])
            slide_i = int(item.get("slide", 0))
            rec: dict[str, Any] = {
                "step_index": idx,
                "saved_path": str(snap),
                "status": "skipped",
                "dialogs": [],
                "png": "",
            }
            if not snap.is_file():
                rec["status"] = "missing_snapshot"
                result["reopen_steps"].append(rec)
                continue
            doc = None
            before_dlgs = len(getattr(wd, "dismissed", []) or [])
            try:
                if app_key == "word":
                    doc = app_obj.Documents.Open(
                        str(snap), ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False
                    )
                elif app_key == "excel":
                    doc = app_obj.Workbooks.Open(
                        str(snap),
                        UpdateLinks=0,
                        ReadOnly=True,
                        IgnoreReadOnlyRecommended=True,
                        CorruptLoad=0,
                    )
                else:
                    doc = app_obj.Presentations.Open(
                        str(snap), ReadOnly=True, Untitled=False, WithWindow=True
                    )
                    target_sl = min(max(1, slide_i + 1), int(doc.Slides.Count))
                    doc.Windows(1).View.GotoSlide(target_sl)
                time.sleep(0.6)
                new_dlgs = list((getattr(wd, "dismissed", []) or [])[before_dlgs:])
                repair_hit = any(
                    any(
                        k in str(d).lower()
                        for k in ("修复", "repair", "problem", "损坏", "corrupt")
                    )
                    for d in new_dlgs
                )
                rec["dialogs"] = new_dlgs
                rec["status"] = "repair_dialog_detected" if repair_hit else "clean_open"
                rec["png"] = _capture_canvas(
                    app_key,
                    app_obj,
                    pids,
                    shots_dir / f"step_{idx:02d}_atb_in_office.png",
                    _find_main_hwnd,
                    _find_canvas_hwnd,
                    _capture_hwnd_printwindow,
                )
            except Exception as exc:
                rec["status"] = "com_error"
                rec["error"] = str(exc)[:300]
                rec["dialogs"] = list((getattr(wd, "dismissed", []) or [])[before_dlgs:])
            finally:
                if doc is not None:
                    try:
                        doc.Close(SaveChanges=False) if app_key in (
                            "word",
                            "excel",
                        ) else doc.Close()
                    except Exception:
                        pass
            result["reopen_steps"].append(rec)

    _with_office(_session_edit)
    if atb_snapshots:
        _with_office(_session_reopen)

    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
