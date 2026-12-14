# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for offscreen/headless CJK font registration and substitution (TASK-BFC-01)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QTextLayout

from atboffice.core.settings import AppSettings
from atboffice.ui.styles.luna_2003 import ui_font
from atboffice.utils import font_registry
from atboffice.utils.font_registry import (
    _BUNDLED_FAMILIES,
    _ensure_system_cjk_fonts,
    _install_substitutions,
    glyph_fallback_families,
    register_bundled_fonts,
    resolve_font_family,
    scan_system_fonts,
    text_font_families,
    with_glyph_fallbacks,
)

CJK_PAIRS: tuple[tuple[str, str], ...] = (
    ("宋体", "SimSun"),
    ("黑体", "SimHei"),
    ("微软雅黑", "Microsoft YaHei"),
    ("等线", "DengXian"),
    ("楷体", "KaiTi"),
    ("仿宋", "FangSong"),
)


def _missing_glyph_count(font: QFont, text: str) -> int:
    layout = QTextLayout(text, font)
    layout.beginLayout()
    layout.createLine()
    layout.endLayout()
    runs = layout.glyphRuns()
    if not runs:
        return len(text)
    return sum(1 for run in runs for glyph_idx in run.glyphIndexes() if glyph_idx == 0)


def test_cjk_families_registered_for_offscreen_rendering(qapp) -> None:
    assert register_bundled_fonts() is True
    assert register_bundled_fonts() is True  # idempotent
    cjk_families = set(QFontDatabase.families(QFontDatabase.WritingSystem.SimplifiedChinese))
    assert cjk_families, "Expected Simplified Chinese families to be registered"
    fallbacks = glyph_fallback_families()
    assert any(f in cjk_families for f in fallbacks)
    assert any(f in cjk_families for f in ui_font().families())


@pytest.mark.parametrize(("cn_name", "en_name"), CJK_PAIRS)
def test_cjk_substitutions_and_glyphs_render_without_tofu(qapp, cn_name: str, en_name: str) -> None:
    register_bundled_fonts()
    installed = set(QFontDatabase.families())
    cjk_installed = set(QFontDatabase.families(QFontDatabase.WritingSystem.SimplifiedChinese))
    assert cjk_installed

    sample = "中文测试帝景湖畔社保计算中秋节"
    for requested in (cn_name, en_name):
        resolved = resolve_font_family(requested)
        assert resolved in installed
        assert resolved in cjk_installed

        font = QFont(requested)
        info_family = QFontInfo(font).family()
        assert info_family in cjk_installed, f"{requested!r} resolved to non-CJK {info_family!r}"
        if en_name in installed:
            assert info_family == en_name
        assert _missing_glyph_count(font, sample) == 0

        if requested not in installed:
            subs = QFont.substitutes(requested)
            assert subs, f"Expected QFont.insertSubstitutions entry for {requested!r}"


def test_latin_and_theme_fonts_fallback_to_cjk_glyphs(qapp) -> None:
    register_bundled_fonts()
    sample = "帝景湖畔25平米FASHION设计"

    calibri_with_fallback = with_glyph_fallbacks(QFont("Calibri"))
    assert _missing_glyph_count(calibri_with_fallback, sample) == 0

    for requested in ("Calibri", "宋体", "微软雅黑", "等线 Light"):
        fams = text_font_families(requested)
        assert fams[0] == requested
        f = QFont()
        f.setFamilies(fams)
        assert _missing_glyph_count(f, sample) == 0


def test_scan_system_fonts_setting_is_honored(qapp) -> None:
    register_bundled_fonts()
    settings = AppSettings.get_instance()
    prev = settings.get_value("fonts/scan_system_fonts", True)
    try:
        settings.set_value("fonts/scan_system_fonts", False)
        limited = scan_system_fonts(force=False)
        assert set(limited) == set(_BUNDLED_FAMILIES)
        full = scan_system_fonts(force=True)
        assert len(full) >= len(limited)
        assert set(_BUNDLED_FAMILIES) <= set(full)
    finally:
        settings.set_value("fonts/scan_system_fonts", prev)


def test_ensure_system_cjk_fonts_skips_when_already_enumerated(qapp, monkeypatch) -> None:
    monkeypatch.setattr(
        QFontDatabase,
        "families",
        staticmethod(lambda *args: ["SimSun", "Microsoft YaHei"]),
    )
    called: list[str] = []
    monkeypatch.setattr(
        QFontDatabase,
        "addApplicationFont",
        staticmethod(lambda path: called.append(path) or 1),
    )
    _ensure_system_cjk_fonts(force=True)
    assert called == []


def test_ensure_system_cjk_fonts_loads_windows_fonts_and_maps_substitutions(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    fonts_dir = tmp_path / "Fonts"
    fonts_dir.mkdir()
    for fname in ("msyh.ttc", "simsun.ttc", "simhei.ttf", "Deng.ttf", "simkai.ttf", "simfang.ttf"):
        (fonts_dir / fname).write_bytes(b"dummy")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("WINDIR", str(tmp_path))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(font_registry, "_system_cjk_scanned", False)
    monkeypatch.setattr(font_registry, "_SYSTEM_CJK_FAMILIES", set())
    monkeypatch.setattr(
        QFontDatabase,
        "families",
        staticmethod(lambda *args: [] if args else ["Carlito", "Caladea", "Tinos"]),
    )

    loaded_paths: list[str] = []
    fake_id_to_fams = {
        10: ["Microsoft YaHei", "Microsoft YaHei UI"],
        11: ["SimSun", "NSimSun"],
        12: ["SimHei"],
        13: ["DengXian"],
        14: ["KaiTi"],
        15: ["FangSong"],
    }
    file_to_id = {
        "msyh.ttc": 10,
        "simsun.ttc": 11,
        "simhei.ttf": 12,
        "Deng.ttf": 13,
        "simkai.ttf": 14,
        "simfang.ttf": 15,
    }

    def fake_add(path: str) -> int:
        loaded_paths.append(Path(path).name)
        return file_to_id.get(Path(path).name, -1)

    monkeypatch.setattr(QFontDatabase, "addApplicationFont", staticmethod(fake_add))
    monkeypatch.setattr(
        QFontDatabase,
        "applicationFontFamilies",
        staticmethod(lambda fid: fake_id_to_fams.get(fid, [])),
    )

    registered = _ensure_system_cjk_fonts(force=True)
    assert set(loaded_paths) == {
        "msyh.ttc",
        "simsun.ttc",
        "simhei.ttf",
        "Deng.ttf",
        "simkai.ttf",
        "simfang.ttf",
    }
    assert {"Microsoft YaHei", "SimSun", "SimHei", "DengXian", "KaiTi", "FangSong"} <= set(
        registered
    )

    recorded_subs: dict[str, list[str]] = {}
    monkeypatch.setattr(QFont, "removeSubstitutions", staticmethod(lambda _fam: None))
    monkeypatch.setattr(
        QFont,
        "insertSubstitutions",
        staticmethod(lambda fam, cands: recorded_subs.__setitem__(fam, list(cands))),
    )
    _install_substitutions(set(registered))
    assert recorded_subs["宋体"][0] == "SimSun"
    assert recorded_subs["黑体"][0] == "SimHei"
    assert recorded_subs["微软雅黑"][0] == "Microsoft YaHei"
    assert recorded_subs["等线"][0] == "DengXian"
    assert recorded_subs["楷体"][0] == "KaiTi"
    assert recorded_subs["仿宋"][0] == "FangSong"
