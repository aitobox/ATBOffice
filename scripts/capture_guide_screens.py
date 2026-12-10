#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Capture reproducible English User Guide screenshots for ATBOffice."""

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
from atboffice.ui.dialogs.options_dialog import OptionsDialog  # noqa: E402
from atboffice.ui.dialogs.theme_dialog import ThemeDialog  # noqa: E402
from atboffice.ui.shell.lectern_window import LecternWindow  # noqa: E402
from atboffice.ui.shell.ledger_window import LedgerWindow  # noqa: E402
from atboffice.ui.shell.quire_window import QuireWindow  # noqa: E402
from atboffice.ui.shell.start_center import StartCenterWindow  # noqa: E402
from atboffice.ui.styles.luna_2003 import apply_theme_globally  # noqa: E402

EXPECTED_FILES: tuple[str, ...] = (
    "start-center-recent.png",
    "start-center-templates.png",
    "quire-overview.png",
    "quire-ribbon.png",
    "ledger-overview.png",
    "lectern-overview.png",
    "classic-luna-2003.png",
    "theme-chooser.png",
    "options-and-language.png",
)


def _pump_events(app: QApplication, rounds: int = 5) -> None:
    """Process pending Qt layout and paint events."""
    for _ in range(rounds):
        app.processEvents()


def _grab_widget(
    app: QApplication,
    widget: QWidget,
    target: Path,
    width: int | None = None,
    height: int | None = None,
) -> None:
    """Optionally resize, render, and save a widget snapshot as PNG."""
    if width is not None and height is not None:
        widget.resize(width, height)
    widget.show()
    _pump_events(app)
    pixmap = widget.grab()
    if pixmap.isNull() or not pixmap.save(str(target), "PNG"):
        raise RuntimeError(f"Failed to save screenshot to {target}")


def _close_widget(app: QApplication, widget: Any) -> None:
    """Close a window or dialog without triggering unsaved-changes prompts."""
    if hasattr(widget, "set_modified"):
        widget.set_modified(False)
    widget.close()
    widget.deleteLater()
    _pump_events(app, rounds=2)


def _seed_recent_samples(
    app: QApplication,
    docs_dir: Path,
    recent: RecentFilesManager,
) -> None:
    """Create sample recent files with cached page-1 thumbnails for Start Center."""
    docs_dir.mkdir(parents=True, exist_ok=True)
    samples: list[tuple[str, str, type[Any], str]] = [
        ("Team_Weekly_Sync.pptx", "lectern", LecternWindow, "meeting"),
        ("2026_Monthly_Budget.xlsx", "ledger", LedgerWindow, "budget"),
        ("Q4_Product_Proposal.docx", "quire", QuireWindow, "report"),
    ]
    for filename, app_id, win_cls, template_id in samples:
        sample_path = docs_dir / filename
        sample_path.write_bytes(b"ATBOffice Sample")
        win = win_cls()
        try:
            if win.load_template(template_id):
                win.resize(1280, 800)
                _pump_events(app, rounds=3)
                thumb = win.render_thumbnail()
                if thumb is not None:
                    recent.save_thumbnail(sample_path, thumb)
        finally:
            _close_widget(app, win)
        recent.add_file(sample_path, app_id)


