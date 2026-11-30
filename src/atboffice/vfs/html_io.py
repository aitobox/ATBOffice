# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""VFS HTML Document I/O bridge for Quire."""

from __future__ import annotations

from atboffice.modules.writer.io.html_io import (
    HtmlReader,
    HtmlWriter,
    read_html,
    web_page,
    write_html,
)

__all__ = [
    "HtmlReader",
    "HtmlWriter",
    "read_html",
    "web_page",
    "write_html",
]
