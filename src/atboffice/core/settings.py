# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Global application settings and preference persistence for ATBOffice."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSettings

from atboffice.core.distribution import is_mas_build
from atboffice.core.i18n import SYSTEM_LOCALE_OPTION

logger = logging.getLogger(__name__)

MAS_ORGANIZATION_DOMAIN = "aitobox.com"
MAS_APPLICATION_NAME = "atboffice"

DEFAULT_SETTINGS: dict[str, Any] = {
    # General
    "general/default_open_path": str(Path.home()),
    "general/recent_files_limit": 20,
    "general/start_behavior": "start_center",  # "start_center" or "new_doc"
    # View
    "view/ui_scale": "100%",  # "100%", "125%", "150%", "200%"
    "view/status_bar_timeout": 3000,  # milliseconds
    "view/pane_follows_selection": True,
    # Fonts
    "fonts/scan_system_fonts": True,
    # Edit
    "edit/default_font_family": "Tahoma",
    "edit/default_font_size": 14,  # point size
    "edit/show_gridlines": True,
    # Save
    "save/auto_save_interval": 10,  # minutes
    "save/default_format_quire": "docx",  # One of SAVE_FORMAT_CHOICES["quire"]
    "save/default_format_ledger": "xlsx",
    "save/default_format_lectern": "pptx",
    # Language
    "locale/language": SYSTEM_LOCALE_OPTION,
    # Theme
    "theme/active_theme": "apple",  # "apple", "blue", "silver", "olive", "classic", "paper"
    "theme/ui_style": "classic",  # "classic", "paper", "ribbon"
    # Proofing & AutoCorrect
    "spelling/check_as_you_type": True,
    "spelling/ignore_uppercase": True,
    "spelling/ignore_numbers": True,
    "autocorrect/smart_quotes": True,
    "autocorrect/replace_text_as_you_type": True,
    "autocorrect/dashes": True,
    "autocorrect/fractions": True,
    "autocorrect/auto_lists": True,
    # AI agents (MCP). Off by default: nothing listens until the person says so.
    "mcp/enable_local_server": False,
    "mcp/port": 7345,
    # Agents may then only touch documents the person already has open.
    "mcp/restrict_to_open_documents": False,
}


#: Formats each editor can save to by default, its own native format first.
SAVE_FORMAT_CHOICES: dict[str, tuple[str, ...]] = {
    "quire": ("docx", "docm", "dotx", "dotm", "rtf", "html", "md", "txt"),
    "ledger": ("xlsx", "xlsm", "csv", "tsv", "xml", "html"),
    "lectern": ("pptx", "ppsx", "potx"),
}

#: The single save format of earlier versions, read when an editor has none of its own.
LEGACY_SAVE_FORMAT_KEY = "save/default_save_format"


def save_format_key(app_type: str) -> str:
    """Settings key of ``app_type``'s default save format."""
    return f"save/default_format_{app_type}"


def create_qsettings(
    organization: str = "ATBOffice",
    application: str = "ATBOffice",
    settings_cls: type[QSettings] | None = None,
) -> QSettings:
    """Create QSettings targeting the bundle preference domain under MAS App Sandbox."""
    cls = settings_cls if settings_cls is not None else QSettings
    if is_mas_build():
        return cls(MAS_ORGANIZATION_DOMAIN, MAS_APPLICATION_NAME)
    return cls(organization, application)


