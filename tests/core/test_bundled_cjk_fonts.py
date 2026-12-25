# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for bundled SIL OFL 1.1 CJK fonts, fallback precedence, metrics, and PDF export."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest
from PySide6.QtGui import QFont, QFontDatabase, QFontMetricsF, QPainter
from PySide6.QtPrintSupport import QPrinter

from atboffice.modules.common.wordart_gallery import WordArtTextDialog
from atboffice.ui.dialogs.license_dialog import OSS_COMPONENTS
from atboffice.ui.styles.luna_2003 import UI_FONT_FAMILIES
from atboffice.utils import font_metrics, font_registry
from atboffice.utils.font_registry import (
    _LXGW_WENKAI_LITE,
    _NOTO_SANS_SC,
    _NOTO_SERIF_SC,
    _SMILEY_SANS,
    _ZHUQUE_FANGSONG,
    CJK_FONTS_DIR,
    FONTS_DIR,
    bundled_cjk_families,
    register_bundled_fonts,
)

EXPECTED_BUNDLED_CJK: tuple[str, ...] = (
    _NOTO_SANS_SC,
    _NOTO_SERIF_SC,
    _LXGW_WENKAI_LITE,
    _ZHUQUE_FANGSONG,
    _SMILEY_SANS,
)


def _cjk_fonts_fetched() -> bool:
    return CJK_FONTS_DIR.is_dir() and any(
        p.suffix.lower() in {".ttf", ".otf"} for p in CJK_FONTS_DIR.iterdir()
    )


def _isolate_font_caches(monkeypatch: pytest.MonkeyPatch) -> None:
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


def test_bundled_cjk_fonts_registered_and_bold_styles(qapp) -> None:
    if not _cjk_fonts_fetched():
        pytest.skip("Optional CJK fonts not fetched; run scripts/fetch_fonts.py")
    register_bundled_fonts()
    families = set(QFontDatabase.families())
    assert set(EXPECTED_BUNDLED_CJK) <= families
    assert bundled_cjk_families() == EXPECTED_BUNDLED_CJK
    for fam in (_NOTO_SANS_SC, _NOTO_SERIF_SC):
        styles = set(QFontDatabase.styles(fam))
        assert {"Regular", "Bold"} <= styles


def test_full_names_of_bundled_faces_are_not_listed_as_families(monkeypatch) -> None:
    registered = {_SMILEY_SANS, "Smiley Sans Oblique", _NOTO_SANS_SC, "Another Sans"}
    monkeypatch.setattr(font_registry, "_BUNDLED_CJK_FAMILIES", registered)
    assert bundled_cjk_families() == (_NOTO_SANS_SC, _SMILEY_SANS, "Another Sans")
    monkeypatch.setattr(font_registry, "_BUNDLED_CJK_FAMILIES", {"Smiley Sans Oblique"})
    assert bundled_cjk_families() == ("Smiley Sans Oblique",)


def test_style_matched_cjk_fallbacks_prefer_bundled_over_distro_noto(qapp, monkeypatch) -> None:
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
    available = {
        _NOTO_SANS_SC,
        _NOTO_SERIF_SC,
        _LXGW_WENKAI_LITE,
        _ZHUQUE_FANGSONG,
        _SMILEY_SANS,
        "Noto Sans CJK SC",
        "Noto Serif CJK SC",
    }
    font_registry._install_substitutions(available)

    assert recorded_subs["宋体"][0] == _NOTO_SERIF_SC
    assert recorded_subs["黑体"][0] == _NOTO_SANS_SC
    assert recorded_subs["微软雅黑"][0] == _NOTO_SANS_SC
    assert recorded_subs["等线"][0] == _NOTO_SANS_SC
    assert recorded_subs["楷体"][0] == _LXGW_WENKAI_LITE
    assert recorded_subs["仿宋"][0] == _ZHUQUE_FANGSONG
    assert recorded_subs["思源宋体"][0] == _NOTO_SERIF_SC
    assert recorded_subs["思源黑体"][0] == _NOTO_SANS_SC
    assert recorded_subs["得意黑"][0] == _SMILEY_SANS


def test_native_office_fonts_keep_precedence_over_bundled_cjk(qapp, monkeypatch) -> None:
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
    available = {
        "SimSun",
        "Microsoft YaHei",
        "KaiTi",
        "FangSong",
        _NOTO_SANS_SC,
        _NOTO_SERIF_SC,
        _LXGW_WENKAI_LITE,
        _ZHUQUE_FANGSONG,
    }
    font_registry._install_substitutions(available)

    assert "SimSun" not in recorded_subs
    assert "Microsoft YaHei" not in recorded_subs
    assert "KaiTi" not in recorded_subs
    assert "FangSong" not in recorded_subs
    assert recorded_subs["宋体"][0] == "SimSun"
    assert recorded_subs["微软雅黑"][0] == "Microsoft YaHei"
    assert recorded_subs["楷体"][0] == "KaiTi"
    assert recorded_subs["仿宋"][0] == "FangSong"


