#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E501
"""MS Office 2010 COM edit-mode capture worker and Pillow 4-panel compositor.

Runs under ``BASE_PY`` (``win32com.client``, ``win32gui``, ``win32con``, ``PIL``).
Provides:
1. Reusable helper ``enter_and_capture_office_edit_mode(...)`` (also reused by
   ``crud_office_worker.py`` for ``click_edit_*`` steps).
2. Standalone CLI:
   - ``--app <word|excel|powerpoint> --spec <spec.json> --out <out.json>``
   - ``--compose-4panel <manifest.json>``
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Office 2010 COM edit-mode worker & 4-panel compositor")
    p.add_argument("--app", choices=("word", "excel", "powerpoint"), default="")
    p.add_argument("--spec", default="", help="Path to Office edit-mode spec JSON")
    p.add_argument("--out", default="", help="Path to output JSON")
    p.add_argument(
        "--compose-4panel",
        default="",
        help="Path to 4-panel composition manifest JSON (runs Pillow compositor only)",
    )
    return p.parse_args()


def _clamp_crop_box(
    box: tuple[int, int, int, int] | None,
    img_size: tuple[int, int],
    *,
    pad: int = 16,
    min_dim: int = 12,
) -> tuple[int, int, int, int] | None:
    if box is None:
        return None
    w, h = img_size
    x0, y0, x1, y1 = box
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    x0 = max(0, x0 - pad)
    y0 = max(0, y0 - pad)
    x1 = min(w, x1 + pad)
    y1 = min(h, y1 + pad)
    if (x1 - x0) < min_dim or (y1 - y0) < min_dim:
        return None
    return (int(x0), int(y0), int(x1), int(y1))


def _save_crop(
    src_png: Path,
    box: tuple[int, int, int, int] | None,
    dst_png: Path,
    *,
    inset: int = 0,
) -> tuple[str, list[int] | None]:
    if not src_png.is_file() or box is None:
        return "", None
    from PIL import Image

    with Image.open(src_png) as img:
        x0, y0, x1, y1 = box
        if inset > 0 and (x1 - x0) > inset * 2 + 8 and (y1 - y0) > inset * 2 + 8:
            x0, y0, x1, y1 = x0 + inset, y0 + inset, x1 - inset, y1 - inset
        x0 = max(0, min(img.width - 1, x0))
        y0 = max(0, min(img.height - 1, y0))
        x1 = max(x0 + 1, min(img.width, x1))
        y1 = max(y0 + 1, min(img.height, y1))
        if (x1 - x0) < 8 or (y1 - y0) < 8:
            return "", None
        crop = img.crop((x0, y0, x1, y1))
        dst_png.parent.mkdir(parents=True, exist_ok=True)
        crop.save(dst_png, "PNG")
        return str(dst_png), [x0, y0, x1 - x0, y1 - y0]


def _client_bbox_from_screen_pts(
    canvas_hwnd: int,
    sx0: int,
    sy0: int,
    sx1: int,
    sy1: int,
) -> tuple[int, int, int, int] | None:
    import win32gui

    try:
        origin_x, origin_y = win32gui.ClientToScreen(canvas_hwnd, (0, 0))
        return (sx0 - origin_x, sy0 - origin_y, sx1 - origin_x, sy1 - origin_y)
    except Exception:
        return None


def _norm_iou(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b or len(a) != 4 or len(b) != 4:
        return 0.0
    ax0, ay0, ax1, ay1 = a[0], a[1], a[0] + a[2], a[1] + a[3]
    bx0, by0, bx1, by1 = b[0], b[1], b[0] + b[2], b[1] + b[3]
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    iw, ih = max(0.0, ix1 - ix0), max(0.0, iy1 - iy0)
    inter = iw * ih
    area_a = max(0.0, a[2]) * max(0.0, a[3])
    area_b = max(0.0, b[2]) * max(0.0, b[3])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _ppt_find_shape(doc: Any, sl: Any, locator: dict[str, Any]) -> Any:
    name = str(locator.get("shape_name") or "").strip()
    snippet = str(locator.get("text_contains") or locator.get("text_snippet") or "").strip().lower()
    norm_bbox = locator.get("norm_bbox")
    count = int(sl.Shapes.Count)

    if name:
        for i in range(1, count + 1):
            shp = sl.Shapes(i)
            if str(getattr(shp, "Name", "")) == name:
                return shp

    if snippet:
        for i in range(1, count + 1):
            shp = sl.Shapes(i)
            try:
                if shp.HasTextFrame and shp.TextFrame.HasText:
                    txt = str(shp.TextFrame.TextRange.Text or "").lower()
                    if snippet in txt:
                        return shp
                if (
                    shp.HasTable
                    and locator.get("row") is not None
                    and locator.get("col") is not None
                ):
                    r_i, c_i = int(locator["row"]) + 1, int(locator["col"]) + 1
                    txt = str(shp.Table.Cell(r_i, c_i).Shape.TextFrame.TextRange.Text or "").lower()
                    if snippet in txt:
                        return shp
            except Exception:
                continue

    if norm_bbox and len(norm_bbox) == 4:
        try:
            sw = float(doc.PageSetup.SlideWidth)
            sh = float(doc.PageSetup.SlideHeight)
        except Exception:
            sw, sh = 720.0, 540.0
        best_shp = None
        best_iou = 0.0
        for i in range(1, count + 1):
            shp = sl.Shapes(i)
            try:
                sb = [
                    float(shp.Left) / sw,
                    float(shp.Top) / sh,
                    float(shp.Width) / sw,
                    float(shp.Height) / sh,
                ]
                iou = _norm_iou(norm_bbox, sb)
                if iou > best_iou:
                    best_iou = iou
                    best_shp = shp
            except Exception:
                continue
        if best_shp is not None and best_iou >= 0.35:
            return best_shp

    s_idx = locator.get("shape_index")
    if s_idx is not None:
        i0 = int(s_idx)
        if i0 < 0:
            i0 = count + i0
        if 0 <= i0 < count:
            return sl.Shapes(i0 + 1)
    return None


def _wd_find_paragraph(doc: Any, locator: dict[str, Any]) -> Any:
    needle = (
        str(locator.get("paragraph_text_contains") or locator.get("text_snippet") or "")
        .strip()
        .lower()
    )
    count = int(doc.Paragraphs.Count)
    if needle:
        for i in range(1, count + 1):
            p = doc.Paragraphs(i)
            try:
                if needle in str(p.Range.Text or "").lower():
                    return p
            except Exception:
                continue
    p_idx = locator.get("paragraph_index")
    if p_idx is not None:
        i0 = int(p_idx)
        if i0 < 0:
            i0 = count + i0
        if 0 <= i0 < count:
            return doc.Paragraphs(i0 + 1)
    return doc.Paragraphs(1) if count >= 1 else None


def _post_key(hwnd: int, vk: int) -> None:
    import win32con
    import win32gui

    win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, 0)
    time.sleep(0.04)
    win32gui.PostMessage(hwnd, win32con.WM_KEYUP, vk, 0)


def _poll_excel_ready(app_obj: Any, ws: Any, timeout_s: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            _ = ws.Name
            ready = getattr(app_obj, "Ready", True)
            if ready:
                return True
        except Exception:
            time.sleep(0.08)
    return False


def _capture_hwnd(
    app_key: str,
    app_obj: Any,
    pids: list[int],
    out_png: Path,
) -> tuple[str, int, tuple[int, int]]:
    from capture_msoffice import (
        _capture_hwnd_printwindow,
        _find_canvas_hwnd,
        _find_main_hwnd,
    )

    main_hwnd = _find_main_hwnd(app_key, app_obj, pids)
    if not main_hwnd:
        return "", 0, (0, 0)
    hwnd = _find_canvas_hwnd(main_hwnd, app_key) or main_hwnd
    try:
        img = _capture_hwnd_printwindow(hwnd)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_png, "PNG")
        return str(out_png), hwnd, (int(img.width), int(img.height))
    except Exception:
        try:
            img = _capture_hwnd_printwindow(main_hwnd)
            out_png.parent.mkdir(parents=True, exist_ok=True)
            img.save(out_png, "PNG")
            return str(out_png), main_hwnd, (int(img.width), int(img.height))
        except Exception:
            return "", hwnd, (0, 0)


def enter_and_capture_office_edit_mode(
    app_key: str,
    app_obj: Any,
    doc: Any,
    pids: list[int],
    element: dict[str, Any],
    shots_dir: Path,
    *,
    prefix: str,
) -> dict[str, Any]:
    """Activate edit mode on the exact semantic element in Office 2010 and capture Idle+Edit PNGs."""
    import win32con
    import win32gui

    locator = dict(element.get("locator") or {})
    kind = str(element.get("kind") or element.get("op") or "")
    shots_dir.mkdir(parents=True, exist_ok=True)

    rec: dict[str, Any] = {
        "element_id": str(element.get("element_id") or element.get("step_id") or prefix),
        "kind": kind,
        "status": "UNMATCHED",
        "identity_verified": False,
        "reason": "",
        "canvas_size": [0, 0],
        "idle_full_png": "",
        "edit_full_png": "",
        "idle_crop_png": "",
        "edit_crop_png": "",
        "idle_inner_crop_png": "",
        "edit_inner_crop_png": "",
        "crop_box": None,
        "matched_name": "",
    }

    idle_path = shots_dir / f"{prefix}_office_idle_full.png"
    edit_path = shots_dir / f"{prefix}_office_edit_full.png"

    try:
        if app_key == "powerpoint":
            slide_idx = int(locator.get("slide", element.get("slide", 0)))
            slide_num = min(max(1, slide_idx + 1), int(doc.Slides.Count))
            sl = doc.Slides(slide_num)
            win = doc.Windows(1)
            win.View.GotoSlide(slide_num)
            time.sleep(0.3)

            idle_png, canvas_hwnd, size = _capture_hwnd(app_key, app_obj, pids, idle_path)
            rec["idle_full_png"] = idle_png
            rec["canvas_size"] = [size[0], size[1]]
            if not idle_png:
                rec["reason"] = "idle_capture_failed"
                return rec

            shp = _ppt_find_shape(doc, sl, locator)
            if shp is None:
                rec["reason"] = "shape_not_found"
                return rec
            rec["matched_name"] = str(getattr(shp, "Name", ""))

            crop_raw: tuple[int, int, int, int] | None = None
            is_table = kind == "table_cell" or (
                locator.get("row") is not None
                and locator.get("col") is not None
                and bool(shp.HasTable)
            )
            if is_table:
                if not shp.HasTable:
                    rec["reason"] = "shape_has_no_table"
                    return rec
                r_i = int(locator.get("row", 0)) + 1
                c_i = int(locator.get("col", 0)) + 1
                cell_shp = shp.Table.Cell(r_i, c_i).Shape
                cell_shp.TextFrame.TextRange.Characters(1, 0).Select()
                target_geom = cell_shp
            else:
                if not shp.HasTextFrame:
                    rec["reason"] = "shape_has_no_text_frame"
                    return rec
                shp.TextFrame.TextRange.Characters(1, 0).Select()
                target_geom = shp

            time.sleep(0.35)
            sel = app_obj.ActiveWindow.Selection
            sel_type = int(getattr(sel, "Type", 0))
            sel_name = ""
            try:
                if sel.ShapeRange.Count >= 1:
                    sel_name = str(sel.ShapeRange(1).Name)
            except Exception:
                sel_name = ""
            # ppSelectionText == 3
            if sel_type != 3:
                rec["reason"] = f"selection_type_not_text:{sel_type}"
                return rec
            if sel_name and rec["matched_name"] and sel_name != rec["matched_name"]:
                rec["reason"] = f"shape_name_mismatch:{sel_name}!={rec['matched_name']}"
                return rec

            rec["identity_verified"] = True
            rec["status"] = "OK"

            edit_png, canvas_hwnd, size = _capture_hwnd(app_key, app_obj, pids, edit_path)
            rec["edit_full_png"] = edit_png

            try:
                aw = app_obj.ActiveWindow
                x0 = int(aw.PointsToScreenPixelsX(float(target_geom.Left)))
                y0 = int(aw.PointsToScreenPixelsY(float(target_geom.Top)))
                x1 = int(
                    aw.PointsToScreenPixelsX(float(target_geom.Left) + float(target_geom.Width))
                )
                y1 = int(
                    aw.PointsToScreenPixelsY(float(target_geom.Top) + float(target_geom.Height))
                )
                crop_raw = _client_bbox_from_screen_pts(canvas_hwnd, x0, y0, x1, y1)
            except Exception:
                crop_raw = None

            outer = _clamp_crop_box(crop_raw, size, pad=16)
            inner = _clamp_crop_box(crop_raw, size, pad=0)
            if outer is not None:
                rec["crop_box"] = list(outer)
                rec["idle_crop_png"], _ = _save_crop(
                    idle_path, outer, shots_dir / f"{prefix}_office_idle_crop.png"
                )
                rec["edit_crop_png"], _ = _save_crop(
                    edit_path, outer, shots_dir / f"{prefix}_office_edit_crop.png"
                )
            if inner is not None:
                rec["idle_inner_crop_png"], _ = _save_crop(
                    idle_path, inner, shots_dir / f"{prefix}_office_idle_inner.png", inset=4
                )
                rec["edit_inner_crop_png"], _ = _save_crop(
                    edit_path, inner, shots_dir / f"{prefix}_office_edit_inner.png", inset=4
                )

            try:
                app_obj.ActiveWindow.Selection.Unselect()
            except Exception:
                pass
            return rec

        if app_key == "excel":
            sheet_name = locator.get("sheet")
            ws = doc.Worksheets(str(sheet_name)) if sheet_name else doc.Worksheets(1)
            ws.Activate()
            cell_ref = str(locator.get("cell") or "A1").upper()
            rng = ws.Range(cell_ref)
            rng.Select()
            try:
                app_obj.Goto(Reference=rng, Scroll=True)
            except Exception:
                pass
            time.sleep(0.25)

            active_addr = str(app_obj.ActiveCell.Address(False, False)).upper()
            merged_tl = active_addr
            try:
                if app_obj.ActiveCell.MergeCells:
                    merged_tl = str(
                        app_obj.ActiveCell.MergeArea.Cells(1, 1).Address(False, False)
                    ).upper()
            except Exception:
                pass
            expected_tl = str(rng.Cells(1, 1).Address(False, False)).upper()
            if expected_tl != active_addr and expected_tl != merged_tl:
                rec["reason"] = f"active_cell_mismatch:{active_addr}!={expected_tl}"
                return rec

            rec["matched_name"] = f"{ws.Name}!{active_addr}"
            idle_png, canvas_hwnd, size = _capture_hwnd(app_key, app_obj, pids, idle_path)
            rec["idle_full_png"] = idle_png
            rec["canvas_size"] = [size[0], size[1]]
            if not idle_png:
                rec["reason"] = "idle_capture_failed"
                return rec

            crop_raw = None
            try:
                aw = app_obj.ActiveWindow
                area = (
                    app_obj.ActiveCell.MergeArea
                    if app_obj.ActiveCell.MergeCells
                    else app_obj.ActiveCell
                )
                x0 = int(aw.PointsToScreenPixelsX(float(area.Left)))
                y0 = int(aw.PointsToScreenPixelsY(float(area.Top)))
                x1 = int(aw.PointsToScreenPixelsX(float(area.Left) + float(area.Width)))
                y1 = int(aw.PointsToScreenPixelsY(float(area.Top) + float(area.Height)))
                crop_raw = _client_bbox_from_screen_pts(canvas_hwnd, x0, y0, x1, y1)
            except Exception:
                crop_raw = None

            # Enter cell edit mode via F2 on EXCEL7 child HWND (with SendKeys fallback).
            entered_via = "post_f2"
            try:
                win32gui.SetForegroundWindow(canvas_hwnd)
            except Exception:
                pass
            _post_key(canvas_hwnd, win32con.VK_F2)
            time.sleep(0.35)
            edit_png, canvas_hwnd, size = _capture_hwnd(app_key, app_obj, pids, edit_path)
            rec["edit_full_png"] = edit_png

            # Exit edit mode cleanly and wait until Excel COM responds again.
            _post_key(canvas_hwnd, win32con.VK_ESCAPE)
            if not _poll_excel_ready(app_obj, ws, timeout_s=2.0):
                _post_key(canvas_hwnd, win32con.VK_ESCAPE)
                _poll_excel_ready(app_obj, ws, timeout_s=2.0)

            rec["entered_via"] = entered_via
            rec["identity_verified"] = bool(edit_png)
            rec["status"] = "OK" if edit_png else "UNMATCHED"

            outer = _clamp_crop_box(crop_raw, size, pad=16)
            inner = _clamp_crop_box(crop_raw, size, pad=0)
            if outer is not None:
                rec["crop_box"] = list(outer)
                rec["idle_crop_png"], _ = _save_crop(
                    idle_path, outer, shots_dir / f"{prefix}_office_idle_crop.png"
                )
                rec["edit_crop_png"], _ = _save_crop(
                    edit_path, outer, shots_dir / f"{prefix}_office_edit_crop.png"
                )
            if inner is not None:
                rec["idle_inner_crop_png"], _ = _save_crop(
                    idle_path, inner, shots_dir / f"{prefix}_office_idle_inner.png", inset=2
                )
                rec["edit_inner_crop_png"], _ = _save_crop(
                    edit_path, inner, shots_dir / f"{prefix}_office_edit_inner.png", inset=2
                )
            return rec

        # Word 2010
        idle_png, canvas_hwnd, size = _capture_hwnd(app_key, app_obj, pids, idle_path)
        rec["idle_full_png"] = idle_png
        rec["canvas_size"] = [size[0], size[1]]
        if not idle_png:
            rec["reason"] = "idle_capture_failed"
            return rec

        view = doc.ActiveWindow.ActivePane.View
        if kind in ("floating_textbox", "click_edit_textbox"):
            target_name = str(locator.get("shape_name") or "").strip()
            snippet = str(locator.get("text_snippet") or "").strip().lower()
            found = None
            for i in range(1, int(doc.Shapes.Count) + 1):
                shp = doc.Shapes(i)
                if target_name and str(getattr(shp, "Name", "")) == target_name:
                    found = shp
                    break
                if snippet:
                    try:
                        if (
                            shp.TextFrame.HasText
                            and snippet in str(shp.TextFrame.TextRange.Text or "").lower()
                        ):
                            found = shp
                            break
                    except Exception:
                        continue
            if found is None:
                rec["reason"] = "word_textbox_not_found"
                return rec
            found.TextFrame.TextRange.Select()
            app_obj.Selection.Collapse(1)
            time.sleep(0.3)
            rec["matched_name"] = str(getattr(found, "Name", ""))
            rec["identity_verified"] = True
            rec["status"] = "OK"

        elif kind == "header_footer":
            hf_kind = str(locator.get("hf_kind") or "hdr").lower()
            seek_val = 9 if hf_kind in ("hdr", "header") else 10
            view.SeekView = seek_val
            time.sleep(0.3)
            if int(view.SeekView) != seek_val:
                rec["reason"] = f"seekview_mismatch:{view.SeekView}!={seek_val}"
                return rec
            rec["matched_name"] = f"hf:{hf_kind}"
            rec["identity_verified"] = True
            rec["status"] = "OK"

        elif kind in ("table_cell", "click_edit_table_cell"):
            t_i = int(locator.get("table_index", 0)) + 1
            r_i = int(locator.get("row", 0)) + 1
            c_i = int(locator.get("col", 0)) + 1
            if t_i > int(doc.Tables.Count):
                rec["reason"] = f"table_index_out_of_range:{t_i}"
                return rec
            tbl = doc.Tables(t_i)
            tbl.Cell(r_i, c_i).Range.Select()
            app_obj.Selection.Collapse(1)
            time.sleep(0.3)
            # wdWithInTable == 12
            if not bool(app_obj.Selection.Information(12)):
                rec["reason"] = "selection_not_in_table"
                return rec
            rec["matched_name"] = f"table:{t_i - 1}:{r_i - 1}:{c_i - 1}"
            rec["identity_verified"] = True
            rec["status"] = "OK"

        else:  # styled_paragraph / click_edit_paragraph
            p = _wd_find_paragraph(doc, locator)
            if p is None:
                rec["reason"] = "paragraph_not_found"
                return rec
            p.Range.Select()
            app_obj.Selection.Collapse(1)
            time.sleep(0.3)
            sel_txt = str(app_obj.Selection.Paragraphs(1).Range.Text or "").strip()
            expected = str(
                locator.get("paragraph_text_contains") or locator.get("text_snippet") or ""
            ).strip()
            if expected and expected.lower() not in sel_txt.lower():
                rec["reason"] = f"paragraph_text_mismatch:{sel_txt[:30]!r}"
                return rec
            rec["matched_name"] = sel_txt[:40]
            rec["identity_verified"] = True
            rec["status"] = "OK"

        edit_png, canvas_hwnd, size = _capture_hwnd(app_key, app_obj, pids, edit_path)
        rec["edit_full_png"] = edit_png

        # Optional Word crop via ActiveWindow.GetPoint (may raise on floating shapes/headers).
        try:
            pts = doc.ActiveWindow.GetPoint(0, 0, 0, 0, app_obj.Selection.Range)
            if isinstance(pts, (tuple, list)) and len(pts) >= 4:
                lx, ly, lw, lh = int(pts[0]), int(pts[1]), int(pts[2]), int(pts[3])
                crop_raw = _client_bbox_from_screen_pts(
                    canvas_hwnd, lx, ly, lx + max(80, lw), ly + max(24, lh)
                )
                outer = _clamp_crop_box(crop_raw, size, pad=16)
                if outer is not None:
                    rec["crop_box"] = list(outer)
                    rec["idle_crop_png"], _ = _save_crop(
                        idle_path, outer, shots_dir / f"{prefix}_office_idle_crop.png"
                    )
                    rec["edit_crop_png"], _ = _save_crop(
                        edit_path, outer, shots_dir / f"{prefix}_office_edit_crop.png"
                    )
        except Exception:
            pass

        try:
            if int(view.SeekView) != 0:
                view.SeekView = 0
            doc.Range(0, 0).Select()
        except Exception:
            pass
        return rec
    except Exception as exc:
        rec["reason"] = f"com_error:{type(exc).__name__}:{exc}"[:260]
        rec["identity_verified"] = False
        rec["status"] = "UNMATCHED"
        return rec


def _load_font(size: int) -> Any:
    from PIL import ImageFont

    for cand in ("arial.ttf", "consola.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(cand, size)
        except Exception:
            continue
    return ImageFont.load_default()


def compose_4panel_sheet(
    panels: list[tuple[str, str]],
    out_png: Path,
    *,
    title: str = "",
    subtitle: str = "",
    panel_w: int = 640,
    panel_h: int = 400,
) -> str:
    """Compose a labeled 2x2 contact sheet via Pillow."""
    from PIL import Image, ImageDraw

    header_h = 62
    label_h = 26
    gap = 10
    margin = 12

    total_w = margin * 2 + panel_w * 2 + gap
    total_h = margin * 2 + header_h + (label_h + panel_h) * 2 + gap

    canvas = Image.new("RGB", (total_w, total_h), (244, 246, 250))
    draw = ImageDraw.Draw(canvas)
    font_title = _load_font(18)
    font_sub = _load_font(13)
    font_lbl = _load_font(14)

    draw.rectangle([0, 0, total_w, header_h], fill=(32, 48, 74))
    draw.text((margin, 10), title[:110], fill=(255, 255, 255), font=font_title)
    draw.text((margin, 36), subtitle[:140], fill=(210, 224, 245), font=font_sub)

    for idx in range(4):
        lbl, path_str = panels[idx] if idx < len(panels) else ("(missing)", "")
        row, col = divmod(idx, 2)
        px = margin + col * (panel_w + gap)
        py = header_h + margin + row * (label_h + panel_h + gap)

        bar_col = (43, 87, 154) if row == 0 else (33, 115, 70)
        draw.rectangle([px, py, px + panel_w, py + label_h], fill=bar_col)
        draw.text((px + 8, py + 5), lbl, fill=(255, 255, 255), font=font_lbl)

        body_y = py + label_h
        draw.rectangle(
            [px, body_y, px + panel_w, body_y + panel_h],
            fill=(255, 255, 255),
            outline=(180, 190, 205),
        )
        img_path = Path(path_str) if path_str else None
        if img_path and img_path.is_file():
            with Image.open(img_path) as raw:
                fitted = raw.convert("RGB")
                resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
                fitted.thumbnail((panel_w - 4, panel_h - 4), resample)
                ox = px + (panel_w - fitted.width) // 2
                oy = body_y + (panel_h - fitted.height) // 2
                canvas.paste(fitted, (ox, oy))
        else:
            draw.text(
                (px + 16, body_y + panel_h // 2 - 8), "NO IMAGE", fill=(160, 60, 60), font=font_lbl
            )

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, "PNG")
    return str(out_png)


def _run_compose_manifest(manifest_path: Path) -> int:
    jobs = json.loads(manifest_path.read_text(encoding="utf-8"))
    results = []
    for job in jobs:
        out_path = Path(job["out_png"])
        panels = [(str(lbl), str(p)) for lbl, p in (job.get("panels") or [])]
        pw = int(job.get("panel_w", 640))
        ph = int(job.get("panel_h", 400))
        saved = compose_4panel_sheet(
            panels,
            out_path,
            title=str(job.get("title", "")),
            subtitle=str(job.get("subtitle", "")),
            panel_w=pw,
            panel_h=ph,
        )
        results.append({"id": job.get("id", ""), "out_png": saved})
    out_meta = manifest_path.with_suffix(".out.json")
    out_meta.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def main() -> int:
    args = _parse_args()
    if args.compose_4panel:
        return _run_compose_manifest(Path(args.compose_4panel))

    if not args.app or not args.spec or not args.out:
        raise SystemExit("Expected --compose-4panel OR (--app, --spec, --out)")

    import pythoncom
    from capture_msoffice import (
        ModalDialogWatchdog,
        _launch_office_app,
        _quit_office_app,
        enable_dpi_awareness,
    )

    enable_dpi_awareness()
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    app_key = args.app
    office_copy = Path(spec["office_copy"]).resolve()
    shots_dir = Path(spec["shots_dir"]).resolve()
    elements: list[dict[str, Any]] = list(spec.get("elements") or [])

    result: dict[str, Any] = {
        "app": app_key,
        "office_copy": str(office_copy),
        "canvas_size": [0, 0],
        "elements": [],
        "error": "",
    }

    pythoncom.CoInitialize()
    app_obj = None
    pids: list[int] = []
    wd = None
    doc = None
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

        if app_key == "word":
            doc = app_obj.Documents.Open(
                str(office_copy), ConfirmConversions=False, ReadOnly=False, AddToRecentFiles=False
            )
        elif app_key == "excel":
            doc = app_obj.Workbooks.Open(
                str(office_copy),
                UpdateLinks=0,
                ReadOnly=False,
                IgnoreReadOnlyRecommended=True,
                CorruptLoad=0,
            )
        else:
            doc = app_obj.Presentations.Open(
                str(office_copy), ReadOnly=False, Untitled=False, WithWindow=True
            )
        time.sleep(0.5)

        for idx, el in enumerate(elements, start=1):
            prefix = f"el_{idx:02d}"
            er = enter_and_capture_office_edit_mode(
                app_key, app_obj, doc, pids, el, shots_dir, prefix=prefix
            )
            if result["canvas_size"] == [0, 0] and er.get("canvas_size", [0, 0])[0] > 0:
                result["canvas_size"] = er["canvas_size"]
            result["elements"].append(er)
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"[:400]
    finally:
        if doc is not None:
            try:
                if app_key in ("word", "excel"):
                    doc.Close(SaveChanges=False)
                else:
                    doc.Close()
            except Exception:
                pass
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

    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
