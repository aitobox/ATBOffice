# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Text moved with Track Changes on is saved as a move, never as half of one."""

from __future__ import annotations

import copy
import io
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.layout.pagination import paginate_document
from atboffice.modules.writer.models.document import MoveRangeItem, TextItem, plain_text, reindex
from atboffice.modules.writer.models.revision import (
    accept_all_revisions,
    list_revisions,
    reject_all_revisions,
    resolve_revision,
)
from atboffice.vfs import etree as ET

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "docs/word/craft/libreoffice__f4333eb00714__tdf149711.docx"
)
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
RANGES = ("moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd")
CHANGES = ("moveFrom", "moveTo", "ins", "del")


def _root(data: bytes) -> ET.Element:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return ET.fromstring(z.read("word/document.xml"))


def _with_body(change) -> bytes:
    """The fixture with its document part changed by ``change(xml) -> xml``."""
    out = io.BytesIO()
    with zipfile.ZipFile(FIXTURE) as src, zipfile.ZipFile(out, "w") as dst:
        for name in src.namelist():
            data = src.read(name)
            if name == "word/document.xml":
                new = change(data.decode())
                assert new != data.decode()
                data = new.encode()
            dst.writestr(name, data)
    return out.getvalue()


def _outline(root: ET.Element) -> list[tuple[str, str, str]]:
    """Moves and range marks in order: element, its parent, and author, date and name."""
    return [
        (
            ET.QName(el).localname,
            ET.QName(el.getparent()).localname,
            "|".join(el.get(f"{W}{a}", "") for a in ("author", "date", "name")),
        )
        for el in root.iter(*(f"{W}{t}" for t in (*RANGES, "moveFrom", "moveTo")))
    ]


def _count(root: ET.Element) -> dict[str, int]:
    names = (*RANGES, *CHANGES)
    return {t: n for t in names if (n := sum(1 for _ in root.iter(f"{W}{t}")))}


def _ids(root: ET.Element, tag: str) -> list[str]:
    return [el.get(f"{W}id") for el in root.iter(f"{W}{tag}")]


def test_a_move_keeps_its_place_through_two_saves():
    source = FIXTURE.read_bytes()
    once = write_docx(read_docx(source))
    twice = write_docx(read_docx(once))
    for data in (once, twice):
        root = _root(data)
        assert _outline(root) == _outline(_root(source))
        assert not list(root.iter(f"{W}delText", f"{W}ins", f"{W}del"))
        for side in ("moveFrom", "moveTo"):
            assert _ids(root, f"{side}RangeStart") == _ids(root, f"{side}RangeEnd")
        ids = [i for t in ("moveFrom", "moveTo", RANGES[0], RANGES[2]) for i in _ids(root, t)]
        assert len(ids) == len(set(ids))


def test_a_moved_document_is_laid_out(qapp):
    doc = read_docx(FIXTURE.read_bytes())
    assert any(isinstance(r, MoveRangeItem) for b in doc.main.blocks for r in b.runs)
    assert paginate_document(doc).pages


@pytest.mark.parametrize("accept", [True, False])
def test_resolving_all_moves_leaves_no_marks(accept):
    doc = read_docx(FIXTURE.read_bytes())
    (accept_all_revisions if accept else reject_all_revisions)(doc)
    assert not any(isinstance(r, MoveRangeItem) for p in doc.main.paras for r in p.runs)
    assert _count(_root(write_docx(doc))) == {}
    items = [plain_text(p)[:6] for p in doc.main.paras if plain_text(p)]
    order = ["Item 1", "Item 3", "Item 2", "Item 4"] if accept else sorted(items)
    assert items == order and len(items) == 4


@pytest.mark.parametrize(
    ("side", "left"), [("moveTo", {"del": 2}), ("moveFrom", {"ins": 2})], ids=["to", "from"]
)
def test_the_other_side_of_a_resolved_move_is_a_plain_change(side, left):
    doc = read_docx(FIXTURE.read_bytes())
    kinds = ("ins", "mins") if side == "moveTo" else ("del", "mdel")
    for rev in [r for r in reversed(list_revisions(doc)) if r.type in kinds]:
        resolve_revision(doc, rev, accept=True)
    marks = [r for p in doc.main.paras for r in p.runs if isinstance(r, MoveRangeItem)]
    assert len(marks) == 2 and all(m.side != side for m in marks)
    root = _root(write_docx(doc))
    assert _count(root) == left
    if left == {"del": 2}:
        deleted = "".join(el.text for el in root.iter(f"{W}delText"))
        assert deleted == "Item 2 is a sentence."
        assert not [t for d in root.iter(f"{W}del") for t in d.iter(f"{W}t")]


def test_moves_without_a_range_or_a_partner_are_saved_as_plain_changes():
    cases = {
        "no range": lambda x: x.replace('<w:moveFromRangeEnd w:id="1"/>', ""),
        "other name": lambda x: x.replace("move108082269", "elsewhere", 1),
    }
    for change in cases.values():
        root = _root(write_docx(read_docx(_with_body(change))))
        assert _count(root) == {"ins": 2, "del": 2}


def test_a_copy_of_the_moved_text_is_an_insertion():
    doc = read_docx(FIXTURE.read_bytes())
    at = next(i for i, b in enumerate(doc.main.blocks) if b.mark_ins is not None)
    doc.main.blocks.insert(at + 1, copy.deepcopy(doc.main.blocks[at]))
    reindex(doc)
    count = _count(_root(write_docx(doc)))
    assert count == {**dict.fromkeys(RANGES, 1), "moveFrom": 2, "moveTo": 2, "ins": 2}


def test_an_insertion_next_to_moved_text_stays_an_insertion():
    doc = read_docx(FIXTURE.read_bytes())
    para = next(b for b in doc.main.blocks if b.mark_ins is not None)
    moved = next(r for r in para.runs if isinstance(r, TextItem) and r.r_pr.ins)
    typed = TextItem("typed", copy.deepcopy(moved.r_pr))
    typed.r_pr.ins.move = False
    para.runs.insert(para.runs.index(moved) + 1, typed)
    root = _root(write_docx(doc))
    assert ["".join(el.itertext()) for el in root.iter(f"{W}ins")] == ["typed"]
    assert _count(root)["moveTo"] == 2
