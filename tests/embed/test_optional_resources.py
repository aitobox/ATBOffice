# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Missing fonts, dictionaries and catalogs, and the theme inside a host window (#1347)."""

from __future__ import annotations

import logging
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtWidgets import QMainWindow, QWidget

from atboffice.core import i18n
from atboffice.embed import set_embed_translator
from atboffice.modules.writer import spell
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem
from atboffice.modules.writer.views.canvas_view import WriterCanvasView
from atboffice.ui.styles.luna_2003 import active_theme_and_style
from tests.embed.conftest import source_environment


@pytest.fixture
def no_locale_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(i18n, "_LOCALE_DIR", tmp_path / "locale")
    monkeypatch.setattr(i18n, "_SOURCE_EN", None)
    yield
    i18n.set_fallback_translator(None)


@pytest.fixture
def fresh_engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(spell.SpellEngine, "_instance", None)
    yield
    spell.set_spellcheck_disabled(False)


def test_missing_catalogs_log_at_debug_only(no_locale_dir, caplog) -> None:
    caplog.set_level(logging.DEBUG, logger=i18n.__name__)
    for locale in i18n.SUPPORTED_LOCALES:
        assert i18n.TranslationCatalog(locale).translate("保存") == "保存"
    assert caplog.records
    assert {record.levelno for record in caplog.records} == {logging.DEBUG}


def test_damaged_source_map_is_still_an_error(no_locale_dir, tmp_path, caplog) -> None:
    source = tmp_path / "locale" / "source" / "zh-CN_to_en.json"
    source.parent.mkdir(parents=True)
    source.write_text("{", encoding="utf-8")
    i18n.TranslationCatalog("en").translate("保存")
    assert any(record.levelno == logging.ERROR for record in caplog.records)


def test_fallback_translator_fills_in_missing_texts(no_locale_dir) -> None:
    texts = {"保存": "Save!", "第 {0} 页": "Page {0}", "Save": "Sichern"}
    i18n.set_fallback_translator(lambda key: texts.get(key, key))
    for locale in ("zh-CN", "en", "de"):
        catalog = i18n.TranslationCatalog(locale)
        assert catalog.translate("保存") == "Save!"
        assert catalog.translate("第 {0} 页", 3) == "Page 3"
        assert catalog.translate("另存为") == "另存为"  # the host does not know it either
    assert i18n.TranslationCatalog("de").translate("Save") == "Sichern"
    i18n.set_fallback_translator(None)
    assert i18n.TranslationCatalog("zh-CN").translate("保存") == "保存"


def test_fallback_translator_never_overrides_a_catalog() -> None:
    asked: list[str] = []
    try:
        i18n.set_fallback_translator(lambda key: asked.append(key) or "host text")
        assert i18n.TranslationCatalog("de").translate("保存") == "Speichern"
        assert i18n.TranslationCatalog("en").translate("保存") == "Save"
        assert i18n.TranslationCatalog("zh-CN").translate("Save") == "保存"
    finally:
        i18n.set_fallback_translator(None)
    assert asked == []


def test_fallback_translator_is_asked_for_english_texts_in_english() -> None:
    catalog = i18n.TranslationCatalog("en")
    texts = {"Save": "Guardar", "Page {0}": "Página {0}", "Empty": ""}
    try:
        i18n.set_fallback_translator(texts.get)
        assert catalog.translate("Save") == "Guardar"
        assert catalog.translate("Page {0}", 3) == "Página 3"
        for unknown in ("Empty", "Open"):
            assert catalog.translate(unknown) == unknown
        assert catalog.translate("Line|chart") == "Line"
    finally:
        i18n.set_fallback_translator(None)
    assert catalog.translate("Save") == "Save"
    assert catalog.translate("Page {0}", 3) == "Page 3"


def test_embed_translator_works_after_switching_to_english() -> None:
    try:
        i18n.load_locale("en")
        set_embed_translator({"Save": "Guardar"}.get)
        assert i18n.safe_tr("Save") == "Guardar"
        set_embed_translator(None)
        assert i18n.safe_tr("Save") == "Save"
    finally:
        set_embed_translator(None)
        i18n.load_locale("zh-CN")


