# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The faces and the hand of Wingdings are the ones Word shows (#1092)."""

from __future__ import annotations

from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.layout.portions import map_symbol_char

TEXTURE = (
    Path(__file__).parents[3]
    / "docs/word/craft/openxml-sdk__011e2504d563__background_-_texture.docx"
)


@pytest.mark.parametrize(
    ("code", "want"), [(0x49, "✋"), (0x4A, "☺"), (0x4B, "\U0001f610"), (0x4C, "☹")]
)
def test_faces_and_hand(code: int, want: str) -> None:
    assert map_symbol_char(chr(0xF000 + code), "Wingdings") == want
    assert map_symbol_char(chr(code), "Wingdings") == want
    assert map_symbol_char(chr(0xF000 + code)) == want  # without its font
    assert map_symbol_char(chr(code), "Arial") == chr(code)


def test_neighbours_are_unchanged() -> None:
    assert map_symbol_char("l", "Wingdings") == "●"
    assert map_symbol_char("\uf04c", "Webdings") != "☹"
    assert map_symbol_char("\uf0b2", "Wingdings") == "✧"


def test_the_file_shows_the_frown() -> None:
    page = paginate_document(read_docx(TEXTURE)).pages[0]
    text = "".join(
        po.text
        for frag in page.regions[0].columns[0].fragments
        for line in frag.lines
        for po in line.portions
    )
    assert "sentence☹." in text and "•" not in text
