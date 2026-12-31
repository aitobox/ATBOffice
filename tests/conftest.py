# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Global pytest configuration and shared fixtures for ATBOffice."""

import os
import shutil
import sys
import tempfile
from collections.abc import Generator
from pathlib import Path
from typing import Any

import PySide6.QtCore as _qtcore
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtPrintSupport import QPrintDialog
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox

from atboffice.core.app import ATBApplication, create_application

_ORIG_QSETTINGS = QSettings
_PYTEST_QSETTINGS_DIR: str | None = None


class _IsolatedQSettings(_ORIG_QSETTINGS):  # type: ignore[misc]
    """Redirect 1/2-arg QSettings(org, app) calls to per-worker INI files during pytest."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if (
            _PYTEST_QSETTINGS_DIR
            and len(args) in (1, 2)
            and all(isinstance(a, str) for a in args)
            and not kwargs
        ):
            org = args[0]
            app = args[1] if len(args) == 2 else org
            ini_path = str(Path(_PYTEST_QSETTINGS_DIR) / f"{org}__{app}.ini")
            super().__init__(ini_path, _ORIG_QSETTINGS.Format.IniFormat)
        else:
            super().__init__(*args, **kwargs)


def pytest_configure(config: pytest.Config) -> None:
    """Create the suite's application before any test module can make a plain one."""
    global _PYTEST_QSETTINGS_DIR
    _PYTEST_QSETTINGS_DIR = tempfile.mkdtemp(prefix="atboffice-pytest-settings-")
    # Keep the MCP discovery file of the person's own ATBOffice, and of other
    # workers, out of this run (and this run's out of theirs).
    os.environ["ATBOFFICE_MCP_RUNTIME_FILE"] = str(Path(_PYTEST_QSETTINGS_DIR) / "mcp-runtime.json")
    os.environ["ATBOFFICE_MCP_LOG_FILE"] = str(Path(_PYTEST_QSETTINGS_DIR) / "mcp-history.jsonl")
    _qtcore.QSettings = _IsolatedQSettings  # type: ignore[misc]
    settings_mod = sys.modules.get("atboffice.core.settings")
    if settings_mod is not None:
        settings_mod.QSettings = _IsolatedQSettings  # type: ignore[attr-defined]
    create_application([])


def pytest_unconfigure(config: pytest.Config) -> None:
    """Remove per-worker QSettings storage created during pytest_configure."""
    global _PYTEST_QSETTINGS_DIR
    _qtcore.QSettings = _ORIG_QSETTINGS  # type: ignore[misc]
    settings_mod = sys.modules.get("atboffice.core.settings")
    if settings_mod is not None:
        settings_mod.QSettings = _ORIG_QSETTINGS  # type: ignore[attr-defined]
    if _PYTEST_QSETTINGS_DIR:
        shutil.rmtree(_PYTEST_QSETTINGS_DIR, ignore_errors=True)
        _PYTEST_QSETTINGS_DIR = None


@pytest.fixture(scope="session")
def qapp() -> ATBApplication:
    """Provide the ATBApplication singleton for all GUI test fixtures."""
    return create_application([])


