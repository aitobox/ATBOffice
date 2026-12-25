# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Programmatic legacy Office (.xls, .doc, .ppt) fixtures for regression tests.

Generates clean BIFF8 .xls workbooks, SpreadsheetML 2003 .xls XML files,
corrupt .xls payloads, and OLE2 .doc/.ppt stubs without checked-in binary fuzz files.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Sequence
from typing import Any

from atboffice.vfs.crypto import CFB_SIGNATURE

_ENDOFCHAIN = 0xFFFFFFFE
_FREESECT = 0xFFFFFFFF
_FATSECT = 0xFFFFFFFD


def _rec(rid: int, data: bytes = b"") -> bytes:
    """Pack a single BIFF8 record header + payload."""
    return struct.pack("<HH", rid, len(data)) + data


def _biff_str(text: str) -> bytes:
    """Pack a BIFF8 16-bit length Unicode string."""
    raw = text.encode("utf-16le")
    return struct.pack("<HB", len(text), 1) + raw


def _biff_short_str(text: str) -> bytes:
    """Pack a BIFF8 8-bit length ASCII string (BoundSheet name / font name)."""
    raw = text.encode("ascii")
    return struct.pack("<BB", len(raw), 0) + raw


def build_biff8_xls(
    sheets: Sequence[
        tuple[str, dict[tuple[int, int], Any], Sequence[tuple[int, int, int, int]]]
    ] = (
        ("Sheet1", {(0, 0): 0, (0, 1): 1, (1, 0): 0.1, (0, 2): "Hello"}, [(0, 0, 1, 1)]),
        ("Sheet2", {(0, 0): True}, []),
        ("Sheet3", {(0, 0): "End"}, []),
    ),
    *,
    global_records: bytes = b"",
    sheet_records: dict[int, bytes] | None = None,
) -> bytes:
    """Build a valid minimal BIFF8 (.xls) OLE2 Compound File in memory.

    ``global_records`` go behind the sheet list and ``sheet_records`` (by sheet index)
    behind the cells, both as packed by :func:`_rec`.
    """
    pre = bytearray()
    # BOF (Workbook globals, BIFF8)
    pre += _rec(0x0809, struct.pack("<HHHHII", 0x0600, 0x0005, 0x0DBB, 0x07CC, 0, 0x00000006))
    # CODEPAGE = UTF-16LE (1200)
    pre += _rec(0x0042, struct.pack("<H", 1200))
    # DATEMODE = 1900
    pre += _rec(0x0022, struct.pack("<H", 0))
    # 4 FONT records (font index 4 is reserved in BIFF8)
    font_data = struct.pack("<HHHHHBBBBB", 200, 0, 0x7FFF, 400, 0, 0, 0, 0, 0, 0) + _biff_short_str(
        "Arial"
    )
    for _ in range(4):
        pre += _rec(0x0031, font_data)
    # 16 XF records (XF 15 is default cell XF)
    for idx in range(16):
        xf_type = 0x0001 if idx == 15 else 0xFFF5
        pre += _rec(0x00E0, struct.pack("<HHHBBBBIIII", 0, 0, xf_type, 0, 0, 0, 0, 0, 0, 0, 0))

    sheet_blobs: list[bytes] = []
    for index, (_name, cells, merges) in enumerate(sheets):
        sb = bytearray()
        # BOF (Worksheet, BIFF8)
        sb += _rec(0x0809, struct.pack("<HHHHII", 0x0600, 0x0010, 0x0DBB, 0x07CC, 0, 0x00000006))
        max_r = max((r for r, _ in cells), default=0) + 1
        max_c = max((c for _, c in cells), default=0) + 1
        sb += _rec(0x0200, struct.pack("<IIHHH", 0, max_r, 0, max_c, 0))
        for (r, c), val in sorted(cells.items()):
            if isinstance(val, bool):
                sb += _rec(0x0205, struct.pack("<HHHBB", r, c, 15, 1 if val else 0, 0))
            elif isinstance(val, (int, float)):
                sb += _rec(0x0203, struct.pack("<HHHd", r, c, 15, float(val)))
            else:
                sb += _rec(0x0204, struct.pack("<HHH", r, c, 15) + _biff_str(str(val)))
        if merges:
            mdata = struct.pack("<H", len(merges))
            for r1, c1, r2, c2 in merges:
                mdata += struct.pack("<HHHH", r1, r2, c1, c2)
            sb += _rec(0x00E5, mdata)
        sb += (sheet_records or {}).get(index, b"")
        sb += _rec(0x000A)  # EOF
        sheet_blobs.append(bytes(sb))

    bs_sizes = [4 + 4 + 2 + len(_biff_short_str(name)) for name, _, _ in sheets]
    offset = len(pre) + sum(bs_sizes) + len(global_records) + 4
    bs_part = bytearray()
    for (name, _, _), blob in zip(sheets, sheet_blobs):
        bs_part += _rec(0x0085, struct.pack("<IH", offset, 0) + _biff_short_str(name))
        offset += len(blob)

    workbook_stream = (
        bytes(pre) + bytes(bs_part) + global_records + _rec(0x000A) + b"".join(sheet_blobs)
    )
    # Pad stream to >= 4096 bytes so xlrd reads it via regular FAT rather than MiniFAT.
    padded_len = max(4096, ((len(workbook_stream) + 511) // 512) * 512)
    padded_stream = workbook_stream + b"\x00" * (padded_len - len(workbook_stream))
    n_stream_sectors = padded_len // 512

    # Compute FAT sector count (sectors 0..n_fat-1 = FAT, n_fat = Directory, rest = Workbook).
    n_fat_sectors = 1
    while n_fat_sectors * 128 < n_fat_sectors + 1 + n_stream_sectors:
        n_fat_sectors += 1

    dir_sector_idx = n_fat_sectors
    stream_start_idx = n_fat_sectors + 1
    total_fat_entries = n_fat_sectors * 128
    fat = [_FREESECT] * total_fat_entries
    for i in range(n_fat_sectors):
        fat[i] = _FATSECT
    fat[dir_sector_idx] = _ENDOFCHAIN
    for i in range(n_stream_sectors):
        fat[stream_start_idx + i] = (
            stream_start_idx + i + 1 if i + 1 < n_stream_sectors else _ENDOFCHAIN
        )

    fat_bytes = struct.pack(f"<{total_fat_entries}I", *fat)

    def _dir_entry(name: str, etype: int, start_sec: int, size: int, child: int = -1) -> bytes:
        nm = name.encode("utf-16le") + b"\x00\x00"
        nm_len = len(nm)
        return (
            nm.ljust(64, b"\x00")
            + struct.pack(
                "<HBBiii16sIQQII",
                nm_len,
                etype,
                1,
                -1,
                -1,
                child,
                b"\x00" * 16,
                0,
                0,
                0,
                start_sec,
                size,
            )
            + b"\x00" * 4
        )

    d0 = _dir_entry("Root Entry", 5, _ENDOFCHAIN, 0, child=1)
    d1 = _dir_entry("Workbook", 2, stream_start_idx, padded_len)
    dir_sector = (d0 + d1).ljust(512, b"\x00")

    hdr = bytearray(512)
    hdr[0:8] = CFB_SIGNATURE
    struct.pack_into("<HHHHHH", hdr, 24, 0x003E, 0x0003, 0xFFFE, 9, 6, 0)
    struct.pack_into(
        "<IIIIIIII",
        hdr,
        44,
        n_fat_sectors,
        dir_sector_idx,
        0,
        0x1000,
        _ENDOFCHAIN,
        0,
        _ENDOFCHAIN,
        0,
    )
    difat = list(range(n_fat_sectors)) + [_FREESECT] * (109 - n_fat_sectors)
    struct.pack_into("<109I", hdr, 76, *difat)

    assert math.ceil(padded_len / 512) == n_stream_sectors
    return bytes(hdr) + fat_bytes + dir_sector + padded_stream


def build_xmlss_xls(rows: int = 120) -> bytes:
    """Build a valid SpreadsheetML 2003 XML workbook named .xls."""
    row_xml = "".join(
        f'<Row><Cell><Data ss:Type="String">K{r}</Data></Cell>'
        f'<Cell><Data ss:Type="Number">{r}</Data></Cell></Row>'
        for r in range(1, rows + 1)
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<?mso-application progid="Excel.Sheet"?>\n'
        '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"\n'
        ' xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">\n'
        ' <Worksheet ss:Name="Sheet1">\n'
        f"  <Table>{row_xml}</Table>\n"
        " </Worksheet>\n"
        "</Workbook>\n"
    )
    return xml.encode("utf-8")


def build_corrupt_xls(variant: int = 0) -> bytes:
    """Build deterministic corrupt .xls payloads."""
    if variant == 0:
        return CFB_SIGNATURE + b"\x00" * 504 + "Workbook".encode("utf-16le") + b"\xff\xfeCORRUPT"
    return b"\x09\x08\x10\x00CORRUPT_BIFF_STREAM" + b"\x00" * 64


def build_legacy_doc() -> bytes:
    """Build a minimal legacy OLE2 binary .doc stub recognized by compound-file probers."""
    return CFB_SIGNATURE + b"\x00" * 504 + "WordDocument".encode("utf-16le") + b"\x00" * 512


def build_legacy_ppt() -> bytes:
    """Build a minimal legacy OLE2 binary .ppt stub recognized by compound-file probers."""
    return CFB_SIGNATURE + b"\x00" * 504 + "PowerPoint Document".encode("utf-16le") + b"\x00" * 512
