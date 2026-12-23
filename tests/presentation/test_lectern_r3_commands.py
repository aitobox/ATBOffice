# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Transition sound, effect options, objects and equations through the command bus (#862)."""

from __future__ import annotations

from pathlib import Path

import pytest

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.animation_directions import (
    EFFECT_DIRECTIONS,
    direction_of,
    subtype_of,
)
from atboffice.modules.presentation.models.shape import Shape
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import SourcePackage
from tests.presentation.lectern_command_helpers import Lectern

SLIDE1 = "ppt/slides/slide1.xml"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
DOCX = Path(__file__).parents[1] / "fixtures" / "docs" / "linecases.docx"
QUADRATIC = "x=(-b±√(b^2-4ac))/(2a)"


def _slide1(data: bytes) -> ET.ElementType:
    return ET.fromstring(SourcePackage.from_bytes(data).read_part(SLIDE1))


@pytest.fixture
def deck(qapp) -> Lectern:
    return Lectern()


def test_a_transition_takes_a_sound_in_one_step(deck: Lectern) -> None:
    deck.ok("lectern.transition.set", type="fade", sound="chime", after=2.5, duration_ms=700)
    trans = deck.pres.slides[0].transition
    assert (trans.sound, trans.after, trans.dur) == ("chime", 2.5, 700)
    assert deck.steps == 1
    deck.undo()
    assert deck.pres.slides[0].transition.sound == ""
    assert deck.error("lectern.transition.set", sound="nonsense") == "invalid_params"
    assert deck.error("lectern.transition.set", duration_ms=-1) == "invalid_params"


@pytest.mark.parametrize(
    ("eff", "direction", "code"),
    [("flyIn", "b", 4), ("flyIn", "l", 8), ("wipe", "t", 1), ("split", "vertIn", 21)],
)
def test_directions_are_saved_with_powerpoints_codes(deck: Lectern, eff, direction, code) -> None:
    shape = deck.ok("lectern.shape.insert", slide=0)["shape_id"]
    deck.ok("lectern.animation.add", slide=0, shape_id=shape, eff=eff, dir=direction)
    data = write_pptx(deck.pres)
    (effect,) = [e for e in _slide1(data).iter(f"{P}cTn") if e.get("presetID")]
    assert effect.get("presetSubtype") == str(code)
    assert read_pptx(data).slides[0].animations[0].dir == direction


def test_every_direction_has_its_own_code() -> None:
    for effect, directions in EFFECT_DIRECTIONS.items():
        for key, _name, code in directions:
            assert (subtype_of(key), direction_of(effect, code)) == (code, key)


@pytest.mark.parametrize(("eff", "default"), [("spin", 360.0), ("growShrink", 150.0)])
def test_an_emphasis_keeps_its_amount(deck: Lectern, eff: str, default: float) -> None:
    shape = deck.ok("lectern.shape.insert", slide=0)["shape_id"]
    anim = deck.ok("lectern.animation.add", slide=0, shape_id=shape, cls="emph", eff=eff)
    ref = {"slide": 0, "animation_id": anim["animation_id"]}
    assert deck.pres.slides[0].animations[0].amount == default
    deck.ok("lectern.animation.update", **ref, values={"amount": 90.0, "delay": 250})
    again = read_pptx(write_pptx(deck.pres)).slides[0].animations[0]
    assert (again.eff, again.amount, again.delay) == (eff, 90.0, 250)
    code = deck.error("lectern.animation.update", **ref, values={"amount": 0})
    assert code == "invalid_params"


def _object(shapes: list[Shape]) -> Shape:
    (shape,) = [s for s in shapes if s.ole]
    return shape


def test_an_embedded_object_carries_its_file(deck: Lectern) -> None:
    deck.ok("lectern.object.insert", slide=0, path=str(DOCX))
    assert deck.steps == 1
    data = write_pptx(deck.pres)
    ole = next(_slide1(data).iter(f"{P}oleObj"))
    assert ole.get("progId") == "Word.Document.12"
    assert [c.tag for c in ole] == [f"{P}embed", f"{P}pic"]

    pres = read_pptx(data)
    shape = _object(pres.slides[0].shapes)
    assert shape.type == "image" and shape.ole["label"] == DOCX.name
    shape.x += 20  # moved, so its slide is written again
    pkg = SourcePackage.from_bytes(write_pptx(pres))
    again = _object(read_pptx(write_pptx(pres)).slides[0].shapes)
    assert again.x == pytest.approx(shape.x, abs=0.1)
    assert pkg.read_part(again.ole["key"]) == DOCX.read_bytes()
    assert len([p for p in pkg.parts() if p.startswith("ppt/embeddings/")]) == 1

    deck.undo()
    assert not any(s.ole for s in deck.pres.slides[0].shapes)


def test_a_linked_object_stays_in_its_file(deck: Lectern) -> None:
    deck.ok("lectern.object.insert", slide=0, path=str(DOCX), link=True)
    data = write_pptx(deck.pres)
    pkg = SourcePackage.from_bytes(data)
    (rel,) = [r for r in pkg.get_relationships(SLIDE1) if r.type.endswith("/oleObject")]
    assert rel.is_external and rel.target == DOCX.resolve().as_uri()
    assert not [p for p in pkg.parts() if p.startswith("ppt/embeddings/")]
    assert _object(read_pptx(data).slides[0].shapes).ole["link"] == rel.target


def test_an_object_must_be_an_office_document_that_exists(deck: Lectern, tmp_path) -> None:
    other = tmp_path / "notes.txt"
    other.write_text("x", encoding="utf-8")
    for path in (other, tmp_path / "missing.docx"):
        assert deck.error("lectern.object.insert", slide=0, path=str(path)) == "invalid_params"
    assert deck.steps == 0 and not any(s.ole for s in deck.pres.slides[0].shapes)


def test_an_equation_is_saved_as_a_formula_with_plain_text_beside_it(deck: Lectern) -> None:
    deck.ok("lectern.equation.insert", slide=0, text=QUADRATIC)
    data = write_pptx(deck.pres)
    root = _slide1(data)
    choice, fallback = root.find(f".//{MC}AlternateContent")
    assert choice.get("Requires") == "a14" and choice.nsmap["a14"]
    assert choice.find(f".//{M}f/{M}num//{M}rad") is not None
    assert fallback.find(f".//{M}oMath") is None
    assert QUADRATIC in "".join(fallback.itertext())

    pres = read_pptx(data)
    (run,) = pres.slides[0].shapes[-1].text.paragraphs[0].runs
    assert run.text == QUADRATIC and run.equation is not None
    pres.slides[0].shapes[-1].x += 10
    assert _slide1(write_pptx(pres)).find(f".//{M}f") is not None

    run.text = "x = 1"  # typed over: the old formula must not come back
    assert run.equation is None
    assert _slide1(write_pptx(pres)).find(f".//{M}oMath") is None


def test_a_copied_equation_is_still_one(deck: Lectern) -> None:
    deck.ok("lectern.equation.insert", slide=0, text="a/b")
    copy = Shape.from_dict(deck.pres.slides[0].shapes[-1].to_dict())
    assert copy.text.paragraphs[0].runs[0].equation is not None


def test_an_empty_equation_is_refused(deck: Lectern) -> None:
    assert deck.error("lectern.equation.insert", slide=0, text="  ") == "invalid_params"
