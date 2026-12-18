# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Presentation I/O module for ECMA-376 PresentationML files.

The reader and writer load on first use, so registering Lectern's format
adapter (``atboffice.modules.presentation.io.adapters``) at startup does not
pull them in until a deck is opened.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from atboffice.modules.presentation.io.pptx_reader import PptxReader, read_pptx
    from atboffice.modules.presentation.io.pptx_writer import PptxWriter, write_pptx

_EXPORTS: dict[str, str] = {
    "PptxReader": "pptx_reader",
    "read_pptx": "pptx_reader",
    "PptxWriter": "pptx_writer",
    "write_pptx": "pptx_writer",
}

__all__ = [
    "PptxReader",
    "PptxWriter",
    "read_pptx",
    "write_pptx",
]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value
