#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E402, E501
"""Strict real-click ATBOffice Qt GUI worker for ``edit-mode-audit``.

Runs under ``ATB_PY`` (PySide6 6.12+, NO ``PIL``/``numpy``/``win32com``/``yaml``).
Unlike ``crud_atb_worker.py``, this worker NEVER falls back to programmatic
``start_text_editing()``: if a real ``QTest`` mouse click / double-click cannot enter
edit mode on the exact target element, it explicitly records ``CLICK_FAILED``.
In ``--skip-ms-live`` mode it also renders 1x2 ``ATB Idle | ATB Edit`` sheets using
pure Qt (``QImage`` + ``QPainter``).
"""

from __future__ import annotations

import argparse
import atexit
import gc
import json
import os
import re
import shutil
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="ATBOffice strict real-click edit-mode worker")
    p.add_argument("--app", required=True, choices=("word", "excel", "powerpoint"))
    p.add_argument("--spec", required=True, help="Path to worker spec JSON")
    p.add_argument("--out", required=True, help="Path to output JSON")
    p.add_argument(
        "--visible", action="store_true", help="Show real Qt window instead of offscreen"
    )
    return p.parse_args()


def _a1_to_rc(ref: str) -> tuple[int, int]:
    m = re.fullmatch(r"\$?([A-Za-z]+)\$?(\d+)", ref.strip())
    if not m:
        raise ValueError(f"Invalid A1 reference: {ref!r}")
    col_str, row_str = m.group(1).upper(), m.group(2)
    col = 0
    for ch in col_str:
        col = col * 26 + (ord(ch) - ord("A") + 1)
    return int(row_str) - 1, col - 1


def _shape_text(shape: Any) -> str:
    body = getattr(shape, "text", None)
    if body is None:
        return ""
    return "\n".join(
        "".join(str(getattr(r, "text", "")) for r in (getattr(p, "runs", None) or []))
        for p in (getattr(body, "paragraphs", None) or [])
    )


def _para_text(para: Any) -> str:
    return "".join(str(getattr(it, "text", "")) for it in (getattr(para, "runs", None) or []))


def _rect_dict(rect: Any) -> dict[str, int]:
    return {
        "x": int(rect.x()),
        "y": int(rect.y()),
        "width": int(rect.width()),
        "height": int(rect.height()),
    }


