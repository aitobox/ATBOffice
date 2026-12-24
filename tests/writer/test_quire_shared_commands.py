# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Quire's hyperlink, object and table commands shared with the other editors."""

from __future__ import annotations

import io
import zipfile

import pytest

from atboffice.drawing.dml import DmlFill
from atboffice.drawing.object_styles import arrows_of, dash_of
from atboffice.drawing.shape_style import DmlLine
from atboffice.modules.writer.commands.links import link_at
from atboffice.modules.writer.commands.objects import anchored_objects
from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Table, plain_text
from atboffice.modules.writer.models.drawing import FloatProperties, PositionH, ShapeItem
from atboffice.modules.writer.models.position import DocPos
from tests.writer.quire_command_helpers import Quire, make_document


def _range(start: int, end: int, para: int = 0) -> dict:
    return {"start": [para, start], "end": [para, end]}


def _link(quire: Quire, offset: int):
    paragraph = quire.doc.main.blocks[0]
    return link_at(quire.doc, DocPos(paragraph.id, offset))


def _reopened(quire: Quire) -> Quire:
    return Quire(doc=read_docx(write_docx(quire.doc)))


# -- hyperlinks ------------------------------------------------------------------------


def test_a_link_goes_on_existing_text_and_survives_the_file():
    quire = Quire("see the manual now")
    quire.ok(
        "quire.hyperlink.set", target="https://example.com", range=_range(8, 14), tooltip="Tip"
    )
    assert quire.texts() == ["see the manual now"]
    again = _reopened(quire)
    found = _link(again, 9)
    assert found is not None and found.text == "manual"
    assert found.link["url"].rstrip("/") == "https://example.com"
    assert found.link["tooltip"] == "Tip"
    assert _link(again, 3) is None and _link(again, 14) is None
    quire.undo()
    assert _link(quire, 9) is None


def test_a_caret_in_a_link_edits_the_whole_link():
    quire = _reopened_with_link()
    quire.ok("quire.hyperlink.set", target="https://b.example", text="guide", range=_range(10, 10))
    assert quire.texts() == ["see the guide now"]
    again = _reopened(quire)
    assert _link(again, 9).link["url"].rstrip("/") == "https://b.example"
    assert _link(again, 9).text == "guide"


def test_removing_a_link_keeps_the_text_and_drops_its_look():
    quire = _reopened_with_link()
    quire.ok("quire.hyperlink.remove", range=_range(10, 10))
    again = _reopened(quire)
    assert again.texts() == ["see the manual now"]
    assert _link(again, 9) is None
    looks = {(r.r_pr.color, r.r_pr.u) for r in again.doc.main.blocks[0].runs}
    assert looks == {("auto", "none")}


def _reopened_with_link() -> Quire:
    quire = Quire("see the manual now")
    quire.ok("quire.hyperlink.set", target="https://example.com", range=_range(8, 14))
    return _reopened(quire)


def test_link_commands_refuse_what_they_cannot_do():
    quire = Quire("one", "two")
    assert quire.error("quire.hyperlink.set", target=" ", range=_range(0, 3))
    assert quire.error("quire.hyperlink.set", target="https://x.example", range=_range(1, 1))
    assert quire.error("quire.hyperlink.remove", range=_range(1, 1))
    both = {"start": [0, 0], "end": [1, 3]}
    assert quire.error("quire.hyperlink.set", target="https://x.example", text="t", range=both)
    quire.ok("quire.hyperlink.set", target="https://x.example", range=both)
    assert all(link_at(quire.doc, DocPos(p.id, 0)) for p in quire.doc.main.blocks)


# -- objects ---------------------------------------------------------------------------


def _with_shapes(count: int = 1) -> Quire:
    doc = make_document("text")
    for i in range(count):
        doc.main.blocks[0].runs.append(
            ShapeItem(
                id=i + 1,
                name=f"box{i}",
                width=80.0,
                height=40.0,
                fill=DmlFill(kind="solid", color="#4472C4"),
                line=DmlLine(visible=True, color="#112233", width=1.0),
                float_pr=FloatProperties(pos_h=PositionH(offset=20.0 * i), z_index=i + 1),
            )
        )
    return Quire(doc=doc)


def _shapes(quire: Quire) -> list[ShapeItem]:
    return [item for _p, item in anchored_objects(quire.doc)]


@pytest.mark.parametrize("reopen", [False, True])
def test_turning_and_flipping_survives_the_file(reopen):
    quire = _with_shapes()
    if reopen:  # a shape read from a file is patched in place, a new one is written
        quire = _reopened(quire)
    quire.ok("quire.object.turn", objects=[0], by=90)
    quire.ok("quire.object.turn", objects=[0], flip="vertical")
    now, (saved,) = _shapes(quire)[0], _shapes(_reopened(quire))
    assert now.rotation and saved.rotation == pytest.approx(now.rotation)
    assert (saved.flip_h, saved.flip_v) == (now.flip_h, now.flip_v) == (False, True)