@pytest.fixture(autouse=True, scope="session")
def guard_modal_dialogs_session() -> Generator[None, None, None]:
    """Prevent unmocked QMessageBox dialogs from blocking the automated test suite.

    If a test specifically mocks QMessageBox via monkeypatch or unittest.mock,
    that mock takes precedence. If a test does not mock it, this fallback prevents
    modal event loops from freezing pytest runs.
    """
    orig_warning = QMessageBox.warning
    orig_question = QMessageBox.question
    orig_information = QMessageBox.information
    orig_critical = QMessageBox.critical
    orig_about = QMessageBox.about

    def safe_warning(
        parent: Any = None,
        title: str = "",
        text: str = "",
        buttons: Any = QMessageBox.StandardButton.Ok,
        defaultButton: Any = QMessageBox.StandardButton.NoButton,
    ) -> Any:
        try:
            if buttons & QMessageBox.StandardButton.Discard:
                return QMessageBox.StandardButton.Discard
            if buttons & QMessageBox.StandardButton.Cancel:
                return QMessageBox.StandardButton.Cancel
            if buttons & QMessageBox.StandardButton.No:
                return QMessageBox.StandardButton.No
            if buttons & QMessageBox.StandardButton.Ok:
                return QMessageBox.StandardButton.Ok
        except Exception:
            pass
        return QMessageBox.StandardButton.Discard

    def safe_question(
        parent: Any = None,
        title: str = "",
        text: str = "",
        buttons: Any = QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        defaultButton: Any = QMessageBox.StandardButton.NoButton,
    ) -> Any:
        try:
            if buttons & QMessageBox.StandardButton.Yes:
                return QMessageBox.StandardButton.Yes
            if buttons & QMessageBox.StandardButton.Ok:
                return QMessageBox.StandardButton.Ok
            if buttons & QMessageBox.StandardButton.No:
                return QMessageBox.StandardButton.No
        except Exception:
            pass
        return QMessageBox.StandardButton.Yes

    def safe_information(
        parent: Any = None,
        title: str = "",
        text: str = "",
        buttons: Any = QMessageBox.StandardButton.Ok,
        defaultButton: Any = QMessageBox.StandardButton.NoButton,
    ) -> Any:
        return QMessageBox.StandardButton.Ok

    def safe_critical(
        parent: Any = None,
        title: str = "",
        text: str = "",
        buttons: Any = QMessageBox.StandardButton.Ok,
        defaultButton: Any = QMessageBox.StandardButton.NoButton,
    ) -> Any:
        return QMessageBox.StandardButton.Ok

    def safe_about(
        parent: Any = None,
        title: str = "",
        text: str = "",
    ) -> None:
        return None

    QMessageBox.warning = safe_warning  # type: ignore[assignment]
    QMessageBox.question = safe_question  # type: ignore[assignment]
    QMessageBox.information = safe_information  # type: ignore[assignment]
    QMessageBox.critical = safe_critical  # type: ignore[assignment]
    QMessageBox.about = safe_about  # type: ignore[assignment]

    # File dialogs answer "cancelled" and the print dialog "OK", so commands
    # that ask for a path or a printer run without a person at the keyboard.
    # Tests that need a path monkeypatch these themselves.
    file_dialog_stubs = {
        "getOpenFileName": lambda *a, **k: ("", ""),
        "getOpenFileNames": lambda *a, **k: ([], ""),
        "getSaveFileName": lambda *a, **k: ("", ""),
        "getExistingDirectory": lambda *a, **k: "",
    }
    orig_file_dialog = {name: getattr(QFileDialog, name) for name in file_dialog_stubs}
    for name, stub in file_dialog_stubs.items():
        setattr(QFileDialog, name, staticmethod(stub))
    orig_print_exec = QPrintDialog.exec
    QPrintDialog.exec = lambda self: QPrintDialog.DialogCode.Accepted  # type: ignore[assignment]

    yield

    for name, original in orig_file_dialog.items():
        setattr(QFileDialog, name, original)
    QPrintDialog.exec = orig_print_exec  # type: ignore[assignment]

    QMessageBox.warning = orig_warning  # type: ignore[assignment]
    QMessageBox.question = orig_question  # type: ignore[assignment]
    QMessageBox.information = orig_information  # type: ignore[assignment]
    QMessageBox.critical = orig_critical  # type: ignore[assignment]
    QMessageBox.about = orig_about  # type: ignore[assignment]


@pytest.fixture(autouse=True)
def cleanup_dirty_windows_fixture() -> Generator[None, None, None]:
    """Fixture to reset dirty state on all windows before teardown closes them."""
    yield
    app = QApplication.instance()
    if app is not None and hasattr(app, "topLevelWidgets"):
        # Only main windows carry dirty state; skipping the many top-level QMenus
        # keeps this per-test walk cheap as closed windows accumulate.
        for top_w in app.topLevelWidgets():
            if isinstance(top_w, QMainWindow) and hasattr(top_w, "set_modified"):
                top_w.set_modified(False)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> None:
    """Ensure all Qt widgets have dirty state cleared before pytest-qt closes them."""
    widgets = getattr(item, "qt_widgets", None)
    if widgets:
        for w_ref, _ in widgets:
            w = w_ref()
            if w is not None and hasattr(w, "set_modified"):
                w.set_modified(False)

    app = QApplication.instance()
    if app is not None and hasattr(app, "topLevelWidgets"):
        # Only main windows carry dirty state; skipping the many top-level QMenus
        # keeps this per-test walk cheap as closed windows accumulate.
        for top_w in app.topLevelWidgets():
            if isinstance(top_w, QMainWindow) and hasattr(top_w, "set_modified"):
                top_w.set_modified(False)


def pytest_runtest_logfinish(nodeid: str, location: tuple) -> None:
    """Flush deferred deletions after every test (runs after widget teardown).

    Closed windows are only ``deleteLater``-ed; letting hundreds pile up makes the
    next event-loop drain destroy them all at once, and PySide's per-object
    signal-tracker cleanup turns that into a multi-minute (quadratic) stall.
    """
    from PySide6.QtCore import QCoreApplication, QEvent

    _delete_leftover_windows(closed_only=True)
    if QCoreApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def pytest_runtest_logstart(nodeid: str, location: tuple) -> None:
    """Drop windows a finished module never closed, before the next module starts."""
    global _current_module
    module = nodeid.split("::", 1)[0]
    if _current_module not in (None, module):
        _delete_leftover_windows(closed_only=False)
    _current_module = module


