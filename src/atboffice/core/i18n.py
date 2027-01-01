# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Multi-language localization and translation catalog system for ATBOffice."""

from __future__ import annotations

import json
import logging
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QObject, QTranslator, Signal

logger = logging.getLogger(__name__)

SYSTEM_LOCALE_OPTION = "system"

SUPPORTED_LOCALES = [
    "zh-CN",
    "zh-Hant",
    "en",
    "ja",
    "ko",
    "fr",
    "de",
    "es",
    "ru",
]

LOCALE_DISPLAY_NAMES = {
    "zh-CN": "简体中文 (Simplified Chinese)",
    "zh-Hant": "繁體中文 (Traditional Chinese)",
    "en": "English",
    "ja": "日本語 (Japanese)",
    "ko": "한국어 (Korean)",
    "fr": "Français (French)",
    "de": "Deutsch (German)",
    "es": "Español (Spanish)",
    "ru": "Русский (Russian)",
}

# Regex for stripping trailing Asian mnemonic accelerator, e.g. "保存(&S)" -> "保存"
RE_ASIAN_MNEMONIC = re.compile(r"\(&[A-Za-z0-9]\)")
# Regex for context stripping, e.g. "Line|chart" -> "Line"
RE_CONTEXT = re.compile(r"(\S)\|[A-Za-z][A-Za-z -]*$")
# Regex for CJK characters
RE_CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def match_supported_locale(locale_name: str | None) -> str | None:
    """Match a locale tag to a supported canonical ID, or return None if unsupported."""
    if not locale_name:
        return None

    tag = locale_name.strip().replace("_", "-").lower()
    if not tag or tag in ("c", "posix"):
        return None

    # Traditional Chinese variants
    if tag in ("zh-tw", "zh-hk", "zh-mo", "zh-hant") or tag.startswith("zh-hant"):
        return "zh-Hant"

    # Simplified Chinese variants
    if (
        tag == "zh"
        or tag in ("zh-cn", "zh-sg", "zh-hans")
        or tag.startswith("zh-hans")
        or tag.startswith("zh-cn")
    ):
        return "zh-CN"

    # Base language codes
    base = tag.split("-")[0]
    if base in ("ja", "ko", "fr", "de", "es", "ru", "en"):
        return base

    return None


def normalize_locale_name(locale_name: str | None) -> str:
    """Normalize input locale string to canonical ID (e.g. 'zh_CN' -> 'zh-CN')."""
    if not locale_name:
        return "zh-CN"

    matched = match_supported_locale(locale_name)
    if matched is not None:
        return matched

    # Fallback to English for other non-supported languages
    return "en"


def detect_system_locale() -> str:
    """Detect the best supported UI locale matching the OS preference, defaulting to 'en'."""
    try:
        sys_locale = QLocale.system()
        for tag in sys_locale.uiLanguages():
            matched = match_supported_locale(tag)
            if matched is not None:
                return matched
        matched = match_supported_locale(sys_locale.name())
        if matched is not None:
            return matched
    except Exception:
        logger.debug("Failed to detect system locale; falling back to en", exc_info=True)
    return "en"


def resolve_locale(locale_name: str | None) -> str:
    """Resolve a configured locale (including 'system') to a concrete supported locale ID."""
    if isinstance(locale_name, str) and locale_name.strip().lower() == SYSTEM_LOCALE_OPTION:
        return detect_system_locale()
    return normalize_locale_name(locale_name)


def plain_key(key: str) -> str:
    """Return text without context suffix (e.g. 'Line|chart' -> 'Line')."""
    return RE_CONTEXT.sub(r"\1", key)


def clean_amp(s: str) -> str:
    """Strip ampersand accelerators (e.g. '&Save' -> 'Save', '&&' -> '&')."""
    return re.sub(r"(?<!&)&(?!&)(?=\S)", "", s).replace("&&", "&")


def clean_asian_mnemonic(s: str) -> str:
    """Strip trailing mnemonic accelerator (e.g. '保存(&S)' -> '保存')."""
    return RE_ASIAN_MNEMONIC.sub("", s)


_LOCALE_DIR = Path(__file__).resolve().parent.parent / "resources" / "locale"
_SOURCE_EN: dict[str, str] | None = None
_FALLBACK_TRANSLATOR: Callable[[str], str] | None = None


