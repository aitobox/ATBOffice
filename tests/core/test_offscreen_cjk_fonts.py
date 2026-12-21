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
    _platform_cjk_font_paths,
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


def _require_system_cjk_fonts() -> set[str]:
    """Ensure Simplified Chinese system fonts are available, skipping on bare Linux hosts."""
    register_bundled_fonts()
    cjk_families = set(QFontDatabase.families(QFontDatabase.WritingSystem.SimplifiedChinese))
    if not cjk_families and sys.platform.startswith("linux") and not _platform_cjk_font_paths():
        pytest.skip(
            "No Simplified Chinese system fonts installed on Linux "
            "(install fonts-noto-cjk or fonts-wqy-zenhei)"
        )
    assert cjk_families, "Expected Simplified Chinese families to be registered"
    return cjk_families


def test_cjk_families_registered_for_offscreen_rendering(qapp) -> None:
    assert register_bundled_fonts() is True
    assert register_bundled_fonts() is True  # idempotent
    cjk_families = _require_system_cjk_fonts()
    fallbacks = glyph_fallback_families()
    assert any(f in cjk_families for f in fallbacks)
    assert any(f in cjk_families for f in ui_font().families())


@pytest.mark.parametrize(("cn_name", "en_name"), CJK_PAIRS)
def test_cjk_substitutions_and_glyphs_render_without_tofu(qapp, cn_name: str, en_name: str) -> None:
    cjk_installed = _require_system_cjk_fonts()
    installed = set(QFontDatabase.families())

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
    _require_system_cjk_fonts()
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


def _isolate_font_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    """Snapshot derived font caches so teardown restores them after autouse fixtures run."""
    monkeypatch.setattr(font_registry, "_glyph_fallbacks", font_registry._glyph_fallbacks)
    monkeypatch.setattr(
        font_registry, "_AVAILABLE_FONT_FAMILIES", font_registry._AVAILABLE_FONT_FAMILIES
    )
    monkeypatch.setattr(
        font_registry,
        "_AVAILABLE_FONT_FAMILIES_LOWER",
        dict(font_registry._AVAILABLE_FONT_FAMILIES_LOWER),
    )
    monkeypatch.setattr(font_registry, "_FONT_FAMILY_MAP", dict(font_registry._FONT_FAMILY_MAP))
    monkeypatch.setattr(
        font_registry, "_TEXT_FAMILIES_CACHE", dict(font_registry._TEXT_FAMILIES_CACHE)
    )


def test_ensure_system_cjk_fonts_skips_when_already_enumerated(qapp, monkeypatch) -> None:
    called: list[str] = []

    class _FakeDB:
        WritingSystem = QFontDatabase.WritingSystem

        @staticmethod
        def families(*_args):
            return ["SimSun", "Microsoft YaHei"]

        @staticmethod
        def addApplicationFont(path: str) -> int:
            called.append(path)
            return 1

    monkeypatch.setattr(font_registry, "QFontDatabase", _FakeDB)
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
    _isolate_font_caches(monkeypatch)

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

    class _FakeDB:
        WritingSystem = QFontDatabase.WritingSystem

        @staticmethod
        def families(*args):
            return [] if args else ["Carlito", "Caladea", "Tinos"]

        @staticmethod
        def addApplicationFont(path: str) -> int:
            loaded_paths.append(Path(path).name)
            return file_to_id.get(Path(path).name, -1)

        @staticmethod
        def applicationFontFamilies(fid: int) -> list[str]:
            return fake_id_to_fams.get(fid, [])

    monkeypatch.setattr(font_registry, "QFontDatabase", _FakeDB)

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

    class _FakeQFont:
        @staticmethod
        def removeSubstitutions(_fam: str) -> None:
            return None

        @staticmethod
        def insertSubstitutions(fam: str, cands) -> None:
            recorded_subs[fam] = list(cands)

        @staticmethod
        def substitutes(fam: str) -> list[str]:
            return list(recorded_subs.get(fam, []))

    monkeypatch.setattr(font_registry, "QFont", _FakeQFont)
    _install_substitutions(set(registered))
    assert recorded_subs["宋体"][0] == "SimSun"
    assert recorded_subs["黑体"][0] == "SimHei"
    assert recorded_subs["微软雅黑"][0] == "Microsoft YaHei"
    assert recorded_subs["等线"][0] == "DengXian"
    assert recorded_subs["楷体"][0] == "KaiTi"
    assert recorded_subs["仿宋"][0] == "FangSong"


def test_ensure_system_fallback_fonts_skips_when_mono_and_arabic_present(qapp, monkeypatch) -> None:
    called: list[str] = []

    class _FakeDB:
        WritingSystem = QFontDatabase.WritingSystem

        @staticmethod
        def families(*args):
            if args == (QFontDatabase.WritingSystem.Arabic,):
                return ["Arial"]
            return ["Carlito", "Courier New", "Arial"]

        @staticmethod
        def addApplicationFont(path: str) -> int:
            called.append(path)
            return 1

    monkeypatch.setattr(font_registry, "QFontDatabase", _FakeDB)
    font_registry._ensure_system_fallback_fonts(force=True)
    assert called == []


