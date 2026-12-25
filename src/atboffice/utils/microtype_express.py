# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""MicroType Express: the compression of the TrueType fonts Office embeds in a deck (#976).

The font is split in three blocks (tables and outlines, pushed values, instructions), each
packed with LZCOMP, a sliding window whose symbols have adaptive Huffman codes. The first
block is a font whose ``glyf`` table is stored more tightly and which has no ``loca``.
No Python library reads this, hence the decoder. ``hdmx`` and ``VDMX``, which only hold
sizes measured ahead of time, are left out of the result.
"""

from __future__ import annotations

import struct

from atboffice.utils.sfnt import FontFormatError, build_sfnt, read_tables

#: More than any font has; a damaged length must not fill the memory.
MAX_BLOCK = 64 * 1024 * 1024
_ROOT = 1


class _Bits:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def read(self, count: int) -> int:
        value = 0
        for _ in range(count):
            byte = self.data[self.pos >> 3]
            value = value << 1 | byte >> (7 - (self.pos & 7)) & 1
            self.pos += 1
        return value


class _Huffman:
    """An adaptive Huffman code: every symbol read gets a little shorter.

    The tree is in arrays ordered by falling weight, with the root at 1.
    """

    def __init__(self, bits: _Bits, size: int) -> None:
        self.bits = bits
        self.up = [i // 2 for i in range(2 * size)]
        # The two children of a node follow each other here: leaves have none.
        self.left = [2 * i for i in range(size)] + [0] * size
        self.right = [2 * i + 1 for i in range(size)] + [0] * size
        self.symbol = [-1] * size + list(range(size))
        self.leaf = [size + i for i in range(size)]
        self.weight = [1] * (2 * size)
        for i in range(size - 1, 0, -1):
            self.weight[i] = self.weight[2 * i] + self.weight[2 * i + 1]
        if size > 256:
            # The start both sides agree on: runs of equal pairs are frequent.
            for symbol in (256, 257, *[size - 3] * 12, *[size - 2] * 6):
                self._count(self.leaf[symbol])
        else:
            for symbol in (*range(size), *range(size)):
                self._count(self.leaf[symbol])

    def _count(self, node: int) -> None:
        weight, up = self.weight, self.up
        while node != _ROOT:
            own = weight[node]
            first = node - 1
            if weight[first] == own:
                # Swap with the first node of this weight, so the order holds.
                while weight[first] == own:
                    first -= 1
                first += 1
                if first > _ROOT:
                    self._swap(node, first)
                    node = first
            weight[node] = own + 1
            node = up[node]
        weight[_ROOT] += 1

    def _swap(self, a: int, b: int) -> None:
        left, right, symbol, up = self.left, self.right, self.symbol, self.up
        left[a], left[b] = left[b], left[a]
        right[a], right[b] = right[b], right[a]
        symbol[a], symbol[b] = symbol[b], symbol[a]
        for node in (a, b):
            if symbol[node] < 0:
                up[left[node]] = up[right[node]] = node
            else:
                self.leaf[symbol[node]] = node

    def read(self) -> int:
        bits = self.bits
        data, pos = bits.data, bits.pos
        left, right, symbol = self.left, self.right, self.symbol
        node = _ROOT
        while symbol[node] < 0:
            node = right[node] if data[pos >> 3] >> (7 - (pos & 7)) & 1 else left[node]
            pos += 1
        bits.pos = pos
        found = symbol[node]
        self._count(node)
        return found


def _window() -> bytearray:
    """What the sliding window holds before the first byte."""
    window = bytearray()
    for i in range(32):
        for j in range(96):
            window += bytes((i, j))
    for i in range(256):
        window += bytes((i,)) * 4
    return window


def unpack_block(data: bytes) -> bytes:
    """Undo LZCOMP."""
    bits = _Bits(data)
    has_runs = bits.read(1)
    distances, lengths = _Huffman(bits, 8), _Huffman(bits, 8)
    size = bits.read(24)
    if size > MAX_BLOCK:
        raise FontFormatError(f"a block of {size} bytes is too large")
    digits = 1  # of three bits each, enough for a distance over the whole block
    while 1 << 3 * digits < size:
        digits += 1
    pairs = 256 + 8 * digits  # copies of two bytes from 2, 4 and 6 bytes back
    symbols = _Huffman(bits, pairs + 3)
    out = _window()
    start = len(out)
    end = start + size
    while len(out) < end:
        symbol = symbols.read()
        if symbol < 256:
            out.append(symbol)
            continue
        if symbol >= pairs:
            out.append(out[-2 * (symbol - pairs + 1)])
            continue
        more, part = divmod(symbol - 256, 8)
        length = part & 3
        while part & 4:
            part = lengths.read()
            length = length << 2 | part & 3
        distance = 0
        for _ in range(more + 1):
            distance = distance << 3 | distances.read()
        distance += 1
        length += 3 if distance >= 512 else 2
        source = len(out) - distance - length + 1
        if source < 0 or length > end - len(out):
            raise FontFormatError("a copy reaches outside the font")
        out += out[source : source + length]
    block = bytes(out[start:])
    return _expand_runs(block) if has_runs and block else block


def _expand_runs(data: bytes) -> bytes:
    """Undo the run lengths: the first byte marks (count, value) pairs; a count of 0 is it."""
    mark, out, pos = data[0], bytearray(), 1
    while pos < len(data):
        byte = data[pos]
        pos += 1
        if byte != mark:
            out.append(byte)
            continue
        count = data[pos]
        pos += 1
        if count == 0:
            out.append(mark)
        else:
            out += data[pos : pos + 1] * count
            pos += 1
    return bytes(out)


class _Reader:
    """Reads one block from front to back."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def take(self, count: int) -> bytes:
        found = self.data[self.pos : self.pos + count]
        if len(found) != count:
            raise FontFormatError("the font ends too early")
        self.pos += count
        return found

    def byte(self) -> int:
        return self.take(1)[0]

    def short(self) -> int:
        return int.from_bytes(self.take(2), "big", signed=True)

    def packed_ushort(self) -> int:
        code = self.byte()
        if code == 253:
            return int.from_bytes(self.take(2), "big")
        if code == 254:
            return self.byte() + 506
        return self.byte() + 253 if code == 255 else code

    def packed_short(self, code: int) -> int:
        """The value that starts with the byte ``code``."""
        if code == 253:
            return self.short()
        sign = 1
        if code == 250:
            sign, code = -1, self.byte()
        if code == 255:
            code = self.byte() + 250
        elif code == 254:
            code = self.byte() + 500
        return sign * code