def set_fallback_translator(fn: Callable[[str], str] | None) -> None:
    """Ask ``fn`` for texts the active catalog has no entry for; None stops asking.

    A host that embeds the editors may leave ``resources/locale/`` out and translate the
    few texts they still show itself. ``fn`` gets the source text, which is Chinese or
    English; to decline, it returns that text unchanged or an empty string.
    """
    global _FALLBACK_TRANSLATOR
    _FALLBACK_TRANSLATOR = fn


def _ask_fallback(key: str) -> str | None:
    """The fallback translator's text for ``key``, or None when it has none."""
    if _FALLBACK_TRANSLATOR is None:
        return None
    try:
        text = _FALLBACK_TRANSLATOR(key)
    except Exception:
        logger.exception("The fallback translator failed for %r", key)
        return None
    return text if isinstance(text, str) and text and text != key else None


def _source_en() -> dict[str, str]:
    """Chinese UI source text -> English text, loaded once.

    Most UI strings are written in Chinese in the source code, while the locale
    catalogs are keyed by English text. This map links the two so that other
    locales can translate Chinese source strings.
    """
    global _SOURCE_EN
    if _SOURCE_EN is None:
        try:
            with open(_LOCALE_DIR / "source" / "zh-CN_to_en.json", encoding="utf-8") as f:
                data = json.load(f)
            _SOURCE_EN = {k: v for k, v in data.items() if isinstance(v, str) and v}
        except FileNotFoundError:
            logger.debug("No source text map; Chinese source texts stay as written")
            _SOURCE_EN = {}
        except Exception as e:
            logger.error("Failed to load the source text map: %s", e)
            _SOURCE_EN = {}
    return _SOURCE_EN


def source_to_english(text: str) -> str | None:
    """English text for a Chinese UI source string, or None when unknown.

    Accelerators survive only when the Chinese text has one, so a menu label
    "保存(&S)" becomes "&Save" while a message "保存" becomes "Save".
    """
    table = _source_en()
    english = table.get(text)
    if english is None:
        bare = clean_asian_mnemonic(text)
        if bare != text:
            english = table.get(bare)
    if english is None:
        return None
    if "&" not in text:
        english = clean_amp(english)
    return english


