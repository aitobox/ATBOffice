# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The state and colours of a Microsoft Forms control in its binary part (#1220).

Check boxes, option buttons, toggle buttons, text, list and combo boxes are all stored as a
``MorphDataControl`` (MS-OFORMS 2.2.5): the class id, the version and size, a 64-bit mask of
the properties that follow, those of a fixed size, and then the strings.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

#: Size of each property in the data block, by its bit in the mask, in the order they are
#: stored. A property starts at a multiple of its size. ``fSize`` (8) has no entry there.
_SIZES = {
    0: 4,  # VariousPropertyBits
    1: 4,  # BackColor
    2: 4,  # ForeColor
    3: 4,  # MaxLength
    4: 1,  # BorderStyle
    5: 1,  # ScrollBars
    6: 1,  # DisplayStyle
    7: 1,  # MousePointer
    9: 2,  # PasswordChar
    10: 4,  # ListWidth
    11: 2,  # BoundColumn
    12: 2,  # TextColumn
    13: 2,  # ColumnCount
    14: 2,  # ListRows
    15: 2,  # cColumnInfo
    16: 1,  # MatchEntry
    17: 1,  # ListStyle
    18: 1,  # ShowDropButtonWhen
    20: 1,  # DropButtonStyle
    21: 1,  # MultiSelect
    22: 4,  # length of Value
    23: 4,  # length of Caption
    24: 4,  # PicturePosition
    25: 4,  # BorderColor
    26: 4,  # SpecialEffect
    27: 2,  # MouseIcon
    28: 2,  # Picture
    29: 2,  # Accelerator
    32: 4,  # length of GroupName
}
_BITS, _BACK, _FORE, _SIZE, _VALUE = 0, 1, 2, 8, 22
#: ``fBackStyle`` of VariousPropertyBits: the background is painted.
_OPAQUE = 0x8
_CLASS_ID = 16
_HEADER = _CLASS_ID + 12

#: Windows' system colours by index, as Windows 10 sets them.
_SYSTEM = (
    "#C8C8C8 #000000 #99B4D1 #BFCDDB #F0F0F0 #FFFFFF #646464 #000000 #000000 #000000 #B4B4B4 "
    "#F4F7FC #ABABAB #0078D7 #FFFFFF #F0F0F0 #A0A0A0 #6D6D6D #000000 #000000 #FFFFFF #696969 "
    "#E3E3E3 #000000 #FFFFE1"
).split()


@dataclass(frozen=True)
class MorphData:
    """What a control states; None for what it leaves out."""

    value: str | None = None
    back_color: int | None = None
    fore_color: int | None = None
    opaque: bool = True


def ole_color(raw: int) -> str | None:
    """An ``OLE_COLOR`` as "#RRGGBB": ``0x00BBGGRR``, or a system colour ``0x800000NN``."""
    raw &= 0xFFFFFFFF
    kind = raw >> 24
    if kind == 0x80:
        index = raw & 0xFFFFFF
        return _SYSTEM[index] if index < len(_SYSTEM) else None
    if kind in (0x00, 0x02):  # 0x02: the nearest colour of the palette
        return f"#{raw & 0xFF:02X}{raw >> 8 & 0xFF:02X}{raw >> 16 & 0xFF:02X}"
    return None


def parse_morph_data(data: bytes) -> MorphData | None:
    """The properties in an ``activeX*.bin``; None when it is damaged or something else."""
    if len(data) < _HEADER or data[_CLASS_ID : _CLASS_ID + 2] != b"\x00\x02":
        return None
    mask = struct.unpack_from("<Q", data, _CLASS_ID + 4)[0]
    found: dict[int, int] = {}
    pos = _HEADER  # a multiple of 4 from the version on, as the alignment asks for
    try:
        for bit, size in _SIZES.items():
            if not mask >> bit & 1:
                continue
            pos = -(-pos // size) * size
            found[bit] = struct.unpack_from({1: "<B", 2: "<H", 4: "<I"}[size], data, pos)[0]
            pos += size
    except struct.error:
        return None
    pos = -(-pos // 4) * 4 + (8 if mask >> _SIZE & 1 else 0)
    value = None
    if _VALUE in found:  # the first string; the high bit says that it has a byte a letter
        length = found[_VALUE] & 0x7FFFFFFF
        raw = data[pos : pos + length]
        if len(raw) < length:
            return None
        value = raw.decode("latin-1" if found[_VALUE] >> 31 else "utf-16-le", errors="replace")
    return MorphData(
        value=value,
        back_color=found.get(_BACK),
        fore_color=found.get(_FORE),
        opaque=bool(found.get(_BITS, _OPAQUE) & _OPAQUE),
    )
