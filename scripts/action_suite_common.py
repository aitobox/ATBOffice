#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shared harness for ATBOffice end-to-end document editing action suites."""

from __future__ import annotations

import atexit
import gc
import json
import os
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

# Force offscreen QPA before importing PySide6 widgets.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

import PySide6.QtCore as _qtcore  # noqa: E402
from PySide6.QtCore import (  # noqa: E402
    QBuffer,
    QByteArray,
    QCoreApplication,
    QEvent,
    QIODevice,
    QSettings,
)
from PySide6.QtGui import QColor, QFont, QImage, QInputMethodEvent, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QColorDialog,
    QDialog,
    QFileDialog,
    QFontDialog,
    QInputDialog,
    QMainWindow,
    QMessageBox,
)

from atboffice.core.action_registry import ActionRegistry  # noqa: E402

_APP_INSTANCE: QApplication | None = None
_ISOLATED_ROOT: Path | None = None
_ORIG_QSETTINGS = QSettings
_ATEXIT_REGISTERED = False


def _flush_qt_cleanup() -> None:
    """Close lingering top-level widgets, clear clipboard, and flush DeferredDelete events."""
    app = QApplication.instance()
    if app is None:
        return
    try:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.clear()
    except Exception:
        pass
    for w in list(app.topLevelWidgets()):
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
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    gc.collect()


def _cleanup_standalone_qapp() -> None:
    """Ensure top-level widgets and Qt deletions finish before Python tears down."""
    global _APP_INSTANCE
    _flush_qt_cleanup()
    _APP_INSTANCE = None