class TranslationCatalog:
    """High-performance translation dictionary loader and lookup engine."""

    def __init__(self, locale: str = "zh-CN") -> None:
        self.locale = normalize_locale_name(locale)
        self._raw_dict: dict[str, Any] = {}
        self._stripped_lookup: dict[str, str] = {}
        self._load_dictionary()

    def _get_locale_file_path(self, locale: str) -> Path:
        return _LOCALE_DIR / f"{locale}.json"

    def _load_dictionary(self) -> None:
        file_path = self._get_locale_file_path(self.locale)
        if not file_path.exists():
            logger.debug("Locale file %s does not exist; falling back to empty dict", file_path)
            self._raw_dict = {}
            return

        try:
            with open(file_path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._raw_dict = data
            else:
                self._raw_dict = {}
        except Exception as e:
            logger.error("Failed to load locale %s from %s: %s", self.locale, file_path, e)
            self._raw_dict = {}

        # Precompute stripped key lookup cache
        self._stripped_lookup = {}
        for k, v in self._raw_dict.items():
            if isinstance(v, str) and v:
                # Key without & accelerator
                c_key = clean_amp(k)
                if c_key not in self._stripped_lookup:
                    self._stripped_lookup[c_key] = v

    def translate(self, key: str | None, *args: Any) -> str:
        """Translate key into the active locale text with intelligent fallback."""
        if key is None:
            return ""
        if not isinstance(key, str):
            key = str(key)
        if not key:
            return ""

        # Chinese source text: Simplified Chinese shows it as written; other
        # locales go through its English text.
        if self.locale != "zh-CN" and RE_CJK.search(key):
            return self._translate_source(key, *args)

        # English locale returns plain key, unless an embedding host has its own text
        if self.locale == "en":
            supplied = _ask_fallback(key)
            return self._format(plain_key(key) if supplied is None else supplied, *args)

        # 1. Exact match in catalog
        val = self._raw_dict.get(key)
        if isinstance(val, str) and val:
            return self._format(val, *args)

        # 2. Context-stripped match (e.g. 'Line|chart' fallback to 'Line')
        base_key = plain_key(key)
        if base_key != key:
            val = self._raw_dict.get(base_key)
            if isinstance(val, str) and val:
                return self._format(val, *args)

        # 3. Mnemonic matching
        # Case A: Caller gave stripped key 'Save', catalog has '&Save' -> '保存(&S)'
        if key in self._stripped_lookup:
            raw_target = self._stripped_lookup[key]
            # If target has trailing mnemonic like '保存(&S)', strip to '保存'
            clean_target = clean_asian_mnemonic(raw_target)
            return self._format(clean_target, *args)

        # Case B: Caller gave '&Save', catalog only has 'Save'
        c_k = clean_amp(key)
        if c_k != key:
            val = self._raw_dict.get(c_k)
            if isinstance(val, str) and val:
                return self._format(val, *args)
            if c_k in self._stripped_lookup:
                val = self._stripped_lookup[c_k]
                return self._format(clean_asian_mnemonic(val), *args)

        # 4. Not in the catalog: an embedding host may know the text
        supplied = _ask_fallback(key)
        if supplied is not None:
            return self._format(supplied, *args)

        # 5. If text contains CJK characters, it is already localized Chinese
        if RE_CJK.search(key):
            return self._format(key, *args)

        # 6. Untranslated fallback: return plain base key
        return self._format(base_key, *args)

    def _translate_source(self, key: str, *args: Any) -> str:
        english = source_to_english(key)
        if english is None:
            return self._format(_ask_fallback(key) or key, *args)
        if self.locale == "en":
            return self._format(english, *args)
        if self._lookup(english) is not None:
            return self.translate(english, *args)
        supplied = _ask_fallback(key)
        if supplied is not None:
            return self._format(supplied, *args)
        # Not in this locale's catalog: Traditional Chinese readers are better
        # served by the Simplified source text, everyone else by English.
        return self._format(key if self.locale == "zh-Hant" else english, *args)

    def _lookup(self, key: str) -> str | None:
        """The catalog's own entry for ``key`` (with or without accelerators)."""
        for candidate in (key, plain_key(key), clean_amp(key)):
            val = self._raw_dict.get(candidate)
            if isinstance(val, str) and val:
                return val
        return self._stripped_lookup.get(clean_amp(key))

    def _format(self, template: str, *args: Any) -> str:
        """Safely format string using positional args ({0}, {1}, etc.)."""
        if not args:
            return template
        try:
            for idx, arg in enumerate(args):
                template = template.replace(f"{{{idx}}}", str(arg))
            return template
        except Exception:
            return template


#: Qt's own catalog name for each locale (for standard dialogs and buttons).
_QT_LOCALE_NAMES = {"zh-CN": "zh_CN", "zh-Hant": "zh_TW"}

#: Contexts recognized by ``_BuiltinQtTranslator`` for standard buttons and text edit menus.
_QT_BUTTON_CONTEXTS = frozenset(
    {"QPlatformTheme", "QCocoaTheme", "QDialogButtonBox", "QMessageBox"}
)
_QT_TEXT_CONTEXTS = frozenset({"QWidgetTextControl", "QLineEdit", "QTextControl"})

#: Fallback translations for Qt standard buttons & edit-menu items when ``qtbase_*.qm``
#: is absent or omits a platform-specific key (e.g. macOS ``QCocoaTheme`` "Don't Save").
_QT_BUILTIN_TRANSLATIONS: dict[str, dict[str, str]] = {
    "zh-CN": {
        "OK": "确定",
        "Cancel": "取消",
        "Apply": "应用",
        "Save": "保存",
        "Save All": "全部保存",
        "Discard": "丢弃",
        "Don't Save": "不保存",
        "Close without Saving": "不保存并关闭",
        "Yes": "是",
        "No": "否",
        "Yes to All": "全是",
        "No to All": "全否",
        "Open": "打开",
        "Close": "关闭",
        "Reset": "重置",
        "Restore Defaults": "恢复默认值",
        "Help": "帮助",
        "Abort": "中止",
        "Retry": "重试",
        "Ignore": "忽略",
        "Show Details...": "显示详细信息...",
        "Hide Details...": "隐藏详细信息...",
        "Undo": "撤销",
        "Redo": "重做",
        "Cut": "剪切",
        "Copy": "复制",
        "Paste": "粘贴",
        "Delete": "删除",
        "Select All": "全选",
    },
    "zh-Hant": {
        "OK": "確定",
        "Cancel": "取消",
        "Apply": "套用",
        "Save": "儲存",
        "Save All": "全部儲存",
        "Discard": "捨棄",
        "Don't Save": "不儲存",
        "Close without Saving": "不儲存並關閉",
        "Yes": "是",
        "No": "否",
        "Yes to All": "全部皆是",
        "No to All": "全部皆否",
        "Open": "開啟",
        "Close": "關閉",
        "Reset": "重設",
        "Restore Defaults": "回復預設值",
        "Help": "說明",
        "Abort": "中止",
        "Retry": "重試",
        "Ignore": "略過",
        "Show Details...": "顯示詳細資訊...",
        "Hide Details...": "隱藏詳細資訊...",
        "Undo": "復原",
        "Redo": "重做",
        "Cut": "剪下",
        "Copy": "複製",
        "Paste": "貼上",
        "Delete": "刪除",
        "Select All": "全選",
    },
    "ja": {
        "OK": "OK",
        "Cancel": "キャンセル",
        "Apply": "適用",
        "Save": "保存",
        "Save All": "すべて保存",
        "Discard": "変更を破棄",
        "Don't Save": "保存しない",
        "Close without Saving": "保存せずに閉じる",
        "Yes": "はい",
        "No": "いいえ",
        "Yes to All": "すべてはい",
        "No to All": "すべていいえ",
        "Open": "開く",
        "Close": "閉じる",
        "Reset": "リセット",
        "Restore Defaults": "既定値に戻す",
        "Help": "ヘルプ",
        "Abort": "中止",
        "Retry": "再試行",
        "Ignore": "無視",
        "Show Details...": "詳細を表示...",
        "Hide Details...": "詳細を隠す...",
        "Undo": "元に戻す",
        "Redo": "やり直し",
        "Cut": "切り取り",
        "Copy": "コピー",
        "Paste": "貼り付け",
        "Delete": "削除",
        "Select All": "すべて選択",
    },
    "ko": {
        "OK": "확인",
        "Cancel": "취소",
        "Apply": "적용",
        "Save": "저장",
        "Save All": "모두 저장",
        "Discard": "무시",
        "Don't Save": "저장 안 함",
        "Close without Saving": "저장하지 않고 닫기",
        "Yes": "예",
        "No": "아니요",
        "Yes to All": "모두 예",
        "No to All": "모두 아니요",
        "Open": "열기",
        "Close": "닫기",
        "Reset": "재설정",
        "Restore Defaults": "기본값 복원",
        "Help": "도움말",
        "Abort": "중단",
        "Retry": "다시 시도",
        "Ignore": "무시",
        "Show Details...": "자세히 보기...",
        "Hide Details...": "자세히 숨기기...",
        "Undo": "실행 취소",
        "Redo": "다시 실행",
        "Cut": "잘라내기",
        "Copy": "복사",
        "Paste": "붙여넣기",
        "Delete": "삭제",
        "Select All": "모두 선택",
    },
    "fr": {
        "OK": "OK",
        "Cancel": "Annuler",
        "Apply": "Appliquer",
        "Save": "Enregistrer",
        "Save All": "Tout enregistrer",
        "Discard": "Ne pas tenir compte",
        "Don't Save": "Ne pas enregistrer",
        "Close without Saving": "Fermer sans enregistrer",
        "Yes": "Oui",
        "No": "Non",
        "Yes to All": "Oui pour tout",
        "No to All": "Non pour tout",
        "Open": "Ouvrir",
        "Close": "Fermer",
        "Reset": "Réinitialiser",
        "Restore Defaults": "Rétablir les paramètres par défaut",
        "Help": "Aide",
        "Abort": "Abandonner",
        "Retry": "Réessayer",
        "Ignore": "Ignorer",
        "Show Details...": "Afficher les détails...",
        "Hide Details...": "Masquer les détails...",
        "Undo": "Annuler",
        "Redo": "Rétablir",
        "Cut": "Couper",
        "Copy": "Copier",
        "Paste": "Coller",
        "Delete": "Supprimer",
        "Select All": "Tout sélectionner",
    },
    "de": {
        "OK": "OK",
        "Cancel": "Abbrechen",
        "Apply": "Anwenden",
        "Save": "Speichern",
        "Save All": "Alle speichern",
        "Discard": "Verwerfen",
        "Don't Save": "Nicht speichern",
        "Close without Saving": "Ohne Speichern schließen",
        "Yes": "Ja",
        "No": "Nein",
        "Yes to All": "Ja, alle",
        "No to All": "Nein, keine",
        "Open": "Öffnen",
        "Close": "Schließen",
        "Reset": "Zurücksetzen",
        "Restore Defaults": "Standardwerte wiederherstellen",
        "Help": "Hilfe",
        "Abort": "Abbrechen",
        "Retry": "Wiederholen",
        "Ignore": "Ignorieren",
        "Show Details...": "Details anzeigen...",
        "Hide Details...": "Details ausblenden...",
        "Undo": "Rückgängig",
        "Redo": "Wiederholen",
        "Cut": "Ausschneiden",
        "Copy": "Kopieren",
        "Paste": "Einfügen",
        "Delete": "Löschen",
        "Select All": "Alles auswählen",
    },
    "es": {
        "OK": "Aceptar",
        "Cancel": "Cancelar",
        "Apply": "Aplicar",
        "Save": "Guardar",
        "Save All": "Guardar todo",
        "Discard": "Descartar",
        "Don't Save": "No guardar",
        "Close without Saving": "Cerrar sin guardar",
        "Yes": "Sí",
        "No": "No",
        "Yes to All": "Sí a todo",
        "No to All": "No a todo",
        "Open": "Abrir",
        "Close": "Cerrar",
        "Reset": "Restablecer",
        "Restore Defaults": "Restaurar valores predeterminados",
        "Help": "Ayuda",
        "Abort": "Abortar",
        "Retry": "Reintentar",
        "Ignore": "Ignorar",
        "Show Details...": "Mostrar detalles...",
        "Hide Details...": "Ocultar detalles...",
        "Undo": "Deshacer",
        "Redo": "Rehacer",
        "Cut": "Cortar",
        "Copy": "Copiar",
        "Paste": "Pegar",
        "Delete": "Eliminar",
        "Select All": "Seleccionar todo",
    },
    "ru": {
        "OK": "OK",
        "Cancel": "Отмена",
        "Apply": "Применить",
        "Save": "Сохранить",
        "Save All": "Сохранить все",
        "Discard": "Отклонить",
        "Don't Save": "Не сохранять",
        "Close without Saving": "Закрыть без сохранения",
        "Yes": "Да",
        "No": "Нет",
        "Yes to All": "Да для всех",
        "No to All": "Нет для всех",
        "Open": "Открыть",
        "Close": "Закрыть",
        "Reset": "Сбросить",
        "Restore Defaults": "Восстановить по умолчанию",
        "Help": "Справка",
        "Abort": "Прервать",
        "Retry": "Повторить",
        "Ignore": "Пропустить",
        "Show Details...": "Показать подробности...",
        "Hide Details...": "Скрыть подробности...",
        "Undo": "Отменить",
        "Redo": "Повторить",
        "Cut": "Вырезать",
        "Copy": "Копировать",
        "Paste": "Вставить",
        "Delete": "Удалить",
        "Select All": "Выделить все",
    },
}


class _BuiltinQtTranslator(QTranslator):
    """Built-in fallback QTranslator for Qt standard buttons and input menus."""

    def __init__(self, locale: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._locale = normalize_locale_name(locale)
        self._table = _QT_BUILTIN_TRANSLATIONS.get(self._locale, {})

    def translate(
        self,
        context: str | None,
        sourceText: str | None,
        disambiguation: str | None = None,
        n: int = -1,
    ) -> str | None:  # type: ignore[override]
        """The translation, or None for text this table does not hold.

        An empty string would count as a translation: Qt then reads the key names of
        ``QKeySequence("Ctrl+B")`` as empty and the shortcut is lost (#797).
        """
        if not self._table or not sourceText:
            return None
        if context not in _QT_BUTTON_CONTEXTS and context not in _QT_TEXT_CONTEXTS:
            return None
        val = self._table.get(sourceText)
        if val is not None:
            return val
        stripped = clean_amp(sourceText)
        return self._table.get(stripped)


def _qt_translation_search_dirs() -> list[Path]:
    """Candidate directories where ``qtbase_*.qm`` may reside (dev and packaged builds)."""
    dirs: list[Path] = []
    lib_path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if lib_path:
        dirs.append(Path(lib_path))
    exe_dir = Path(sys.executable).resolve().parent
    dirs.append(exe_dir / "PySide6" / "Qt" / "translations")
    dirs.append(exe_dir.parent / "Resources" / "PySide6" / "Qt" / "translations")
    dirs.append(Path(__file__).resolve().parent.parent / "resources" / "qt_translations")
    return dirs


def _qt_translator(locale: str) -> QTranslator | None:
    """Qt's translation of its standard dialogs and buttons for ``locale``."""
    if locale == "en":
        return None
    name = _QT_LOCALE_NAMES.get(locale, locale)
    for folder in _qt_translation_search_dirs():
        if not folder.is_dir():
            continue
        translator = QTranslator()
        if translator.load(f"qtbase_{name}", str(folder)):
            return translator
    return None


class I18nManager(QObject):
    """Global manager for application locale state and dynamic switching."""

    locale_changed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._current_locale = "zh-CN"
        self._catalog = TranslationCatalog(self._current_locale)
        self._builtin_qt_translator: QTranslator | None = None
        self._qt_translator: QTranslator | None = None
        self._qt_translator_locale: str | None = None

    @property
    def current_locale(self) -> str:
        """Return the active normalized locale ID."""
        return self._current_locale

    def ensure_qt_translator(self) -> None:
        """Ensure Qt standard translators are installed on the active QApplication."""
        self._install_qt_translator(self._current_locale)

    def set_locale(self, locale_name: str) -> None:
        """Switch active locale, reload catalog, and emit locale_changed."""
        norm = resolve_locale(locale_name)
        self._install_qt_translator(norm)
        if norm != self._current_locale or self._catalog.locale != norm:
            self._current_locale = norm
            self._catalog = TranslationCatalog(norm)
            self.locale_changed.emit(norm)

    def _install_qt_translator(self, locale: str) -> None:
        """Translate Qt's own texts (standard buttons, file dialogs) too."""
        app = QCoreApplication.instance()
        if app is None or self._qt_translator_locale == locale:
            return
        if self._qt_translator is not None:
            app.removeTranslator(self._qt_translator)
            self._qt_translator = None
        if self._builtin_qt_translator is not None:
            app.removeTranslator(self._builtin_qt_translator)
            self._builtin_qt_translator = None

        if locale != "en":
            # Install built-in fallback first, then official qtbase_*.qm second so Qt's
            # LIFO lookup checks qtbase first and falls back for missing files/keys
            # (e.g. macOS QCocoaTheme "Don't Save").
            builtin = _BuiltinQtTranslator(locale, self)
            if app.installTranslator(builtin):
                self._builtin_qt_translator = builtin
            translator = _qt_translator(locale)
            if translator is not None and app.installTranslator(translator):
                self._qt_translator = translator

        self._qt_translator_locale = locale

    def load_locale(self, locale_name: str) -> None:
        """Alias for set_locale."""
        self.set_locale(locale_name)

    def translate(self, key: str | None, *args: Any) -> str:
        """Translate key using current active catalog."""
        return self._catalog.translate(key, *args)


_GLOBAL_I18N_MANAGER: I18nManager | None = None


def get_i18n_manager() -> I18nManager:
    """Return the global I18nManager singleton."""
    global _GLOBAL_I18N_MANAGER
    if _GLOBAL_I18N_MANAGER is None:
        _GLOBAL_I18N_MANAGER = I18nManager()
    return _GLOBAL_I18N_MANAGER


def load_locale(locale_name: str) -> None:
    """Switch global active locale to locale_name."""
    get_i18n_manager().set_locale(locale_name)


def safe_tr(key: str | None, *args: Any) -> str:
    """Translate UI text safely using the active locale catalog."""
    return get_i18n_manager().translate(key, *args)


tr = safe_tr


def get_available_locales() -> list[str]:
    """Return list of supported locale IDs."""
    return list(SUPPORTED_LOCALES)


def get_locale_display_name(locale_name: str) -> str:
    """Return user-facing display name for a locale."""
    norm = normalize_locale_name(locale_name)
    return LOCALE_DISPLAY_NAMES.get(norm, norm)
