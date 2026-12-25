# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""One ``w:pict`` with several top-level VML shapes: each is an item, none is duplicated."""

from __future__ import annotations

import copy
from typing import Any

import pytest
from lxml import etree

from atboffice.modules.writer.io import read_docx, write_docx
from atboffice.modules.writer.models.document import Paragraph, TextItem
from atboffice.modules.writer.models.drawing import PictureItem, ShapeItem
from atboffice.modules.writer.views import canvas_object_commands as cmds
from tests.modules.writer.test_docx_drawing_edit_roundtrip import NS, _docx, _saved_body
from tests.writer.quire_command_helpers import Quire

_O = "urn:schemas-microsoft-com:office:office"
_V = f"{{{NS['v']}}}"


def _style(left: int) -> str:
    return f"position:absolute;margin-left:{left}pt;margin-top:5pt;width:50pt;height:40pt"


def _group(name: str, left: int) -> str:
    members = "".join(
        f'<v:rect id="{name}m{i}" style="left:{i * 100};top:0;width:90;height:90"/>'
        for i in range(8)
    )
    return (
        f'<v:group id="{name}" style="{_style(left)}" coordsize="1000,1000">{members}'
        f'<w10:wrap type="square"/></v:group>'
    )


def _typed(name: str, left: int, text: str = "") -> str:
    box = (
        f"<v:textbox><w:txbxContent><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:txbxContent>"
        "</v:textbox>"
    )
    return (
        f'<v:shape id="{name}" type="#t202" style="{_style(left)}">{box if text else ""}</v:shape>'
    )


_TYPE = '<v:shapetype id="t202" coordsize="21600,21600"><v:stroke joinstyle="miter"/></v:shapetype>'
GROUPS = f"<w:pict>{_group('g1', 10)}{_group('g2', 100)}{_group('g3', 200)}</w:pict>"
TYPED = f"<w:pict>{_TYPE}{_typed('s1', 10, 'one')}{_typed('s2', 100, 'two')}</w:pict>"
OBJECT = f"""<w:object w:dxaOrig="1440" w:dyaOrig="1440" xmlns:o="{_O}">
<v:rect id="r1" style="width:20pt;height:20pt"/>{_TYPE}
<v:shape id="ole1" type="#t202" style="width:72pt;height:72pt">
<v:imagedata r:id="rIdImg1"/></v:shape>
<o:OLEObject Type="Embed" ProgID="Package" ShapeID="ole1" DrawAspect="Icon" r:id="rIdImg1"/>
</w:object>"""


def _runs(doc: Any) -> list[Any]:
    return doc.main.blocks[0].runs


def _ids(root: Any, tag: str = "*") -> list[str]:
    """The ids of the top-level shapes of every container, in order."""
    return [
        s.get("id")
        for path in (".//w:pict", ".//w:object")
        for pict in root.findall(path, NS)
        for s in pict.findall(f"v:{tag}", NS)
        if s.tag != f"{_V}shapetype"
    ]


def _canon(elem: Any) -> bytes:
    parser = etree.XMLParser(remove_blank_text=True)
    text = etree.tostring(elem, method="c14n", exclusive=True, with_tail=False)
    return etree.tostring(etree.fromstring(text, parser), method="c14n", exclusive=True)


@pytest.mark.parametrize("source", [GROUPS, TYPED, OBJECT], ids=["groups", "typed", "object"])
def test_unedited_container_is_written_unchanged(source: str) -> None:
    data = _docx(source)
    doc = read_docx(data)
    tag = "w:object" if source is OBJECT else "w:pict"
    for _ in range(2):  # and saving what was saved does not grow it either
        found = _saved_body(doc).findall(f".//{tag}", NS)
        assert len(found) == 1
        original = etree.fromstring(
            f"<x {' '.join(f'xmlns:{k}={v!r}' for k, v in NS.items())} "
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"{source}</x>"
        )[0]
        assert _canon(found[0]) == _canon(original)
        doc = read_docx(write_docx(doc))


def test_each_sibling_is_one_item_with_only_its_own_xml() -> None:
    items = _runs(read_docx(_docx(GROUPS)))
    assert [(type(i), i.name, len(i.children)) for i in items] == [
        (ShapeItem, "g1", 8),
        (ShapeItem, "g2", 8),
        (ShapeItem, "g3", 8),
    ]
    for item in items:
        assert _ids(etree.fromstring(f"<x>{item.raw_xml}</x>")) == [item.name]
    assert [i.plain_text() for i in _runs(read_docx(_docx(TYPED)))] == ["one", "two"]


@pytest.mark.parametrize("gone", [0, 1, 2])
def test_deleting_one_sibling_keeps_the_others(gone: int) -> None:
    doc = read_docx(_docx(GROUPS))
    del _runs(doc)[gone]
    left = [n for i, n in enumerate(("g1", "g2", "g3")) if i != gone]
    body = _saved_body(doc)
    assert _ids(body) == left
    assert len(body.findall(".//v:rect", NS)) == 16
    assert [r.name for r in _runs(read_docx(write_docx(doc)))] == left


def test_deleting_a_sibling_keeps_the_shared_shapetype() -> None:
    doc = read_docx(_docx(TYPED))
    # Saved and opened first: the definition must still be with both after that.
    doc = read_docx(write_docx(doc))
    del _runs(doc)[0]
    body = _saved_body(doc)
    assert _ids(body) == ["s2"]
    assert len(body.findall(".//v:shapetype", NS)) == 1


