# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""``w:cnfStyle`` (#792) and ``w:tblLook`` (#793) survive a save."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.writer.io.docx_reader import read_docx
from atboffice.modules.writer.io.docx_writer import write_docx
from atboffice.modules.writer.models.document import Document, Table
from atboffice.modules.writer.models.table_look import look_attrs, parse_look
from atboffice.vfs import etree as ET

CRAFT = Path(__file__).parents[3] / "docs" / "word" / "craft"
WITH_STYLE = CRAFT / "openxml-sdk__0d69f135d93c__Table with style.docx"
FIRST_ROW = CRAFT / "libreoffice__c7cbaa858b0a__tdf167843_tblLook_firstRow_tblHeader.docx"
BACK_COLOR = CRAFT / "libreoffice__48ab31582895__table-style-cell-back-color.docx"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

TC_PR_ORDER = ["cnfStyle", "tcW", "gridSpan", "vMerge", "tcBorders", "shd", "tcMar", "vAlign"]


def _body(source: Path | bytes) -> ET.Element:
    data = source if isinstance(source, bytes) else source.read_bytes()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return ET.fromstring(z.read("word/document.xml"))


def _cnf(root: ET.Element) -> list[tuple[str, dict[str, str]]]:
    return [
        (parent.tag.replace(W, ""), {k.replace(W, ""): v for k, v in el.attrib.items()})
        for parent in root.iter(f"{W}trPr", f"{W}tcPr", f"{W}pPr")
        for el in parent.findall(f"{W}cnfStyle")
    ]


def _table(doc: Document) -> Table:
    return next(b for b in doc.main.blocks if isinstance(b, Table))


def _looks(root: ET.Element) -> list[dict[str, str]]:
    return [{k.replace(W, ""): v for k, v in el.attrib.items()} for el in root.iter(f"{W}tblLook")]


@pytest.mark.parametrize(
    ("path", "count"),
    [(WITH_STYLE, 6), (FIRST_ROW, 61), (BACK_COLOR, 2)],
    ids=lambda v: str(v)[-24:],
)
def test_cnf_style_round_trips_with_its_attributes(path: Path, count: int) -> None:
    before = _cnf(_body(path))
    assert len(before) == count
    assert _cnf(_body(write_docx(read_docx(path)))) == before


@pytest.mark.parametrize("path", [WITH_STYLE, FIRST_ROW, BACK_COLOR], ids=lambda v: v.name[-24:])
def test_unedited_table_look_is_saved_as_read(path: Path) -> None:
    assert _looks(_body(write_docx(read_docx(path)))) == _looks(_body(path))


def test_missing_named_flags_count_as_on() -> None:
    # Word 2010 reopens and saves this file as w:val="07C0".
    look = _table(read_docx(FIRST_ROW)).tbl_pr.look
    assert look == {
        "firstRow": False,
        "lastRow": True,
        "firstCol": True,
        "lastCol": True,
        "noHBand": True,
        "noVBand": True,
    }
    assert look_attrs(look, None)["val"] == "07C0"


def test_legacy_mask_is_read_when_no_flag_is_named() -> None:
    assert parse_look({"val": "04A0"}) == {
        "firstRow": True,
        "lastRow": False,
        "firstCol": True,
        "lastCol": False,
        "noHBand": False,
        "noVBand": True,
    }
    assert parse_look({"val": "zz"}) == {}


def test_edited_look_is_written_in_full() -> None:
    doc = read_docx(FIRST_ROW)
    _table(doc).tbl_pr.look["firstRow"] = True
    assert _looks(_body(write_docx(doc))) == [
        {
            "val": "07E0",
            "firstRow": "1",
            "lastRow": "1",
            "firstColumn": "1",
            "lastColumn": "1",
            "noHBand": "1",
            "noVBand": "1",
        }
    ]


def test_cell_properties_keep_the_schema_order() -> None:
    doc = read_docx(FIRST_ROW)
    cell = _table(doc).rows[0].cells[0].tc_pr
    cell.v_align, cell.tc_mar, cell.shd.fill = "center", {"t": 2.0}, "D9D9D9"
    tc_pr = next(_body(write_docx(doc)).iter(f"{W}tcPr"))
    tags = [c.tag.replace(W, "") for c in tc_pr]
    assert {"cnfStyle", "shd", "tcMar", "vAlign"} <= set(tags)
    assert tags == sorted(tags, key=TC_PR_ORDER.index)
