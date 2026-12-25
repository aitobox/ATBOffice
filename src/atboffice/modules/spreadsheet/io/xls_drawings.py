# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Pictures, shapes and chart frames of ``.xls`` sheets as floating objects (#1003).

The drawings of a sheet are one Escher ([MS-ODRAW]) stream cut into MSODRAWING records. Every
shape in it that Excel shows has an OBJ record, in the same order, with its kind behind it: a
TXO record for text, a chart substream for a chart.
"""

from __future__ import annotations

import logging
import struct
import zlib
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from atboffice.modules.spreadsheet.io.xls_records import (
    BOF,
    EOF,
    Record,
    XlsRecords,
    iter_records,
    read_string,
)
from atboffice.modules.spreadsheet.models.floating_object import (
    AnchorType,
    CellAnchorPoint,
    FloatingObject,
)
from atboffice.modules.spreadsheet.models.sheet_model import SheetDataModel

logger = logging.getLogger(__name__)

Colour = Callable[[int], str | None]
#: Name, size in points, bold, italic and colour of a font by its index
Font = Callable[[int], tuple[str, float, bool, bool, str | None] | None]

_MSODRAWING, _OBJ, _TXO = 0x00EC, 0x005D, 0x01B6
_DGG, _DG, _SPGR, _SP, _BSTORE, _BSE = 0xF000, 0xF002, 0xF003, 0xF004, 0xF001, 0xF007
_FSPGR, _FSP, _FOPT, _CHILD_ANCHOR, _CLIENT_ANCHOR, _CLIENT_DATA = (
    0xF009,
    0xF00A,
    0xF00B,
    0xF00F,
    0xF010,
    0xF011,
)
_EMU_PER_PX = 9525
_MAX_METAFILE = 64 << 20  # bytes of an unpacked metafile, and of all of them four times that
_CHART = 5
#: Notes, form controls and filter arrows; notes and arrows are read elsewhere.
_NOT_DRAWN = frozenset({7, 11, 12, 13, 14, 16, 17, 18, 19, 20, 25})
_NAMES = {_CHART: "Chart", 8: "Picture", 6: "TextBox"}

#: Escher shape type -> DrawingML preset. Freeforms (0) and the rest are left out.
_PRESETS = {
    1: "rect",
    2: "roundRect",
    3: "ellipse",
    4: "diamond",
    5: "triangle",
    6: "rtTriangle",
    7: "parallelogram",
    8: "trapezoid",
    9: "hexagon",
    10: "octagon",
    11: "plus",
    12: "star5",
    13: "rightArrow",
    15: "homePlate",
    16: "cube",
    19: "arc",
    20: "line",
    21: "plaque",
    22: "can",
    23: "donut",
    32: "straightConnector1",
    33: "bentConnector2",
    34: "bentConnector3",
    35: "bentConnector4",
    36: "bentConnector5",
    37: "curvedConnector2",
    38: "curvedConnector3",
    39: "curvedConnector4",
    40: "curvedConnector5",
    55: "chevron",
    56: "pentagon",
    57: "noSmoking",
    58: "star8",
    59: "star16",
    60: "star32",
    61: "wedgeRectCallout",
    62: "wedgeRoundRectCallout",
    63: "wedgeEllipseCallout",
    64: "wave",
    65: "foldedCorner",
    66: "leftArrow",
    67: "downArrow",
    68: "upArrow",
    69: "leftRightArrow",
    70: "upDownArrow",
    71: "irregularSeal1",
    72: "irregularSeal2",
    73: "lightningBolt",
    74: "heart",
    75: "rect",
    76: "quadArrow",
    84: "bevel",
    85: "leftBracket",
    86: "rightBracket",
    87: "leftBrace",
    88: "rightBrace",
    92: "star24",
    95: "blockArc",
    96: "smileyFace",
    109: "flowChartProcess",
    110: "flowChartDecision",
    111: "flowChartInputOutput",
    112: "flowChartPredefinedProcess",
    113: "flowChartInternalStorage",
    114: "flowChartDocument",
    115: "flowChartMultidocument",
    116: "flowChartTerminator",
    117: "flowChartPreparation",
    118: "flowChartManualInput",
    119: "flowChartManualOperation",
    120: "flowChartConnector",
    187: "star4",
    202: "rect",
}
_LINES = frozenset({20, *range(32, 41)})
_KINDS = {2: "roundRect", 3: "oval", 13: "arrow", 20: "line", 32: "line", 202: "textbox"}
_ALIGN = {1: "left", 2: "center", 3: "right", 4: "justify"}
_VALIGN = {1: "top", 2: "center", 3: "bottom"}
_DASHES = dict(
    enumerate(
        "sysDash sysDot sysDashDot sysDashDotDot dot dash lgDash dashDot lgDashDot "
        "lgDashDotDot".split(),
        1,
    )
)


# -- the Escher stream --------------------------------------------------------


@dataclass
class _Atom:
    type: int
    instance: int
    data: bytes
    children: list[_Atom] = field(default_factory=list)

    def first(self, kind: int) -> _Atom | None:
        return next((c for c in self.children if c.type == kind), None)


def _atoms(data: bytes, depth: int = 0) -> list[_Atom]:
    """The Escher records of ``data``; a damaged one ends the list."""
    found = []
    pos = 0
    while pos + 8 <= len(data):
        options, kind, size = struct.unpack_from("<HHI", data, pos)
        if kind < 0xF000:
            break
        body = data[pos + 8 : pos + 8 + size]
        atom = _Atom(kind, options >> 4, body)
        if kind < _BSE and depth < 32:  # a container
            atom.children = _atoms(body, depth + 1)
        found.append(atom)
        pos += 8 + size
    return found


def _properties(shape: _Atom) -> tuple[dict[int, int], dict[int, bytes]]:
    """The numeric and the variable-length properties of a shape."""
    plain: dict[int, int] = {}
    long: dict[int, bytes] = {}
    table = shape.first(_FOPT)
    if table is None:
        return plain, long
    pos = 6 * table.instance
    for i in range(min(table.instance, len(table.data) // 6)):
        key, value = struct.unpack_from("<HI", table.data, 6 * i)
        plain[key & 0x3FFF] = value
        if key & 0x8000:
            long[key & 0x3FFF] = table.data[pos : pos + value]
            pos += value
    return plain, long


# -- pictures -----------------------------------------------------------------


def _metafile(data: bytes, windows: bool) -> bytes | None:
    """A metafile without its Escher header, unpacked."""
    left, top, right, bottom = struct.unpack_from("<iiii", data, 4)
    packed = data[34:]
    if data[32] == 0:
        unpacker = zlib.decompressobj()
        packed = unpacker.decompress(packed, _MAX_METAFILE)
        if unpacker.unconsumed_tail:
            raise ValueError("the metafile is too large")
    if not windows:
        return packed
    # The header that carries the size of a .wmf file is not stored.
    box = [max(-32768, min(32767, v)) for v in (left, top, right, bottom)]
    head = struct.pack("<IHhhhhHI", 0x9AC6CDD7, 0, *box, 96, 0)
    check = 0
    for word in struct.unpack("<10H", head):
        check ^= word
    return head + struct.pack("<H", check) + packed


def _bitmap(dib: bytes) -> bytes:
    """A .bmp file for a bitmap stored without its file header."""
    (size,) = struct.unpack_from("<I", dib)
    if size == 12:
        colours = 1 << bits if (bits := struct.unpack_from("<H", dib, 10)[0]) <= 8 else 0
        offset = 14 + size + 3 * colours
    else:
        (bits,) = struct.unpack_from("<H", dib, 14)
        (packing,) = struct.unpack_from("<I", dib, 16)
        (used,) = struct.unpack_from("<I", dib, 32)
        colours = used or (1 << bits if bits <= 8 else 0)
        offset = 14 + size + 4 * colours + 12 * (packing == 3 and size == 40)
    return b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, offset) + dib


def _picture(blip: _Atom) -> tuple[bytes, str] | None:
    """Bytes and content type of a stored picture."""
    start = 32 if blip.instance & 1 else 16  # one or two checksums
    data = blip.data[start:]
    if blip.type in (0xF01A, 0xF01B):
        content = _metafile(data, blip.type == 0xF01B)
        return (
            (content, "image/x-wmf" if blip.type == 0xF01B else "image/x-emf") if content else None
        )
    data = data[1:]
    if blip.type in (0xF01D, 0xF02A):
        return data, "image/jpeg"
    if blip.type == 0xF01E:
        return data, "image/png"
    if blip.type == 0xF01F:
        return _bitmap(data), "image/bmp"
    return None


def _pictures(book: XlsRecords) -> list[tuple[bytes, str] | None]:
    """The pictures of the workbook, in the order shapes count them."""
    found: list[tuple[bytes, str] | None] = []
    room = 4 * _MAX_METAFILE
    for group in _atoms(book.drawing_group):
        store = group.first(_BSTORE)
        for entry in store.children if store is not None else ():
            picture = None
            if entry.type == _BSE and len(entry.data) > 36:
                blips = _atoms(entry.data[36 + entry.data[33] :])
                try:
                    picture = _picture(blips[0]) if blips and room > 0 else None
                    room -= len(picture[0]) if picture else 0
                except (struct.error, zlib.error, IndexError, ValueError):
                    logger.warning("A picture of the .xls workbook is damaged", exc_info=True)
            found.append(picture)
    return found


# -- what stands behind the shapes --------------------------------------------


@dataclass
class _Object:
    """An OBJ record with the text or chart that follows it."""

    kind: int = -1
    number: int = 0
    anchor: bytes = b""  # of a BIFF5 object, which has no shape
    text: Record | None = None
    chart: list[Record] = field(default_factory=list)


def _objects(records: Iterable[Record], biff5: bool = False) -> tuple[bytes, list[_Object]]:
    """The Escher stream of a sheet and the objects its shapes stand for."""
    stream = bytearray()
    objects: list[_Object] = []
    depth = 0
    for rec in records:
        if rec.type == BOF:
            depth += 1
        if depth > 1:
            if objects:
                objects[-1].chart.append(rec)
        elif rec.type == _MSODRAWING:
            stream += rec.data
        elif rec.type == _OBJ:
            if biff5:
                kind, number = struct.unpack_from("<HH", rec.data, 4)
                objects.append(_Object(kind, number, rec.data[8:26]))
                continue
            kind, number = -1, 0
            if len(rec.data) >= 8 and struct.unpack_from("<H", rec.data)[0] == 0x15:
                kind, number = struct.unpack_from("<HH", rec.data, 4)
            objects.append(_Object(kind, number))
            stream += b"".join(rec.parts[1:])  # more shapes, in CONTINUE records
        elif rec.type == _TXO and objects:
            objects[-1].text = rec
            stream += b"".join(rec.parts[_text_parts(rec) :])
        if rec.type == EOF:
            depth -= 1
    return bytes(stream), objects


def _object_text(rec: Record) -> tuple[str, int, int]:
    """The text of a TXO record, the font index of its first run (-1 without one), and how
    many parts of the record that takes."""
    head = rec.parts[0]
    chars, runs = struct.unpack_from("<HH", head, 10) if len(head) >= 14 else (0, 0)
    text = ""
    used = 1
    while used < len(rec.parts) and len(text) < chars:
        part = rec.parts[used]
        if not part:
            break
        text += read_string(part, 0, (len(part) - 1) // (2 if part[0] & 1 else 1))[0]
        used += 1
    font = -1
    if text and runs and used < len(rec.parts):
        first = rec.parts[used]
        font = struct.unpack_from("<H", first, 2)[0] if len(first) >= 4 else -1
        size = 0
        while used < len(rec.parts) and size < runs:
            size += len(rec.parts[used])
            used += 1
    return text[:chars], font, used


def _text_parts(rec: Record) -> int:
    return _object_text(rec)[2]


# -- one sheet ----------------------------------------------------------------


@dataclass
class _Reader:
    book: XlsRecords
    workbook: Any
    sheet: SheetDataModel
    colour: Colour
    font: Font
    pictures: list[tuple[bytes, str] | None]
    objects: Iterator[_Object]

    def _colour(self, value: int | None, default: str) -> str:
        if value is None:
            return default
        flags = value >> 24
        if flags & 0x08:
            return self.colour(value & 0xFF) or default
        if flags & 0x10:
            return default
        return f"#{value & 0xFF:02X}{value >> 8 & 0xFF:02X}{value >> 16 & 0xFF:02X}"

    def _point(self, col: int, dx: int, row: int, dy: int) -> CellAnchorPoint:
        geometry = self.sheet.geometry
        return CellAnchorPoint(
            col=col,
            col_off=round(geometry.col_size(col) * min(dx, 1024) / 1024),
            row=row,
            row_off=round(geometry.row_size(row) * min(dy, 256) / 256),
        )

    def _place(self, obj: FloatingObject, anchor: bytes) -> None:
        flags, c1, dx1, r1, dy1, c2, dx2, r2, dy2 = struct.unpack_from("<9H", anchor)
        obj.from_point = self._point(c1, dx1, r1, dy1)
        obj.to_point = self._point(c2, dx2, r2, dy2)
        kinds = {2: AnchorType.ONE_CELL, 3: AnchorType.ABSOLUTE}
        obj.anchor_type = kinds.get(flags & 3, AnchorType.TWO_CELL)
        # The size comes from the two cells; the layer works it out.
        obj.anchor_resolved = obj.anchor_type == AnchorType.TWO_CELL

    def _style(self, obj: FloatingObject, props: dict[int, int], line_only: bool) -> None:
        fill = props.get(0x01BF, 0)
        filled = bool(fill & 0x10) if fill & 0x100000 else not line_only
        obj.fill_type = "solid" if filled and not line_only else "none"
        obj.fill_color = self._colour(props.get(0x0181), "#FFFFFF")
        obj.fill_alpha = min(1.0, props.get(0x0182, 0x10000) / 0x10000)
        line = props.get(0x01FF, 0)
        obj.line_visible = bool(line & 0x08) if line & 0x080000 else True
        obj.line_color = self._colour(props.get(0x01C0), "#000000")
        obj.line_dash = _DASHES.get(props.get(0x01CE, 0), "solid")
        obj.line_width = max(1.0, props.get(0x01CB, 9525) / _EMU_PER_PX)

    def _write_text(self, obj: FloatingObject, rec: Record) -> None:
        text, font, _used = _object_text(rec)
        obj.text = text.replace("\r\n", "\n").replace("\r", "\n")
        (flags,) = struct.unpack_from("<H", rec.data)
        obj.text_align = _ALIGN.get(flags >> 1 & 7, "left")
        obj.text_valign = _VALIGN.get(flags >> 4 & 7, "top")
        found = self.font(font) if font >= 0 else None
        if found is not None:
            obj.font_family, size, obj.text_bold, obj.text_italic, colour = found
            obj.font_size = max(1, round(size))
            obj.text_color = colour or "#000000"

    def _content(self, target: _Object, shape: int, props: dict[int, int]) -> FloatingObject | None:
        """The object without its place; None for what Ledger does not draw."""
        if target.kind == _CHART:
            from atboffice.modules.spreadsheet.io.xls_charts import read_chart

            data = read_chart(self.book, target.chart, self.workbook, self.sheet)
            if data is None:
                return None
            chart = FloatingObject(kind="chart", chart_data=data, fill_color="#FFFFFF")
            chart.line_color = "#000000"
            return chart
        index = props.get(0x0104, 0)
        if shape == 75 or index:
            picture = self.pictures[index - 1] if 0 < index <= len(self.pictures) else None
            if picture is None:
                return None
            obj = FloatingObject(kind="image", image_data=picture[0], image_mime=picture[1])
            self._style(obj, props, line_only=False)
            obj.fill_type = "none"
            obj.line_visible = bool(props.get(0x01FF, 0) & 0x08)
            obj.lock_aspect = True
            return obj
        preset = _PRESETS.get(shape)
        if preset is None or target.kind in _NOT_DRAWN:
            return None
        obj = FloatingObject(kind=_KINDS.get(shape, "rect"), geometry=preset)
        self._style(obj, props, shape in _LINES)
        if target.text is not None:
            self._write_text(obj, target.text)
        return obj

    def _shape(self, atom: _Atom) -> FloatingObject | None:
        head = atom.first(_FSP)
        data = atom.first(_CLIENT_DATA)
        # Every shape with client data has its OBJ record, drawn or not.
        target = next(self.objects, None) if data is not None else None
        if head is None or target is None:
            return None
        props, long = _properties(atom)
        obj = self._content(target, head.instance, props)
        if obj is None:
            return None
        (flags,) = struct.unpack_from("<I", head.data, 4)
        obj.flip_h, obj.flip_v = bool(flags & 0x40), bool(flags & 0x80)
        angle = props.get(0x0004, 0)
        obj.rotation = ((angle - (1 << 32) if angle & 0x80000000 else angle) / 65536) % 360
        name = long.get(0x0380, b"").decode("utf-16-le", "replace").rstrip("\0")
        obj.name = name or f"{_NAMES.get(target.kind, 'Shape')} {target.number}"
        anchor = atom.first(_CLIENT_ANCHOR)
        if anchor is not None and len(anchor.data) >= 18:
            self._place(obj, anchor.data)
        return obj

    def _group(self, atom: _Atom) -> FloatingObject | None:
        """A group: its first shape is the frame, the others stand in the frame's units."""
        if not atom.children:
            return None
        frame, *members = atom.children
        group = FloatingObject(kind="group", fill_type="none", line_visible=False)
        if frame.first(_CLIENT_DATA) is not None:
            target = next(self.objects, None)
            group.name = f"Group {target.number if target is not None else 0}"
        anchor = frame.first(_CLIENT_ANCHOR)
        if anchor is not None and len(anchor.data) >= 18:
            self._place(group, anchor.data)
        units = frame.first(_FSPGR)
        x1, y1, x2, y2 = struct.unpack_from("<iiii", units.data) if units else (0, 0, 0, 0)
        for member in members:
            child = self._any(member)
            if child is None:
                continue
            own = member.children[0] if member.type == _SPGR else member
            box = own.first(_CHILD_ANCHOR)
            child.group_frac = (0.0, 0.0, 1.0, 1.0)
            if box is not None and x2 > x1 and y2 > y1:
                left, top, right, bottom = struct.unpack_from("<iiii", box.data)
                child.group_frac = (
                    (left - x1) / (x2 - x1),
                    (top - y1) / (y2 - y1),
                    (right - left) / (x2 - x1),
                    (bottom - top) / (y2 - y1),
                )
            child.z_index = len(group.children)
            group.children.append(child)
        return group if group.children else None

    def _any(self, atom: _Atom) -> FloatingObject | None:
        try:
            if atom.type == _SPGR:
                return self._group(atom)
            return self._shape(atom) if atom.type == _SP else None
        except Exception:  # one damaged object does not cost the others
            logger.warning("A drawing on %r is damaged", self.sheet.name, exc_info=True)
            return None

    def read_charts5(self, objects: list[_Object]) -> None:
        """The charts of a BIFF5 sheet, whose objects say themselves where they are."""
        for target in objects:
            try:
                obj = self._content(target, 0, {}) if target.kind == _CHART else None
                if obj is None:
                    continue
                self._place(obj, target.anchor)
            except Exception:
                logger.warning("A chart on %r is damaged", self.sheet.name, exc_info=True)
                continue
            obj.name = f"Chart {target.number}"
            obj.z_index = len(self.sheet.drawings)
            self.sheet.drawings.append(obj)

    def read(self, stream: bytes) -> None:
        for drawing in _atoms(stream):
            patriarch = drawing.first(_SPGR)
            # The first child is the sheet itself, as a shape without an object.
            for atom in patriarch.children[1:] if patriarch is not None else ():
                obj = self._any(atom)
                if obj is not None:
                    obj.z_index = len(self.sheet.drawings)
                    self.sheet.drawings.append(obj)


