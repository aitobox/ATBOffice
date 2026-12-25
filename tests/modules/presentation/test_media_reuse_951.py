# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#951: media nobody touched keeps its part when a slide is edited."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.media_item import MediaItem
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import dup_slide
from atboffice.modules.presentation.models.text import TextBody
from atboffice.vfs.opc import SourcePackage

SLIDE = "ppt/slides/slide1.xml"
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    b"\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff"
    b"\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        assert len(zf.namelist()) == len(set(zf.namelist()))
        return {name: zf.read(name) for name in zf.namelist()}


def _edit(pres: Presentation, slide: int = 0) -> None:
    shape = Shape(id="new_box", type="text", x=10, y=10, text=TextBody.from_text("Unrelated"))
    pres.slides[slide].shapes.append(shape)


def _picture(pres: Presentation, key: str, data: bytes, shape_id: str, slide: int = 0) -> Shape:
    pres.props.setdefault("_media_map", {})[key] = data
    shape = Shape(id=shape_id, type="image", name=shape_id, media=key, x=5, y=5, w=50, h=50)
    pres.slides[slide].shapes.append(shape)
    return shape


def _media(data: bytes) -> dict[str, bytes]:
    return {k: v for k, v in _parts(data).items() if k.startswith("ppt/media/")}


def _picture_deck() -> bytes:
    pres = Presentation.create_new()
    _picture(pres, "one.png", PNG, "pic1")
    return write_pptx(pres)


def test_untouched_image_is_reused_through_repeated_edits() -> None:
    first = data = _picture_deck()
    assert len(_media(first)) == 1
    for _round in range(3):
        pres = read_pptx(data)
        _edit(pres)
        data = write_pptx(pres)
        assert _media(data) == _media(first)
        rels = SourcePackage.from_bytes(data).get_relationships(SLIDE)
        assert sum(r.type.endswith("/image") for r in rels) == 1
    shapes = read_pptx(data).slides[0].shapes
    assert [s.name for s in shapes if s.type == "image"] == ["pic1"]


def test_new_image_is_written_once_under_a_free_name() -> None:
    first = _picture_deck()
    pres = read_pptx(first)
    pres.slides.append(dup_slide(pres.slides[0]))
    new = PNG + b"new"
    _picture(pres, "a.png", new, "a")
    _picture(pres, "b.png", new, "b")
    _picture(pres, "c.png", new, "c", slide=1)
    data = write_pptx(pres)
    added = {k: v for k, v in _media(data).items() if k not in _media(first)}
    assert list(added.values()) == [new]
    assert _media(first).items() <= _media(data).items()
    for slide in read_pptx(data).slides:
        assert all(s.media for s in slide.shapes if s.type == "image")


def test_image_replaced_under_its_old_key_leaves_the_loaded_part_alone() -> None:
    first = _picture_deck()
    pres = read_pptx(first)
    ((part, _bytes),) = _media(first).items()
    pres.props["_media_map"][part] = PNG + b"recoloured"
    _edit(pres)
    media = _media(write_pptx(pres))
    assert media.pop(part) == PNG
    assert list(media.values()) == [PNG + b"recoloured"]


@pytest.mark.parametrize("kind", ["video", "audio"])
def test_untouched_media_clip_is_reused(kind: str) -> None:
    pres = Presentation.create_new()
    ext, mime = ("mp4", "video/mp4") if kind == "video" else ("mp3", "audio/mpeg")
    item = MediaItem(
        media_type=kind,
        media_path=f"clip.{ext}",
        content_type=mime,
        media_bytes=b"clip bytes",
        poster_bytes=PNG,
    )
    pres.slides[0].shapes.append(
        Shape(id="clip", type="image", x=5, y=5, w=50, h=50, media_item=item)
    )
    first = write_pptx(pres)
    assert sorted(_media(first).values()) == sorted([b"clip bytes", PNG])
    pres = read_pptx(first)
    _edit(pres)
    data = write_pptx(pres)
    assert _media(data) == _media(first)
    clip = next(s for s in read_pptx(data).slides[0].shapes if s.media_item)
    assert clip.media_item is not None
    assert (clip.media_item.media_type, clip.media_item.media_bytes) == (kind, b"clip bytes")