_current_module: str | None = None


def _delete_leftover_windows(*, closed_only: bool) -> None:
    """Delete editor windows that tests left behind.

    ``close()`` only hides an editor window. Kept for the rest of the run, each one adds
    about a thousand widgets that every later theme change and widget walk must visit, and
    the suite slows down from minutes to hours. A module may share one open window between
    its tests, so windows still open are only deleted once the module is over.
    """
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return
    from atboffice.core.window_manager import WindowManager
    from atboffice.ui.shell.base_window import BaseOfficeWindow

    manager = WindowManager._instance
    for window in app.topLevelWidgets():
        if not isinstance(window, BaseOfficeWindow):
            continue
        if closed_only and not getattr(window, "_is_closed", False):
            continue
        if manager is not None:
            manager._active_windows.discard(window)
        window.deleteLater()


@pytest.fixture(autouse=True)
def _no_unexpected_compatibility_dialog(monkeypatch: pytest.MonkeyPatch) -> None:
    """A modal Compatibility Checker would block the run: fail fast unless a test patches it."""
    from atboffice.ui.dialogs.compatibility_dialog import CompatibilityDialog

    def unexpected(dlg: Any) -> int:
        raise AssertionError(
            "Unexpected Compatibility Checker dialog: "
            + ", ".join(loss.feature for loss in dlg.losses)
        )

    monkeypatch.setattr(CompatibilityDialog, "exec", unexpected)


@pytest.fixture(autouse=True)
def _restore_default_locale() -> Generator[None, None, None]:
    """Every test starts and ends in Simplified Chinese, the default UI language.

    Tests that switch to another language would otherwise change the text later
    tests on the same worker see.
    """
    from atboffice.core.i18n import get_i18n_manager

    manager = get_i18n_manager()
    if manager.current_locale != "zh-CN":
        manager.set_locale("zh-CN")
    yield
    if manager.current_locale != "zh-CN":
        manager.set_locale("zh-CN")


@pytest.fixture(autouse=True)
def _restore_builtin_commands() -> Generator[None, None, None]:
    """Tests that call ``reset_command_bus`` leave an empty registry behind.

    Drop the process-wide bus after each test so the next one gets a fresh
    registry with every editor's built-in commands loaded.
    """
    yield
    import atboffice.control.commands as commands

    commands._registry = None
    commands._bus = None


@pytest.fixture(autouse=True)
def _reset_editor_options() -> Generator[None, None, None]:
    """Saved Tools > Options of Ledger and Lectern do not leak into later tests on the worker.

    A Lectern window applies the saved ruler and status bar options when it opens.
    """
    yield
    from atboffice.core.settings import get_app_settings

    settings = get_app_settings()
    for key in ("ledger/options", "lectern/options"):
        if settings.get_value(key, ""):
            settings.set_value(key, "")


@pytest.fixture(autouse=True)
def _restore_default_theme() -> Generator[None, None, None]:
    """Every test starts and ends with the default theme and UI style.

    Tests that switch to classic/paper/other themes would otherwise leak
    persisted QSettings state to subsequent tests on the same worker.
    """
    from atboffice.core.settings import DEFAULT_SETTINGS, AppSettings
    from atboffice.ui.styles.luna_2003 import apply_application_look, ui_font

    default_theme = DEFAULT_SETTINGS["theme/active_theme"]
    default_style = DEFAULT_SETTINGS["theme/ui_style"]
    default_scale = DEFAULT_SETTINGS["view/ui_scale"]
    default_font_size = DEFAULT_SETTINGS["edit/default_font_size"]
    default_scan = DEFAULT_SETTINGS["fonts/scan_system_fonts"]

    def _reset() -> None:
        settings = AppSettings.get_instance()
        changed = False
        if settings.get_value("theme/active_theme") != default_theme:
            settings.set_value("theme/active_theme", default_theme)
            changed = True
        if settings.get_value("theme/ui_style") != default_style:
            settings.set_value("theme/ui_style", default_style)
            changed = True
        if settings.get_value("view/ui_scale") != default_scale:
            settings.set_value("view/ui_scale", default_scale)
            changed = True
        if settings.get_value("edit/default_font_size") != default_font_size:
            settings.set_value("edit/default_font_size", default_font_size)
        if settings.get_value("fonts/scan_system_fonts") != default_scan:
            settings.set_value("fonts/scan_system_fonts", default_scan)
        app = QApplication.instance()
        if isinstance(app, QApplication) and (
            changed or app.font().pointSizeF() != ui_font().pointSizeF()
        ):
            apply_application_look(app, default_theme)
            if app.styleSheet():
                app.setStyleSheet("")

    _reset()
    yield
    _reset()
