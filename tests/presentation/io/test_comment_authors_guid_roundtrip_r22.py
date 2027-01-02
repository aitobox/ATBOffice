# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The legacy author list of a deck holds numbers only, and stays as it was (#1389)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from atboffice.modules.presentation.io.pptx_reader import read_pptx
from atboffice.modules.presentation.models.comment import Comment
from atboffice.modules.presentation.models.presentation import Presentation
from tests.presentation.pptx_r9_helpers import (
    add_textbox,
    fixture,
    load,
    names,
    part,
    save,
    with_parts,
)

DECK = "tdf147586"
AUTHORS = "ppt/commentAuthors.xml"
MODERN = "{D14CBF53-70EB-F724-DD64-50EE36B6877C}"


def _ids(data: bytes) -> dict[str, str]:
    return {el.get("name"): el.get("id") for el in part(data, AUTHORS)}


def _comment(author_id: str, *, idx: int = 1, modern: bool = False) -> Comment:
    return Comment(id=f"c{idx}", author_id=author_id, text="Hello", idx=idx, is_modern=modern)


def _raw(source: bytes | Path, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(source) if isinstance(source, bytes) else source) as zf:
        return zf.read(name)


def test_an_edit_elsewhere_leaves_both_author_lists_alone() -> None:
    pres = load(DECK)
    assert [a.id for a in pres.comment_authors] == ["1", "2", MODERN]
    add_textbox(pres)
    data = save(pres)
    assert names(fixture(DECK)) <= names(data)
    for name in (AUTHORS, "ppt/authors.xml"):
        assert _raw(data, name) == _raw(fixture(DECK), name)


def test_a_modern_author_gets_a_number_for_a_legacy_comment() -> None:
    pres = load(DECK)
    pres.slides[0].comments.append(_comment(MODERN, idx=4))
    data = save(pres)
    assert _ids(data) == {"Luis": "1", "Umesh Divakaran": "2", "Jim Mercer": "3"}
    authors = part(data, AUTHORS)
    assert authors[2].get("lastIdx") == "4"
    assert [len(el) for el in authors] == [1, 1, 0]  # the others keep their a:extLst
    (comment,) = part(data, "ppt/comments/comment1.xml")
    assert comment.get("authorId") == "3"
    again = read_pptx(io.BytesIO(data))
    author = again.find_author(again.slides[0].comments[0].author_id)
    assert author is not None and author.name == "Jim Mercer"


def test_a_new_comment_of_a_known_author_updates_only_the_last_index() -> None:
    pres = load(DECK)
    pres.slides[0].comments.append(_comment("1", idx=10))
    (luis, umesh) = part(save(pres), AUTHORS)
    before = part(fixture(DECK), AUTHORS)
    assert luis.attrib == {**before[0].attrib, "lastIdx": "10"} and len(luis) == 1
    assert umesh.attrib == before[1].attrib


def test_numbers_are_not_given_twice() -> None:
    pres = load(DECK)
    # The second comment's author is not in the list, so they get a number of their own.
    pres.slides[0].comments += [_comment(MODERN), _comment("77", idx=2)]
    data = save(pres)
    ids = _ids(data)
    assert len(set(ids.values())) == len(ids) == 4
    comments = part(data, "ppt/comments/comment1.xml")
    assert [c.get("authorId") for c in comments] == [ids["Jim Mercer"], ids["Author 77"]]


def test_a_file_with_such_an_id_is_mended() -> None:
    pres = load(DECK)
    pres.slides[0].comments.append(_comment("2", idx=2))
    guid = MODERN.encode()
    broken = with_parts(
        save(pres),
        {
            AUTHORS: lambda b: b.replace(b'id="2"', b'id="' + guid + b'"'),
            "ppt/comments/comment1.xml": lambda b: b.replace(
                b'authorId="2"', b'authorId="' + guid + b'"'
            ),
        },
    )
    data = save(read_pptx(io.BytesIO(broken)))
    ids = _ids(data)
    assert all(i.isdigit() for i in ids.values()) and "Umesh Divakaran" in ids
    (comment,) = part(data, "ppt/comments/comment1.xml")
    assert comment.get("authorId") == ids["Umesh Divakaran"]


def test_a_new_deck_lists_its_authors() -> None:
    pres = Presentation.create_new(title="New")
    author = pres.get_or_create_author("Ann Lee")
    pres.slides[0].comments.append(_comment(author.id, idx=3))
    (el,) = part(save(pres), AUTHORS)
    assert dict(el.attrib) == {
        "id": "0",
        "name": "Ann Lee",
        "initials": "AL",
        "lastIdx": "3",
        "clrIdx": "0",
    }