def test_ensure_system_fallback_fonts_loads_windows_mono_and_arabic(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    fonts_dir = tmp_path / "Fonts"
    fonts_dir.mkdir()
    for fname in ("cour.ttf", "consola.ttf", "tahoma.ttf", "arial.ttf"):
        (fonts_dir / fname).write_bytes(b"dummy")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("WINDIR", str(tmp_path))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(font_registry, "_system_fallback_scanned", False)
    monkeypatch.setattr(font_registry, "_SYSTEM_FALLBACK_FAMILIES", set())
    _isolate_font_caches(monkeypatch)

    loaded_paths: list[str] = []
    file_to_id = {"cour.ttf": 20, "consola.ttf": 21, "tahoma.ttf": 22, "arial.ttf": 23}
    id_to_fams = {20: ["Courier New"], 21: ["Consolas"], 22: ["Tahoma"], 23: ["Arial"]}

    class _FakeDB:
        WritingSystem = QFontDatabase.WritingSystem

        @staticmethod
        def families(*args):
            return [] if args else ["Carlito", "Caladea", "Tinos"]

        @staticmethod
        def addApplicationFont(path: str) -> int:
            loaded_paths.append(Path(path).name)
            return file_to_id.get(Path(path).name, -1)

        @staticmethod
        def applicationFontFamilies(fid: int) -> list[str]:
            return id_to_fams.get(fid, [])

    monkeypatch.setattr(font_registry, "QFontDatabase", _FakeDB)
    registered = font_registry._ensure_system_fallback_fonts(force=True)
    assert set(loaded_paths) == {"cour.ttf", "consola.ttf", "tahoma.ttf", "arial.ttf"}
    assert {"Courier New", "Consolas", "Tahoma", "Arial"} <= set(registered)


def test_ensure_system_cjk_fonts_loads_linux_wqy_and_maps_all_cjk_pairs(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    wqy_font = tmp_path / "wqy-zenhei.ttc"
    wqy_font.write_bytes(b"dummy")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(font_registry, "_system_cjk_scanned", False)
    monkeypatch.setattr(font_registry, "_SYSTEM_CJK_FAMILIES", set())
    monkeypatch.setattr(font_registry, "_platform_cjk_font_paths", lambda: [wqy_font])
    _isolate_font_caches(monkeypatch)

    loaded_paths: list[str] = []

    class _FakeDB:
        WritingSystem = QFontDatabase.WritingSystem

        @staticmethod
        def families(*args):
            if args == (QFontDatabase.WritingSystem.SimplifiedChinese,):
                return ["WenQuanYi Zen Hei"] if loaded_paths else []
            if args:
                return []
            base = ["Carlito", "Caladea", "Tinos"]
            return [*base, "WenQuanYi Zen Hei"] if loaded_paths else base

        @staticmethod
        def addApplicationFont(path: str) -> int:
            loaded_paths.append(Path(path).name)
            return 30

        @staticmethod
        def applicationFontFamilies(fid: int) -> list[str]:
            return ["WenQuanYi Zen Hei"] if fid == 30 else []

        @staticmethod
        def isPrivateFamily(_fam: str) -> bool:
            return False

    monkeypatch.setattr(font_registry, "QFontDatabase", _FakeDB)

    registered = _ensure_system_cjk_fonts(force=True)
    assert loaded_paths == ["wqy-zenhei.ttc"]
    assert registered == ["WenQuanYi Zen Hei"]

    recorded_subs: dict[str, list[str]] = {}

    class _FakeQFont:
        @staticmethod
        def removeSubstitutions(_fam: str) -> None:
            return None

        @staticmethod
        def insertSubstitutions(fam: str, cands) -> None:
            recorded_subs[fam] = list(cands)

        @staticmethod
        def substitutes(fam: str) -> list[str]:
            return list(recorded_subs.get(fam, []))

    monkeypatch.setattr(font_registry, "QFont", _FakeQFont)
    available = set(_FakeDB.families())
    _install_substitutions(available)

    for cn_name, en_name in CJK_PAIRS:
        assert recorded_subs[cn_name][0] == "WenQuanYi Zen Hei"
        assert recorded_subs[en_name][0] == "WenQuanYi Zen Hei"
        assert resolve_font_family(cn_name) == "WenQuanYi Zen Hei"
        assert resolve_font_family(en_name) == "WenQuanYi Zen Hei"


@pytest.mark.parametrize(
    ("requested", "kind"),
    [
        ("Times New Roman", "serif"),
        ("Cambria", "serif"),
        ("Courier New", "mono"),
    ],
)
def test_glyph_fallbacks_keep_office_serif_and_mono_faces(qapp, requested, kind) -> None:
    """#750: a family list must not drop the Office face's substitute (Times New Roman ->
    Tinos) and fall through to the first fallback, a sans face."""
    register_bundled_fonts()
    plain = QFontInfo(QFont(requested)).family()
    font = with_glyph_fallbacks(QFont(requested))
    assert font.families()[0] == requested
    assert QFontInfo(font).family() == plain
    if kind == "mono":
        assert QFontInfo(font).fixedPitch()
