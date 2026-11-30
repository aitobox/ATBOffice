# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Platform-specific glue and compatibility adapters for ATBOffice."""

from atboffice.platform.cursors import (
    MacOSToolBarCursorFilter,
    get_safe_cursor,
    handle_toolbar_hover_move,
    install_macos_cursor_guard,
    safe_restore_override_cursor,
    safe_set_override_cursor,
    set_safe_cursor,
)

__all__ = [
    "MacOSToolBarCursorFilter",
    "get_safe_cursor",
    "handle_toolbar_hover_move",
    "install_macos_cursor_guard",
    "set_safe_cursor",
    "safe_set_override_cursor",
    "safe_restore_override_cursor",
]
