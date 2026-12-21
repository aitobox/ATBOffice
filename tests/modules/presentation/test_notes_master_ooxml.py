# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #722: notes master parts that PowerPoint 2010 opens without a COM error.

PowerPoint 2010 refuses a deck whose synthesized ``notesMaster1.xml`` shares
``theme1.xml`` with the slide master, and it validates the ``CT_Presentation``
child order. Picture shapes whose media is a ``data:`` URI must keep their bytes.
"""

from __future__ import annotations

import base64
import io
import zipfile

from atboffice.modules.presentation.io import read_pptx, write_pptx
from atboffice.modules.presentation.io.data_uri import decode_data_uri, image_content_type
from atboffice.modules.presentation.models.presentation import (
    HandoutMasterSettings,
    Presentation,
)
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.slide import Slide
from atboffice.vfs import etree as ET

NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"

_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def _theme_target(zf: zipfile.ZipFile, rels_part: str) -> str:
    root = ET.fromstring(zf.read(rels_part))
    targets = [r.get("Target") for r in root if (r.get("Type") or "").endswith("/theme")]
    assert len(targets) == 1, targets
    return targets[0]


def _child_order(zf: zipfile.ZipFile) -> list[str]:
    root = ET.fromstring(zf.read("ppt/presentation.xml"))
    return [child.tag.split("}", 1)[-1] for child in root]


def _assert_ct_presentation_order(names: list[str]) -> None:
    expected = [
        "sldMasterIdLst",
        "notesMasterIdLst",
        "handoutMasterIdLst",
        "sldIdLst",
        "sldSz",
        "notesSz",
    ]
    present = [n for n in names if n in expected]
    assert present == [n for n in expected if n in present], names


def _notes_deck() -> Presentation:
    pres = Presentation()
    pres.slides = [Slide(id="s1", notes="Speaker notes")]
    return pres


def test_scratch_notes_master_gets_its_own_theme(tmp_path) -> None:
    target = tmp_path / "notes.pptx"
    write_pptx(_notes_deck(), target)
    with zipfile.ZipFile(target) as zf:
        nm_theme = _theme_target(zf, "ppt/notesMasters/_rels/notesMaster1.xml.rels")
        sm_theme = _theme_target(zf, "ppt/slideMasters/_rels/slideMaster1.xml.rels")
        assert nm_theme != sm_theme
        assert f"ppt/theme/{nm_theme.rsplit('/', 1)[-1]}" in zf.namelist()
        ct = zf.read("[Content_Types].xml").decode()
        assert "/ppt/theme/theme2.xml" in ct
        _assert_ct_presentation_order(_child_order(zf))


def test_scratch_handout_master_gets_its_own_theme(tmp_path) -> None:
    pres = _notes_deck()
    pres.handout_master = HandoutMasterSettings(slides_per_page=3)
    target = tmp_path / "handout.pptx"
    write_pptx(pres, target)
    with zipfile.ZipFile(target) as zf:
        themes = {
            _theme_target(zf, "ppt/slideMasters/_rels/slideMaster1.xml.rels"),
            _theme_target(zf, "ppt/notesMasters/_rels/notesMaster1.xml.rels"),
            _theme_target(zf, "ppt/handoutMasters/_rels/handoutMaster1.xml.rels"),
        }
        assert len(themes) == 3
        names = _child_order(zf)
        assert "handoutMasterIdLst" in names
        _assert_ct_presentation_order(names)


def test_lossless_added_notes_master_order_and_theme(tmp_path) -> None:
    """A deck saved without notes, reopened, given notes and saved again."""
    first = tmp_path / "plain.pptx"
    pres = Presentation()
    pres.slides = [Slide(id="s1")]
    write_pptx(pres, first)
    with zipfile.ZipFile(first) as zf:
        assert not any(n.startswith("ppt/notesMasters/") for n in zf.namelist())

    reopened = read_pptx(first)
    reopened.slides[0].notes = "Added later"
    second = tmp_path / "edited.pptx"
    write_pptx(reopened, second)
    with zipfile.ZipFile(second) as zf:
        names = _child_order(zf)
        assert "notesMasterIdLst" in names
        _assert_ct_presentation_order(names)
        nm_theme = _theme_target(zf, "ppt/notesMasters/_rels/notesMaster1.xml.rels")
        sm_theme = _theme_target(zf, "ppt/slideMasters/_rels/slideMaster1.xml.rels")
        assert nm_theme != sm_theme
        theme_part = f"ppt/theme/{nm_theme.rsplit('/', 1)[-1]}"
        assert theme_part in zf.namelist()
        assert zf.read(theme_part)

    # And the result reads back with the notes intact.
    assert read_pptx(second).slides[0].notes.strip() == "Added later"


def test_data_uri_image_bytes_are_written(tmp_path) -> None:
    uri = "data:image/png;base64," + base64.b64encode(_PNG).decode("ascii")
    pres = Presentation()
    pres.slides = [
        Slide(id="s1", shapes=[Shape(id="p1", type="image", x=10, y=10, w=50, h=50, media=uri)])
    ]
    target = tmp_path / "img.pptx"
    write_pptx(pres, target)
    with zipfile.ZipFile(target) as zf:
        media = [n for n in zf.namelist() if n.startswith("ppt/media/")]
        assert media == ["ppt/media/image1.png"]
        assert zf.read(media[0]) == _PNG


def test_decode_data_uri_variants() -> None:
    assert decode_data_uri("data:image/jpeg;base64,AAEC") == (b"\x00\x01\x02", "jpeg")
    assert decode_data_uri("data:image/svg+xml,%3Csvg%2F%3E") == (b"<svg/>", "svg")
    assert decode_data_uri("/tmp/a.png") is None
    assert decode_data_uri("data:image/png;base64,***") is None
    assert image_content_type("svg") == "image/svg+xml"
    assert image_content_type("png") == "image/png"


def test_written_deck_has_no_empty_parts(tmp_path) -> None:
    buf = io.BytesIO()
    target = tmp_path / "notes.pptx"
    write_pptx(_notes_deck(), target)
    buf.write(target.read_bytes())
    with zipfile.ZipFile(buf) as zf:
        empty = [i.filename for i in zf.infolist() if i.file_size == 0]
        assert empty == []
