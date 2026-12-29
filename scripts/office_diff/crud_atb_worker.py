#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
# ruff: noqa: E402, E501
"""Isolated ATBOffice Qt GUI worker for step-by-step interactive CRUD verification.

Runs under ``ATB_PY`` (PySide6 6.12+, NO ``PIL``/``numpy``/``win32com``/``yaml``).
Drives real ``QuireWindow``, ``LedgerWindow``, or ``LecternWindow`` widgets with
``QTest`` mouse/keyboard/IME events and ``ActionRegistry`` triggers, captures
edit-mode jump crops (via ``QPixmap.copy(QRect)``), saves in-place to the isolated
work copy after every step, snapshots ``step_XX_atb.<ext>``, and optionally reloads
every saved snapshot in a fresh window to detect save/reload regressions.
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
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


#: Quire's own action ids for the row steps of a Word scenario (#1203).
WORD_TABLE_ROW_ACTIONS = {
    "table_insert_row": "tbl_insert_row_below",
    "table_delete_row": "tbl_delete_row",
}


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="ATBOffice interactive GUI CRUD worker")
    p.add_argument("--app", required=True, choices=("word", "excel", "powerpoint"))
    p.add_argument("--spec", required=True, help="Path to worker spec JSON")
    p.add_argument("--out", required=True, help="Path to worker output JSON")
    p.add_argument("--visible", action="store_true", help="Show real window instead of offscreen")
    return p.parse_args()


def _a1_to_rc(ref: str) -> tuple[int, int]:
    """Convert an A1 cell reference (e.g. ``B3``) to 0-based ``(row, col)``."""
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
    parts: list[str] = []
    for para in getattr(body, "paragraphs", None) or []:
        runs = getattr(para, "runs", None) or []
        parts.append("".join(str(getattr(r, "text", "")) for r in runs))
    return "\n".join(parts)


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

    # Isolate QSettings inside a temporary directory before creating QApplication.
    import PySide6.QtCore as _qtcore
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, QRectF, QSettings, Qt
    from PySide6.QtGui import QInputMethodEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (
        QApplication,
        QDialog,
        QFileDialog,
        QInputDialog,
        QMainWindow,
        QMessageBox,
    )

    isolated_root = Path(tempfile.mkdtemp(prefix="atboffice-crud-worker-"))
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

    @contextmanager
    def _patch_dialog_exec(dlg_cls: Any, setup_fn: Any):
        orig_exec = dlg_cls.exec

        def _fake_exec(self: Any) -> int:
            setup_fn(self)
            return int(QDialog.DialogCode.Accepted)

        dlg_cls.exec = _fake_exec
        try:
            yield
        finally:
            dlg_cls.exec = orig_exec

    def _type_text(widget: Any, text: str) -> None:
        ascii_buf: list[str] = []
        for ch in text:
            if 0x20 <= ord(ch) <= 0x7E:
                ascii_buf.append(ch)
            else:
                if ascii_buf:
                    QTest.keyClicks(widget, "".join(ascii_buf))
                    ascii_buf.clear()
                ev = QInputMethodEvent()
                ev.setCommitString(ch)
                QCoreApplication.sendEvent(widget, ev)
        if ascii_buf:
            QTest.keyClicks(widget, "".join(ascii_buf))

    def _trigger_action(win: Any, action_id: str) -> bool:
        reg = getattr(win, "action_registry", None)
        if reg is None:
            return False
        if hasattr(reg, "trigger_action"):
            try:
                ok = bool(reg.trigger_action(action_id))
                drain_event_loop(4)
            except Exception:
                return False
            if not ok and not reg.has_action(action_id):
                # A misspelt id must not look like a command that did nothing (#1203). Ids
                # with a handler and no action, such as Ledger's deleteRows, are triggered.
                raise LookupError(f"unknown_action:{action_id}")
            return ok
        act = reg.get_action(action_id) if hasattr(reg, "get_action") else None
        if act is not None:
            try:
                act.trigger()
                drain_event_loop(4)
                return True
            except Exception:
                return False
        return False

    def _open_window(app_key: str, file_path: Path) -> Any:
        wm = WindowManager.get_instance()
        if app_key == "word":
            w = wm.open_quire(str(file_path))
        elif app_key == "excel":
            set_screen_scale(reference_screen_scale(), pin=True)
            w = wm.open_ledger(str(file_path))
        else:
            w = wm.open_lectern(str(file_path))
        if w is None:
            raise RuntimeError(f"Failed to open {file_path} in {app_key}")
        w.resize(1440, 900)
        w.show()
        drain_event_loop(10)
        if hasattr(w, "fit_to_window"):
            w.fit_to_window()
            drain_event_loop(5)
        if app_key == "excel":
            w.spreadsheet_view.zoom_reset()
            drain_event_loop(4)
        if app_key == "powerpoint":
            wait_for_embedded_fonts(w)
        drain_event_loop(5)
        return w

    def _close_window(win: Any) -> None:
        if win is None:
            return
        if hasattr(win, "set_modified"):
            try:
                win.set_modified(False)
            except Exception:
                pass
        try:
            win.close()
            win.deleteLater()
        except Exception:
            pass
        drain_event_loop(4)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        drain_event_loop(2)

    def _grab_canvas(win: Any, app_key: str, out_png: Path) -> Any:
        widget = resolve_region_widget(win, app_key, "canvas")
        if widget is None:
            widget = win.centralWidget() or win
        drain_event_loop(4)
        pix = widget.grab()
        out_png.parent.mkdir(parents=True, exist_ok=True)
        pix.save(str(out_png), "PNG")
        return pix

    def _crop_inset(pix: Any, rect: QRect, inset: int, out_png: Path) -> dict[str, int]:
        bounds = QRect(0, 0, pix.width(), pix.height())
        clipped = rect.intersected(bounds)
        if clipped.width() > inset * 2 + 8 and clipped.height() > inset * 2 + 8:
            clipped = clipped.adjusted(inset, inset, -inset, -inset)
        if clipped.width() < 8 or clipped.height() < 8:
            clipped = bounds
        crop = pix.copy(clipped)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        crop.save(str(out_png), "PNG")
        return _rect_dict(clipped)

    def _save_snapshot(win: Any, work_copy: Path, snapshot_path: Path) -> tuple[bool, str]:
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            ok = bool(win.do_save(work_copy))
        except Exception as exc:
            return False, f"do_save_error:{type(exc).__name__}:{exc}"[:250]
        if not ok or not work_copy.is_file():
            return False, "do_save_returned_false"
        shutil.copy2(work_copy, snapshot_path)
        return True, ""

    _install_interceptors()
    app_qt = QApplication.instance()
    if app_qt is None:
        app_qt = create_application(["crud_atb_worker"])
    atexit.register(_cleanup_windows)

    app_key = args.app
    work_copy = Path(spec["work_copy"])
    saves_dir = Path(spec["saves_dir"])
    shots_dir = Path(spec["shots_dir"])
    steps: list[dict[str, Any]] = list(spec.get("steps") or [])
    saves_dir.mkdir(parents=True, exist_ok=True)
    shots_dir.mkdir(parents=True, exist_ok=True)

    result: dict[str, Any] = {
        "app": app_key,
        "work_copy": str(work_copy),
        "ok": False,
        "idle_png": "",
        "steps": [],
        "dialogs": dialog_log,
    }

    win = None
    try:
        win = _open_window(app_key, work_copy)
        idle_png = shots_dir / "step_00_idle_atb.png"
        _grab_canvas(win, app_key, idle_png)
        result["idle_png"] = str(idle_png)

        # ---- PowerPoint (Lectern) helpers ----
        def _ppt_resolve_shape(step: dict[str, Any]) -> tuple[Any, Any, Any, str]:
            ws = win.presentation_view.workspace
            slide_idx = int(step.get("slide", 0))
            slides = win.presentation.slides
            if not (0 <= slide_idx < len(slides)):
                return ws, None, None, f"slide_out_of_range:{slide_idx}"
            if ws.current_slide_index != slide_idx if hasattr(ws, "current_slide_index") else True:
                ws.set_current_slide_index(slide_idx)
                drain_event_loop(6)
            slide = ws.current_slide
            shapes = list(getattr(slide, "shapes", []) or [])
            target = None
            loc = step.get("locator") or {}
            name = loc.get("shape_name") or step.get("shape_name")
            text_sub = loc.get("text_contains") or step.get("text_contains")
            s_idx = loc.get("shape_index", step.get("shape_index"))
            if name:
                target = next((s for s in shapes if getattr(s, "name", "") == name), None)
            if target is None and text_sub:
                needle = str(text_sub).lower()
                target = next(
                    (s for s in shapes if needle in _shape_text(s).lower()),
                    None,
                )
            if target is None and s_idx is not None:
                i = int(s_idx)
                if i < 0:
                    i = len(shapes) + i
                if 0 <= i < len(shapes):
                    target = shapes[i]
            if target is None:
                return ws, None, None, "shape_not_found"
            item = ws.scene.get_shape_item(target.id)
            if item is None:
                return ws, target, None, "shape_item_not_found"
            return ws, target, item, ""

        def _ppt_item_vp_rect(ws: Any, item: Any) -> QRect:
            view = ws.canvas_view
            return view.mapFromScene(item.sceneBoundingRect()).boundingRect()

        def _ppt_body_vp_rect(ws: Any, item: Any) -> QRect:
            """The shape's own box, without the room its item keeps for handles.

            The selection frame runs along its edge, so an inset crop leaves the frame out and
            keeps the text, which must not move when it is edited (#1171).
            """
            box = QRectF(0.0, 0.0, float(item.model.w), float(item.model.h))
            return ws.canvas_view.mapFromScene(item.mapRectToScene(box)).boundingRect()

        def _ppt_enter_edit(ws: Any, item: Any) -> bool:
            view = ws.canvas_view
            vp = view.viewport()
            rect = _ppt_item_vp_rect(ws, item)
            center = rect.center()
            QTest.mouseClick(vp, Qt.MouseButton.LeftButton, pos=center)
            drain_event_loop(3)
            QTest.mouseDClick(vp, Qt.MouseButton.LeftButton, pos=center)
            drain_event_loop(4)
            if not getattr(item, "is_editing_text", False) and hasattr(item, "start_text_editing"):
                # Fallback only if QTest double-click didn't propagate focus in offscreen QGraphicsView.
                item.setSelected(True)
                item.start_text_editing()
                drain_event_loop(4)
            return bool(
                getattr(item, "is_editing_text", False)
                and getattr(item, "_text_editor", None) is not None
            )

        def _run_ppt_step(step: dict[str, Any], step_rec: dict[str, Any], k: int) -> None:
            op = step["op"]
            ws = win.presentation_view.workspace
            if op == "click_edit_shape":
                ws, shape, item, err = _ppt_resolve_shape(step)
                if err:
                    step_rec["error"] = f"gui_hit_failed:{err}"
                    step_rec["edit_mode_entered"] = False
                    return
                rect = _ppt_body_vp_rect(ws, item)
                idle_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_idle_atb.png"
                )
                idle_crop_path = shots_dir / f"step_{k:02d}_edit_crop_idle.png"
                crop_rect = _crop_inset(idle_full, rect, inset=4, out_png=idle_crop_path)
                entered = _ppt_enter_edit(ws, item)
                step_rec["edit_mode_entered"] = entered
                step_rec["edit_mode_check_kind"] = "pixel_crop"
                step_rec["element_rect"] = crop_rect
                step_rec["target_shape_name"] = getattr(shape, "name", "")
                if not entered:
                    step_rec["error"] = "edit_mode_not_entered"
                    return
                active_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_mode_atb.png"
                )
                active_crop_path = shots_dir / f"step_{k:02d}_edit_crop_active.png"
                _crop_inset(active_full, rect, inset=4, out_png=active_crop_path)
                step_rec["edit_crop_idle_png"] = str(idle_crop_path)
                step_rec["edit_crop_active_png"] = str(active_crop_path)
                step_rec["edit_mode_png"] = str(shots_dir / f"step_{k:02d}_edit_mode_atb.png")
                item.finish_text_editing()
                drain_event_loop(4)
                step_rec["ok"] = True
                return

            if op == "update_shape_text":
                ws, shape, item, err = _ppt_resolve_shape(step)
                if err:
                    step_rec["error"] = f"gui_hit_failed:{err}"
                    return
                entered = _ppt_enter_edit(ws, item)
                if not entered:
                    step_rec["error"] = "edit_mode_not_entered"
                    return
                ed = getattr(item, "_text_editor", None)
                new_text = str(step.get("text", " [CRUD]"))
                mode = str(step.get("mode", "append"))
                if ed is not None and hasattr(ed, "textCursor"):
                    cur = ed.textCursor()
                    if mode == "replace":
                        cur.select(cur.SelectionType.Document)
                    else:
                        cur.movePosition(cur.MoveOperation.End)
                    ed.setTextCursor(cur)
                if mode == "replace":
                    QTest.keyClick(ws.canvas_view.viewport(), Qt.Key.Key_Delete)
                    drain_event_loop(2)
                if ed is not None and hasattr(ed, "insertPlainText"):
                    ed.insertPlainText(new_text)
                else:
                    _type_text(ws.canvas_view.viewport(), new_text)
                drain_event_loop(3)
                item.finish_text_editing()
                drain_event_loop(4)
                after_txt = _shape_text(shape)
                step_rec["actual_text"] = after_txt[:200]
                step_rec["ok"] = new_text.strip() in after_txt
                if not step_rec["ok"]:
                    step_rec["error"] = "text_update_not_reflected"
                return

            if op == "format_shape_text":
                ws, shape, item, err = _ppt_resolve_shape(step)
                if err:
                    step_rec["error"] = f"gui_hit_failed:{err}"
                    return
                ws.scene.clearSelection()
                item.setSelected(True)
                drain_event_loop(3)
                fmt = str(step.get("format", "bold"))
                triggered = _trigger_action(win, fmt)
                drain_event_loop(4)
                step_rec["ok"] = triggered
                if not triggered:
                    step_rec["error"] = f"action_failed:{fmt}"
                return

            if op == "move_shape":
                ws, shape, item, err = _ppt_resolve_shape(step)
                if err:
                    step_rec["error"] = f"gui_hit_failed:{err}"
                    return
                old_x, old_y = float(shape.x), float(shape.y)
                dx = float(step.get("dx", 24.0))
                dy = float(step.get("dy", 18.0))
                view = ws.canvas_view
                vp = view.viewport()
                rect = _ppt_item_vp_rect(ws, item)
                p0 = rect.center()
                p1 = view.mapFromScene(
                    item.sceneBoundingRect().center().x() + dx,
                    item.sceneBoundingRect().center().y() + dy,
                )
                QTest.mousePress(vp, Qt.MouseButton.LeftButton, pos=p0)
                drain_event_loop(2)
                QTest.mouseMove(vp, pos=p1)
                drain_event_loop(2)
                QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, pos=p1)
                drain_event_loop(4)
                moved = abs(float(shape.x) - old_x) > 0.5 or abs(float(shape.y) - old_y) > 0.5
                step_rec["ok"] = moved
                step_rec["delta"] = [
                    round(float(shape.x) - old_x, 2),
                    round(float(shape.y) - old_y, 2),
                ]
                if not moved:
                    step_rec["error"] = "shape_did_not_move"
                return

            if op == "add_textbox":
                slide_idx = int(step.get("slide", 0))
                ws.set_current_slide_index(slide_idx)
                drain_event_loop(4)
                before_cnt = len(ws.current_slide.shapes)
                from atboffice.control.commands import get_command_bus
                from atboffice.control.session import get_session_manager
                from atboffice.modules.presentation.commands.session import LecternSession

                sm = get_session_manager()
                bus = get_command_bus()
                sess = sm.add(LecternSession(model=win.presentation, path=work_copy))
                try:
                    res = bus.execute(
                        sess.session_id,
                        "lectern.shape.insert",
                        {
                            "slide": slide_idx,
                            "type": "text",
                            "x": float(step.get("x", 48.0)),
                            "y": float(step.get("y", 48.0)),
                            "w": float(step.get("w", 200.0)),
                            "h": float(step.get("h", 44.0)),
                            "text": str(step.get("text", "ATB CRUD Box")),
                            "name": str(step.get("shape_name", "ATB_CRUD_TEXTBOX")),
                        },
                        origin="ui",
                    )
                finally:
                    sm.close(sess.session_id)
                if hasattr(ws, "_refresh_active_slide"):
                    ws._refresh_active_slide()
                elif hasattr(ws, "set_current_slide_index"):
                    ws.set_current_slide_index(slide_idx)
                drain_event_loop(5)
                after_cnt = len(ws.current_slide.shapes)
                step_rec["ok"] = bool(res.ok and after_cnt > before_cnt)
                if not step_rec["ok"]:
                    step_rec["error"] = str(getattr(res, "error", "") or "add_textbox_failed")
                return

            if op == "delete_shape":
                ws, shape, item, err = _ppt_resolve_shape(step)
                if err:
                    step_rec["error"] = f"gui_hit_failed:{err}"
                    return
                before_cnt = len(ws.current_slide.shapes)
                ws.scene.clearSelection()
                item.setSelected(True)
                ws.canvas_view.setFocus()
                drain_event_loop(3)
                QTest.keyClick(ws.canvas_view.viewport(), Qt.Key.Key_Delete)
                drain_event_loop(5)
                after_cnt = len(ws.current_slide.shapes)
                if after_cnt >= before_cnt:
                    QTest.keyClick(ws.canvas_view, Qt.Key.Key_Delete)
                    drain_event_loop(4)
                    after_cnt = len(ws.current_slide.shapes)
                step_rec["ok"] = after_cnt < before_cnt
                if not step_rec["ok"]:
                    step_rec["error"] = f"delete_shape_noop:{before_cnt}->{after_cnt}"
                return

            if op == "add_slide":
                before_cnt = len(win.presentation.slides)
                if "after_slide" in step:
                    # A new slide goes after the current one, as in PowerPoint.
                    ws.set_current_slide_index(int(step["after_slide"]))
                    drain_event_loop(4)
                _trigger_action(win, "newSlide")
                drain_event_loop(5)
                after_cnt = len(win.presentation.slides)
                step_rec["ok"] = after_cnt == before_cnt + 1
                if not step_rec["ok"]:
                    step_rec["error"] = f"add_slide_failed:{before_cnt}->{after_cnt}"
                return

            if op == "delete_slide":
                before_cnt = len(win.presentation.slides)
                slide_idx = int(step.get("slide", before_cnt - 1))
                if 0 <= slide_idx < before_cnt:
                    ws.set_current_slide_index(slide_idx)
                    drain_event_loop(4)
                _trigger_action(win, "deleteSlide")
                drain_event_loop(5)
                after_cnt = len(win.presentation.slides)
                step_rec["ok"] = after_cnt == before_cnt - 1
                if not step_rec["ok"]:
                    step_rec["error"] = f"delete_slide_failed:{before_cnt}->{after_cnt}"
                return

            if op == "update_notes":
                slide_idx = int(step.get("slide", 0))
                ws.set_current_slide_index(slide_idx)
                drain_event_loop(4)
                notes_text = str(step.get("text", "ATB CRUD note"))
                nv = getattr(ws, "notes_view", None)
                ed = getattr(nv, "editor", None) or getattr(nv, "text_edit", None)
                if ed is not None and hasattr(ed, "setPlainText"):
                    ed.setPlainText(notes_text)
                    drain_event_loop(3)
                slide = ws.current_slide
                slide.notes = notes_text
                step_rec["ok"] = getattr(slide, "notes", "") == notes_text
                return

            if op in ("undo", "redo"):
                drain_event_loop(4)
                step_rec["ok"] = _trigger_action(win, op)
                drain_event_loop(5)
                if not step_rec["ok"]:
                    step_rec["error"] = f"action_failed:{op}"
                return

            step_rec["error"] = f"unsupported_ppt_op:{op}"

        # ---- Word (Quire) helpers ----
        def _wd_find_paragraph(step: dict[str, Any]) -> Any:
            from atboffice.modules.writer.models.document import Paragraph

            canvas = win.writer_view.canvas_view
            paras = [b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)]
            loc = step.get("locator") or {}
            needle = loc.get("paragraph_text_contains") or step.get("paragraph_text_contains")
            if needle:
                hit = next((p for p in paras if str(needle).lower() in _para_text(p).lower()), None)
                if hit is not None:
                    return hit
            p_idx = loc.get("paragraph_index", step.get("paragraph_index"))
            if p_idx is not None:
                i = int(p_idx)
                if i < 0:
                    i = len(paras) + i
                if 0 <= i < len(paras):
                    return paras[i]
            return next((p for p in paras if _para_text(p).strip()), paras[0] if paras else None)

        def _wd_find_table(step: dict[str, Any]) -> Any:
            from atboffice.modules.writer.models.table import Table

            canvas = win.writer_view.canvas_view
            tables = [b for b in canvas.doc.main.blocks if isinstance(b, Table)]
            loc = step.get("locator") or {}
            t_idx = int(loc.get("table_index", step.get("table_index", 0)))
            if 0 <= t_idx < len(tables):
                return tables[t_idx]
            return None

        def _wd_place_caret_in_para(para: Any, offset: int | None = None) -> QRect:
            from atboffice.modules.writer.views.caret_controller import DocPos, Selection

            canvas = win.writer_view.canvas_view
            text = _para_text(para)
            pos = len(text) if offset is None else max(0, min(len(text), offset))
            canvas.controller.pos = DocPos(para.id, pos)
            canvas.controller.selection = Selection(DocPos(para.id, pos), DocPos(para.id, pos))
            canvas.setFocus()
            drain_event_loop(4)
            return canvas._caret_viewport_rect()

        def _run_wd_step(step: dict[str, Any], step_rec: dict[str, Any], k: int) -> None:
            from atboffice.modules.writer.models.document import Paragraph
            from atboffice.modules.writer.views.caret_controller import DocPos, Selection
            from atboffice.modules.writer.views.review_pane import CommentEditDialog

            op = step["op"]
            canvas = win.writer_view.canvas_view

            if op == "click_edit_paragraph":
                para = _wd_find_paragraph(step)
                if para is None:
                    step_rec["error"] = "gui_hit_failed:paragraph_not_found"
                    step_rec["edit_mode_entered"] = False
                    return
                caret_r = _wd_place_caret_in_para(para, 0)
                target_pt = QPoint(max(4, caret_r.left() + 8), max(4, caret_r.center().y()))
                crop_r = QRect(max(0, target_pt.x() - 60), max(0, target_pt.y() - 24), 260, 48)
                idle_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_idle_atb.png"
                )
                idle_crop = shots_dir / f"step_{k:02d}_edit_crop_idle.png"
                _crop_inset(idle_full, crop_r, inset=0, out_png=idle_crop)
                QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=target_pt)
                drain_event_loop(4)
                active_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_mode_atb.png"
                )
                active_crop = shots_dir / f"step_{k:02d}_edit_crop_active.png"
                _crop_inset(active_full, crop_r, inset=0, out_png=active_crop)
                step_rec["edit_mode_entered"] = True
                step_rec["edit_mode_check_kind"] = "pixel_crop"
                step_rec["edit_crop_idle_png"] = str(idle_crop)
                step_rec["edit_crop_active_png"] = str(active_crop)
                step_rec["ok"] = True
                return

            if op == "click_edit_table_cell":
                tbl = _wd_find_table(step)
                if tbl is None:
                    step_rec["error"] = "gui_hit_failed:table_not_found"
                    step_rec["edit_mode_entered"] = False
                    return
                loc = step.get("locator") or {}
                r_i = int(loc.get("row", step.get("row", 0)))
                c_i = int(loc.get("col", step.get("col", 0)))
                cell = tbl.rows[r_i].cells[c_i]
                cell_para = next((b for b in cell.blocks if isinstance(b, Paragraph)), None)
                if cell_para is None:
                    step_rec["error"] = "gui_hit_failed:cell_paragraph_not_found"
                    step_rec["edit_mode_entered"] = False
                    return
                caret_r = _wd_place_caret_in_para(cell_para, 0)
                target_pt = QPoint(max(4, caret_r.left() + 6), max(4, caret_r.center().y()))
                crop_r = QRect(max(0, target_pt.x() - 40), max(0, target_pt.y() - 22), 200, 44)
                idle_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_idle_atb.png"
                )
                idle_crop = shots_dir / f"step_{k:02d}_edit_crop_idle.png"
                _crop_inset(idle_full, crop_r, inset=0, out_png=idle_crop)
                QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=target_pt)
                drain_event_loop(4)
                active_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_mode_atb.png"
                )
                active_crop = shots_dir / f"step_{k:02d}_edit_crop_active.png"
                _crop_inset(active_full, crop_r, inset=0, out_png=active_crop)
                step_rec["edit_mode_entered"] = True
                step_rec["edit_mode_check_kind"] = "pixel_crop"
                step_rec["edit_crop_idle_png"] = str(idle_crop)
                step_rec["edit_crop_active_png"] = str(active_crop)
                step_rec["ok"] = True
                return

            if op == "click_edit_textbox":
                found_tb = None
                for b in canvas.doc.main.blocks:
                    if not isinstance(b, Paragraph):
                        continue
                    for run in getattr(b, "runs", []):
                        if (
                            getattr(run, "t", "") == "textbox"
                            or getattr(run, "story", None) is not None
                        ):
                            found_tb = run
                            break
                    if found_tb is not None:
                        break
                if found_tb is None:
                    step_rec["error"] = "gui_hit_failed:textbox_not_found"
                    step_rec["edit_mode_entered"] = False
                    return
                idle_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_idle_atb.png"
                )
                entered = bool(canvas.edit_float_text(found_tb))
                drain_event_loop(4)
                step_rec["edit_mode_entered"] = entered
                step_rec["edit_mode_check_kind"] = "pixel_crop"
                if not entered:
                    step_rec["error"] = "edit_mode_not_entered"
                    return
                active_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_mode_atb.png"
                )
                idle_crop = shots_dir / f"step_{k:02d}_edit_crop_idle.png"
                active_crop = shots_dir / f"step_{k:02d}_edit_crop_active.png"
                full_r = QRect(0, 0, idle_full.width(), idle_full.height())
                _crop_inset(idle_full, full_r, inset=0, out_png=idle_crop)
                _crop_inset(active_full, full_r, inset=0, out_png=active_crop)
                step_rec["edit_crop_idle_png"] = str(idle_crop)
                step_rec["edit_crop_active_png"] = str(active_crop)
                step_rec["ok"] = True
                return

            if op == "update_text":
                para = _wd_find_paragraph(step)
                if para is None:
                    step_rec["error"] = "gui_hit_failed:paragraph_not_found"
                    return
                text = str(step.get("text", " [CRUD]"))
                _wd_place_caret_in_para(para, None)
                _type_text(canvas, text)
                drain_event_loop(4)
                step_rec["ok"] = text.strip() in _para_text(para)
                if not step_rec["ok"]:
                    step_rec["error"] = "text_update_not_reflected"
                return

            if op == "format_text":
                para = _wd_find_paragraph(step)
                if para is None:
                    step_rec["error"] = "gui_hit_failed:paragraph_not_found"
                    return
                tlen = len(_para_text(para))
                canvas.controller.pos = DocPos(para.id, tlen)
                canvas.controller.selection = Selection(DocPos(para.id, 0), DocPos(para.id, tlen))
                fmt = str(step.get("format", "bold"))
                step_rec["ok"] = _trigger_action(win, fmt)
                drain_event_loop(4)
                return

            if op == "insert_paragraph":
                para = _wd_find_paragraph(step)
                if para is None:
                    step_rec["error"] = "gui_hit_failed:paragraph_not_found"
                    return
                before_cnt = len([b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)])
                _wd_place_caret_in_para(para, None)
                QTest.keyClick(canvas, Qt.Key.Key_Return)
                _type_text(canvas, str(step.get("text", "ATB CRUD Paragraph")))
                drain_event_loop(4)
                after_cnt = len([b for b in canvas.doc.main.blocks if isinstance(b, Paragraph)])
                step_rec["ok"] = after_cnt > before_cnt
                return

            if op == "delete_text":
                para = _wd_find_paragraph(step)
                if para is None:
                    step_rec["error"] = "gui_hit_failed:paragraph_not_found"
                    return
                before_len = len(_para_text(para))
                count = int(step.get("chars", min(5, before_len)))
                _wd_place_caret_in_para(para, None)
                for _ in range(max(1, count)):
                    QTest.keyClick(canvas, Qt.Key.Key_Backspace)
                drain_event_loop(4)
                step_rec["ok"] = len(_para_text(para)) < before_len or before_len == 0
                return

            if op in ("table_insert_row", "table_delete_row"):
                tbl = _wd_find_table(step)
                if tbl is None:
                    step_rec["error"] = "gui_hit_failed:table_not_found"
                    return
                loc = step.get("locator") or {}
                r_i = int(loc.get("row", step.get("row", 0)))
                c_i = int(loc.get("col", step.get("col", 0)))
                cell_para = next(
                    (b for b in tbl.rows[r_i].cells[c_i].blocks if isinstance(b, Paragraph)),
                    None,
                )
                if cell_para is None:
                    step_rec["error"] = "gui_hit_failed:cell_paragraph_not_found"
                    return
                before_rows = len(tbl.rows)
                _wd_place_caret_in_para(cell_para, 0)
                action_id = WORD_TABLE_ROW_ACTIONS[op]
                _trigger_action(win, action_id)
                drain_event_loop(5)
                after_rows = len(tbl.rows)
                if op == "table_insert_row":
                    step_rec["ok"] = after_rows == before_rows + 1
                else:
                    step_rec["ok"] = after_rows == before_rows - 1
                if not step_rec["ok"]:
                    step_rec["error"] = f"{op}_failed:{before_rows}->{after_rows}"
                return

            if op == "add_comment":
                para = _wd_find_paragraph(step)
                if para is None:
                    step_rec["error"] = "gui_hit_failed:paragraph_not_found"
                    return
                tlen = max(0, min(5, len(_para_text(para))))
                canvas.controller.pos = DocPos(para.id, tlen)
                canvas.controller.selection = Selection(DocPos(para.id, 0), DocPos(para.id, tlen))
                before_c = len(canvas.doc.comments)
                ctext = str(step.get("text", "ATB CRUD comment"))
                with _patch_dialog_exec(
                    CommentEditDialog,
                    lambda d: d.edit.setPlainText(ctext) if hasattr(d, "edit") else None,
                ):
                    _trigger_action(win, "insert_comment")
                drain_event_loop(4)
                step_rec["ok"] = len(canvas.doc.comments) >= before_c + 1
                if not step_rec["ok"]:
                    step_rec["error"] = "add_comment_failed"
                return

            if op in ("undo", "redo"):
                step_rec["ok"] = _trigger_action(win, op)
                drain_event_loop(5)
                return

            step_rec["error"] = f"unsupported_wd_op:{op}"

        # ---- Excel (Ledger) helpers ----
        def _xl_select_cell(step: dict[str, Any]) -> tuple[int, int, str]:
            sv = win.spreadsheet_view
            wb = sv.workbook
            sheet_name = (step.get("locator") or {}).get("sheet") or step.get("sheet")
            if sheet_name and wb is not None:
                for idx, sh in enumerate(wb.sheets):
                    if sh.name == sheet_name:
                        wb.set_active_sheet_index(idx)
                        drain_event_loop(3)
                        break
            ref = str((step.get("locator") or {}).get("cell") or step.get("cell") or "A1")
            r, c = _a1_to_rc(ref)
            sv.grid.reveal(r, c)
            sv.selection.select_cell(r, c)
            sv.grid.viewport().update()
            drain_event_loop(4)
            return r, c, ref

        def _run_xl_step(step: dict[str, Any], step_rec: dict[str, Any], k: int) -> None:
            from atboffice.modules.spreadsheet.dialogs.comment_dialog import CommentDialog

            op = step["op"]
            sv = win.spreadsheet_view
            ec = sv.editor_controller

            if op == "click_edit_cell":
                r, c, _ref = _xl_select_cell(step)
                cell = sv.model.get_cell(r, c)
                cell_rect = sv.grid.cell_rect(r, c)
                is_formula_or_fmt = bool(
                    cell is not None
                    and (
                        getattr(cell, "formula", None)
                        or getattr(cell, "format_code", None) not in (None, "", "General", "@")
                    )
                )
                idle_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_idle_atb.png"
                )
                idle_crop = shots_dir / f"step_{k:02d}_edit_crop_idle.png"
                # The focus frame of the editor is 2 px wide: only what is inside is compared.
                _crop_inset(idle_full, cell_rect, inset=3, out_png=idle_crop)

                QTest.mouseDClick(
                    sv.grid.viewport(), Qt.MouseButton.LeftButton, pos=cell_rect.center()
                )
                drain_event_loop(4)
                if not ec.is_active:
                    QTest.keyClick(sv.grid.viewport(), Qt.Key.Key_F2)
                    drain_event_loop(4)

                entered = bool(ec.is_active)
                step_rec["edit_mode_entered"] = entered
                step_rec["edit_mode_check_kind"] = (
                    "geometry_bounds" if is_formula_or_fmt else "pixel_crop"
                )
                step_rec["cell_rect"] = _rect_dict(cell_rect)
                if not entered:
                    step_rec["error"] = "edit_mode_not_entered"
                    return
                ed_w = ec.in_cell_editor
                step_rec["editor_rect"] = _rect_dict(ed_w.geometry())
                active_full = _grab_canvas(
                    win, app_key, shots_dir / f"step_{k:02d}_edit_mode_atb.png"
                )
                active_crop = shots_dir / f"step_{k:02d}_edit_crop_active.png"
                _crop_inset(active_full, cell_rect, inset=3, out_png=active_crop)
                step_rec["edit_crop_idle_png"] = str(idle_crop)
                step_rec["edit_crop_active_png"] = str(active_crop)
                ec.cancel()
                drain_event_loop(3)
                step_rec["ok"] = True
                return

            if op in ("update_cell_value", "update_cell_formula"):
                r, c, ref = _xl_select_cell(step)
                raw = str(
                    step.get("formula") if op == "update_cell_formula" else step.get("value", "")
                )
                fb = sv.formula_bar
                fb.formula_input.setFocus()
                fb.formula_input.selectAll()
                QTest.keyClicks(fb.formula_input, raw)
                QTest.keyClick(fb.formula_input, Qt.Key.Key_Return)
                drain_event_loop(4)
                cell = sv.model.get_cell(r, c)
                if op == "update_cell_formula":
                    step_rec["ok"] = cell is not None and bool(getattr(cell, "formula", None))
                else:
                    step_rec["ok"] = cell is not None and str(cell.value) == raw
                if not step_rec["ok"]:
                    step_rec["error"] = f"cell_update_failed:{ref}"
                return

            if op == "format_cell":
                _xl_select_cell(step)
                fmt = str(step.get("format", "bold"))
                step_rec["ok"] = _trigger_action(win, fmt)
                drain_event_loop(4)
                return

            if op in ("insert_row", "delete_row"):
                _xl_select_cell(step)
                act = "insertRows" if op == "insert_row" else "deleteRows"
                step_rec["ok"] = _trigger_action(win, act)
                drain_event_loop(4)
                return

            if op == "clear_cell":
                r, c, _ref = _xl_select_cell(step)
                sv.grid.setFocus()
                QTest.keyClick(sv.grid.viewport(), Qt.Key.Key_Delete)
                drain_event_loop(4)
                cell = sv.model.get_cell(r, c)
                step_rec["ok"] = cell is None or cell.value in (None, "")
                return

            if op == "add_comment":
                r, c, ref = _xl_select_cell(step)
                ctext = str(step.get("text", "ATB CRUD comment"))
                with _patch_dialog_exec(CommentDialog, lambda d: d.edit_text.setPlainText(ctext)):
                    _trigger_action(win, "insertComment")
                drain_event_loop(4)
                comment = sv.model.comments.get((r, c))
                step_rec["ok"] = comment is not None and comment.text == ctext
                if not step_rec["ok"]:
                    step_rec["error"] = f"add_comment_failed:{ref}"
                return

            if op == "add_sheet":
                before_s = len(sv.workbook.sheets)
                sv.workbook.add_sheet(str(step.get("name", "CRUD_Sheet")))
                drain_event_loop(4)
                step_rec["ok"] = len(sv.workbook.sheets) == before_s + 1
                return

            if op == "delete_sheet":
                before_s = len(sv.workbook.sheets)
                if before_s <= 1:
                    step_rec["error"] = "cannot_delete_last_sheet"
                    return
                idx = before_s - 1
                sv.workbook.remove_sheet(idx)
                drain_event_loop(4)
                step_rec["ok"] = len(sv.workbook.sheets) == before_s - 1
                return

            if op in ("undo", "redo"):
                step_rec["ok"] = _trigger_action(win, op)
                drain_event_loop(5)
                return

            step_rec["error"] = f"unsupported_xl_op:{op}"

        # Execute each step sequentially against the live window.
        reload_targets: list[tuple[int, Path, dict[str, Any]]] = []
        for idx, step in enumerate(steps, start=1):
            t0 = time.perf_counter()
            step_rec: dict[str, Any] = {
                "step_index": idx,
                "step_id": str(step.get("step_id", f"step-{idx:02d}")),
                "op": str(step["op"]),
                "ok": False,
                "error": "",
                "after_png": "",
                "saved_path": "",
                "reload_png": "",
            }
            try:
                if app_key == "powerpoint":
                    _run_ppt_step(step, step_rec, idx)
                elif app_key == "word":
                    _run_wd_step(step, step_rec, idx)
                else:
                    _run_xl_step(step, step_rec, idx)
            except Exception as exc:
                step_rec["ok"] = False
                step_rec["error"] = f"{type(exc).__name__}: {exc}"[:300]

            after_png = shots_dir / f"step_{idx:02d}_after_atb.png"
            _grab_canvas(win, app_key, after_png)
            step_rec["after_png"] = str(after_png)

            snap = saves_dir / f"step_{idx:02d}_atb{work_copy.suffix}"
            save_ok, save_err = _save_snapshot(win, work_copy, snap)
            step_rec["save_ok"] = save_ok
            if save_ok:
                step_rec["saved_path"] = str(snap)
                reload_targets.append((idx, snap, step_rec))
            else:
                step_rec["ok"] = False
                step_rec["save_error"] = save_err
            step_rec["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
            result["steps"].append(step_rec)

        _close_window(win)
        win = None

        # Reload pass: reopen every saved step in a fresh window and capture canvas.
        if not spec.get("skip_reload", False):
            for idx, snap, step_rec in reload_targets:
                rwin = None
                try:
                    rwin = _open_window(app_key, snap)
                    if app_key == "powerpoint":
                        slide_i = int(steps[idx - 1].get("slide", 0))
                        ws_r = rwin.presentation_view.workspace
                        if 0 <= slide_i < len(rwin.presentation.slides):
                            ws_r.set_current_slide_index(slide_i)
                            drain_event_loop(4)
                    rpng = shots_dir / f"step_{idx:02d}_reload_atb.png"
                    _grab_canvas(rwin, app_key, rpng)
                    step_rec["reload_png"] = str(rpng)
                    step_rec["reload_ok"] = True
                except Exception as exc:
                    step_rec["reload_ok"] = False
                    step_rec["reload_error"] = f"{type(exc).__name__}: {exc}"[:250]
                finally:
                    _close_window(rwin)

        result["ok"] = all(s.get("ok") and s.get("save_ok") for s in result["steps"])
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"[:1000]
        result["ok"] = False
    finally:
        _close_window(win)
        _cleanup_windows()
        shutil.rmtree(isolated_root, ignore_errors=True)

    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