def main() -> int:
    args = _parse_args()
    if not args.visible:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    import PySide6.QtCore as _qtcore
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, QRect, QSettings, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (
        QApplication,
        QDialog,
        QFileDialog,
        QInputDialog,
        QMainWindow,
        QMessageBox,
    )

    isolated_root = Path(tempfile.mkdtemp(prefix="atboffice-ema-worker-"))
    orig_qsettings = QSettings

    class _IsolatedQSettings(orig_qsettings):  # type: ignore[misc]
        def __init__(self, *s_args: Any, **s_kwargs: Any) -> None:
            if len(s_args) in (1, 2) and all(isinstance(a, str) for a in s_args) and not s_kwargs:
                org = s_args[0]
                name = s_args[1] if len(s_args) == 2 else org
                ini = str(isolated_root / "settings" / f"{org}__{name}.ini")
                super().__init__(ini, orig_qsettings.Format.IniFormat)
            else:
                super().__init__(*s_args, **s_kwargs)

    for sub in ("home", "xdg_config", "xdg_data", "tmp", "settings"):
        (isolated_root / sub).mkdir(parents=True, exist_ok=True)
    os.environ["HOME"] = str(isolated_root / "home")
    os.environ["XDG_CONFIG_HOME"] = str(isolated_root / "xdg_config")
    os.environ["XDG_DATA_HOME"] = str(isolated_root / "xdg_data")
    os.environ["TMPDIR"] = str(isolated_root / "tmp")
    _qtcore.QSettings = _IsolatedQSettings  # type: ignore[misc]

    import atboffice.core.settings as _settings_mod

    _settings_mod.QSettings = _IsolatedQSettings  # type: ignore[attr-defined]
    _settings_mod.AppSettings.reset_instance()

    from atboffice.core.app import create_application
    from atboffice.core.window_manager import WindowManager
    from atboffice.modules.spreadsheet.models.excel_units import set_screen_scale
    from scripts.office_diff.capture import (
        drain_event_loop,
        fit_region_to_size,
        reference_screen_scale,
        wait_for_embedded_fonts,
    )
    from scripts.office_diff.regions import resolve_region_widget

    dialog_log: list[str] = []

    def _install_interceptors() -> None:
        def _cap(kind: str):
            def _fn(_parent=None, title="", text="", *_a, **_kw):
                dialog_log.append(f"{kind}: {title} - {text}")
                return QMessageBox.StandardButton.Ok

            return _fn

        QMessageBox.critical = _cap("critical")  # type: ignore[assignment]
        QMessageBox.warning = _cap("warning")  # type: ignore[assignment]
        QMessageBox.information = lambda *_a, **_kw: QMessageBox.StandardButton.Ok  # type: ignore[assignment]
        QMessageBox.question = lambda *_a, **_kw: QMessageBox.StandardButton.Yes  # type: ignore[assignment]
        QMessageBox.exec = lambda self, *_a, **_kw: QMessageBox.StandardButton.Ok  # type: ignore[assignment]
        QMessageBox.exec_ = lambda self, *_a, **_kw: QMessageBox.StandardButton.Ok  # type: ignore[assignment]
        QDialog.exec = lambda self, *_a, **_kw: QDialog.DialogCode.Accepted  # type: ignore[assignment]
        QDialog.exec_ = lambda self, *_a, **_kw: QDialog.DialogCode.Accepted  # type: ignore[assignment]
        QFileDialog.getSaveFileName = staticmethod(lambda *_a, **_kw: ("", ""))  # type: ignore[assignment]
        QFileDialog.getOpenFileName = staticmethod(lambda *_a, **_kw: ("", ""))  # type: ignore[assignment]
        QInputDialog.getText = staticmethod(lambda *_a, **_kw: ("", False))  # type: ignore[assignment]

    def _cleanup_windows() -> None:
        app_inst = QApplication.instance()
        if app_inst is None:
            return
        for w in list(app_inst.topLevelWidgets()):
            if isinstance(w, QMainWindow) and hasattr(w, "set_modified"):
                try:
                    w.set_modified(False)
                except Exception:
                    pass
            try:
                w.close()
                w.deleteLater()
            except Exception:
                pass
        app_inst.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app_inst.processEvents()
        gc.collect()

    def _grab_canvas(win: Any, app_key: str, out_png: Path) -> Any:
        widget = resolve_region_widget(win, app_key, "canvas")
        if widget is None:
            widget = win.centralWidget() or win
        drain_event_loop(4)
        pix = widget.grab()
        out_png.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(out_png), "PNG")
        return pix

    def _save_crop(
        pix: Any, rect: QRect, out_png: Path, *, pad: int = 0, inset: int = 0
    ) -> tuple[str, dict[str, int] | None]:
        bounds = QRect(0, 0, pix.width(), pix.height())
        r = rect.adjusted(-pad, -pad, pad, pad).intersected(bounds)
        if inset > 0 and r.width() > inset * 2 + 8 and r.height() > inset * 2 + 8:
            r = r.adjusted(inset, inset, -inset, -inset)
        if r.width() < 8 or r.height() < 8:
            return "", None
        crop = pix.copy(r)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        crop.save(str(out_png), "PNG")
        return str(out_png), _rect_dict(r)

    def _compose_2panel_qt(
        idle_png: Path,
        edit_png: Path,
        out_png: Path,
        *,
        title: str,
        subtitle: str,
        panel_w: int = 640,
        panel_h: int = 400,
    ) -> str:
        header_h, label_h, gap, margin = 56, 26, 10, 12
        total_w = margin * 2 + panel_w * 2 + gap
        total_h = margin * 2 + header_h + label_h + panel_h
        img = QImage(total_w, total_h, QImage.Format.Format_RGB32)
        img.fill(QColor(244, 246, 250))

        painter = QPainter(img)
        painter.fillRect(0, 0, total_w, header_h, QColor(32, 48, 74))
        painter.setPen(QColor(255, 255, 255))
        f_title = QFont()
        f_title.setPointSize(11)
        f_title.setBold(True)
        painter.setFont(f_title)
        painter.drawText(margin, 24, title[:100])
        painter.setPen(QColor(210, 224, 245))
        f_sub = QFont()
        f_sub.setPointSize(9)
        painter.setFont(f_sub)
        painter.drawText(margin, 44, subtitle[:130])

        panels = [("ATBOffice — Idle", idle_png), ("ATBOffice — Edit Mode", edit_png)]
        for col, (lbl, p_path) in enumerate(panels):
            px = margin + col * (panel_w + gap)
            py = header_h + margin
            painter.fillRect(px, py, panel_w, label_h, QColor(33, 115, 70))
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(px + 8, py + 17, lbl)
            by = py + label_h
            painter.fillRect(px, by, panel_w, panel_h, QColor(255, 255, 255))
            painter.setPen(QColor(180, 190, 205))
            painter.drawRect(px, by, panel_w, panel_h)
            if p_path.is_file():
                pimg = QImage(str(p_path))
                if not pimg.isNull():
                    scaled = pimg.scaled(
                        panel_w - 4,
                        panel_h - 4,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    ox = px + (panel_w - scaled.width()) // 2
                    oy = by + (panel_h - scaled.height()) // 2
                    painter.drawImage(ox, oy, scaled)
        painter.end()
        out_png.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(out_png), "PNG")
        return str(out_png)

    _install_interceptors()
    app_qt = QApplication.instance()
    if app_qt is None:
        app_qt = create_application(["edit_mode_atb_worker"])
    atexit.register(_cleanup_windows)

    app_key = args.app
    atb_copy = Path(spec["atb_copy"])
    shots_dir = Path(spec["shots_dir"])
    elements: list[dict[str, Any]] = list(spec.get("elements") or [])
    target_size_raw = spec.get("target_canvas_size")
    compose_2panel = bool(spec.get("compose_2panel", False))
    shots_dir.mkdir(parents=True, exist_ok=True)

    result: dict[str, Any] = {
        "app": app_key,
        "atb_copy": str(atb_copy),
        "canvas_size": [0, 0],
        "elements": [],
        "dialogs": dialog_log,
        "error": "",
    }

    win = None
    try:
        wm = WindowManager.get_instance()
        if app_key == "word":
            win = wm.open_quire(str(atb_copy))
        elif app_key == "excel":
            set_screen_scale(reference_screen_scale(), pin=True)
            win = wm.open_ledger(str(atb_copy))
        else:
            win = wm.open_lectern(str(atb_copy))
        if win is None:
            raise RuntimeError(f"Failed to open {atb_copy} in {app_key}")

        win.resize(1440, 900)
        win.show()
        drain_event_loop(10)
        if hasattr(win, "fit_to_window"):
            win.fit_to_window()
            drain_event_loop(5)
        if app_key == "excel":
            win.spreadsheet_view.zoom_reset()
            drain_event_loop(4)
        if app_key == "powerpoint":
            wait_for_embedded_fonts(win)
        if (
            isinstance(target_size_raw, list)
            and len(target_size_raw) == 2
            and int(target_size_raw[0]) >= 200
            and int(target_size_raw[1]) >= 200
        ):
            fit_region_to_size(
                win, app_key, "canvas", (int(target_size_raw[0]), int(target_size_raw[1]))
            )
            drain_event_loop(5)

        cwidget = resolve_region_widget(win, app_key, "canvas") or win.centralWidget() or win
        result["canvas_size"] = [int(cwidget.width()), int(cwidget.height())]

        # ---- Element probes ----
        def _probe_ppt(el: dict[str, Any], rec: dict[str, Any], prefix: str) -> None:
            from atboffice.modules.presentation.tools import table_ops

            ws = win.presentation_view.workspace
            loc = dict(el.get("locator") or {})
            kind = str(el.get("kind") or "")
            slide_idx = int(loc.get("slide", 0))
            if not (0 <= slide_idx < len(win.presentation.slides)):
                rec["reason"] = f"slide_out_of_range:{slide_idx}"
                return
            ws.set_current_slide_index(slide_idx)
            drain_event_loop(6)

            slide = ws.current_slide
            shapes = list(getattr(slide, "shapes", []) or [])
            target = None
            name = str(loc.get("shape_name") or "").strip()
            snippet = str(loc.get("text_contains") or loc.get("text_snippet") or "").strip().lower()
            if name:
                target = next((s for s in shapes if str(getattr(s, "name", "")) == name), None)
            if target is None and snippet:
                target = next((s for s in shapes if snippet in _shape_text(s).lower()), None)
            if target is None and loc.get("shape_index") is not None:
                i = int(loc["shape_index"])
                if 0 <= i < len(shapes):
                    target = shapes[i]
            if target is None:
                rec["reason"] = "shape_not_found"
                return
            item = ws.scene.get_shape_item(target.id)
            if item is None:
                rec["reason"] = "shape_item_not_found"
                return

            view = ws.canvas_view
            vp = view.viewport()
            item_scene_rect = item.sceneBoundingRect()
            if kind == "table_cell" and getattr(target, "tbl", None):
                tbl = target.tbl
                r_i = int(loc.get("row", 0))
                c_i = int(loc.get("col", 0))
                n_r, n_c = table_ops.dims(tbl)
                if not (0 <= r_i < n_r and 0 <= c_i < n_c):
                    rec["reason"] = f"table_cell_out_of_range:{r_i},{c_i}"
                    return
                row_hs = list(tbl.get("row_heights") or []) or [float(target.h) / max(1, n_r)] * n_r
                col_ws = list(tbl.get("col_widths") or []) or [float(target.w) / max(1, n_c)] * n_c
                sx_scale = item_scene_rect.width() / max(1.0, sum(col_ws))
                sy_scale = item_scene_rect.height() / max(1.0, sum(row_hs))
                cx0 = item_scene_rect.left() + sum(col_ws[:c_i]) * sx_scale
                cy0 = item_scene_rect.top() + sum(row_hs[:r_i]) * sy_scale
                cw = col_ws[c_i] * sx_scale
                ch = row_hs[r_i] * sy_scale
                vp_rect = view.mapFromScene(cx0, cy0, cw, ch).boundingRect()
            else:
                vp_rect = view.mapFromScene(item_scene_rect).boundingRect()

            idle_full = shots_dir / f"{prefix}_atb_idle_full.png"
            idle_pix = _grab_canvas(win, app_key, idle_full)
            rec["idle_full_png"] = str(idle_full)
            rec["idle_crop_png"], rec["crop_rect"] = _save_crop(
                idle_pix, vp_rect, shots_dir / f"{prefix}_atb_idle_crop.png", pad=16
            )
            rec["idle_inner_crop_png"], _ = _save_crop(
                idle_pix, vp_rect, shots_dir / f"{prefix}_atb_idle_inner.png", inset=4
            )

            # Strict real mouse click + double-click — NO silent fallback!
            center = vp_rect.center()
            QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=center)
            drain_event_loop(3)
            QTest.mouseDClick(vp, Qt.MouseButton.LeftButton, pos=center)
            drain_event_loop(5)

            ed = getattr(item, "_text_editor", None)
            if not (getattr(item, "is_editing_text", False) and ed is not None):
                rec["status"] = "CLICK_FAILED"
                rec["click_failed"] = True
                rec["reason"] = "double_click_did_not_enter_edit_mode"
                return

            if kind == "table_cell":
                ed_r = getattr(ed, "row", None)
                ed_c = getattr(ed, "col", None)
                if getattr(item, "_editing_cell", None) is None or (ed_r, ed_c) != (
                    int(loc.get("row", 0)),
                    int(loc.get("col", 0)),
                ):
                    rec["status"] = "CLICK_FAILED"
                    rec["click_failed"] = True
                    rec["reason"] = f"table_cell_mismatch:({ed_r},{ed_c})"
                    item.finish_text_editing()
                    return
                rec["matched_name"] = f"{getattr(target, 'name', '')}[{ed_r},{ed_c}]"
            else:
                actual_name = str(getattr(target, "name", ""))
                if name and actual_name and actual_name != name:
                    rec["status"] = "CLICK_FAILED"
                    rec["click_failed"] = True
                    rec["reason"] = f"shape_name_mismatch:{actual_name}!={name}"
                    item.finish_text_editing()
                    return
                rec["matched_name"] = actual_name

            rec["identity_verified"] = True
            rec["status"] = "OK"
            edit_full = shots_dir / f"{prefix}_atb_edit_full.png"
            edit_pix = _grab_canvas(win, app_key, edit_full)
            rec["edit_full_png"] = str(edit_full)
            rec["edit_crop_png"], _ = _save_crop(
                edit_pix, vp_rect, shots_dir / f"{prefix}_atb_edit_crop.png", pad=16
            )
            rec["edit_inner_crop_png"], _ = _save_crop(
                edit_pix, vp_rect, shots_dir / f"{prefix}_atb_edit_inner.png", inset=4
            )
            item.finish_text_editing()
            ws.scene.clearSelection()
            drain_event_loop(4)

        def _probe_xl(el: dict[str, Any], rec: dict[str, Any], prefix: str) -> None:
            sv = win.spreadsheet_view
            wb = sv.workbook
            ec = sv.editor_controller
            loc = dict(el.get("locator") or {})
            sheet_name = loc.get("sheet")
            if sheet_name and wb is not None:
                for i, sh in enumerate(wb.sheets):
                    if sh.name == sheet_name:
                        wb.set_active_sheet_index(i)
                        drain_event_loop(3)
                        break
            ref = str(loc.get("cell") or "A1")
            r, c = _a1_to_rc(ref)
            merge_fn = getattr(sv.model, "get_merge_range", None)
            m = merge_fn(r, c) if merge_fn is not None else None
            exp_r, exp_c = (m[0], m[1]) if m is not None else (r, c)

            sv.grid.reveal(exp_r, exp_c)
            sv.selection.select_cell(exp_r, exp_c)
            sv.grid.viewport().update()
            drain_event_loop(4)

            cell_rect = sv.grid.cell_rect(exp_r, exp_c)
            idle_full = shots_dir / f"{prefix}_atb_idle_full.png"
            idle_pix = _grab_canvas(win, app_key, idle_full)
            rec["idle_full_png"] = str(idle_full)
            rec["cell_rect"] = _rect_dict(cell_rect)
            rec["idle_crop_png"], rec["crop_rect"] = _save_crop(
                idle_pix, cell_rect, shots_dir / f"{prefix}_atb_idle_crop.png", pad=16
            )
            rec["idle_inner_crop_png"], _ = _save_crop(
                idle_pix, cell_rect, shots_dir / f"{prefix}_atb_idle_inner.png", inset=2
            )

            # Strict real double-click — NO silent fallback!
            QTest.mouseDClick(sv.grid.viewport(), Qt.MouseButton.LeftButton, pos=cell_rect.center())
            drain_event_loop(5)

            if not ec.is_active:
                rec["status"] = "CLICK_FAILED"
                rec["click_failed"] = True
                rec["reason"] = "double_click_did_not_enter_cell_edit"
                return
            if (ec.active_row, ec.active_col) != (exp_r, exp_c):
                rec["status"] = "CLICK_FAILED"
                rec["click_failed"] = True
                rec["reason"] = (
                    f"cell_mismatch:({ec.active_row},{ec.active_col})!=({exp_r},{exp_c})"
                )
                ec.cancel()
                return

            rec["identity_verified"] = True
            rec["status"] = "OK"
            rec["matched_name"] = f"{sv.model.name}!{ref.upper()}"
            rec["editor_rect"] = _rect_dict(ec.in_cell_editor.geometry())
            edit_full = shots_dir / f"{prefix}_atb_edit_full.png"
            edit_pix = _grab_canvas(win, app_key, edit_full)
            rec["edit_full_png"] = str(edit_full)
            rec["edit_crop_png"], _ = _save_crop(
                edit_pix, cell_rect, shots_dir / f"{prefix}_atb_edit_crop.png", pad=16
            )
            rec["edit_inner_crop_png"], _ = _save_crop(
                edit_pix, cell_rect, shots_dir / f"{prefix}_atb_edit_inner.png", inset=2
            )
            ec.cancel()
            drain_event_loop(3)

        def _probe_wd(el: dict[str, Any], rec: dict[str, Any], prefix: str) -> None:
            from atboffice.modules.writer.models.document import Paragraph
            from atboffice.modules.writer.models.table import Table
            from atboffice.modules.writer.views.caret_controller import DocPos, Selection

            canvas = win.writer_view.canvas_view
            loc = dict(el.get("locator") or {})
            kind = str(el.get("kind") or "")
            idle_full = shots_dir / f"{prefix}_atb_idle_full.png"
            idle_pix = _grab_canvas(win, app_key, idle_full)
            rec["idle_full_png"] = str(idle_full)

            if kind == "header_footer":
                pages = canvas.pagination.pages
                if not pages:
                    rec["reason"] = "no_pages"
                    return
                page = pages[0]
                page_rect = canvas.page_rect_canvas(0)
                sx = canvas.horizontalScrollBar().value()
                sy = canvas.verticalScrollBar().value()
                hf_kind = str(loc.get("hf_kind") or "hdr").lower()
                if hf_kind in ("hdr", "header"):
                    band_y = max(4.0, canvas.pt_to_px(page.body_top) * 0.5)
                    target_pt = QPoint(
                        int(page_rect.center().x() - sx), int(page_rect.top() - sy + band_y)
                    )
                    crop_r = QRect(
                        int(page_rect.left() - sx),
                        int(page_rect.top() - sy),
                        int(page_rect.width()),
                        max(40, int(canvas.pt_to_px(page.body_top))),
                    )
                else:
                    ftr_px = max(30.0, canvas.pt_to_px(page.body_bottom_gap))
                    target_pt = QPoint(
                        int(page_rect.center().x() - sx),
                        int(page_rect.bottom() - sy - ftr_px * 0.5),
                    )
                    crop_r = QRect(
                        int(page_rect.left() - sx),
                        int(page_rect.bottom() - sy - ftr_px),
                        int(page_rect.width()),
                        int(ftr_px),
                    )
                rec["idle_crop_png"], rec["crop_rect"] = _save_crop(
                    idle_pix, crop_r, shots_dir / f"{prefix}_atb_idle_crop.png"
                )
                QTest.mouseDClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=target_pt)
                drain_event_loop(5)
                if getattr(canvas, "hf_edit_kind", None) != hf_kind:
                    rec["status"] = "CLICK_FAILED"
                    rec["click_failed"] = True
                    rec["reason"] = f"hf_not_entered:{getattr(canvas, 'hf_edit_kind', None)}"
                    return
                rec["identity_verified"] = True
                rec["status"] = "OK"
                rec["matched_name"] = f"hf:{hf_kind}"
                edit_full = shots_dir / f"{prefix}_atb_edit_full.png"
                edit_pix = _grab_canvas(win, app_key, edit_full)
                rec["edit_full_png"] = str(edit_full)
                rec["edit_crop_png"], _ = _save_crop(
                    edit_pix, crop_r, shots_dir / f"{prefix}_atb_edit_crop.png"
                )
                canvas.exit_header_footer_mode()
                drain_event_loop(4)
                return

            if kind == "floating_textbox":
                target_name = str(loc.get("shape_name") or "").strip()
                target_item = None
                for b in canvas.doc.main.blocks:
                    if not isinstance(b, Paragraph):
                        continue
                    for r in getattr(b, "runs", []):
                        if (
                            getattr(r, "t", "") == "textbox"
                            or getattr(r, "story", None) is not None
                        ):
                            rname = str(getattr(r, "name", ""))
                            if not target_name or rname == target_name:
                                target_item = r
                                break
                    if target_item is not None:
                        break
                if target_item is None:
                    rec["reason"] = "floating_textbox_not_found"
                    return
                f_rect = None
                for fbox in getattr(canvas, "_float_rects", None) or []:
                    if getattr(fbox, "item", None) is target_item:
                        f_rect = fbox.rect
                        break
                if f_rect is None and hasattr(canvas, "float_rect_viewport"):
                    f_rect = canvas.float_rect_viewport(target_item)
                if f_rect is None:
                    rec["status"] = "CLICK_FAILED"
                    rec["click_failed"] = True
                    rec["reason"] = "textbox_viewport_rect_unavailable"
                    return
                vp_rect = f_rect.toRect() if hasattr(f_rect, "toRect") else f_rect
                rec["idle_crop_png"], rec["crop_rect"] = _save_crop(
                    idle_pix, vp_rect, shots_dir / f"{prefix}_atb_idle_crop.png", pad=16
                )
                QTest.mouseDClick(
                    canvas.viewport(), Qt.MouseButton.LeftButton, pos=vp_rect.center()
                )
                drain_event_loop(5)
                if canvas.selected_float() is None:
                    rec["status"] = "CLICK_FAILED"
                    rec["click_failed"] = True
                    rec["reason"] = "double_click_did_not_enter_textbox"
                    return
                rec["identity_verified"] = True
                rec["status"] = "OK"
                rec["matched_name"] = str(getattr(target_item, "name", "textbox"))
                edit_full = shots_dir / f"{prefix}_atb_edit_full.png"
                edit_pix = _grab_canvas(win, app_key, edit_full)
                rec["edit_full_png"] = str(edit_full)
                rec["edit_crop_png"], _ = _save_crop(
                    edit_pix, vp_rect, shots_dir / f"{prefix}_atb_edit_crop.png", pad=16
                )
                canvas.select_float(None, None)
                drain_event_loop(3)
                return

            # table_cell or styled_paragraph -> collapsed caret via real single click
            target_para = None
            if kind == "table_cell":
                tables = [b for b in canvas.doc.main.blocks if isinstance(b, Table)]
                t_i = int(loc.get("table_index", 0))
                r_i = int(loc.get("row", 0))
                c_i = int(loc.get("col", 0))
                if not (0 <= t_i < len(tables)):
                    rec["reason"] = f"table_out_of_range:{t_i}"
                    return
                tbl = tables[t_i]
                cell = tbl.rows[r_i].cells[c_i]
                target_para = next((b for b in cell.blocks if isinstance(b, Paragraph)), None)
            else:
                paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
                needle = (
                    str(loc.get("paragraph_text_contains") or loc.get("text_snippet") or "")
                    .strip()
                    .lower()
                )
                if needle:
                    target_para = next((p for p in paras if needle in _para_text(p).lower()), None)
                if target_para is None and loc.get("paragraph_index") is not None:
                    pi = int(loc["paragraph_index"])
                    if 0 <= pi < len(paras):
                        target_para = paras[pi]
            if target_para is None:
                rec["reason"] = "paragraph_not_found"
                return

            # Measure target position from layout without mutating document, then click real viewport point.
            page_idx, start_pt, end_pt = canvas.caret_line(DocPos(target_para.id, 0))
            page_rect = canvas.page_rect_canvas(page_idx)
            sx = canvas.horizontalScrollBar().value()
            sy = canvas.verticalScrollBar().value()
            vx = int(round(page_rect.left() - sx + canvas.pt_to_px(min(start_pt.x(), end_pt.x()))))
            vy = int(round(page_rect.top() - sy + canvas.pt_to_px(min(start_pt.y(), end_pt.y()))))
            vh = max(16, int(round(canvas.pt_to_px(abs(end_pt.y() - start_pt.y())))))
            target_pt = QPoint(max(4, vx + 6), max(4, vy + vh // 2))
            crop_r = QRect(max(0, vx - 24), max(0, vy - 12), 280, vh + 24)

            rec["idle_crop_png"], rec["crop_rect"] = _save_crop(
                idle_pix, crop_r, shots_dir / f"{prefix}_atb_idle_crop.png"
            )
            # Ensure initial caret is elsewhere when possible so click truly hits target_para.
            QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=target_pt)
            drain_event_loop(4)
            if canvas.controller.pos.para_id != target_para.id:
                rec["status"] = "CLICK_FAILED"
                rec["click_failed"] = True
                rec["reason"] = (
                    f"caret_para_mismatch:{canvas.controller.pos.para_id}!={target_para.id}"
                )
                return
            # Ensure collapsed caret matching Word Selection.Collapse(1).
            canvas.controller.selection = Selection(canvas.controller.pos, canvas.controller.pos)
            rec["identity_verified"] = True
            rec["status"] = "OK"
            rec["matched_name"] = _para_text(target_para)[:40]
            edit_full = shots_dir / f"{prefix}_atb_edit_full.png"
            edit_pix = _grab_canvas(win, app_key, edit_full)
            rec["edit_full_png"] = str(edit_full)
            rec["edit_crop_png"], _ = _save_crop(
                edit_pix, crop_r, shots_dir / f"{prefix}_atb_edit_crop.png"
            )
            _ = QPointF  # keep typing import active cleanly

        for idx, el in enumerate(elements, start=1):
            prefix = f"el_{idx:02d}"
            rec: dict[str, Any] = {
                "element_id": str(el.get("element_id") or prefix),
                "kind": str(el.get("kind") or ""),
                "status": "CLICK_FAILED",
                "identity_verified": False,
                "click_failed": False,
                "reason": "",
                "matched_name": "",
                "idle_full_png": "",
                "edit_full_png": "",
                "idle_crop_png": "",
                "edit_crop_png": "",
                "idle_inner_crop_png": "",
                "edit_inner_crop_png": "",
                "two_panel_png": "",
            }
            try:
                if app_key == "powerpoint":
                    _probe_ppt(el, rec, prefix)
                elif app_key == "excel":
                    _probe_xl(el, rec, prefix)
                else:
                    _probe_wd(el, rec, prefix)
            except Exception as exc:
                rec["status"] = "CLICK_FAILED"
                rec["click_failed"] = True
                rec["reason"] = f"worker_error:{type(exc).__name__}:{exc}"[:260]

            if compose_2panel and rec.get("idle_full_png") and rec.get("edit_full_png"):
                src_i = Path(rec.get("idle_crop_png") or rec["idle_full_png"])
                src_e = Path(rec.get("edit_crop_png") or rec["edit_full_png"])
                two_path = shots_dir / f"{prefix}_2panel_atb.png"
                rec["two_panel_png"] = _compose_2panel_qt(
                    src_i,
                    src_e,
                    two_path,
                    title=f"{atb_copy.name} | {rec['element_id']} ({rec['kind']})",
                    subtitle=f"status={rec['status']} matched={rec['matched_name']}",
                )
            result["elements"].append(rec)
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"[:900]
    finally:
        if win is not None:
            try:
                if hasattr(win, "set_modified"):
                    win.set_modified(False)
                win.close()
                win.deleteLater()
            except Exception:
                pass
        _cleanup_windows()
        shutil.rmtree(isolated_root, ignore_errors=True)

    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
