# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The preset patterns moved to :mod:`atboffice.modules.common.pattern_defs` (#1346).

All three editors draw with them, and a host that embeds the views ships no dialogs.
"""

from atboffice.modules.common.pattern_defs import (
    PATTERN_NAMES,
    PATTERNS,
    SHEET_PATTERNS,
    create_pattern_brush,
    create_pattern_pixmap,
)

__all__ = [
    "PATTERNS",
    "PATTERN_NAMES",
    "SHEET_PATTERNS",
    "create_pattern_brush",
    "create_pattern_pixmap",
]