def test_failing_fallback_translator_is_logged(no_locale_dir, caplog) -> None:
    def broken(key: str) -> str:
        raise RuntimeError("host bug")

    i18n.set_fallback_translator(broken)
    assert i18n.TranslationCatalog("zh-CN").translate("保存") == "保存"
    assert "fallback translator failed" in caplog.text


def _refuse(*_args: object, **_kwargs: object) -> None:
    raise AssertionError("spell checking is off")


def test_disabled_engine_touches_neither_settings_nor_dictionaries(
    fresh_engine, monkeypatch
) -> None:
    spell.set_spellcheck_disabled(True)
    with monkeypatch.context() as patch:
        patch.setattr(spell.AppSettings, "get_instance", _refuse)
        patch.setattr(spell.SpellEngine, "_load_lexicon", _refuse)
        engine = spell.SpellEngine.get_instance()
        assert spell.is_spellcheck_disabled()
        assert engine.is_enabled("spelling/check_as_you_type", True) is False
        assert engine.is_valid_word("qwzxv")
        engine.add_to_custom_dict("qwzxv")
    spell.set_spellcheck_disabled(False)
    assert engine.loaded_lang == "en_US"
    assert not engine.is_valid_word("qwzxv")
    assert engine.is_enabled("spelling/check_as_you_type", True)


def test_view_without_spellcheck_draws_no_squiggles(qtbot, monkeypatch) -> None:
    doc = Document()
    doc.main.blocks.append(Paragraph(runs=[TextItem(text="qwzxv mispeled")]))
    view = WriterCanvasView(doc)
    qtbot.addWidget(view)
    view.resize(900, 600)
    drawn: list[str] = []
    monkeypatch.setattr(
        view, "_draw_spellcheck_for_text", lambda *args, **_k: drawn.append("squiggle")
    )
    view.grab()
    assert drawn
    drawn.clear()
    view.set_spellcheck_disabled(True)
    view.grab()
    view.open_spelling_dialog()
    assert not drawn
    view.set_spellcheck_disabled(False)
    view.grab()
    assert drawn


def test_theme_comes_from_the_nearest_ancestor(qtbot) -> None:
    host = QMainWindow()
    qtbot.addWidget(host)
    root = QWidget(host)
    child = QWidget(QWidget(root))
    assert active_theme_and_style(child) == ("apple", "classic")
    root.current_theme, root.current_style = "blue", "classic"
    assert active_theme_and_style(child) == ("blue", "classic")
    assert active_theme_and_style(root) == ("blue", "classic")
    assert active_theme_and_style(host) == ("apple", "classic")
    host.current_theme = "silver"
    assert active_theme_and_style(child) == ("blue", "classic")
    assert active_theme_and_style(host) == ("silver", "classic")


_FONTS_WITHOUT_CJK = """
import logging, pathlib, shutil, sys
logging.basicConfig(level=logging.WARNING, format="LOG %(name)s %(message)s")
from PySide6.QtGui import QFontDatabase, QGuiApplication
app = QGuiApplication([])
from atboffice.utils import font_registry as fr
target = pathlib.Path(sys.argv[1])
for font in fr.FONTS_DIR.glob("*.ttf"):
    shutil.copy(font, target)
fr.FONTS_DIR = target
assert fr.register_bundled_fonts() and fr.register_bundled_fonts()
assert {"Carlito", "Caladea", "Tinos"} <= set(QFontDatabase.families())
assert fr.bundled_cjk_families() == ()
assert fr.document_font_families("宋体")
"""


def test_latin_fonts_load_without_the_cjk_folder(tmp_path) -> None:
    done = subprocess.run(
        [sys.executable, "-c", _FONTS_WITHOUT_CJK, str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=120,
        env=source_environment(),
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "LOG atboffice" not in done.stderr
