#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Capture reproducible README preview screenshots for ATBOffice in a chosen locale."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from PySide6.QtCore import QSettings  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from atboffice.core.app import create_application  # noqa: E402
from atboffice.core.i18n import get_i18n_manager, load_locale  # noqa: E402
from atboffice.core.recent_files import RecentFilesManager  # noqa: E402
from atboffice.core.settings import AppSettings  # noqa: E402
from atboffice.core.templates import TemplateRegistry  # noqa: E402
from atboffice.core.window_manager import WindowManager  # noqa: E402
from atboffice.ui.shell.lectern_window import LecternWindow  # noqa: E402
from atboffice.ui.shell.ledger_window import LedgerWindow  # noqa: E402
from atboffice.ui.shell.quire_window import QuireWindow  # noqa: E402
from atboffice.ui.shell.start_center import StartCenterWindow  # noqa: E402

EXPECTED_FILES: tuple[str, ...] = (
    "start-center-recent.png",
    "start-center-templates.png",
    "quire.png",
    "ledger.png",
    "lectern.png",
)


def _pump_events(app: QApplication, rounds: int = 4) -> None:
    """Process pending Qt layout and paint events."""
    for _ in range(rounds):
        app.processEvents()


def _grab_window(app: QApplication, window: QWidget, target: Path, width: int, height: int) -> None:
    """Resize, render, and save a widget snapshot as PNG."""
    window.resize(width, height)
    window.show()
    _pump_events(app)
    pixmap = window.grab()
    if pixmap.isNull() or not pixmap.save(str(target), "PNG"):
        raise RuntimeError(f"Failed to save screenshot to {target}")


def _close_window(app: QApplication, window: Any) -> None:
    """Close a window without triggering unsaved-changes prompts."""
    if hasattr(window, "set_modified"):
        window.set_modified(False)
    window.close()
    window.deleteLater()
    _pump_events(app, rounds=2)


def capture_readme_screens(
    output_dir: Path,
    locale: str = "en",
    width: int = 1280,
    height: int = 800,
) -> list[Path]:
    """Render and save the 5 README preview screenshots into ``output_dir``."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance()
    if not isinstance(app, QApplication):
        app = create_application([])

    i18n = get_i18n_manager()
    prev_locale = i18n.current_locale
    prev_settings = AppSettings._instance
    wm = WindowManager.get_instance()
    prev_recent = wm.recent_files

    saved: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="atboffice-readme-screens-") as tmp:
        tmp_dir = Path(tmp)
        isolated_settings = AppSettings.__new__(AppSettings)
        isolated_settings._qsettings = QSettings(
            str(tmp_dir / "settings.ini"), QSettings.Format.IniFormat
        )
        isolated_settings.set_value("locale/language", locale)
        isolated_settings.set_value("theme/active_theme", "blue")
        AppSettings._instance = isolated_settings

        wm.recent_files = RecentFilesManager(storage_path=tmp_dir / "recent_files.json")

        try:
            load_locale(locale)
            TemplateRegistry.reset_instance()

            # 1 & 2. Start Center (Recent Documents + Templates)
            start_center = StartCenterWindow()
            try:
                empty_recovery = tmp_dir / "recovery"
                empty_recovery.mkdir(exist_ok=True)
                start_center.refresh_recovery_drafts(empty_recovery)
                recent_path = output_dir / EXPECTED_FILES[0]
                _grab_window(app, start_center, recent_path, width, height)
                saved.append(recent_path)

                start_center.btn_nav_templates.click()
                _pump_events(app)
                templates_path = output_dir / EXPECTED_FILES[1]
                _grab_window(app, start_center, templates_path, width, height)
                saved.append(templates_path)
            finally:
                _close_window(app, start_center)

            # 3. Quire (Meeting Agenda template)
            quire = QuireWindow()
            try:
                if not quire.load_template("agenda"):
                    raise RuntimeError("Failed to load Quire 'agenda' template")
                quire_path = output_dir / EXPECTED_FILES[2]
                _grab_window(app, quire, quire_path, width, height)
                saved.append(quire_path)
            finally:
                _close_window(app, quire)

            # 4. Ledger (Loan Amortization template)
            ledger = LedgerWindow()
            try:
                if not ledger.load_template("loan"):
                    raise RuntimeError("Failed to load Ledger 'loan' template")
                ledger_path = output_dir / EXPECTED_FILES[3]
                _grab_window(app, ledger, ledger_path, width, height)
                saved.append(ledger_path)
            finally:
                _close_window(app, ledger)

            # 5. Lectern (Team Meeting template)
            lectern = LecternWindow()
            try:
                if not lectern.load_template("meeting"):
                    raise RuntimeError("Failed to load Lectern 'meeting' template")
                lectern_path = output_dir / EXPECTED_FILES[4]
                _grab_window(app, lectern, lectern_path, width, height)
                saved.append(lectern_path)
            finally:
                _close_window(app, lectern)
        finally:
            wm.recent_files = prev_recent
            AppSettings._instance = prev_settings
            load_locale(prev_locale)
            TemplateRegistry.reset_instance()

    return saved


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for capturing README preview screenshots."""
    parser = argparse.ArgumentParser(
        description="Capture ATBOffice README preview screenshots in a chosen locale."
    )
    parser.add_argument("--locale", default="en", help="UI locale to capture (default: en)")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "docs" / "images" / "en",
        help="Destination directory for PNG files (default: docs/images/en)",
    )
    parser.add_argument("--width", type=int, default=1280, help="Window width in pixels")
    parser.add_argument("--height", type=int, default=800, help="Window height in pixels")
    args = parser.parse_args(argv)

    paths = capture_readme_screens(
        output_dir=args.output_dir,
        locale=args.locale,
        width=args.width,
        height=args.height,
    )
    for path in paths:
        print(f"Saved {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
