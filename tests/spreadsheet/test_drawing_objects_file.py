# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Names, visibility and stacking order of drawing objects in xlsx files.

The Selection pane changes these three only, and saving must leave the rest of the drawing
part as it was in the file.
"""

from __future__ import annotations

import io
import zipfile

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage

from atboffice.modules.spreadsheet.io.xlsx_reader import read_xlsx
from atboffice.modules.spreadsheet.io.xlsx_writer import write_xlsx
from atboffice.modules.spreadsheet.models.floating_object import CellAnchorPoint, FloatingObject
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel
from atboffice.modules.spreadsheet.models.workbook_model import WorkbookModel
from atboffice.modules.spreadsheet.views.object_layer import SpreadsheetObjectLayer
from atboffice.vfs.xml_tree import local_name, parse_lxml

DRAWING = "xl/drawings/drawing1.xml"
EXT = (
    '<a:extLst><a:ext uri="{00000000-1111-2222-3333-444444444444}">'
    '<x:keep xmlns:x="urn:test:unknown"/></a:ext></a:extLst>'
)


def _object(object_id: int, name: str, **kw) -> FloatingObject:
    return FloatingObject(
        id=object_id,
        name=name,
        kind="rect",
        from_point=CellAnchorPoint(col=object_id, row=1),
        to_point=CellAnchorPoint(col=object_id + 2, row=6),
        z_index=object_id,
        **kw,
    )


def _save(wb: WorkbookModel) -> bytes:
    out = io.BytesIO()
    write_xlsx(wb, out)
    return out.getvalue()


def _part(data: bytes, name: str = DRAWING) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name).decode()


def _file(*objects: FloatingObject, change=None) -> bytes:
    sheet = SheetDataModel(name="Sheet1")
    sheet.drawings = list(objects)
    data = _save(WorkbookModel(sheets=[sheet]))
    if change is None:
        return data
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(out, "w") as new:
        for name in old.namelist():
            body = old.read(name)
            new.writestr(name, change(body.decode()).encode() if name == DRAWING else body)
    return out.getvalue()


def _with_unknown_parts(xml: str) -> str:
    """Give every shape a property the model does not hold."""
    assert xml.count("</xdr:spPr>") == 3
    return xml.replace("</xdr:spPr>", f"{EXT}</xdr:spPr>")


def _three(**kw) -> bytes:
    objects = [_object(1, "one"), _object(2, "two"), _object(3, "three")]
    return _file(*objects, change=_with_unknown_parts, **kw)


def _names(xml: str) -> list[str]:
    root = parse_lxml(xml.encode())
    return [el.get("name") for el in root.iter() if local_name(el) == "cNvPr"]


def _by_name(wb: WorkbookModel) -> dict[str, FloatingObject]:
    return {o.name: o for o in wb.sheets[0].drawings}


def test_hiding_renaming_and_reordering_keep_the_rest_of_the_part():
    data = _three()
    wb = read_xlsx(io.BytesIO(data))
    objects = _by_name(wb)
    objects["one"].hidden = True
    objects["two"].name = 'Logo "A" & B'
    objects["one"].z_index = 9
    saved = _save(wb)
    xml = _part(saved)
    assert _names(xml) == ['Logo "A" & B', "three", "one"]
    assert xml.count("urn:test:unknown") == 3 and xml.count('hidden="1"') == 1

    again = _by_name(read_xlsx(io.BytesIO(saved)))
    assert [name for name, o in again.items() if o.hidden] == ["one"]
    assert sorted(again, key=lambda n: again[n].z_index) == ['Logo "A" & B', "three", "one"]


def test_showing_again_takes_the_attribute_out():
    wb = read_xlsx(io.BytesIO(_three()))
    _by_name(wb)["two"].hidden = True
    wb = read_xlsx(io.BytesIO(_save(wb)))
    _by_name(wb)["two"].hidden = False
    xml = _part(_save(wb))
    assert "hidden" not in xml and xml.count("urn:test:unknown") == 3


def test_an_untouched_drawing_is_saved_as_it_was():
    data = _three()
    assert _part(_save(read_xlsx(io.BytesIO(data)))) == _part(data)


def test_a_drawing_written_anew_keeps_the_hidden_object_hidden():
    wb = read_xlsx(io.BytesIO(_three()))
    objects = _by_name(wb)
    objects["two"].hidden = True
    objects["three"].fill_color = "#FF0000"
    saved = _by_name(read_xlsx(io.BytesIO(_save(wb))))
    assert [name for name, o in saved.items() if o.hidden] == ["two"]
    assert saved["three"].fill_color == "#FF0000"


def test_objects_with_the_same_id_in_the_file_are_told_apart():
    data = _file(
        _object(1, "one"),
        _object(2, "two"),
        change=lambda xml: xml.replace('id="3"', 'id="2"'),
    )
    ids = [o.id for o in read_xlsx(io.BytesIO(data)).sheets[0].drawings]
    assert len(set(ids)) == 2


@pytest.mark.parametrize("arrows", [("triangle", "oval"), ("", "stealth")])
def test_arrowheads_of_a_line_are_saved(arrows):
    line = _object(1, "line", geometry="line", head_end=arrows[0], tail_end=arrows[1])
    line.kind = "line"
    (saved,) = read_xlsx(io.BytesIO(_file(line))).sheets[0].drawings
    assert (saved.head_end, saved.tail_end) == arrows


def test_a_hidden_object_is_not_painted_or_clicked(qtbot):
    sheet = SheetDataModel(name="Sheet1")
    layer = SpreadsheetObjectLayer(sheet)
    qtbot.addWidget(layer)
    layer.resize(600, 300)
    obj = _object(1, "one", fill_color="#FF0000")
    layer.add_object(obj)
    spot = layer.get_object_rect(obj).center()

    def painted() -> QImage:
        return layer.grab(QRect(0, 0, 600, 300)).toImage()

    shown = painted()
    assert layer.hit_test(spot.x(), spot.y())[0] is obj
    obj.hidden = True
    layer.select_object(None)
    layer.update()
    assert layer.hit_test(spot.x(), spot.y())[0] is None
    assert painted() != shown