class _IsolatedQSettings(_ORIG_QSETTINGS):  # type: ignore[misc]
    """Redirect QSettings(org, app) calls to isolated temp INI files."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if (
            _ISOLATED_ROOT is not None
            and len(args) in (1, 2)
            and all(isinstance(a, str) for a in args)
            and not kwargs
        ):
            org = args[0]
            app_name = args[1] if len(args) == 2 else org
            ini_path = str(_ISOLATED_ROOT / "settings" / f"{org}__{app_name}.ini")
            super().__init__(ini_path, _ORIG_QSETTINGS.Format.IniFormat)
        else:
            super().__init__(*args, **kwargs)


def ensure_isolated_qapp() -> QApplication:
    """Create or return an isolated offscreen QApplication with temporary HOME/settings."""
    global _APP_INSTANCE, _ISOLATED_ROOT, _ATEXIT_REGISTERED
    existing = QApplication.instance()
    if existing is not None:
        _APP_INSTANCE = existing
        return existing

    if _ISOLATED_ROOT is None:
        _ISOLATED_ROOT = Path(tempfile.mkdtemp(prefix="atboffice-action-suite-"))
        home = _ISOLATED_ROOT / "home"
        cfg = _ISOLATED_ROOT / "xdg_config"
        data = _ISOLATED_ROOT / "xdg_data"
        tmp = _ISOLATED_ROOT / "tmp"
        settings_dir = _ISOLATED_ROOT / "settings"
        for d in (home, cfg, data, tmp, settings_dir):
            d.mkdir(parents=True, exist_ok=True)
        os.environ["HOME"] = str(home)
        os.environ["XDG_CONFIG_HOME"] = str(cfg)
        os.environ["XDG_DATA_HOME"] = str(data)
        os.environ["TMPDIR"] = str(tmp)
        _qtcore.QSettings = _IsolatedQSettings  # type: ignore[misc]
        import atboffice.core.settings as _settings_mod

        _settings_mod.QSettings = _IsolatedQSettings  # type: ignore[attr-defined]
        _settings_mod.AppSettings.reset_instance()

    from atboffice.core.app import create_application

    app = create_application(["atboffice-action-suite"])
    _APP_INSTANCE = app
    if not _ATEXIT_REGISTERED:
        atexit.register(_cleanup_standalone_qapp)
        _ATEXIT_REGISTERED = True
    return app


def make_sample_png_bytes(width: int = 120, height: int = 80) -> bytes:
    """Generate a deterministic valid PNG byte payload via Qt without external deps."""
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(QColor("#2B579A"))
    painter = QPainter(img)
    painter.fillRect(10, 10, width - 20, height - 20, QColor("#D9E2F3"))
    painter.setPen(QColor("#C00000"))
    painter.drawRect(14, 14, width - 28, height - 28)
    painter.drawLine(14, 14, width - 14, height - 14)
    painter.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    data: QByteArray = buf.data()
    return bytes(data)


def type_text(widget: Any, text: str) -> None:
    """Type ASCII via QTest.keyClicks and non-ASCII text via QInputMethodEvent."""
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


@dataclass
class StepResult:
    """Result of a single editing action step or round-trip verification check."""

    name: str
    category: str
    actions: list[str]
    status: str  # PASS | FAIL | SKIP
    detail: str = ""
    duration_ms: float = 0.0


@dataclass
class SuiteReport:
    """Structured report for a document-type action suite execution."""

    doc_type: str
    output_file: str
    steps: list[StepResult] = field(default_factory=list)
    roundtrip_checks: list[StepResult] = field(default_factory=list)
    total_bound_actions: int = 0
    covered_actions: list[str] = field(default_factory=list)
    uncovered_bound_actions: list[str] = field(default_factory=list)
    fallback_toasts: list[str] = field(default_factory=list)
    exceptions: list[str] = field(default_factory=list)
    unexpected_dialogs: list[str] = field(default_factory=list)

    @property
    def failed_steps(self) -> int:
        return sum(1 for s in self.steps if s.status == "FAIL")

    @property
    def failed_roundtrip(self) -> int:
        return sum(1 for s in self.roundtrip_checks if s.status == "FAIL")

    @property
    def ok(self) -> bool:
        return (
            self.failed_steps == 0
            and self.failed_roundtrip == 0
            and not self.fallback_toasts
            and not self.exceptions
            and not self.unexpected_dialogs
        )


class ActionSuiteHarness:
    """Hooks ActionRegistry toasts/errors and QMessageBox while tracking action coverage."""

    def __init__(self, doc_type: str, output_file: Path) -> None:
        self.app = ensure_isolated_qapp()
        self.doc_type = doc_type
        self.output_file = output_file
        self.steps: list[StepResult] = []
        self.roundtrip_checks: list[StepResult] = []
        self.fallback_toasts: list[str] = []
        self.exceptions: list[str] = []
        self.unexpected_dialogs: list[str] = []
        self.triggered_actions: set[str] = set()
        self._expected_msg_buttons: list[QMessageBox.StandardButton] = []
        self._step_toasts_start = 0
        self._step_errors_start = 0
        self._step_dialogs_start = 0
        self._orig_toast: Any = None
        self._orig_report: Any = None
        self._orig_msg_boxes: dict[str, Any] = {}
        self._orig_msg_exec: Any = None
        self._orig_qdialog_exec: Any = None
        self._orig_font_get: Any = None
        self._orig_color_get: Any = None
        self._orig_input_methods: dict[str, Any] = {}
        self._patched_dialog_classes: set[type[QDialog]] = set()
        self._expected_font: QFont | None = None
        self._expected_color: QColor | None = None
        self._connected_registries: list[ActionRegistry] = []

    def __enter__(self) -> ActionSuiteHarness:
        harness = self
        self._orig_toast = ActionRegistry._show_fallback_toast
        self._orig_report = ActionRegistry._report_failure

        def _hooked_toast(reg: ActionRegistry, action_id: str) -> None:
            spec = reg.get_spec(action_id)
            label = spec.label if spec else ""
            harness.fallback_toasts.append(f"{action_id} ({label})")
            if harness._orig_toast is not None:
                harness._orig_toast(reg, action_id)

        def _hooked_report(reg: ActionRegistry, spec: Any, exc: Exception) -> None:
            harness.exceptions.append(f"{spec.id}: {type(exc).__name__}: {exc}")

        ActionRegistry._show_fallback_toast = _hooked_toast  # type: ignore[method-assign]
        ActionRegistry._report_failure = _hooked_report  # type: ignore[method-assign]

        for method_name in ("warning", "critical", "information", "question"):
            self._orig_msg_boxes[method_name] = getattr(QMessageBox, method_name)

            def _make_stub(mname: str) -> Any:
                def _stub(parent: Any, title: str, text: str, *args: Any, **kwargs: Any) -> Any:
                    if harness._expected_msg_buttons:
                        return harness._expected_msg_buttons.pop(0)
                    harness.unexpected_dialogs.append(f"QMessageBox.{mname}: {title} | {text}")
                    return QMessageBox.StandardButton.Ok

                return staticmethod(_stub)

            setattr(QMessageBox, method_name, _make_stub(method_name))

        self._orig_msg_exec = QMessageBox.exec

        def _hooked_msg_exec(box: QMessageBox) -> int:
            if harness._expected_msg_buttons:
                btn = harness._expected_msg_buttons.pop(0)
                return int(btn)
            harness.unexpected_dialogs.append(
                f"QMessageBox.exec: {box.windowTitle()} | {box.text()}"
            )
            return int(QMessageBox.StandardButton.Ok)

        QMessageBox.exec = _hooked_msg_exec  # type: ignore[method-assign]

        self._orig_qdialog_exec = QDialog.exec

        def _guarded_dialog_exec(dlg: QDialog) -> int:
            if type(dlg) in harness._patched_dialog_classes:
                return int(harness._orig_qdialog_exec(dlg))
            harness.unexpected_dialogs.append(
                f"Unpatched QDialog.exec: {type(dlg).__name__} ({dlg.windowTitle()})"
            )
            return int(QDialog.DialogCode.Rejected)

        QDialog.exec = _guarded_dialog_exec  # type: ignore[method-assign]

        self._orig_font_get = QFontDialog.getFont
        self._orig_color_get = QColorDialog.getColor

        def _guarded_get_font(*args: Any, **kwargs: Any) -> tuple[QFont, bool]:
            if harness._expected_font is not None:
                f = harness._expected_font
                harness._expected_font = None
                return f, True
            harness.unexpected_dialogs.append("Unpatched QFontDialog.getFont")
            return QFont(), False

        def _guarded_get_color(*args: Any, **kwargs: Any) -> QColor:
            if harness._expected_color is not None:
                c = harness._expected_color
                harness._expected_color = None
                return c
            harness.unexpected_dialogs.append("Unpatched QColorDialog.getColor")
            return QColor()

        QFontDialog.getFont = staticmethod(_guarded_get_font)  # type: ignore[assignment]
        QColorDialog.getColor = staticmethod(_guarded_get_color)  # type: ignore[assignment]

        input_defaults: dict[str, Any] = {
            "getText": ("", False),
            "getMultiLineText": ("", False),
            "getInt": (0, False),
            "getDouble": (0.0, False),
            "getItem": ("", False),
        }
        for method_name, default_ret in input_defaults.items():
            self._orig_input_methods[method_name] = getattr(QInputDialog, method_name)

            def _make_input_stub(mname: str, ret: Any) -> Any:
                def _stub(*args: Any, **kwargs: Any) -> Any:
                    harness.unexpected_dialogs.append(f"Unpatched QInputDialog.{mname}")
                    return ret

                return staticmethod(_stub)

            setattr(QInputDialog, method_name, _make_input_stub(method_name, default_ret))
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._orig_toast is not None:
            ActionRegistry._show_fallback_toast = self._orig_toast  # type: ignore[method-assign]
        if self._orig_report is not None:
            ActionRegistry._report_failure = self._orig_report  # type: ignore[method-assign]
        for method_name, orig in self._orig_msg_boxes.items():
            setattr(QMessageBox, method_name, orig)
        if self._orig_msg_exec is not None:
            QMessageBox.exec = self._orig_msg_exec  # type: ignore[method-assign]
        if self._orig_qdialog_exec is not None:
            QDialog.exec = self._orig_qdialog_exec  # type: ignore[method-assign]
        if self._orig_font_get is not None:
            QFontDialog.getFont = self._orig_font_get  # type: ignore[assignment]
        if self._orig_color_get is not None:
            QColorDialog.getColor = self._orig_color_get  # type: ignore[assignment]
        for method_name, orig in self._orig_input_methods.items():
            setattr(QInputDialog, method_name, orig)
        _flush_qt_cleanup()

    def attach_window(self, window: Any) -> None:
        """Connect to a window's ActionRegistry to record every triggered action."""
        reg = getattr(window, "action_registry", None)
        if isinstance(reg, ActionRegistry) and reg not in self._connected_registries:
            reg.action_triggered.connect(self._on_action_triggered)
            self._connected_registries.append(reg)

    def _on_action_triggered(self, action_id: str) -> None:
        self.triggered_actions.add(action_id)

    def trigger(self, window: Any, action_id: str, require_enabled: bool = True) -> bool:
        """Trigger an ActionRegistry command on ``window`` and assert it executed."""
        reg: ActionRegistry = window.action_registry
        canonical = reg.resolve_id(action_id)
        if not reg.has_command(action_id):
            raise AssertionError(f"Action {action_id!r} (canonical={canonical!r}) has no command")
        act = reg.get_action(action_id)
        if act is not None and require_enabled and not act.isEnabled():
            spec = reg.get_spec(action_id)
            reason = spec.disabled_reason if spec else ""
            raise AssertionError(f"Action {action_id!r} is disabled (reason={reason!r})")
        ok = reg.trigger_action(action_id)
        if not ok:
            raise AssertionError(f"trigger_action({action_id!r}) returned False")
        self.triggered_actions.add(action_id)
        self.triggered_actions.add(canonical)
        self.pump()
        return True

    def pump(self, cycles: int = 3) -> None:
        for _ in range(cycles):
            self.app.processEvents()

    @contextmanager
    def expect_message_box(
        self, button: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok
    ) -> Iterator[None]:
        self._expected_msg_buttons.append(button)
        try:
            yield
        finally:
            self.pump(1)

    @contextmanager
    def patch_dialog(
        self,
        dialog_cls: type[QDialog],
        configure_fn: Callable[[Any], None] | None = None,
        accept: bool = True,
    ) -> Iterator[None]:
        """Intercept ``dialog_cls.exec`` to configure real widgets and accept/reject."""
        orig_exec = dialog_cls.exec
        harness = self

        def _fake_exec(dlg: QDialog) -> int:
            dlg.show()
            harness.pump(1)
            if configure_fn is not None:
                configure_fn(dlg)
            harness.pump(1)
            if accept:
                dlg.accept()
                return int(QDialog.DialogCode.Accepted)
            dlg.reject()
            return int(QDialog.DialogCode.Rejected)

        dialog_cls.exec = _fake_exec  # type: ignore[method-assign]
        self._patched_dialog_classes.add(dialog_cls)
        try:
            yield
        finally:
            self._patched_dialog_classes.discard(dialog_cls)
            dialog_cls.exec = orig_exec  # type: ignore[method-assign]

    @contextmanager
    def patch_font_dialog(self, font: QFont) -> Iterator[None]:
        self._expected_font = font
        try:
            yield
        finally:
            self._expected_font = None

    @contextmanager
    def patch_color_dialog(self, color: QColor) -> Iterator[None]:
        self._expected_color = color
        try:
            yield
        finally:
            self._expected_color = None

    @contextmanager
    def patch_file_dialog(self, path: str | Path) -> Iterator[None]:
        """Intercept QFileDialog static pickers and exec() to return ``path``."""
        target = str(path)
        orig_open = QFileDialog.getOpenFileName
        orig_save = QFileDialog.getSaveFileName
        orig_opens = QFileDialog.getOpenFileNames
        orig_exec = QFileDialog.exec
        orig_selected = QFileDialog.selectedFiles

        QFileDialog.getOpenFileName = staticmethod(lambda *a, **kw: (target, ""))  # type: ignore[assignment]
        QFileDialog.getSaveFileName = staticmethod(lambda *a, **kw: (target, ""))  # type: ignore[assignment]
        QFileDialog.getOpenFileNames = staticmethod(lambda *a, **kw: ([target], ""))  # type: ignore[assignment]
        QFileDialog.exec = lambda self_dlg: int(QDialog.DialogCode.Accepted)  # type: ignore[method-assign]
        QFileDialog.selectedFiles = lambda self_dlg: [target]  # type: ignore[method-assign]
        try:
            yield
        finally:
            QFileDialog.getOpenFileName = orig_open  # type: ignore[assignment]
            QFileDialog.getSaveFileName = orig_save  # type: ignore[assignment]
            QFileDialog.getOpenFileNames = orig_opens  # type: ignore[assignment]
            QFileDialog.exec = orig_exec  # type: ignore[method-assign]
            QFileDialog.selectedFiles = orig_selected  # type: ignore[method-assign]

    def save_as_new_file(self, win: Any, path: Path) -> None:
        """Run Save As on ``path`` and check that this run wrote it.

        A file left there by an earlier run is deleted first: Save As would ask before
        replacing it, and the old file could then pass for this run's result (#845).
        """
        path.unlink(missing_ok=True)
        with self.patch_file_dialog(path):
            self.trigger(win, "save_as")
        assert path.exists() and path.stat().st_size > 0, f"Save As did not write {path}"

    @contextmanager
    def patch_input_dialog(
        self,
        text_value: str = "",
        int_value: int = 1,
        double_value: float = 1.0,
        item_value: str | None = None,
        ok: bool = True,
    ) -> Iterator[None]:
        orig_text = QInputDialog.getText
        orig_multi = QInputDialog.getMultiLineText
        orig_int = QInputDialog.getInt
        orig_double = QInputDialog.getDouble
        orig_item = QInputDialog.getItem

        QInputDialog.getText = staticmethod(lambda *a, **kw: (text_value, ok))  # type: ignore[assignment]
        QInputDialog.getMultiLineText = staticmethod(lambda *a, **kw: (text_value, ok))  # type: ignore[assignment]
        QInputDialog.getInt = staticmethod(lambda *a, **kw: (int_value, ok))  # type: ignore[assignment]
        QInputDialog.getDouble = staticmethod(lambda *a, **kw: (double_value, ok))  # type: ignore[assignment]
        QInputDialog.getItem = staticmethod(  # type: ignore[assignment]
            lambda parent, title, label, items, *a, **kw: (
                item_value if item_value is not None else (items[0] if items else ""),
                ok,
            )
        )
        try:
            yield
        finally:
            QInputDialog.getText = orig_text  # type: ignore[assignment]
            QInputDialog.getMultiLineText = orig_multi  # type: ignore[assignment]
            QInputDialog.getInt = orig_int  # type: ignore[assignment]
            QInputDialog.getDouble = orig_double  # type: ignore[assignment]
            QInputDialog.getItem = orig_item  # type: ignore[assignment]

    def _run_recorded(
        self,
        bucket: list[StepResult],
        name: str,
        category: str,
        fn: Callable[[], str | None],
        actions: list[str] | None = None,
    ) -> StepResult:
        t0 = time.perf_counter()
        toast_i = len(self.fallback_toasts)
        err_i = len(self.exceptions)
        dlg_i = len(self.unexpected_dialogs)
        status = "PASS"
        detail = ""
        try:
            res = fn()
            self.pump(2)
            if isinstance(res, str):
                detail = res
        except Exception as exc:
            status = "FAIL"
            detail = f"{type(exc).__name__}: {exc}"
            self.exceptions.append(f"[{name}] {type(exc).__name__}: {exc}")
            traceback.print_exc()

        new_toasts = self.fallback_toasts[toast_i:]
        new_errs = self.exceptions[err_i:]
        new_dlgs = self.unexpected_dialogs[dlg_i:]
        if status == "PASS" and (new_toasts or new_errs or new_dlgs):
            status = "FAIL"
            parts = []
            if new_toasts:
                parts.append(f"fallback_toasts={new_toasts}")
            if new_errs:
                parts.append(f"exceptions={new_errs}")
            if new_dlgs:
                parts.append(f"unexpected_dialogs={new_dlgs}")
            detail = "; ".join(parts)

        dt = round((time.perf_counter() - t0) * 1000.0, 2)
        sr = StepResult(
            name=name,
            category=category,
            actions=list(actions or []),
            status=status,
            detail=detail,
            duration_ms=dt,
        )
        bucket.append(sr)
        print(f"  [{self.doc_type}] {category}: {name} -> {status} ({dt}ms)", flush=True)
        return sr

    def run_step(
        self,
        name: str,
        category: str,
        fn: Callable[[], str | None],
        actions: list[str] | None = None,
    ) -> StepResult:
        return self._run_recorded(self.steps, name, category, fn, actions)

    def run_roundtrip_check(
        self,
        name: str,
        fn: Callable[[], str | None],
    ) -> StepResult:
        return self._run_recorded(self.roundtrip_checks, name, "roundtrip", fn, [])

    def build_report(
        self,
        window: Any,
        non_applicable_actions: set[str] | None = None,
    ) -> SuiteReport:
        reg: ActionRegistry = window.action_registry
        na = non_applicable_actions or set()
        bound = sorted(
            k
            for k in reg._specs
            if reg.resolve_id(k) in reg._handlers or reg._specs[k].handler is not None
        )
        covered_canonical = {
            reg.resolve_id(a) for a in self.triggered_actions
        } | self.triggered_actions
        covered = sorted(
            k for k in bound if k in covered_canonical or reg.resolve_id(k) in covered_canonical
        )
        uncovered = sorted(
            k for k in bound if k not in covered and k not in na and reg.resolve_id(k) not in na
        )
        return SuiteReport(
            doc_type=self.doc_type,
            output_file=str(self.output_file),
            steps=self.steps,
            roundtrip_checks=self.roundtrip_checks,
            total_bound_actions=len(bound),
            covered_actions=covered,
            uncovered_bound_actions=uncovered,
            fallback_toasts=list(self.fallback_toasts),
            exceptions=list(self.exceptions),
            unexpected_dialogs=list(self.unexpected_dialogs),
        )


