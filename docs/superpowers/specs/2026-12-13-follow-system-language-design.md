# Follow System Language Default Design

Date: 2026-12-13

## Intent & Why

Improve out-of-the-box internationalization for ATBOffice so that new users (and users who reset settings to defaults) automatically see the UI in a supported language matching their operating system's language preference, while still allowing explicit manual selection in Options.

## Goals, Non-Goals, and Anti-Goals

- **Goals**
  - Add a `"跟随系统语言设置"` option (`"system"`) to **Options → Language** as the default configuration (`DEFAULT_SETTINGS["locale/language"] = "system"`).
  - Resolve `"system"` on startup (`apply_startup_settings()`) and when applied in Options using the OS UI language preference list (`QLocale.system().uiLanguages()` then `QLocale.system().name()`), falling back to `"en"` when the OS language is unsupported or unavailable.
  - Dynamically translate the `"跟随系统语言设置"` dropdown label via `retranslate_ui()` across all 9 supported locales.
  - Preserve explicitly saved manual locale preferences for existing users.
- **Non-Goals**
  - Listening for OS `LocaleChange` events during a running session to hot-reload without restarting or re-applying in Options.
  - Changing document proofing/spellcheck language settings.
- **Anti-Goals**
  - Never expose `"system"` as `I18nManager.current_locale` or inside `SUPPORTED_LOCALES`, so downstream consumers (ruler units, date formats, Qt standard button translators) always receive a concrete locale ID.
  - Never allow host OS locale to leak into pytest tests (keep `tests/conftest.py` test baseline isolation intact).

## Approaches Considered

1. **Approach A (Selected)**: Persist `"system"` as a sentinel value in `AppSettings` (`locale/language`), and resolve `"system"` to one of the 9 concrete locales inside `core/i18n.py` at startup and when applied in `OptionsDialog`. Keeps `I18nManager.current_locale` strictly concrete with single source of truth and zero impact on downstream consumers.
2. **Approach B (Rejected)**: Track a separate follow-system mode inside `I18nManager` and listen to Qt `LocaleChange` events at runtime. Adds dual state synchronization and platform complexity (e.g., macOS locks process `AppleLanguages` at launch) with minimal benefit.

## Detailed Design

1. **`src/atboffice/core/i18n.py`**:
   - Define `SYSTEM_LOCALE_OPTION = "system"`; keep `SUPPORTED_LOCALES` and `LOCALE_DISPLAY_NAMES` unchanged (the 9 concrete locales).
   - Add `match_supported_locale(locale_name: str | None) -> str | None` to map standard/variant tags (`zh-Hant`/`zh-TW`/`zh-HK`/`zh-MO`, `zh`/`zh-CN`/`zh-SG`/`zh-Hans`, `en`, `ja`, `ko`, `fr`, `de`, `es`, `ru`) and return `None` for empty, `C`/`POSIX`, or unsupported locales.
   - Refactor `normalize_locale_name()` onto `match_supported_locale()`, keeping `normalize_locale_name(None) == "zh-CN"` and unknown-tag fallback to `"en"` unchanged.
   - Add `detect_system_locale() -> str` inspecting `QLocale.system().uiLanguages()` in order, then `QLocale.system().name()`, defaulting to `"en"`.
   - Add `resolve_locale(locale_name: str | None) -> str` which calls `detect_system_locale()` when `locale_name` is `"system"` and `normalize_locale_name()` otherwise.
   - Update `I18nManager.set_locale()` to resolve via `resolve_locale(locale_name)`.
2. **`src/atboffice/core/settings.py`**:
   - Set `DEFAULT_SETTINGS["locale/language"] = SYSTEM_LOCALE_OPTION`.
   - Update `apply_startup_settings()` fallback argument to `SYSTEM_LOCALE_OPTION`.
3. **`src/atboffice/ui/dialogs/options_dialog.py`**:
   - Prepend `"system"` item (`safe_tr("跟随系统语言设置")`) at index 0 of `combo_language`.
   - Update `load_from_settings()`, `save_to_settings()`, `_on_restore_defaults()`, and `retranslate_ui()` to handle `SYSTEM_LOCALE_OPTION` and re-translate item 0 dynamically on locale change.
4. **Locale Catalogs & Tests**:
   - Add `"跟随系统语言设置": "Follow system language"` to `zh-CN_to_en.json` and add `"Follow system language"` entries to `en.json` and all 8 translated locale JSON files.
   - Add unit tests in `tests/core/test_i18n.py` and `tests/ui/test_options_dialog.py`.
