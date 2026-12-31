# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A Strict document is saved Strict in every part: Word refuses a mixture (#1319)."""

from __future__ import annotations

import io
import re
import zipfile

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Paragraph, TextItem, plain_text
from atboffice.vfs.strict_ooxml import STRICT_PREFIX, to_strict

_MIXED = re.compile(
    rb"schemas\.openxmlformats\.org/(wordprocessingml|drawingml|officeDocument)/2006/"
)
_RELS = "word/_rels/document.xml.rels"


def _parts(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {name: z.read(name) for name in z.namelist()}


def _package(parts: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, data in parts.items():
            z.writestr(name, data)
    return out.getvalue()


def _new(text: str = "Body") -> dict[str, bytes]:
    doc = Document()
    doc.main.blocks = [Paragraph(runs=[TextItem(text)])]
    return _parts(write_docx(doc))


@pytest.fixture
def strict() -> dict[str, bytes]:
    parts = {name: to_strict(data) for name, data in _new().items()}
    parts["word/document.xml"] = parts["word/document.xml"].replace(
        b"<w:document ", b'<w:document w:conformance="strict" ', 1
    )
    return parts


def _assert_strict(parts: dict[str, bytes]) -> None:
    for name, data in parts.items():
        assert not _MIXED.search(data), name
    assert STRICT_PREFIX.encode() in parts["word/document.xml"]
    rels = parts[_RELS].decode()
    assert '<Relationships xmlns="' in rels
    assert "ns0:" not in rels
    for part in ("styles.xml", "settings.xml", "fontTable.xml"):
        assert rels.count(f'Target="{part}"') == 1, part


def test_edited_strict_document_stays_strict(strict: dict[str, bytes]) -> None:
    doc = read_docx(_package(strict))
    doc.main.blocks.append(Paragraph(runs=[TextItem("Added")]))
    saved = _parts(write_docx(doc))
    _assert_strict(saved)
    assert b'w:conformance="strict"' in saved["word/document.xml"]
    assert set(strict) <= set(saved)
    untouched = set(strict) - {"word/document.xml", _RELS, "[Content_Types].xml"}
    assert all(saved[name] == strict[name] for name in untouched)
    again = read_docx(_package(saved))
    assert [plain_text(b) for b in again.main.blocks] == ["Body", "Added"]


def test_changed_and_new_parts_are_strict(strict: dict[str, bytes]) -> None:
    from atboffice.modules.writer.models.document import NoteRefItem, Story

    doc = read_docx(_package(strict))
    doc.main.blocks[0].runs.append(NoteRefItem(kind="fn", note_id="1"))
    doc.fn["1"] = Story(kind="footnote", blocks=[Paragraph(runs=[TextItem("n")])])
    next(iter(doc.styles.values())).r_pr.b = True
    saved = _parts(write_docx(doc))
    _assert_strict(saved)
    assert "word/footnotes.xml" in saved
    assert saved["word/styles.xml"] != strict["word/styles.xml"]


@pytest.mark.parametrize("edit", [False, True])
def test_file_an_earlier_version_mixed_is_mended(strict: dict[str, bytes], edit: bool) -> None:
    """Such a file has a Transitional body and its standard parts related twice."""
    mixed = {**strict, "word/document.xml": _new()["word/document.xml"]}
    kind = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    extra = "".join(
        f'<Relationship Id="rId9{i}" Type="{kind}/{name}" Target="{name}.xml"/>'
        for i, name in enumerate(("styles", "settings", "fontTable"))
    )
    end = b"</Relationships>"
    mixed[_RELS] = strict[_RELS].replace(end, extra.encode() + end)
    doc = read_docx(_package(mixed))
    if edit:
        doc.main.blocks.append(Paragraph(runs=[TextItem("Added")]))
    _assert_strict(_parts(write_docx(doc)))


def test_transitional_document_stays_transitional() -> None:
    source = _new()
    saved = _parts(write_docx(read_docx(_package(source))))
    assert not any(STRICT_PREFIX.encode() in data for data in saved.values())
    assert '<Relationships xmlns="' in saved[_RELS].decode()


def test_mentioning_a_strict_name_does_not_make_a_document_strict() -> None:
    source = _new(STRICT_PREFIX + "wordprocessingml/main")
    saved = _parts(write_docx(read_docx(_package(source))))
    assert _MIXED.search(saved["word/document.xml"])
    assert saved["word/styles.xml"] == source["word/styles.xml"]
