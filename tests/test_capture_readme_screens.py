# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for README English UI screenshot capture script."""

from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtGui import QImage

from atboffice.core.i18n import get_i18n_manager, load_locale
from atboffice.core.templates import TemplateRegistry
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


def test_capture_isolates_user_state(qapp, tmp_path: Path, monkeypatch) -> None:
    """Capture isolates RecentFilesManager and does not touch ~/.atboffice/recent_files.json."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    recent_file = fake_home / ".atboffice" / "recent_files.json"
    recent_file.parent.mkdir(parents=True)
    sentinel = '{"entries": [{"path": "/private/secret.docx"}]}'
    recent_file.write_text(sentinel, encoding="utf-8")
    monkeypatch.setenv("HOME", str(fake_home))

    out_dir = tmp_path / "out"
    capture_readme_screens(output_dir=out_dir, locale="en", width=960, height=640)
    assert recent_file.read_text(encoding="utf-8") == sentinel
