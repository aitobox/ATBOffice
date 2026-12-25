# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""The table directory of TrueType and OpenType files, and the names a font goes by."""

from __future__ import annotations

import struct

TRUETYPE = b"\x00\x01\x00\x00"
OPENTYPE = b"OTTO"
COLLECTION = b"ttcf"
_MAX_TABLES = 256  # fonts have about twenty
#: The first bytes of the font files Qt reads.
FONT_TAGS = (TRUETYPE, OPENTYPE, COLLECTION, b"true")


class FontFormatError(ValueError):
    """The data is not a font that can be read."""


def read_tables(font: bytes) -> dict[bytes, bytes]:
    """The tables of a single font by tag."""
    if len(font) < 12 or font[:4] not in FONT_TAGS or font[:4] == COLLECTION:
        raise FontFormatError("not a single TrueType or OpenType font")
    count = struct.unpack_from(">H", font, 4)[0]
    if count > _MAX_TABLES or len(font) < 12 + 16 * count:
        raise FontFormatError("the table directory is damaged")
    tables: dict[bytes, bytes] = {}
    for i in range(count):
        tag, _checksum, offset, length = struct.unpack_from(">4sIII", font, 12 + 16 * i)
        if offset + length > len(font):
            raise FontFormatError(f"table {tag!r} reaches past the end of the font")
        tables[tag] = font[offset : offset + length]
    return tables


def _checksum(data: bytes) -> int:
    padded = data + b"\0" * (-len(data) % 4)
    return sum(struct.unpack(f">{len(padded) // 4}I", padded)) & 0xFFFFFFFF


def build_sfnt(version: bytes, tables: dict[bytes, bytes]) -> bytes:
    """A font file with ``tables`` and correct checksums."""
    tables = dict(sorted(tables.items()))
    head = tables.get(b"head", b"")
    if len(head) >= 12:
        tables[b"head"] = head[:8] + bytes(4) + head[12:]
    count = len(tables)
    power = max(count, 1).bit_length() - 1
    search = 16 << power
    out = bytearray(struct.pack(">4s4H", version, count, search, power, 16 * count - search))
    offset = 12 + 16 * count
    for tag, data in tables.items():
        out += struct.pack(">4sIII", tag, _checksum(data), offset, len(data))
        offset += len(data) + -len(data) % 4
    starts: dict[bytes, int] = {}
    for tag, data in tables.items():
        starts[tag] = len(out)
        out += data + b"\0" * (-len(data) % 4)
    if len(head) >= 12:
        adjustment = (0xB1B0AFBA - _checksum(bytes(out))) & 0xFFFFFFFF
        struct.pack_into(">I", out, starts[b"head"] + 8, adjustment)
    return bytes(out)


def rename_font(font: bytes, family: str, style: str, postscript: str) -> bytes:
    """``font`` with other names; ``postscript`` is plain ASCII without spaces.

    Embedded fonts call themselves by names of another language, or by a family that several
    faces share, while the document knows each by one name of its own.
    """
    tables = read_tables(font)
    texts = {1: family, 2: style, 4: f"{family} {style}", 6: postscript}
    records, strings = b"", b""
    for name_id, text in texts.items():
        data = text.encode("utf-16-be")
        # Windows, Unicode, English (United States)
        records += struct.pack(">6H", 3, 1, 0x409, name_id, len(data), len(strings))
        strings += data
    header = struct.pack(">3H", 0, len(texts), 6 + len(records))
    tables[b"name"] = header + records + strings
    return build_sfnt(font[:4], tables)
