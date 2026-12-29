# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The text of a footnote separator shows between the page's text and its notes (#1275)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.layout.pagination import PageFootnoteArea, paginate_document
from atboffice.modules.writer.models.document import plain_text
from atboffice.modules.writer.models.mailmerge import MailMergeDataSource, MailMergeEngine
from tests.modules.writer._word_r18 import NS, docx, page_image, paragraph, saved_part

RULE = "<w:p><w:r><w:separator/></w:r></w:p>"
TEXT = paragraph("Text in footnote separator")
EMPTY = "<w:p/>"


def _doc(tmp_path: Path, separator: str, paragraphs: int = 1, notes: int = 1) -> Any:
    refs = "".join(f'<w:r><w:footnoteReference w:id="{i}"/></w:r>' for i in range(1, notes + 1))
    body = paragraph("line") * (paragraphs - 1) + f"<w:p><w:r><w:t>last</w:t></w:r>{refs}</w:p>"
    items = "".join(
        f'<w:footnote w:id="{i}">{paragraph(f"note {i}")}</w:footnote>' for i in range(1, notes + 1)
    )
    footnotes = (
        f'<w:footnotes {NS}><w:footnote w:type="separator" w:id="-1">{separator}</w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:continuationSeparator/>'
        f"</w:r></w:p>{paragraph('continued')}</w:footnote>{items}</w:footnotes>"
    )
    rels = {"rIdNotes": ("footnotes", "footnotes.xml")}
    path = docx(tmp_path / "notes.docx", body, {"word/footnotes.xml": footnotes}, rels)
    return read_docx(path)


def _area(doc: Any, page: int = 0) -> PageFootnoteArea:
    area = paginate_document(doc).pages[page].footnote_area
    assert area is not None
    return area


def _rows(doc: Any) -> list[int]:
    """The rows of the page below the text that have ink, as the first of each band."""
    image, scale = page_image(doc)
    top = int(_area(doc).y * scale) - 3
    inked = [
        y
        for y in range(top, image.height())
        if any(image.pixelColor(x, y).lightness() < 128 for x in range(image.width()))
    ]
    return [y - top for i, y in enumerate(inked) if not i or inked[i - 1] != y - 1]


def test_the_text_stands_below_the_rule_and_above_the_notes(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, RULE + TEXT + EMPTY)
    area = _area(doc)
    texts = [plain_text(f.paragraph) for f in area.separator_fragments]
    assert texts == ["", "Text in footnote separator", ""]
    rule, text, blank = area.separator_fragments
    assert area.rule_y is not None and rule.top < area.rule_y < text.top
    assert area.fragments[0].top >= blank.top + blank.height - 0.01
    # The notes end at the bottom margin, as without the text.
    section = doc.sect
    assert area.y + area.height == pytest.approx(section.pg_h - section.mb)


def test_the_text_is_painted(qapp: Any, tmp_path: Path) -> None:
    plain, custom = _doc(tmp_path, RULE), _doc(tmp_path, RULE + TEXT)
    # The rule and the note; with the text there is a band of letters more between them.
    assert len(_rows(custom)) > len(_rows(plain))


def test_a_separator_without_a_rule_shows_only_its_text(qapp: Any, tmp_path: Path) -> None:
    area = _area(_doc(tmp_path, TEXT))
    assert area.rule_y is None
    assert len(area.separator_fragments) == 1


@pytest.mark.parametrize("separator", [RULE, RULE + EMPTY, "<w:p/>"])
def test_words_own_separator_keeps_its_place(qapp: Any, tmp_path: Path, separator: str) -> None:
    doc = _doc(tmp_path, separator)
    assert "separator" not in doc.note_separators
    area = _area(doc)
    assert (area.separator_height, area.rule_y, area.separator_fragments) == (14.0, 0.0, [])
    assert area.fragments[0].top == pytest.approx(14.0 + area.fragments[0].space_before)


def test_the_text_leaves_less_room_on_the_page(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, RULE + TEXT * 10, paragraphs=60, notes=3)
    pages = paginate_document(doc).pages
    for page in pages:
        area = page.footnote_area
        if area is None:
            continue
        assert area.note_ids == ["1", "2", "3"]
        for region in page.regions:
            for column in region.columns:
                used = max((f.top + f.height for f in column.fragments), default=0.0)
                assert page.body_top + used <= area.y + 0.5
    assert sum(page.footnote_area is not None for page in pages) == 1


def test_the_separators_survive_saving(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, RULE + TEXT + EMPTY)
    assert set(doc.note_separators) == {"separator", "continuationSeparator"}
    saved = saved_part(doc, "word/footnotes.xml")
    assert saved.count(b"Text in footnote separator") == 1
    assert saved.count(b"continued") == 1
    assert saved.count(b"<w:separator/>") == 1


def test_a_mail_merge_keeps_the_text(qapp: Any, tmp_path: Path) -> None:
    doc = _doc(tmp_path, RULE + TEXT)
    source = MailMergeDataSource(fields=["Name"], rows=[["A"], ["B"]])
    merged = MailMergeEngine(data_source=source).build_merged_document(doc)
    assert merged is not None
    assert len(_area(merged).separator_fragments) == 2