def _pushed_values(reader: _Reader, count: int) -> list[int]:
    values: list[int] = []
    while len(values) < count:
        code = reader.byte()
        if code not in (251, 252):
            values.append(reader.packed_short(code))
            continue
        # Every other value is the last but one again.
        if len(values) < 2:
            raise FontFormatError("a repeated value has nothing to repeat")
        again = values[-2]
        values.append(again)
        for _ in range(1 if code == 251 else 2):
            values += (reader.packed_short(reader.byte()), again)
    if len(values) != count:
        raise FontFormatError("too many pushed values")
    return values


def _push_instructions(values: list[int]) -> bytes:
    """TrueType instructions that push ``values`` in order."""
    out, pos = bytearray(), 0
    while pos < len(values):
        small = 0 <= values[pos] <= 255
        end = pos
        while end < len(values) and end - pos < 255 and (0 <= values[end] <= 255) == small:
            end += 1
        count = end - pos
        if count <= 8:
            out.append((0xB0 if small else 0xB8) + count - 1)  # PUSHB, PUSHW
        else:
            out += bytes((0x40 if small else 0x41, count))  # NPUSHB, NPUSHW
        for value in values[pos:end]:
            out += bytes((value,)) if small else struct.pack(">H", value & 0xFFFF)
        pos = end
    return bytes(out)


