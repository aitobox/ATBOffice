# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Application brand icon resources and runtime loader."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Final

from PySide6.QtGui import QIcon

logger = logging.getLogger(__name__)

ICONS_DIR: Final[Path] = Path(__file__).resolve().parent
_RUNTIME_PNG_NAMES: Final[tuple[str, ...]] = (
    "atboffice-256.png",
    "atboffice-512.png",
    "atboffice-1024.png",
)


def get_app_icon_path(filename: str = "atboffice-256.png") -> Path:
    """Return the path to a bundled ATBOffice application icon file."""
    return ICONS_DIR / filename


def get_app_icon() -> QIcon:
    """Build a multi-resolution QIcon for ATBApplication and top-level windows."""
    icon = QIcon()
    loaded = False
    for name in _RUNTIME_PNG_NAMES:
        path = get_app_icon_path(name)
        if path.is_file():
            icon.addFile(str(path))
            loaded = True

    if not loaded or icon.isNull():
        logger.warning("ATBOffice application icon assets not found under %s", ICONS_DIR)
        return QIcon()
    return icon
