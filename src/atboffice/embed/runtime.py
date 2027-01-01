# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What an embedded editor needs from the process, and nothing that the host would notice."""

from __future__ import annotations

from collections.abc import Callable

from atboffice.core.i18n import set_fallback_translator


def init_embedded_runtime(
    *,
    load_bundled_fonts: bool = True,
    disable_spellcheck: bool = True,
) -> None:
    """Prepare this process for embedded editors. Call it once the ``QApplication`` exists.

    Calling it again is harmless. The application's style sheet, palette and icon and the
    saved settings stay as they are.

    Args:
        load_bundled_fonts: Register the fonts that stand in for Calibri, Cambria and Times
            New Roman, and the Chinese ones when the build has them.
        disable_spellcheck: Do without spell checking in this process; its dictionaries are
            then never read.
    """
    if disable_spellcheck:
        from atboffice.modules.writer.spell import set_spellcheck_disabled

        set_spellcheck_disabled(True)
    if load_bundled_fonts:
        from atboffice.utils.font_registry import register_bundled_fonts

        register_bundled_fonts()


def set_embed_translator(fn: Callable[[str], str] | None) -> None:
    """Translate the texts the editors show with ``fn`` where the build has no catalog.

    ``fn`` gets the source text, Chinese or English, and returns it unchanged when it has no
    translation. None goes back to the built-in catalogs alone.
    """
    set_fallback_translator(fn)