class _Glyphs:
    """Rebuilds ``glyf`` and ``loca`` from the three blocks."""

    def __init__(self, outlines: bytes, pushed: bytes, code: bytes) -> None:
        self.outlines = _Reader(outlines)
        self.pushed = _Reader(pushed)
        self.code = _Reader(code)

    def tables(self, count: int) -> tuple[bytes, bytes]:
        glyf, offsets = bytearray(), [0]
        for _ in range(count):
            glyf += self._glyph()
            glyf += b"\0" * (-len(glyf) % 4)
            offsets.append(len(glyf))
        return bytes(glyf), struct.pack(f">{len(offsets)}I", *offsets)

    def _glyph(self) -> bytes:
        read = self.outlines
        contours = read.short()
        if contours == 0:
            return b""
        if contours < 0:
            return self._composite(contours)
        box = b""
        if contours == 0x7FFF:  # the box does not follow from the points
            contours = read.short()
            box = read.take(8)
        ends, last = [], -1
        for index in range(contours):
            last = read.packed_ushort() + (last if index else 0)
            ends.append(last)
        if last > 0xFFFF:
            raise FontFormatError("a glyph has too many points")
        points = self._points(last + 1)
        if not box:
            xs, ys = [p[0] for p in points] or [0], [p[1] for p in points] or [0]
            box = struct.pack(">4h", min(xs), min(ys), max(xs), max(ys))
        instructions = self._instructions()
        return b"".join(
            (
                struct.pack(">h", contours),
                box,
                struct.pack(f">{contours}H", *ends),
                struct.pack(">H", len(instructions)),
                instructions,
                _pack_points(points),
            )
        )

    def _composite(self, contours: int) -> bytes:
        read = self.outlines
        out = bytearray(struct.pack(">h", contours) + read.take(8))
        while True:
            head = read.take(4)
            flags = int.from_bytes(head[:2], "big")
            size = 4 if flags & 0x0001 else 2
            size += 2 if flags & 0x0008 else 4 if flags & 0x0040 else 8 if flags & 0x0080 else 0
            out += head + read.take(size)
            if not flags & 0x0020:
                break
        if flags & 0x0100:
            instructions = self._instructions()
            out += struct.pack(">H", len(instructions)) + instructions
        return bytes(out)

    def _instructions(self) -> bytes:
        pushes = self.outlines.packed_ushort()
        size = self.outlines.packed_ushort()
        return _push_instructions(_pushed_values(self.pushed, pushes)) + self.code.take(size)

    def _points(self, count: int) -> list[tuple[int, int, bool]]:
        """The points as (x, y, on the curve)."""
        read = self.outlines
        points, x, y = [], 0, 0
        for flag in read.take(count):
            kind = flag & 0x7F
            sign_x = 1 if kind & 1 else -1
            sign_y = 1 if kind & 2 else -1
            if kind < 10:
                dx, dy = 0, sign_x * (((kind & 14) << 7) + read.byte())
            elif kind < 20:
                dx, dy = sign_x * ((((kind - 10) & 14) << 7) + read.byte()), 0
            elif kind < 84:
                high, low = kind - 20, read.byte()
                dx = sign_x * (1 + (high & 0x30) + (low >> 4))
                dy = sign_y * (1 + ((high & 0x0C) << 2) + (low & 0x0F))
            elif kind < 120:
                high = kind - 84
                a, b = read.take(2)
                dx = sign_x * (1 + (high // 12 << 8) + a)
                dy = sign_y * (1 + (high % 12 >> 2 << 8) + b)
            elif kind < 124:
                a, b, c = read.take(3)
                dx, dy = sign_x * ((a << 4) + (b >> 4)), sign_y * (((b & 0x0F) << 8) + c)
            else:
                a, b, c, d = read.take(4)
                dx, dy = sign_x * ((a << 8) + b), sign_y * ((c << 8) + d)
            x, y = x + dx, y + dy
            points.append((x, y, not flag & 0x80))
        if any(not -32768 <= v <= 32767 for p in points for v in p[:2]):
            raise FontFormatError("a point lies outside the em square's range")
        return points


def _pack_points(points: list[tuple[int, int, bool]]) -> bytes:
    """Flags and coordinates of a simple glyph."""
    flags, xs, ys = bytearray(), bytearray(), bytearray()
    old = (0, 0)
    for x, y, on_curve in points:
        flag = int(on_curve)
        for delta, short, same, out in (
            (x - old[0], 0x02, 0x10, xs),
            (y - old[1], 0x04, 0x20, ys),
        ):
            if delta == 0:
                flag |= same
            elif -256 < delta < 256:
                flag |= short | (same if delta > 0 else 0)
                out.append(abs(delta))
            else:
                out += struct.pack(">H", delta & 0xFFFF)
        flags.append(flag)
        old = (x, y)
    return bytes(flags + xs + ys)


def _control_values(data: bytes) -> bytes:
    """The ``cvt`` table from its differences."""
    read = _Reader(data)
    count, value, out = int.from_bytes(read.take(2), "big"), 0, bytearray()
    for _ in range(count):
        code = read.byte()
        if code < 238:
            delta = code
        elif code == 238:
            delta = read.short()
        elif code < 248:
            delta = -((code - 239) * 238 + read.byte())
        else:
            delta = (code - 247) * 238 + read.byte()
        value = value + delta & 0xFFFF
        out += struct.pack(">H", value)
    return bytes(out)


def unpack_font(data: bytes) -> bytes:
    """The TrueType font in ``data``."""
    if len(data) < 10:
        raise FontFormatError("the font ends too early")
    second, third = int.from_bytes(data[4:7], "big"), int.from_bytes(data[7:10], "big")
    if not 10 <= second <= third <= len(data):
        raise FontFormatError("the blocks of the font are out of order")
    try:
        first = unpack_block(data[10:second])
        tables = read_tables(first)
        if b"glyf" in tables:
            head = bytearray(tables[b"head"])
            count = int.from_bytes(tables[b"maxp"][4:6], "big")
            glyphs = _Glyphs(
                tables[b"glyf"], unpack_block(data[second:third]), unpack_block(data[third:])
            )
            tables[b"glyf"], tables[b"loca"] = glyphs.tables(count)
            struct.pack_into(">h", head, 50, 1)  # long offsets in loca
            tables[b"head"] = bytes(head)
            if b"cvt " in tables:
                tables[b"cvt "] = _control_values(tables[b"cvt "])
    except (IndexError, KeyError, struct.error) as exc:
        raise FontFormatError(f"the font is damaged: {exc!r}") from exc
    for tag in (b"hdmx", b"VDMX", b"DSIG"):
        tables.pop(tag, None)
    return build_sfnt(first[:4], tables)