class AppSettings:
    """Singleton wrapper around QSettings providing schema validation and typed access."""

    _instance: AppSettings | None = None

    def __init__(self, organization: str = "ATBOffice", application: str = "ATBOffice") -> None:
        if organization == "ATBOffice" and application == "ATBOffice":
            self._qsettings = create_qsettings(organization, application)
        else:
            self._qsettings = QSettings(organization, application)

    @classmethod
    def get_instance(cls) -> AppSettings:
        """Return the global AppSettings singleton instance."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset the singleton instance (useful for clean unit testing)."""
        cls._instance = None

    def get_value(self, key: str, default: Any = None) -> Any:
        """Retrieve setting value with automatic type casting based on DEFAULT_SETTINGS schema."""
        expected_default = DEFAULT_SETTINGS.get(key, default)
        val = self._qsettings.value(key, expected_default)
        if val is None:
            return expected_default

        if expected_default is not None:
            # Type coercion
            if isinstance(expected_default, bool):
                if isinstance(val, bool):
                    return val
                return str(val).lower() in ("true", "1", "yes")
            if isinstance(expected_default, int):
                try:
                    return int(val)  # type: ignore[call-overload]
                except (ValueError, TypeError):
                    return expected_default
            if isinstance(expected_default, float):
                try:
                    return float(val)  # type: ignore[arg-type]
                except (ValueError, TypeError):
                    return expected_default
            if isinstance(expected_default, str):
                return str(val)

        return val

    def set_value(self, key: str, value: Any) -> None:
        """Store setting key-value pair and flush to persistent storage."""
        self._qsettings.setValue(key, value)
        self._qsettings.sync()

    def get_all(self) -> dict[str, Any]:
        """Return a copy of all current settings values."""
        result: dict[str, Any] = {}
        for key in DEFAULT_SETTINGS:
            result[key] = self.get_value(key)
        return result

    def reset_defaults(self) -> None:
        """Clear all stored settings and re-apply defaults."""
        for key, default_val in DEFAULT_SETTINGS.items():
            self._qsettings.setValue(key, default_val)
        self._qsettings.sync()

    def sync(self) -> None:
        """Explicitly flush in-memory changes to disk."""
        self._qsettings.sync()

    def has_key(self, key: str) -> bool:
        """Return whether ``key`` has an explicitly saved value in persistent storage."""
        return bool(self._qsettings.contains(key))

    def get_default_open_path(self) -> str:
        """Return the configured default open directory if it exists, else an empty string."""
        raw = str(self.get_value("general/default_open_path", "") or "").strip()
        if raw:
            p = Path(raw).expanduser()
            if p.exists() and p.is_dir():
                return str(p)
        return ""

    def get_default_save_format(self, app_type: str) -> str:
        """Default save extension (no dot) of ``app_type``, or "" for other windows.

        Each editor has its own setting. Before those existed one global value was
        saved; it still counts for the editor that can write that format.
        """
        choices = SAVE_FORMAT_CHOICES.get(app_type)
        if not choices:
            return ""
        key = save_format_key(app_type)
        candidates = []
        if self.has_key(key):
            candidates.append(self.get_value(key))
        if self.has_key(LEGACY_SAVE_FORMAT_KEY):
            candidates.append(self.get_value(LEGACY_SAVE_FORMAT_KEY))
        for raw in candidates:
            fmt = str(raw or "").strip().lstrip(".").lower()
            if fmt in choices:
                return fmt
        return choices[0]

    def get_ui_scale_factor(self) -> float:
        """Parse ``view/ui_scale`` percentage into a float factor clamped to [1.0, 2.0]."""
        raw = str(self.get_value("view/ui_scale", "100%") or "100%").strip().rstrip("%")
        try:
            pct = float(raw)
        except ValueError:
            return 1.0
        if pct <= 0:
            return 1.0
        return max(0.75, min(2.0, pct / 100.0))

    def get_status_bar_timeout(self) -> int:
        """Return status bar message timeout in milliseconds (clamped 1000..10000)."""
        raw = int(self.get_value("view/status_bar_timeout", 3000))
        return max(1000, min(10000, raw))

    def get_default_font(self) -> tuple[str, int]:
        """Return configured ``(default_font_family, default_font_size)``."""
        family = str(self.get_value("edit/default_font_family", "Tahoma") or "Tahoma").strip()
        if not family:
            family = "Tahoma"
        size = max(6, min(72, int(self.get_value("edit/default_font_size", 14))))
        return family, size

    def apply_startup_settings(self) -> None:
        """Apply stored language, theme, UI scale, and recent files configurations on startup."""
        try:
            from atboffice.core.i18n import load_locale

            lang = self.get_value("locale/language", SYSTEM_LOCALE_OPTION)
            load_locale(lang)
        except Exception as exc:
            logger.warning("Error applying startup locale: %s", exc)

        try:
            from PySide6.QtWidgets import QApplication

            from atboffice.ui.styles.luna_2003 import (
                apply_application_look,
                apply_theme_globally,
                read_saved_theme_and_style,
            )

            color, ui_style = read_saved_theme_and_style(self)
            app = QApplication.instance()
            if isinstance(app, QApplication):
                apply_application_look(app, color)
            apply_theme_globally(color, style=ui_style)
        except Exception as exc:
            logger.warning("Error applying startup theme: %s", exc)

        try:
            from atboffice.core.window_manager import WindowManager

            recents_limit = self.get_value("general/recent_files_limit", 20)
            WindowManager.get_instance().recent_files.set_max_items(recents_limit)
        except Exception as exc:
            logger.warning("Error applying startup recent files limit: %s", exc)


def get_app_settings() -> AppSettings:
    """Convenience accessor for the global AppSettings singleton."""
    return AppSettings.get_instance()
