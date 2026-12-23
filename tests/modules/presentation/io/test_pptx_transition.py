# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Transitions keep their exact duration, their sound and effects we do not know (#860)."""

from __future__ import annotations

import io
import wave
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.slide import Transition
from atboffice.modules.presentation.tools.transition_sounds import (
    TRANSITION_SOUNDS,
    builtin_sound,
)
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import SourcePackage

OFFICE = Path(__file__).parents[3] / "fixtures" / "pptx_r3" / "office_transitions.pptx"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
P14 = "{http://schemas.microsoft.com/office/powerpoint/2010/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
SLIDE1 = "ppt/slides/slide1.xml"

VORTEX = (
    '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
    '<mc:Choice xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main" '
    'Requires="p14"><p:transition spd="slow" p14:dur="4000"><p14:vortex dir="r"/></p:transition>'
    '</mc:Choice><mc:Fallback><p:transition spd="slow"><p:fade/></p:transition></mc:Fallback>'
    "</mc:AlternateContent>"
)


def _saved(trans: Transition) -> tuple[ET.ElementType, bytes]:
    pres = Presentation.create_new(title="Deck")
    pres.slides[0].transition = trans
    data = write_pptx(pres)
    return ET.fromstring(SourcePackage.from_bytes(data).read_part(SLIDE1)), data


def _with_transition(data: bytes, xml: str) -> bytes:
    """``data`` with ``xml`` as the transition of its first slide."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            part = src.read(name)
            if name == SLIDE1:
                assert b"</p:clrMapOvr>" in part
                part = part.replace(b"</p:clrMapOvr>", b"</p:clrMapOvr>" + xml.encode(), 1)
            dst.writestr(name, part)
    return out.getvalue()


@pytest.mark.parametrize(
    ("ms", "speed"),
    [(500, "fast"), (750, "med"), (1000, "slow"), (None, "med")],
)
def test_a_speeds_own_time_needs_no_exact_duration(ms, speed) -> None:
    root, data = _saved(Transition(type="fade", speed="med", dur=ms))
    assert root.find(f"{MC}AlternateContent") is None
    assert root.find(f"{P}transition").get("spd") == speed
    assert read_pptx(data).slides[0].transition.length_ms == (ms or 750)


@pytest.mark.parametrize(
    ("ms", "speed"), [(10, "fast"), (300, "fast"), (700, "med"), (900, "slow"), (4000, "slow")]
)
def test_another_duration_is_saved_exactly(ms, speed) -> None:
    trans = Transition(type="push", dir="l", dur=ms, after=3.0, click=False)
    root, data = _saved(trans)
    block = root.find(f"{MC}AlternateContent")
    choice, fallback = block
    assert choice.get("Requires") == "p14" and choice.nsmap["p14"] == P14[1:-1]
    exact, plain = choice.find(f"{P}transition"), fallback.find(f"{P}transition")
    assert exact.get(f"{P14}dur") == str(ms) and plain.get(f"{P14}dur") is None
    for el in (exact, plain):
        assert (el.get("spd"), el.get("advTm"), el.get("advClick")) == (speed, "3000", "0")
        assert el.find(f"{P}push").get("dir") == "l"
    again = read_pptx(data).slides[0].transition
    assert (again.type, again.dir, again.dur, again.after, again.click) == (
        ("push", "l", ms, 3.0, False)
    )


def test_the_block_stands_where_the_transition_would() -> None:
    pres = read_pptx(OFFICE)
    pres.slides[0].has_timing = True
    pres.slides[0].is_dirty = True
    pkg = SourcePackage.from_bytes(write_pptx(pres))
    names = [el.tag.rpartition("}")[2] for el in ET.fromstring(pkg.read_part(SLIDE1))]
    at = names.index("AlternateContent")
    assert names[at - 1] == "clrMapOvr"
    assert "timing" in names[at + 1 :]
    assert set(names[at + 1 :]) <= {"timing", "extLst"}


def test_powerpoints_transitions_are_read() -> None:
    slides = read_pptx(OFFICE).slides
    fade, push = slides[0].transition, slides[1].transition
    assert (fade.type, fade.speed, fade.dur, fade.length_ms) == ("fade", "med", 699, 699)
    assert (push.type, push.speed, push.length_ms, push.after) == ("push", "slow", 1000, 3.0)


def test_an_effect_lectern_does_not_know_survives_an_edit() -> None:
    _root, data = _saved(Transition())
    pres = read_pptx(_with_transition(data, VORTEX))
    slide = pres.slides[0]
    assert (slide.transition.type, slide.transition.dur) == ("fade", 4000)
    slide.notes = "edited"
    slide.is_dirty = True
    saved = SourcePackage.from_bytes(write_pptx(pres)).read_part(SLIDE1)
    assert ET.fromstring(saved).find(f".//{P14}vortex").get("dir") == "r"

    slide.transition.type = "wipe"  # another effect replaces it
    root = ET.fromstring(SourcePackage.from_bytes(write_pptx(pres)).read_part(SLIDE1))
    assert root.find(f".//{P14}vortex") is None
    assert root.find(f".//{P}wipe") is not None


def _sound_part(data: bytes) -> tuple[str, bytes]:
    pkg = SourcePackage.from_bytes(data)
    snd = next(ET.fromstring(pkg.read_part(SLIDE1)).iter(f"{P}snd"))
    (rel,) = [r for r in pkg.get_relationships(SLIDE1) if r.id == snd.get(f"{R}embed")]
    part = rel.resolve_target(SLIDE1)
    assert rel.type.endswith("/audio") and pkg.get_content_type(part) == "audio/x-wav"
    return snd.get("name"), pkg.read_part(part)


def test_a_transition_sound_is_embedded_and_kept() -> None:
    _root, data = _saved(Transition(type="fade", dur=700, sound="chime"))
    assert _sound_part(data) == ("chime", builtin_sound("chime"))
    pres = read_pptx(data)
    trans = pres.slides[0].transition
    assert trans.sound == "chime"
    pres.slides[0].is_dirty = True
    assert _sound_part(write_pptx(pres)) == ("chime", builtin_sound("chime"))
    trans.dur = 300  # rewritten, with the sound the deck already has
    again = write_pptx(pres)
    assert _sound_part(again) == ("chime", builtin_sound("chime"))
    sounds = [n for n in SourcePackage.from_bytes(again).parts() if n.endswith(".wav")]
    assert len(sounds) == 1


def test_a_sound_an_earlier_lectern_only_named_gets_its_file() -> None:
    _root, data = _saved(Transition())
    named = '<p:sndAc><p:stSnd><p:snd name="laser"/></p:stSnd></p:sndAc>'
    old = f'<p:transition spd="med"><p:fade/>{named}</p:transition>'
    pres = read_pptx(_with_transition(data, old))
    pres.slides[0].is_dirty = True
    assert _sound_part(write_pptx(pres)) == ("laser", builtin_sound("laser"))


def test_a_sound_without_a_file_is_left_out() -> None:
    root, _data = _saved(Transition(type="fade", sound="no such sound"))
    assert root.find(f"{P}transition/{P}fade") is not None
    assert root.find(f".//{P}snd") is None


@pytest.mark.parametrize("name", [n for n in TRANSITION_SOUNDS if n])
def test_every_built_in_sound_is_a_wav_file(name: str) -> None:
    with wave.open(io.BytesIO(builtin_sound(name))) as wav:
        assert wav.getnframes() > 1000
        assert any(wav.readframes(2000))
