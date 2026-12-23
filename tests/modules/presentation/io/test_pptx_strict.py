# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A Strict OOXML deck stays Strict in every part Lectern saves (#856)."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.presentation.commands.history import snapshot_presentation
from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.io.pptx_writer import write_pptx
from atboffice.modules.presentation.models.slide import Animation, Transition
from atboffice.vfs import etree as ET
from atboffice.vfs.strict_ooxml import (
    percentages_to_strict,
    percentages_to_transitional,
    to_strict,
    to_transitional,
)

TESTS = Path(__file__).parents[3]
STRICT = TESTS / "fixtures" / "pptx_r3" / "strict_ooxml.pptx"
B4ISO = TESTS / "docs" / "powerpoint" / "pptx" / "openxml-sdk__sldsz-Slide Size-type-b4iso.pptx"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_TRANSITIONAL_NAME = re.compile(rb"http://schemas\.openxmlformats\.org/(?!package/)[^\"']*")


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def _assert_all_strict(parts: dict[str, bytes]) -> None:
    for name, xml in parts.items():
        if name.endswith((".xml", ".rels")):
            assert _TRANSITIONAL_NAME.findall(xml) == [], name


@pytest.mark.parametrize("path", [STRICT, B4ISO], ids=["strict", "b4iso"])
def test_an_untouched_strict_deck_keeps_its_names_and_parts(path: Path) -> None:
    before = _parts(path.read_bytes())
    after = _parts(write_pptx(read_pptx(path)))
    assert set(before) <= set(after)
    _assert_all_strict(after)
    rewritten = {n for n in before if before[n] != after[n]}
    assert rewritten <= {
        "[Content_Types].xml",
        "ppt/presentation.xml",
        "ppt/_rels/presentation.xml.rels",
    }


@pytest.mark.parametrize("path", [STRICT, B4ISO], ids=["strict", "b4iso"])
def test_an_edited_strict_deck_is_strict_throughout(path: Path) -> None:
    pres = read_pptx(path)
    slide = pres.slides[0]
    slide.shapes[0].x += 10
    slide.transition = Transition(type="fade")
    slide.animations = [Animation(id="a", sid=slide.shapes[0].id, eff="fade")]
    slide.notes = "Speaker notes"
    slide.is_modified = True
    pres.add_slide("text")
    # Undo keeps copies of the deck; one of them must still know it is Strict.
    data = write_pptx(snapshot_presentation(pres))
    parts = _parts(data)
    _assert_all_strict(parts)
    assert any(n.startswith("ppt/notesSlides/") for n in parts)
    again = read_pptx(data)
    assert len(again.slides) == len(pres.slides)
    assert again.slides[0].transition.type == "fade"
    assert len(again.slides[0].animations) == 1


def test_strict_percentages_are_read_and_written_back() -> None:
    pres = read_pptx(STRICT)
    source = pres.props["_source_package"]
    master = source.read_part("ppt/slideMasters/slideMaster1.xml")
    assert b'spcPct val="90000"' in master
    pres.slides[0].shapes[0].x += 10
    pres.slides[0].is_modified = True
    saved = _parts(write_pptx(pres))
    assert b'spcPct val="90%"' in saved["ppt/slideMasters/slideMaster1.xml"]


def test_percentages_use_each_vocabularys_unit() -> None:
    strict = (
        f'<c:chart xmlns:c="{C}" xmlns:a="{A}" name="50%"><c:gapWidth val="150%"/>'
        '<a:gs pos="62.5%"/><a:srcRect l="-5%"/><a:off x="5000"/></c:chart>'
    ).encode()
    root = ET.fromstring(percentages_to_transitional(strict))
    assert root.get("name") == "50%"
    assert [dict(e.attrib) for e in root] == [
        {"val": "150"},
        {"pos": "62500"},
        {"l": "-5000"},
        {"x": "5000"},
    ]
    back = ET.fromstring(percentages_to_strict(percentages_to_transitional(strict)))
    assert ET.tostring(back) == ET.tostring(ET.fromstring(strict))


def test_a_vml_relationship_has_no_strict_name() -> None:
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
    assert to_strict(f'"{rel}vmlDrawing"'.encode()) == f'"{rel}vmlDrawing"'.encode()
    image = f'"{rel}image"'.encode()
    assert to_strict(image) == b'"http://purl.oclc.org/ooxml/officeDocument/relationships/image"'
    assert to_transitional(to_strict(image)) == image


def test_a_transitional_deck_is_not_touched() -> None:
    path = B4ISO.with_name("libreoffice__tdf143129.pptx")
    pres = read_pptx(path)
    assert pres.props["_source_package"].strict_original is None
    assert b"purl.oclc.org" not in b"".join(_parts(write_pptx(pres)).values())