def print_summary(report: SuiteReport) -> None:
    """Print concise human-readable report to stdout."""
    passed_s = sum(1 for s in report.steps if s.status == "PASS")
    failed_s = report.failed_steps
    passed_rt = sum(1 for s in report.roundtrip_checks if s.status == "PASS")
    failed_rt = report.failed_roundtrip
    print(f"\n=== Action Suite [{report.doc_type.upper()}] ===")
    print(f"Output file: {report.output_file}")
    print(f"Edit steps:  {passed_s}/{len(report.steps)} PASS, {failed_s} FAIL")
    print(f"Round-trip:  {passed_rt}/{len(report.roundtrip_checks)} PASS, {failed_rt} FAIL")
    print(
        f"Coverage:    {len(report.covered_actions)}/{report.total_bound_actions}"
        " bound actions triggered"
    )
    if report.fallback_toasts:
        print(f"Fallback toasts ({len(report.fallback_toasts)}): {report.fallback_toasts}")
    if report.unexpected_dialogs:
        print(f"Unexpected dialogs ({len(report.unexpected_dialogs)}): {report.unexpected_dialogs}")
    if report.exceptions:
        print(f"Exceptions ({len(report.exceptions)}):")
        for e in report.exceptions:
            print(f"  - {e}")
    for s in report.steps + report.roundtrip_checks:
        if s.status != "PASS":
            print(f"  [{s.status}] ({s.category}) {s.name}: {s.detail}")
    if report.uncovered_bound_actions:
        print(
            f"Uncovered bound actions ({len(report.uncovered_bound_actions)}): "
            f"{report.uncovered_bound_actions}"
        )


def write_json_report(report: SuiteReport, path: Path) -> None:
    """Serialize ``SuiteReport`` to JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = asdict(report)
    payload["ok"] = report.ok
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
