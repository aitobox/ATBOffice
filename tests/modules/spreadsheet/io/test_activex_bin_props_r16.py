# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""#1220: state and colours of ActiveX check boxes and option buttons in ``activeX*.bin``."""

from __future__ import annotations

import io
import struct
import zipfile

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter

from atboffice.modules.spreadsheet.io.oforms import MorphData, ole_color, parse_morph_data
from atboffice.modules.spreadsheet.io.xlsx_form_controls import parse_form_controls
from atboffice.modules.spreadsheet.models.floating_object import FloatingObject
from atboffice.modules.spreadsheet.views.object_painting import paint_form_control
from atboffice.vfs import etree as ET

AX = "http://schemas.microsoft.com/office/2006/activeX"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
CHECKBOX = "{8BD21D40-EC42-11CE-9E0D-00AA006002F3}"
OPTION = "{8BD21D50-EC42-11CE-9E0D-00AA006002F3}"

#: xl/activeX/activeX1.bin of libreoffice__e80921817d6f__activex_checkbox.xlsx
BINARY = bytes.fromhex(
    "401dd28b42ecce119e0d00aa006002f3"
    "000244004601c080010000000d000080"
    "0a00008004000000010000800e000080"
    "06000080d9100000070700003100000043"
    "7573746f6d2043617074696f6e0000"
    "53686565743120430002180035000000"
    "07000080e1000000ee02000043616c69"
    "62726900"
)


def _binary(props: dict[int, bytes], strings: bytes = b"") -> bytes:
    """A control with ``props`` (whole, aligned pieces of the data block by their bit)."""
    mask = sum(1 << bit for bit in props)
    return (
        bytes(16)
        + b"\x00\x02\x00\x00"
        + struct.pack("<Q", mask)
        + b"".join(props.values())
        + strings
    )


def _control(ocx: str = "", binary: bytes | None = BINARY, class_id: str = CHECKBOX):
    parts: dict[str, str | bytes] = {
        "xl/worksheets/sheet1.xml": (
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            f'xmlns:r="{R}"><sheetData/><legacyDrawing r:id="v"/>'
            '<controls><control shapeId="1025" r:id="c" name="CheckBox1"/></controls></worksheet>'
        ),
        "xl/worksheets/_rels/sheet1.xml.rels": (
            f'<Relationships xmlns="{RELS}">'
            f'<Relationship Id="v" Type="{R}/vmlDrawing" Target="../drawings/v.vml"/>'
            f'<Relationship Id="c" Type="{R}/control" Target="../activeX/activeX1.xml"/>'
            "</Relationships>"
        ),
        "xl/drawings/v.vml": (
            '<xml xmlns:v="urn:schemas-microsoft-com:vml" '
            'xmlns:o="urn:schemas-microsoft-com:office:office" '
            'xmlns:x="urn:schemas-microsoft-com:office:excel">'
            '<v:shape id="CheckBox1" o:spid="_x0000_s1025"><x:ClientData ObjectType="Pict">'
            "<x:Anchor>1, 0, 3, 0, 4, 0, 7, 0</x:Anchor></x:ClientData></v:shape></xml>"
        ),
        "xl/activeX/activeX1.xml": (
            f'<ax:ocx xmlns:ax="{AX}" xmlns:r="{R}" ax:classid="{class_id}" r:id="b">{ocx}</ax:ocx>'
        ),
        "xl/activeX/_rels/activeX1.xml.rels": (
            f'<Relationships xmlns="{RELS}">'
            '<Relationship Id="b" Type="x/activeXControlBinary" Target="activeX1.bin"/>'
            "</Relationships>"
        ),
    }
    if binary is not None:
        parts["xl/activeX/activeX1.bin"] = binary
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    sheet = "xl/worksheets/sheet1.xml"
    with zipfile.ZipFile(buf) as zf:
        (control,) = parse_form_controls(zf, sheet, ET.fromstring(parts[sheet]))
    return control


def _prop(name: str, value: str) -> str:
    return f'<ax:ocxPr ax:name="{name}" ax:value="{value}"/>'


