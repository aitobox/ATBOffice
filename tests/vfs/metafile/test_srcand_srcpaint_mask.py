# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Icons stored as a mask and a sprite are see-through around their shape (#1225)."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.vfs.metafile import render_metafile_to_image
from atboffice.vfs.metafile.constants import ROP_SRCAND, ROP_SRCINVERT, ROP_SRCPAINT
from atboffice.vfs.metafile.dib import compose_mask_paint
from atboffice.vfs.metafile.player import MetafilePlayer

FIXTURE = (
    Path(__file__).parents[2]
    / "docs/word/craft/libreoffice__a3a48e16dd17__activex_option_button_group.docx"
)
SRCCOPY = 0x00CC0020


def _bitmap(rows: list[str], fmt: QImage.Format = QImage.Format.Format_RGB32) -> QImage:
    colors = {"W": "white", "K": "black", "R": "red"}
    image = QImage(len(rows[0]), len(rows), QImage.Format.Format_RGB32)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            image.setPixelColor(x, y, QColor(colors[ch]))
    return image.convertToFormat(fmt)


MASK = _bitmap(["WWWW", "WKKW", "WKKW", "WWWW"], QImage.Format.Format_Mono)
SPRITE = _bitmap(["KKKK", "KRKK", "KRRK", "KKKK"])


def _play(*blits: tuple[QImage, int, tuple[int, int, int, int]]) -> QImage:
    out = QImage(4, 4, QImage.Format.Format_ARGB32)
    out.fill(QColor("#00ff00"))
    painter = QPainter(out)
    player = MetafilePlayer(painter, QRectF(0, 0, 4, 4))
    player.setup_wmf_mapping([0, 0, 4, 4])
    for image, rop, dest in blits:
        player.draw_blit(image, 0, 0, 4, 4, *dest, rop)
    painter.end()
    return out


def test_only_the_masked_pixels_are_opaque() -> None:
    full = (0, 0, 4, 4)
    out = compose_mask_paint(MASK, SPRITE, full, full)
    alphas = [[out.pixelColor(x, y).alpha() for x in range(4)] for y in range(4)]
    assert alphas == [[0, 0, 0, 0], [0, 255, 255, 0], [0, 255, 255, 0], [0, 0, 0, 0]]
    assert out.pixelColor(1, 1).name() == "#ff0000"
    assert out.pixelColor(2, 1).name() == "#000000"  # black inside the shape stays


def test_mask_and_sprite_may_share_a_bitmap() -> None:
    sheet = _bitmap(["WWKK", "WKKR"])
    out = compose_mask_paint(sheet, sheet, (0, 0, 2, 2), (2, 0, 2, 2))
    assert (out.width(), out.height()) == (2, 2)
    assert [out.pixelColor(x, 1).alpha() for x in (0, 1)] == [0, 255]
    assert out.pixelColor(1, 1).name() == "#ff0000"


@pytest.mark.parametrize("rop", [ROP_SRCPAINT, ROP_SRCINVERT])
def test_what_is_below_shows_around_the_icon(qapp, rop: int) -> None:
    out = _play((MASK, ROP_SRCAND, (0, 0, 4, 4)), (SPRITE, rop, (0, 0, 4, 4)))
    assert out.pixelColor(0, 0).name() == "#00ff00"
    assert out.pixelColor(1, 1).name() == "#ff0000"


def test_a_mask_for_another_place_is_not_used(qapp) -> None:
    out = _play((MASK, ROP_SRCAND, (0, 0, 2, 2)), (SPRITE, ROP_SRCPAINT, (0, 0, 4, 4)))
    assert out.pixelColor(0, 0).name() == "#000000"
    out = _play((MASK, ROP_SRCAND, (0, 0, 4, 4)), (SPRITE, SRCCOPY, (0, 0, 4, 4)))
    assert out.pixelColor(0, 0).name() == "#000000"


@pytest.mark.parametrize("name", ["image1.wmf", "image2.wmf"])
def test_option_buttons_have_no_black_corners(qapp, name: str) -> None:
    with zipfile.ZipFile(FIXTURE) as zf:
        image = render_metafile_to_image(zf.read(f"word/media/{name}"), max_px=1440)
    assert image is not None
    # The button is 13 x 13 at 1, 5 of a picture 144 x 24.
    unit = image.width() / 144.0
    for x, y in ((1.5, 5.5), (13.5, 5.5), (1.5, 17.5), (13.5, 17.5)):
        pixel = image.pixelColor(int(x * unit), int(y * unit))
        assert pixel.alpha() == 0 or pixel.lightness() > 200
    # Its ring is still there.
    dark = (
        image.pixelColor(int(x * unit), int((5.5 + y) * unit))
        for x in range(1, 14)
        for y in range(13)
    )
    assert any(p.alpha() > 200 and p.lightness() < 150 for p in dark)
