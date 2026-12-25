# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""A save keeps the protection and view markup nobody edited (#966)."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

from atboffice.modules.spreadsheet.commands import protection as prot
from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel

EXCEL = Path(__file__).parents[2] / "docs" / "excel"
VALIDITY = EXCEL / "craft" / "libreoffice__07be269457bb__validity.xlsx"
PAGE_BREAKS = EXCEL / "xlsx" / "poi__49156.xlsx"

BASE = {"workbookViewId": "0"}


def _part(data: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name).decode("utf-8")


def _with_part(data: bytes, name: str, old: str, new: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for item in src.namelist():
            body = src.read(item)
            if item == name:
                assert old.encode() in body
                body = body.replace(old.encode(), new.encode())
            dst.writestr(item, body)
    return out.getvalue()


def _view_attrs(data: bytes) -> dict[str, str]:
    tag = re.search(r"<sheetView\b[^>]*>", _part(data, "xl/worksheets/sheet1.xml"))
    assert tag
    return dict(re.findall(r'(\w+)="([^"]*)"', tag.group(0)))


def _edited(wb: WorkbookModel) -> bytes:
    wb.sheets[0].set_cell_value(40, 0, "edited")
    wb.sheets[0].dirty = True
    wb.dirty = True
    return write_xlsx(wb)


def _file(view_attrs: str) -> bytes:
    data = write_xlsx(WorkbookModel())
    tag = re.search(r"<sheetView\b[^>]*?(?=/?>)", _part(data, "xl/worksheets/sheet1.xml"))
    assert tag
    return _with_part(
        data,
        "xl/worksheets/sheet1.xml",
        tag.group(0),
        f'<sheetView {view_attrs} workbookViewId="0"',
    )


def test_empty_workbook_protection_stays() -> None:
    saved = _edited(read_xlsx(VALIDITY.read_bytes()))
    assert "<workbookProtection/>" in _part(saved, "xl/workbook.xml")


def test_workbook_protection_is_removed_only_when_unprotected() -> None:
    plain = write_xlsx(WorkbookModel())
    source = _with_part(
        plain,
        "xl/workbook.xml",
        "<bookViews>",
        '<workbookProtection lockStructure="1"/><bookViews>',
    )
    wb = read_xlsx(source)
    assert '<workbookProtection lockStructure="1"/>' in _part(_edited(wb), "xl/workbook.xml")
    wb.extra.pop("protection")
    assert "workbookProtection" not in _part(_edited(wb), "xl/workbook.xml")


def test_validity_view_attributes_stay() -> None:
    attrs = _view_attrs(_edited(read_xlsx(VALIDITY.read_bytes())))
    kept = {
        "rightToLeft": "false",
        "showOutlineSymbols": "true",
        "defaultGridColor": "true",
        "colorId": "64",
        "zoomScale": "100",
        "zoomScaleNormal": "100",
        "zoomScalePageLayoutView": "100",
    }
    assert kept.items() <= attrs.items()
    assert "zoomScaleSheetLayoutView" not in attrs


def test_page_break_preview_zoom_is_not_invented() -> None:
    attrs = _view_attrs(_edited(read_xlsx(PAGE_BREAKS.read_bytes())))
    assert attrs["view"] == "pageBreakPreview"
    assert (attrs["zoomScale"], attrs["zoomScaleNormal"]) == ("75", "75")
    assert "zoomScaleSheetLayoutView" not in attrs


@pytest.mark.parametrize(
    ("source", "zoom", "expected"),
    [
        ('zoomScale="85" zoomScaleNormal="85"', 85, {"zoomScale": "85", "zoomScaleNormal": "85"}),
        (
            'zoomScale="85" zoomScaleNormal="85"',
            120,
            {"zoomScale": "120", "zoomScaleNormal": "120"},
        ),
        ('zoomScale="85" zoomScaleNormal="85"', None, {"zoomScaleNormal": "100"}),
        ("", None, {}),
        ("", 120, {"zoomScale": "120"}),
        # The zoom of 100% a file states is the one a sheet without a zoom has.
        (
            'zoomScale="100" zoomScaleNormal="100"',
            None,
            {"zoomScale": "100", "zoomScaleNormal": "100"},
        ),
        # The preview's 60% when nothing is stated
        ('view="pageBreakPreview"', 60, {"view": "pageBreakPreview"}),
        (
            'view="pageBreakPreview" zoomScale="60" zoomScaleNormal="100"',
            80,
            {
                "view": "pageBreakPreview",
                "zoomScale": "80",
                "zoomScaleNormal": "100",
                "zoomScaleSheetLayoutView": "80",
            },
        ),
    ],
)
def test_zooms_follow_an_edit(source: str, zoom: int | None, expected: dict[str, str]) -> None:
    wb = read_xlsx(_file(source))
    wb.sheets[0].view_state.zoom_scale = zoom
    attrs = _view_attrs(_edited(wb))
    attrs.pop("tabSelected", None)
    assert attrs == {**expected, **BASE}


def test_view_attributes_are_in_schema_order() -> None:
    source = (
        'windowProtection="0" rightToLeft="1" showRuler="0" showOutlineSymbols="0" '
        'defaultGridColor="0" showWhiteSpace="0" view="pageLayout" topLeftCell="B2" colorId="10" '
        'zoomScale="90" zoomScaleNormal="80" zoomScaleSheetLayoutView="70" '
        'zoomScalePageLayoutView="90"'
    )
    saved = _part(_edited(read_xlsx(_file(source))), "xl/worksheets/sheet1.xml")
    source = source.replace("showRuler", 'tabSelected="1" showRuler')
    assert f'<sheetView {source} workbookViewId="0"' in saved


def _protected(**kwargs) -> bytes:
    wb = WorkbookModel()
    wb.sheets[0].protection = prot.sheet_protection_payload(**kwargs)
    return write_xlsx(wb)


def _protection_tag(data: bytes) -> str:
    tag = re.search(r"<sheetProtection\b[^>]*>", _part(data, "xl/worksheets/sheet1.xml"))
    assert tag
    return tag.group(0)


def test_new_sheet_protection_states_no_defaults() -> None:
    assert _protection_tag(_protected()) == (
        '<sheetProtection sheet="1" objects="1" scenarios="1"/>'
    )


def test_permissions_survive_when_only_the_others_are_stated() -> None:
    data = _protected(
        permissions={
            "format_cells": True,
            "select_locked_cells": False,
            "edit_objects": True,
            "edit_scenarios": True,
        }
    )
    assert _protection_tag(data) == (
        '<sheetProtection sheet="1" selectLockedCells="1" formatCells="0"/>'
    )
    sheet = read_xlsx(data).sheets[0]
    assert prot.protection_error(sheet, "formatCells") is None
    assert prot.protection_error(sheet, "objects") is None
    assert prot.protection_error(sheet, "formatRows") is not None


def test_stated_defaults_of_a_file_stay() -> None:
    tag = '<sheetProtection sheet="1" selectLockedCells="0" formatCells="1" objects="1"/>'
    data = _with_part(_protected(), "xl/worksheets/sheet1.xml", _protection_tag(_protected()), tag)
    assert _protection_tag(_edited(read_xlsx(data))) == tag