def test_the_control_of_the_workbook() -> None:
    assert parse_morph_data(BINARY) == MorphData("1", 0x8000000D, 0x8000000A)
    control = _control()
    assert (control.kind, control.text, control.checked) == ("formCheckbox", "Custom Caption", 1)
    assert (control.fill_type, control.fill_color) == ("solid", "#0078D7")
    assert control.text_color == "#B4B4B4"


@pytest.mark.parametrize(
    ("raw", "class_id", "checked"),
    [
        (b"1", CHECKBOX, 1),
        (b"0", CHECKBOX, 0),
        (b"-1", CHECKBOX, 1),
        (b"", CHECKBOX, 2),
        (b"", OPTION, 0),
        (b"1", OPTION, 1),
    ],
)
def test_values(raw: bytes, class_id: str, checked: int) -> None:
    binary = _binary({22: struct.pack("<I", len(raw) | 1 << 31)}, raw.ljust(4, b"\0"))
    assert _control(binary=binary, class_id=class_id).checked == checked


def test_a_value_in_two_byte_letters_after_properties_of_every_size() -> None:
    props = {
        0: struct.pack("<I", 0x2C80081B),
        6: b"\x04",
        21: b"\x01\0\0",  # and two bytes up to the next length
        22: struct.pack("<I", 2),
    }
    data = _binary(props | {8: b""}, bytes(8) + "1".encode("utf-16-le") + b"\0\0")
    assert parse_morph_data(data) == MorphData("1", None, None, True)


def test_a_transparent_control_has_no_fill() -> None:
    props = {0: struct.pack("<I", 0x2C800813), 1: struct.pack("<I", 0x0000FF)}
    assert _control(binary=_binary(props)).fill_type == "none"


def test_a_control_that_states_no_colour_has_no_fill() -> None:
    control = _control(binary=_binary({}))
    assert (control.fill_type, control.text_color, control.checked) == ("none", "#000000", 0)


def test_the_xml_part_comes_first() -> None:
    ocx = (
        _prop("Value", "0") + _prop("BackColor", "255") + _prop("ForeColor", "&amp;H80000008&amp;")
    )
    control = _control(ocx)
    assert (control.checked, control.fill_color, control.text_color) == (0, "#FF0000", "#000000")
    assert _control(_prop("BackStyle", "0")).fill_type == "none"
    assert _control(_prop("Value", "-1")).checked == 1


@pytest.mark.parametrize("size", range(len(BINARY)))
def test_a_cut_off_part_is_no_error(size: int) -> None:
    parse_morph_data(BINARY[:size])
    assert _control(binary=BINARY[:size]).kind == "formCheckbox"


def test_ole_colors() -> None:
    assert ole_color(0x00112233) == "#332211"
    assert ole_color(-2147483643) == "#FFFFFF"  # 0x80000005, the window
    assert ole_color(0x800000FF) is None
    assert ole_color(0x01000003) is None  # an index into a palette the file does not have


@pytest.mark.parametrize("kind", ["formCheckbox", "formRadio"])
def test_the_fill_lies_behind_box_and_caption(qapp, kind: str) -> None:
    def paint(fill_type: str) -> QImage:
        image = QImage(200, 80, QImage.Format.Format_RGB32)
        image.fill(QColor("#FFFFFF"))
        painter = QPainter(image)
        obj = FloatingObject(kind=kind, text="Go", checked=1)
        obj.fill_type, obj.fill_color, obj.text_color = fill_type, "#0078D7", "#FF0000"
        paint_form_control(painter, obj, QRect(10, 10, 180, 60))
        painter.end()
        return image

    filled, bare = paint("solid"), paint("none")
    for x, y in ((10, 10), (189, 69), (150, 40)):
        assert filled.pixelColor(x, y).name() == "#0078d7"
        assert bare.pixelColor(x, y).name() == "#ffffff"
    assert filled.pixelColor(8, 40).name() == "#ffffff"
    assert filled.pixelColor(14, 36).name() == "#ffffff"  # the box itself stays white