@pytest.mark.parametrize("dash", ["sysDot", "sysDash", "dash", "lgDashDotDot"])
@pytest.mark.parametrize("reopen", [False, True])
def test_every_dash_of_the_outline_menu_survives_the_file(dash, reopen):
    quire = _with_shapes()
    if reopen:
        quire = _reopened(quire)
    quire.ok("quire.object.style", objects=[0], line_dash=dash)
    assert dash_of(_shapes(_reopened(quire))[0].line.dash) == dash


@pytest.mark.parametrize("arrows", ["end", "both", "stealth", "none"])
@pytest.mark.parametrize("reopen", [False, True])
def test_arrowheads_survive_the_file(arrows, reopen):
    quire = _with_shapes()
    _shapes(quire)[0].geometry = "line"
    _shapes(quire)[0].line.head = {"type": "oval", "w": "lg", "len": "lg"}
    if reopen:
        quire = _reopened(quire)
    quire.ok("quire.object.style", objects=[0], arrows=arrows)
    line = _shapes(_reopened(quire))[0].line
    assert arrows_of(line.head, line.tail) == arrows
    quire.undo()
    assert arrows_of(_shapes(quire)[0].line.head, _shapes(quire)[0].line.tail) != arrows


def test_only_the_lines_among_the_objects_get_arrowheads():
    quire = _with_shapes(2)
    assert quire.error("quire.object.style", objects=[0, 1], arrows="end")
    _shapes(quire)[1].geometry = "straightConnector1"
    _shapes(quire)[0].line.visible = False
    quire.ok("quire.object.style", objects=[0, 1], arrows="end")
    box, line = _shapes(quire)
    assert box.line.tail is None and not box.line.visible
    assert line.line.tail["type"] == "triangle"


def test_taking_the_shadow_away_keeps_the_glow():
    quire = _with_shapes()
    glow = {"rad": 5.0, "color": "#FF0000", "alpha": 0.5}
    _shapes(quire)[0].raw_data = {"shadow": {"blur": 3.0}, "glow": dict(glow)}
    quire.ok("quire.object.style", objects=[0], effect="no_shadow")
    raw = _shapes(quire)[0].raw_data
    assert "shadow" not in raw and raw["glow"] == glow


def test_dash_and_arrows_of_a_vml_line_are_read_and_patched():
    stroke = '<v:stroke dashstyle="1 1" startarrow="oval" endarrow="block" endarrowwidth="wide"/>'
    quire = Quire(doc=read_docx(_vml_line(stroke)))
    (item,) = _shapes(quire)
    assert item.line.dash == "sysDot" and item.line.head["type"] == "oval"
    assert item.line.tail == {"type": "triangle", "w": "lg", "len": "med"}
    quire.ok("quire.object.style", objects=[0], arrows="stealth", line_dash="lgDash")
    data = write_docx(quire.doc)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode()
    assert "startarrow" not in xml and "endarrowwidth" not in xml
    assert 'endarrow="classic"' in xml and 'dashstyle="longdash"' in xml
    (saved,) = _shapes(Quire(doc=read_docx(data)))
    assert saved.line.dash == "lgDash" and arrows_of(saved.line.head, saved.line.tail) == "stealth"


def _vml_line(stroke: str) -> bytes:
    """A document with one ``v:line`` that has ``stroke``."""
    line = (
        '<w:r><w:pict xmlns:v="urn:schemas-microsoft-com:vml"><v:line id="ln" '
        'style="position:absolute" from="10pt,20pt" to="110pt,60pt" strokeweight="2pt">'
        f"{stroke}</v:line></w:pict></w:r>"
    )
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(write_docx(make_document("text")))) as old,
        zipfile.ZipFile(out, "w") as new,
    ):
        for name in old.namelist():
            data = old.read(name)
            if name == "word/document.xml":
                data = data.decode().replace("</w:p>", f"{line}</w:p>", 1).encode()
            new.writestr(name, data)
    return out.getvalue()


def test_reorder_moves_one_step_or_all_the_way():
    quire = _with_shapes(3)

    def order() -> list[int]:
        """The boxes from back to front."""
        front = sorted(_shapes(quire), key=lambda shape: shape.float_pr.z_index)
        return [int(shape.name[-1]) for shape in front]

    assert order() == [0, 1, 2]
    quire.ok("quire.object.reorder", objects=[0], where="forward")
    assert order() == [1, 0, 2]
    quire.ok("quire.object.reorder", objects=[2], where="back")
    assert order() == [2, 1, 0]
    quire.undo()
    assert order() == [1, 0, 2]


# -- tables ----------------------------------------------------------------------------


def test_deleting_a_table_keeps_the_text_around_it():
    quire = Quire("before", "after")
    quire.ok("quire.table.insert", rows=2, cols=2, range=_range(0, 0))
    assert any(isinstance(b, Table) for b in quire.doc.main.blocks)
    quire.ok("quire.table.delete", table=0)
    assert not any(isinstance(b, Table) for b in quire.doc.main.blocks)
    assert [t for t in quire.texts() if t] == ["before", "after"]
    quire.undo()
    assert any(isinstance(b, Table) for b in quire.doc.main.blocks)
    assert plain_text(quire.doc.main.blocks[0]) == "before"