def test_has_cjk_families_excludes_bundled_so_windows_native_fonts_load(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    fonts_dir = tmp_path / "Fonts"
    fonts_dir.mkdir()
    (fonts_dir / "simsun.ttc").write_bytes(b"dummy")

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("WINDIR", str(tmp_path))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(font_registry, "_system_cjk_scanned", False)
    monkeypatch.setattr(font_registry, "_SYSTEM_CJK_FAMILIES", set())
    monkeypatch.setattr(font_registry, "_BUNDLED_CJK_FAMILIES", set(EXPECTED_BUNDLED_CJK))
    _isolate_font_caches(monkeypatch)

    loaded: list[str] = []

    class _FakeDB:
        WritingSystem = QFontDatabase.WritingSystem

        @staticmethod
        def families(*args):
            if args == (QFontDatabase.WritingSystem.SimplifiedChinese,):
                return list(EXPECTED_BUNDLED_CJK)
            return list(EXPECTED_BUNDLED_CJK)

        @staticmethod
        def addApplicationFont(path: str) -> int:
            loaded.append(Path(path).name)
            return 99

        @staticmethod
        def applicationFontFamilies(fid: int) -> list[str]:
            return ["SimSun"] if fid == 99 else []

        @staticmethod
        def isPrivateFamily(_fam: str) -> bool:
            return False

    monkeypatch.setattr(font_registry, "QFontDatabase", _FakeDB)
    assert font_registry._has_cjk_families() is False
    registered = font_registry._ensure_system_cjk_fonts(force=True)
    assert "simsun.ttc" in loaded
    assert "SimSun" in registered


def test_register_bundled_fonts_degrades_gracefully_without_cjk_dir(
    qapp, monkeypatch, tmp_path: Path
) -> None:
    latin_copy = tmp_path / "fonts"
    latin_copy.mkdir()
    shutil.copy2(FONTS_DIR / "Carlito-Regular.ttf", latin_copy / "Carlito-Regular.ttf")

    monkeypatch.setattr(font_registry, "FONTS_DIR", latin_copy)
    monkeypatch.setattr(font_registry, "_registered", False)
    monkeypatch.setattr(font_registry, "_BUNDLED_FAMILIES", set())
    monkeypatch.setattr(font_registry, "_BUNDLED_CJK_FAMILIES", set())
    monkeypatch.setattr(font_registry, "_ensure_system_cjk_fonts", lambda **_kw: [])
    monkeypatch.setattr(font_registry, "_ensure_system_fallback_fonts", lambda **_kw: [])
    _isolate_font_caches(monkeypatch)

    assert register_bundled_fonts() is True
    assert "Carlito" in font_registry._BUNDLED_FAMILIES
    assert bundled_cjk_families() == ()


def test_cjk_font_metrics_calibrated_and_aliases() -> None:
    names = [
        _NOTO_SANS_SC,
        _NOTO_SERIF_SC,
        _LXGW_WENKAI_LITE,
        _ZHUQUE_FANGSONG,
        _SMILEY_SANS,
        "思源黑体",
        "思源宋体",
        "霞鹜文楷",
        "霞鹜文楷轻便版",
        "朱雀仿宋",
        "得意黑",
    ]
    for name in names:
        assert font_metrics.is_cjk_font(name) is True, f"Expected is_cjk=True for {name!r}"
        metric = font_metrics.get_font_metric(name)
        assert metric is not font_metrics.DEFAULT_FONT_METRIC, (
            f"Expected calibrated metric for {name!r}"
        )
        assert metric.line_factor > 1.0


def test_ui_font_families_includes_noto_sans_sc_after_cjk_sc() -> None:
    idx_cjk = UI_FONT_FAMILIES.index("Noto Sans CJK SC")
    idx_sc = UI_FONT_FAMILIES.index("Noto Sans SC")
    assert idx_sc == idx_cjk + 1


def test_wordart_dialog_surfaces_smiley_sans(qapp) -> None:
    if not _cjk_fonts_fetched():
        pytest.skip("Optional CJK fonts not fetched; run scripts/fetch_fonts.py")
    register_bundled_fonts()
    dlg = WordArtTextDialog()
    items = [dlg.font_combo.itemText(i) for i in range(dlg.font_combo.count())]
    assert items[0] == _SMILEY_SANS
    for fam in EXPECTED_BUNDLED_CJK:
        assert fam in items
    dlg.close()


def test_ofl_and_license_dialog_attribute_all_cjk_fonts() -> None:
    ofl_text = (FONTS_DIR / "OFL.txt").read_text(encoding="utf-8")
    for token in (
        "Noto Sans SC",
        "Noto Serif SC",
        "LXGW WenKai Lite",
        "Zhuque Fangsong",
        "Smiley Sans",
        "得意黑",
        "SIL Open Font License",
    ):
        assert token in ofl_text

    comp_names = " | ".join(c.name for c in OSS_COMPONENTS)
    for token in (
        "Carlito",
        "Noto Sans SC",
        "Noto Serif SC",
        "LXGW WenKai Lite",
        "Zhuque Fangsong",
        "Smiley Sans",
    ):
        assert token in comp_names


def test_bundled_cjk_glyphs_and_pdf_export_smoke(qapp, tmp_path: Path) -> None:
    if not _cjk_fonts_fetched():
        pytest.skip("Optional CJK fonts not fetched; run scripts/fetch_fonts.py")
    register_bundled_fonts()
    sample = "简体中文标点与数字，。！？123"
    cases = [
        (_NOTO_SANS_SC, False),
        (_NOTO_SANS_SC, True),
        (_NOTO_SERIF_SC, False),
        (_NOTO_SERIF_SC, True),
        (_LXGW_WENKAI_LITE, False),
        (_ZHUQUE_FANGSONG, False),
        (_SMILEY_SANS, False),
    ]
    for fam, bold in cases:
        f = QFont(fam, 16)
        f.setBold(bold)
        fm = QFontMetricsF(f)
        missing = [ch for ch in sample if not fm.inFontUcs4(ord(ch))]
        assert missing == [], f"{fam} (bold={bold}) missing glyphs: {missing}"

        pdf_path = tmp_path / f"{fam.replace(' ', '_')}_{'b' if bold else 'r'}.pdf"
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(pdf_path))
        painter = QPainter(printer)
        painter.setFont(f)
        painter.drawText(100, 200, f"{fam}: {sample}")
        assert painter.end() is True
        data = pdf_path.read_bytes()
        assert data.startswith(b"%PDF-")
        assert len(data) > 1024