def import_drawings(book: XlsRecords, workbook: Any, colour: Colour, font: Font) -> None:
    """Add the drawings of every sheet. All cells must be read: charts show their values."""
    from atboffice.modules.spreadsheet.io.xlsx_drawing_shapes import number_objects

    try:
        pictures = _pictures(book)
    except Exception:
        logger.warning("Could not read the pictures of the .xls workbook", exc_info=True)
        pictures = []
    for index, sheet in enumerate(workbook.sheets):
        try:
            stream, objects = _objects(book.sheet_records(index), book.biff5)
            reader = _Reader(book, workbook, sheet, colour, font, pictures, iter(objects))
            if book.biff5:
                reader.read_charts5(objects)
            else:
                reader.read(stream)
            number_objects(sheet.drawings)
        except Exception:
            logger.warning("Could not read all drawings of %r", sheet.name, exc_info=True)


def import_chart_sheets(book: XlsRecords, workbook: Any) -> dict[int, int]:
    """Add each chart sheet as a sheet that holds the chart, as the Chart Wizard does.

    Returns where the worksheets are after that: index of worksheets -> index of sheets.
    """
    from atboffice.modules.spreadsheet.io.xls_charts import read_chart

    places: dict[int, int] = {}
    at = 0
    for position, index in enumerate(book.sheet_index):
        if index is not None:
            places[index] = at
            at += 1
            continue
        if position not in book.chart_sheets:
            continue
        name, offset = book.chart_sheets[position]
        try:
            records = list(iter_records(book.stream, offset))
            data = read_chart(book, records, workbook, workbook.sheets[0])
            if data is None:
                continue
            sheet = workbook.add_sheet(name, at)
        except Exception:
            logger.warning("Could not read the chart sheet %r", name, exc_info=True)
            continue
        sheet.extra["chart_sheet"] = True
        end = CellAnchorPoint(col=12, row=30)
        chart = FloatingObject(kind="chart", name=name, to_point=end, chart_data=data)
        chart.fill_color, chart.line_color = "#FFFFFF", "#000000"
        sheet.drawings.append(chart)
        at += 1
    return places
