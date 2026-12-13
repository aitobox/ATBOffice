# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for README English UI screenshot capture script and storefront UI fixes."""

from __future__ import annotations

import datetime
import hashlib
from pathlib import Path

from PySide6.QtGui import QImage

from atboffice.core.i18n import get_i18n_manager, load_locale
from atboffice.core.recent_files import RecentFilesManager
from atboffice.core.settings import AppSettings
from atboffice.core.templates import TemplateRegistry
from atboffice.core.window_manager import WindowManager
from atboffice.modules.spreadsheet.templates.builders import build_loan_spec
from atboffice.modules.writer.templates.base import format_word_date
from atboffice.ui.components.command_search_box import CommandSearchBox
from atboffice.ui.shell.quire_window import QuireWindow
from atboffice.ui.shell.start_center import TemplateCard
from scripts.capture_readme_screens import EXPECTED_FILES, capture_readme_screens


def test_capture_produces_five_distinct_pngs(qapp, tmp_path: Path) -> None:
    """Capture produces all 5 non-empty, exact-size, pairwise-distinct PNGs."""
    paths = capture_readme_screens(output_dir=tmp_path, locale="en", width=1280, height=800)
    assert [p.name for p in paths] == list(EXPECTED_FILES)

    hashes: set[str] = set()
    for p in paths:
        assert p.is_file()
        assert p.stat().st_size > 10_000
        img = QImage(str(p))
        assert not img.isNull()
        assert (img.width(), img.height()) == (1280, 800)
        hashes.add(hashlib.sha256(p.read_bytes()).hexdigest())
    assert len(hashes) == 5


def test_capture_resets_template_registry_locale(qapp, tmp_path: Path) -> None:
    """Templates view switches cleanly to English even if registry was pre-warmed in zh-CN."""
    load_locale("zh-CN")
    TemplateRegistry.reset_instance()
    zh_tpl = TemplateRegistry.get_instance().get("agenda", app="quire")
    assert zh_tpl is not None and zh_tpl.name == "会议议程"

    zh_dir = tmp_path / "zh"
    en_dir = tmp_path / "en"
    capture_readme_screens(output_dir=zh_dir, locale="zh-CN", width=960, height=640)
    capture_readme_screens(output_dir=en_dir, locale="en", width=960, height=640)

    assert (en_dir / "start-center-templates.png").read_bytes() != (
        zh_dir / "start-center-templates.png"
    ).read_bytes()
    assert get_i18n_manager().current_locale == "zh-CN"


def test_capture_isolates_user_state_and_recovery_drafts(qapp, tmp_path: Path, monkeypatch) -> None:
    """Capture isolates recent files, AppSettings, and recovery drafts cleanly."""
    wm = WindowManager.get_instance()
    prev_recent = wm.recent_files
    prev_lang = AppSettings.get_instance().get_value("locale/language")

    # Baseline capture with completely empty recent history and no recovery drafts
    empty_dir = tmp_path / "empty_out"
    capture_readme_screens(output_dir=empty_dir, locale="en", width=960, height=640)

    # Pre-populate caller state: real recent file entry, custom AppSettings locale, and orphan draft
    recent_json = tmp_path / "user_recent.json"
    user_doc = tmp_path / "SecretPersonalDoc.docx"
    user_doc.write_bytes(b"dummy")
    user_recent = RecentFilesManager(storage_path=recent_json)
    user_recent.add_file(user_doc, app="quire")
    saved_before = recent_json.read_text(encoding="utf-8")

    # Simulate an orphan host recovery draft in default_recovery_dir()
    recovery_dir = tmp_path / "host_recovery"
    recovery_dir.mkdir()
    (recovery_dir / "SecretDoc_recovery_99999999.docx").write_bytes(b"draft")
    import atboffice.core.recovery_service as recovery_mod

    monkeypatch.setattr(recovery_mod, "default_recovery_dir", lambda: recovery_dir)

    try:
        wm.recent_files = user_recent
        AppSettings.get_instance().set_value("locale/language", "fr")

        out_dir = tmp_path / "isolated_out"
        capture_readme_screens(output_dir=out_dir, locale="en", width=960, height=640)

        # User state preserved and untouched
        assert recent_json.read_text(encoding="utf-8") == saved_before
        assert [e.path for e in wm.recent_files.get_entries()] == [user_doc.resolve()]
        assert AppSettings.get_instance().get_value("locale/language") == "fr"

        # Output matches clean empty Start Center (neither recent doc nor recovery banner leaked)
        assert (out_dir / "start-center-recent.png").read_bytes() == (
            empty_dir / "start-center-recent.png"
        ).read_bytes()
    finally:
        wm.recent_files = prev_recent
        AppSettings.get_instance().set_value("locale/language", prev_lang)


def test_format_word_date_does_not_corrupt_weekday() -> None:
    """format_word_date replaces tokens cleanly without corrupting 'd' inside 'Wednesday'."""
    dt = datetime.datetime(2026, 12, 2)
    assert format_word_date(dt, "dddd, MMMM d, yyyy") == "Wednesday, December 2, 2026"
    assert format_word_date(dt, "MMMM d, yyyy") == "December 2, 2026"
    assert format_word_date(dt, "M/d/yyyy") == "12/2/2026"


def test_command_search_box_size_hint_matches_fixed_width(qapp) -> None:
    """CommandSearchBox reports a sizeHint wide enough for QMenuBar corner placement."""
    box = CommandSearchBox()
    try:
        assert box.sizeHint().width() >= 210
        assert box.sizeHint().height() >= 24
    finally:
        box.close()
        box.deleteLater()
        qapp.processEvents()


def test_quire_size_combo_uses_numeric_points_in_english(qapp) -> None:
    """Quire formatting toolbar displays numeric point size (not '小四') in non-Chinese locales."""
    prev_locale = get_i18n_manager().current_locale
    try:
        load_locale("en")
        TemplateRegistry.reset_instance()
        win = QuireWindow()
        try:
            assert win.load_template("agenda")
            win.show()
            qapp.processEvents()
            # Numeric points, and the caret's effective size (the 26 pt title) since #580.
            assert win.size_combo.currentText() == "26"
        finally:
            win.set_modified(False)
            win.close()
            win.deleteLater()
            qapp.processEvents()
    finally:
        load_locale(prev_locale)
        TemplateRegistry.reset_instance()


def test_template_card_and_loan_header_fit_without_clipping(qapp) -> None:
    """TemplateCard accommodates 3-line English descriptions and Loan col H fits its header."""
    card = TemplateCard(
        "Contemporary Letter",
        "Formal business letter with company letterhead and date format",
        "app_quire",
        lambda: None,
    )
    try:
        card.show()
        qapp.processEvents()
        sub = card.lbl_subtitle
        assert sub.height() >= sub.heightForWidth(sub.width())
    finally:
        card.close()
        card.deleteLater()
        qapp.processEvents()

    loan_cols = build_loan_spec()["sheets"][0]["cols"]
    assert loan_cols["H"] >= 18
