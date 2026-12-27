# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1099: a sound embedded as ``a:wavAudioFile`` stays one, so PowerPoint opens the saved deck."""

from __future__ import annotations

import io
import zipfile

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.media_item import MediaItem
from atboffice.modules.presentation.models.shape import Shape
from tests.presentation.pptx_r9_helpers import NS, edited, fixture, load, names, part, save

DECK = "SoundTest"
RELS = "ppt/slides/_rels/slide1.xml.rels"
R_EMBED = f"{{{NS['r']}}}embed"


def _targets(data: bytes) -> dict[str, tuple[str, str]]:
    return {
        rel.get("Id"): (rel.get("Type").rsplit("/", 1)[-1], rel.get("Target"))
        for rel in part(data, RELS)
    }


def _check_wav(pic, data: bytes) -> None:
    c_nv_pr = pic.find("p:nvPicPr/p:cNvPr", NS)
    assert c_nv_pr.find("a:hlinkClick", NS).get("action") == "ppaction://media"
    assert pic.find("p:nvPicPr/p:cNvPicPr/a:picLocks", NS).get("noRot") == "1"
    (wav,) = pic.find("p:nvPicPr/p:nvPr", NS)
    assert wav.tag == f"{{{NS['a']}}}wavAudioFile"
    assert wav.get("name") == "J0214098.WAV"
    assert _targets(data)[wav.get(R_EMBED)] == ("audio", "../media/audio1.wav")


def test_the_picture_is_read_as_a_sound() -> None:
    sound = next(s for s in load(DECK).slides[0].shapes if s.name == "J0214098.WAV")
    item = sound.media_item
    assert item.is_audio and item.is_embedded_wav and item.media_bytes
    assert MediaItem.from_dict(item.to_dict()).embed_name == "J0214098.WAV"


def test_the_sound_is_saved_as_it_was() -> None:
    _before, after, data = edited(DECK)
    (pic,) = after.iter(f"{{{NS['p']}}}pic")
    _check_wav(pic, data)
    # The timing plays the same shape, and nothing refers to a p14:media.
    spid = pic.find("p:nvPicPr/p:cNvPr", NS).get("id")
    media = after.find(".//p:audio/p:cMediaNode/p:tgtEl/p:spTgt", NS)
    assert media.get("spid") == spid
    assert after.find(".//p14:media", NS) is None
    assert "media" not in {kind for kind, _target in _targets(data).values()}
    assert names(fixture(DECK)) <= names(data)


def test_a_second_save_changes_nothing() -> None:
    _before, _after, data = edited(DECK)
    again = save(read_pptx(io.BytesIO(data)))
    (pic,) = part(again).iter(f"{{{NS['p']}}}pic")
    _check_wav(pic, again)


def test_a_sound_in_a_group_keeps_its_file() -> None:
    pres = load(DECK)
    shapes = pres.slides[0].shapes
    sound = next(s for s in shapes if s.media_item)
    shapes.remove(sound)
    group = Shape(id="g", type="group", x=sound.x, y=sound.y, w=sound.w, h=sound.h, kids=[sound])
    shapes.append(group)
    data = save(pres)
    (pic,) = part(data).findall(".//p:grpSp/p:pic", NS)
    _check_wav(pic, data)


def test_another_sound_in_its_place_is_an_audio_file() -> None:
    item = MediaItem(media_type="audio", media_path="x.mp3", original_element="wavAudioFile")
    assert not item.is_embedded_wav


def test_a_shape_with_a_sound_keeps_its_text() -> None:
    pres = load(DECK)
    source = save(pres)
    title = '<p:nvPr><p:ph type="ctrTitle"/>'
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "ppt/slides/slide1.xml":
                rid = next(r for r, (kind, _t) in _targets(source).items() if kind == "audio")
                wav = f'<a:wavAudioFile r:embed="{rid}" name="x"/>'
                text = data.decode()
                assert title in text
                data = text.replace(title, title + wav).encode()
            dst.writestr(name, data)
    deck = read_pptx(io.BytesIO(out.getvalue()))
    assert deck.slides[0].shapes[0].type == "text"
    assert deck.slides[0].shapes[0].media_item is None