def capture_guide_screens(
    output_dir: Path,
    locale: str = "en",
    width: int = 1280,
    height: int = 800,
) -> list[Path]:
    """Render and save the 9 English beginner guide screenshots into ``output_dir``."""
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
    with tempfile.TemporaryDirectory(prefix="atboffice-guide-screens-") as tmp:
        tmp_dir = Path(tmp)
        isolated_settings = AppSettings.__new__(AppSettings)
        isolated_settings._qsettings = QSettings(
            str(tmp_dir / "settings.ini"), QSettings.Format.IniFormat
        )
        isolated_settings.set_value("locale/language", locale)
        isolated_settings.set_value("theme/active_theme", "apple")
        isolated_settings.set_value("theme/ui_style", "classic")
        AppSettings._instance = isolated_settings

        wm.recent_files = RecentFilesManager(storage_path=tmp_dir / "recent_files.json")

        try:
            load_locale(locale)
            TemplateRegistry.reset_instance()
            apply_theme_globally("apple", "classic")

            # Seed realistic recent documents with real thumbnails
            _seed_recent_samples(app, tmp_dir / "Documents", wm.recent_files)

            # 1 & 2. Start Center (Recent Documents + Templates)
            apply_theme_globally("apple", "classic")
            start_center = StartCenterWindow()
            try:
                empty_recovery = tmp_dir / "recovery"
                empty_recovery.mkdir(exist_ok=True)
                start_center.refresh_recovery_drafts(empty_recovery)
                recent_path = output_dir / "start-center-recent.png"
                _grab_widget(app, start_center, recent_path, width, height)
                saved.append(recent_path)

                start_center.btn_nav_templates.click()
                _pump_events(app)
                templates_path = output_dir / "start-center-templates.png"
                _grab_widget(app, start_center, templates_path, 1380, 860)
                saved.append(templates_path)
            finally:
                _close_widget(app, start_center)

            # 3. Quire (Apple Modern + Classic Toolbars, Meeting Agenda template)
            apply_theme_globally("apple", "classic")
            quire = QuireWindow()
            try:
                if not quire.load_template("agenda"):
                    raise RuntimeError("Failed to load Quire 'agenda' template")
                quire.set_theme("apple", style="classic")
                quire_path = output_dir / "quire-overview.png"
                _grab_widget(app, quire, quire_path, width, height)
                saved.append(quire_path)
            finally:
                _close_widget(app, quire)

            # 4. Quire (Warm Paper + Ribbon Layout, Event Flyer or Minutes template)
            apply_theme_globally("paper", "ribbon")
            quire_ribbon = QuireWindow()
            try:
                if not quire_ribbon.load_template("minutes"):
                    raise RuntimeError("Failed to load Quire 'minutes' template")
                quire_ribbon.set_theme("paper", style="ribbon")
                quire_ribbon_path = output_dir / "quire-ribbon.png"
                _grab_widget(app, quire_ribbon, quire_ribbon_path, width, height)
                saved.append(quire_ribbon_path)
            finally:
                _close_widget(app, quire_ribbon)

            # 5. Ledger (Apple Modern + Classic Toolbars, Loan Amortization template)
            apply_theme_globally("apple", "classic")
            ledger = LedgerWindow()
            try:
                if not ledger.load_template("loan"):
                    raise RuntimeError("Failed to load Ledger 'loan' template")
                ledger.set_theme("apple", style="classic")
                ledger_path = output_dir / "ledger-overview.png"
                _grab_widget(app, ledger, ledger_path, width, height)
                saved.append(ledger_path)
            finally:
                _close_widget(app, ledger)

            # 6. Lectern (Apple Modern + Classic Toolbars, Team Meeting template)
            apply_theme_globally("apple", "classic")
            lectern = LecternWindow()
            try:
                if not lectern.load_template("meeting"):
                    raise RuntimeError("Failed to load Lectern 'meeting' template")
                lectern.set_theme("apple", style="classic")
                lectern_path = output_dir / "lectern-overview.png"
                _grab_widget(app, lectern, lectern_path, width, height)
                saved.append(lectern_path)
            finally:
                _close_widget(app, lectern)

            # 7. Classic Office 2003 Luna Blue look (Quire Resume template)
            apply_theme_globally("blue", "classic")
            classic_win = QuireWindow()
            try:
                if not classic_win.load_template("resume"):
                    raise RuntimeError("Failed to load Quire 'resume' template")
                classic_win.set_theme("blue", style="classic")
                classic_path = output_dir / "classic-luna-2003.png"
                _grab_widget(app, classic_win, classic_path, width, height)
                saved.append(classic_path)
            finally:
                _close_widget(app, classic_win)

            # 8. Appearance Theme Chooser dialog (Apple Modern default)
            apply_theme_globally("apple", "classic")
            theme_dlg = ThemeDialog()
            try:
                theme_path = output_dir / "theme-chooser.png"
                _grab_widget(app, theme_dlg, theme_path, 1080, 800)
                saved.append(theme_path)
            finally:
                _close_widget(app, theme_dlg)

            # 9. Options & Language dialog (Language tab active)
            apply_theme_globally("apple", "classic")
            options_dlg = OptionsDialog()
            try:
                options_dlg.tab_widget.setCurrentWidget(options_dlg.tab_language)
                options_path = output_dir / "options-and-language.png"
                _grab_widget(app, options_dlg, options_path, 560, 360)
                saved.append(options_path)
            finally:
                _close_widget(app, options_dlg)
        finally:
            wm.recent_files = prev_recent
            AppSettings._instance = prev_settings
            load_locale(prev_locale)
            TemplateRegistry.reset_instance()

    return saved


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for capturing English beginner guide screenshots."""
    parser = argparse.ArgumentParser(
        description="Capture ATBOffice English beginner guide screenshots."
    )
    parser.add_argument("--locale", default="en", help="UI locale to capture (default: en)")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "docs" / "guide" / "en" / "images",
        help="Destination directory for PNG files (default: docs/guide/en/images)",
    )
    parser.add_argument("--width", type=int, default=1280, help="Window width in pixels")
    parser.add_argument("--height", type=int, default=800, help="Window height in pixels")
    args = parser.parse_args(argv)

    paths = capture_guide_screens(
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