def test_moving_one_sibling_patches_only_that_shape() -> None:
    doc = read_docx(_docx(GROUPS))
    before = {g.get("id"): _canon(g) for g in _saved_body(doc).findall(".//v:group", NS)}
    _runs(doc)[1].float_pr.pos_h.offset = 333.0
    after = {g.get("id"): g for g in _saved_body(doc).findall(".//v:group", NS)}
    assert "margin-left:333pt" in after["g2"].get("style")
    assert _canon(after["g1"]) == before["g1"]
    assert _canon(after["g3"]) == before["g3"]
    again = _runs(read_docx(write_docx(doc)))
    assert [r.float_pr.pos_h.offset for r in again] == pytest.approx([10.0, 333.0, 200.0])


def test_moving_a_sibling_to_another_paragraph() -> None:
    doc = read_docx(_docx(TYPED))
    doc.main.blocks.append(Paragraph(runs=[_runs(doc).pop(0)]))
    body = _saved_body(doc)
    paragraphs = body.findall("w:body/w:p", NS)
    assert [_ids(p) for p in paragraphs] == [["s2"], ["s1"]]
    # Apart, each container defines the type its shape uses.
    assert [len(p.findall(".//v:shapetype", NS)) for p in paragraphs] == [1, 1]


def test_siblings_keep_the_order_and_text_put_between_them() -> None:
    doc = read_docx(_docx(TYPED))
    _runs(doc).reverse()
    assert _ids(_saved_body(doc)) == ["s2", "s1"]
    _runs(doc).insert(1, TextItem(text="between"))
    runs = _saved_body(doc).findall("w:body/w:p/w:r", NS)
    assert [_ids(r) for r in runs] == [["s2"], [], ["s1"]]


def test_pasted_copy_of_a_sibling_is_written_once() -> None:
    doc = read_docx(_docx(TYPED))
    _runs(doc).append(copy.deepcopy(_runs(doc)[0]))
    assert _ids(_saved_body(doc)) == ["s1", "s2", "s1"]


def test_text_edit_changes_only_its_own_shape() -> None:
    doc = read_docx(_docx(TYPED))
    item = _runs(doc)[1]
    item.story.blocks[0].runs[0].text = "changed"
    item._story_edited = True
    texts = [t.text for t in _saved_body(doc).findall(".//v:shape//w:t", NS)]
    assert texts == ["one", "changed"]


def test_commands_change_only_their_own_shape_and_undo_restores_the_container() -> None:
    quire = Quire(doc=read_docx(_docx(TYPED)))
    quire.ok("quire.object.set_size", objects=[1], width=99.0, height=88.0)
    styles = [s.get("style") for s in _saved_body(quire.doc).findall(".//v:shape", NS)]
    assert ["width:99pt" in s for s in styles] == [False, True]
    quire.undo()

    quire.ok("quire.object.style", objects=[0], fill="#00FF00")
    body = _saved_body(quire.doc)
    fills = [(s.get("id"), s.get("fillcolor")) for s in body.findall(".//v:shape", NS)]
    assert fills == [("s1", "#00FF00"), ("s2", None)]
    quire.undo()
    body = _saved_body(quire.doc)
    assert len(body.findall(".//w:pict", NS)) == 1
    assert _ids(body) == ["s1", "s2"]


def test_embedded_file_stays_with_its_own_shape() -> None:
    doc = read_docx(_docx(OBJECT))
    rect, picture = _runs(doc)
    assert "OLEObject" not in rect.raw_xml and "OLEObject" in picture.raw_xml
    assert isinstance(picture, PictureItem) and not isinstance(picture, ShapeItem)
    ole = f".//{{{_O}}}OLEObject"

    cmds._clear_stale_raw_xml(rect)  # saved from the model from now on
    body = _saved_body(doc)
    assert _ids(body) == ["ole1"] and len(body.findall(ole)) == 1
    assert len(body.findall(".//w:drawing", NS)) == 1

    _runs(doc).remove(rect)
    assert len(_saved_body(doc).findall(ole)) == 1
    doc = read_docx(_docx(OBJECT))
    del _runs(doc)[1]
    body = _saved_body(doc)
    assert _ids(body) == ["r1"] and not body.findall(ole)


def test_shape_inside_a_picture_shape_is_not_read_again() -> None:
    inner = (
        f'<w:pict><v:shape id="in" style="{_style(1)}"><v:imagedata r:id="rIdImg1"/>'
        "</v:shape></w:pict>"
    )
    outer = (
        f'<w:pict><v:rect id="out" style="{_style(9)}"><v:textbox><w:txbxContent><w:p><w:r>'
        f"{inner}</w:r></w:p></w:txbxContent></v:textbox></v:rect></w:pict>"
    )
    body = _saved_body(read_docx(_docx(outer)))
    assert _ids(body) == ["out", "in"]


_MC = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'


@pytest.mark.parametrize("branch", ["Choice", "Fallback"])
def test_siblings_in_alternate_content_are_not_duplicated(branch: str) -> None:
    other = "<mc:Fallback><w:pict><v:oval id='old'/></w:pict></mc:Fallback>"
    requires = ' Requires="v"' if branch == "Choice" else ""
    source = (
        f"<mc:AlternateContent {_MC}><mc:{branch}{requires}>{GROUPS}</mc:{branch}>"
        f"{other if branch == 'Choice' else ''}</mc:AlternateContent>"
    )
    doc = read_docx(_docx(source))
    body = _saved_body(doc)
    assert sorted(_ids(body, "group")) == ["g1", "g2", "g3"]
    assert len(body.findall(".//v:oval", NS)) == (branch == "Choice")
    assert [r.name for r in _runs(read_docx(write_docx(doc)))] == ["g1", "g2", "g3"]
    del _runs(doc)[1]
    assert _ids(_saved_body(doc), "group") == ["g1", "g3"]
