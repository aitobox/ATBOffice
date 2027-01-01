# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Show and edit Office documents inside another PySide6 application (#1345).

    from atboffice import embed

    embed.init_embedded_runtime()  # once, after the QApplication exists
    if embed.probe(path).supported:
        widget = embed.create_embed_widget(path, parent=host_panel)
        widget.load_file(path, password_provider=ask_for_password)

Nothing here changes the host's ``QApplication`` or saved settings, and nothing opens a
password dialog. Packages in :data:`NUITKA_EXCLUDES` are never needed; a host may leave them
out of its build, and the large resource folders ``resources/fonts/cjk``, ``resources/dict``
and ``resources/locale`` too.
"""

from atboffice.embed.base import (
    EmbedConfig,
    EmbedMode,
    OfficeEmbedWidget,
    create_embed_widget,
)
from atboffice.embed.probe import EmbedCapabilities, probe
from atboffice.embed.runtime import init_embedded_runtime, set_embed_translator

#: Packages for Nuitka's ``--nofollow-import-to``. The editors' ``commands`` packages are
#: missing on purpose: the views record their undo steps with them.
NUITKA_EXCLUDES: tuple[str, ...] = (
    "atboffice.mcp",
    "atboffice.ui.shell",
    "atboffice.ui.dialogs",
    "atboffice.ui.panes",
    "atboffice.core.updater",
    "atboffice.modules.writer.dialogs",
    "atboffice.modules.writer.panes",
    "atboffice.modules.spreadsheet.dialogs",
    "atboffice.modules.spreadsheet.panes",
    "atboffice.modules.presentation.dialogs",
    "atboffice.modules.presentation.panes",
    "mcp",
    "uvicorn",
    "starlette",
    "pydantic",
    "pydantic_core",
    "rpds",
)

__all__ = [
    "NUITKA_EXCLUDES",
    "EmbedCapabilities",
    "EmbedConfig",
    "EmbedMode",
    "OfficeEmbedWidget",
    "create_embed_widget",
    "init_embedded_runtime",
    "probe",
    "set_embed_translator",
]
