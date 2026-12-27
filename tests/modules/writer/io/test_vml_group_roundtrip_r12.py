# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A VML group is one object, and is saved as one (#1133)."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph
from atboffice.modules.writer.models.drawing import PictureItem, ShapeItem
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).parents[3] / "docs/word/craft"
FIXTURE = CRAFT / "libreoffice__236afccd51d8__groupshape-child-rotation.docx"
V = "{urn:schemas-microsoft-com:vml}"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c63f8cfc0000003010100c9fe92ef0000000049454e44ae426082"
)


def _objects(doc: Document) -> list[Any]:
    paras = [b for b in doc.main.blocks if isinstance(b, Paragraph)]
    return [r for p in paras for r in p.runs if isinstance(r, ShapeItem | PictureItem)]


def _body(path: Path) -> Any:
    with zipfile.ZipFile(path) as zf:
        return ET.fromstring(zf.read("word/document.xml"))


def _rewrite(path: Path, source: Path, change: Any, extra: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(path, "w") as out:
        for name in src.namelist():
            out.writestr(name, change(name, src.read(name)))
        for name, data in extra.items():
            out.writestr(name, data)
    return path


def test_the_group_is_the_only_object() -> None:
    (group,) = _objects(read_docx(FIXTURE))
    assert group.name == "_x0000_s1026"
    assert [c.item.name for c in group.children] == [
        "_x0000_s1028",
        "_x0000_s1036",
        "_x0000_s1047",
        "_x0000_s1049",
        "_x0000_s1034",
        "_x0000_s1042",
    ]
    assert (group.width, group.height) == pytest.approx((342.0, 180.65))
    assert all(c.item.width <= group.width for c in group.children)


def test_a_save_keeps_one_group(tmp_path: Path) -> None:
    out = tmp_path / "out.docx"
    write_docx(read_docx(FIXTURE), out)
    before, after = _body(FIXTURE), _body(out)
    for tag in ("group", "shape", "rect", "shapetype"):
        assert [e.get("id") for e in after.iter(V + tag)] == [
            e.get("id") for e in before.iter(V + tag)
        ]
    assert len(list(after.iter(V + "group"))) == 1
    assert len(list(after.iter(V + "shape"))) == 2
    text = ET.tostring(after, encoding="unicode")
    assert "1650pt" not in text and "5073.75pt" not in text
    with zipfile.ZipFile(FIXTURE) as a, zipfile.ZipFile(out) as b:
        assert set(a.namelist()) <= set(b.namelist())
    assert len(_objects(read_docx(out))) == 1


def test_a_picture_in_a_group_stays_in_its_place(tmp_path: Path) -> None:
    picture = (
        f'<v:shape id="pic" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:r="{R_NS}" '
        'style="position:absolute;left:2785;top:-605;width:3257;height:1734">'
        '<v:imagedata r:id="rIdPic"/></v:shape>'
    )

    def change(name: str, data: bytes) -> bytes:
        if name == "word/document.xml":
            return data.replace(b"</v:group>", picture.encode() + b"</v:group>")
        if name == "word/_rels/document.xml.rels":
            rel = f'<Relationship Id="rIdPic" Type="{R_NS}/image" Target="media/p.png"/>'
            return data.replace(b"</Relationships>", rel.encode() + b"</Relationships>")
        if name == "[Content_Types].xml":
            kind = b'<Default Extension="png" ContentType="image/png"/></Types>'
            return data.replace(b"</Types>", kind)
        return data

    path = _rewrite(tmp_path / "pic.docx", FIXTURE, change, {"word/media/p.png": PNG})
    (group,) = _objects(read_docx(path))
    child = group.children[-1]
    assert child.item.image_part == "word/media/p.png"
    assert (child.x, child.y) == pytest.approx((0.0, 0.0))
    assert (child.item.width, child.item.height) == pytest.approx((171.0, 90.325), abs=0.1)


def test_shapes_beside_each_other_are_all_read(tmp_path: Path) -> None:
    more = b'</v:group><v:rect id="beside" style="width:20pt;height:10pt"/>'

    def change(name: str, data: bytes) -> bytes:
        return data.replace(b"</v:group>", more) if name == "word/document.xml" else data

    path = _rewrite(tmp_path / "two.docx", FIXTURE, change, {})
    doc = read_docx(path)
    assert [o.name for o in _objects(doc)] == ["_x0000_s1026", "beside"]
    out = tmp_path / "out.docx"
    write_docx(doc, out)
    ids = [e.get("id") for e in _body(out).iter() if str(e.tag).startswith(V) and e.get("id")]
    shapes = [i for i in ids if i and not i.startswith("_x0000_t")]
    assert len(shapes) == len(set(shapes)) == 8
    assert [o.name for o in _objects(read_docx(out))] == ["_x0000_s1026", "beside"]
