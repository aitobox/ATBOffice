# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for pure Python WMF/EMF metafile player and renderer."""

import struct

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter


def create_synthetic_wmf() -> bytes:
    """Build a minimal valid placeable WMF file with rectangle and text records."""
    # Placeable header (22 bytes)
    key = 0x9AC6CDD7
    hmf = 0
    left, top, right, bottom = 0, 0, 100, 100
    inch = 1440
    reserved = 0

    # Calculate checksum: XOR of the 10 16-bit words
    header_words = struct.pack("<IHhhhhHI", key, hmf, left, top, right, bottom, inch, reserved)
    words = struct.unpack("<10H", header_words)
    checksum = 0
    for w in words:
        checksum ^= w

    placeable_hdr = header_words + struct.pack("<H", checksum)

    # Standard WMF Header (18 bytes = 9 words)
    # file_type=1 (memory), header_size=9, version=0x0300, file_size (words)
    # num_objects=2, max_record_size, num_params=0
    # We will compute file_size and max_record_size after accumulating records
    records = bytearray()

    def add_rec(fn: int, params: bytes):
        size_words = 3 + len(params) // 2
        records.extend(struct.pack("<IH", size_words, fn) + params)

    # SETWINDOWORG: y=0, x=0
    add_rec(0x020B, struct.pack("<hh", 0, 0))
    # SETWINDOWEXT: y=100, x=100
    add_rec(0x020C, struct.pack("<hh", 100, 100))
    # CREATEPENINDIRECT: style=0, width=2, color=0x000000FF (Red in BGR)
    add_rec(0x02FA, struct.pack("<HhHH", 0, 2, 0x00FF, 0x0000))
    # SELECTOBJECT: index=0
    add_rec(0x012D, struct.pack("<H", 0))
    # CREATEBRUSHINDIRECT: style=0 (solid), color=0x0000FF00 (Green in BGR), hatch=0
    add_rec(0x02FC, struct.pack("<HIH", 0, 0x0000FF00, 0))
    # SELECTOBJECT: index=1
    add_rec(0x012D, struct.pack("<H", 1))
    # RECTANGLE: b=80, r=80, t=20, l=20
    add_rec(0x041B, struct.pack("<hhhh", 80, 80, 20, 20))
    # ELLIPSE: b=70, r=70, t=30, l=30
    add_rec(0x0418, struct.pack("<hhhh", 70, 70, 30, 30))
    # POLYGON: count=3, pts: (25, 25), (75, 25), (50, 75)
    add_rec(0x0324, struct.pack("<h", 3) + struct.pack("<6h", 25, 25, 75, 25, 50, 75))
    # EOF: fn=0x0000
    add_rec(0x0000, b"")

    total_words = 9 + len(records) // 2
    wmf_hdr = struct.pack("<HHHIHIH", 1, 9, 0x0300, total_words, 2, 32, 0)

    return placeable_hdr + wmf_hdr + bytes(records)


def create_synthetic_emf() -> bytes:
    """Build a minimal valid EMF file with EMR_HEADER, EMR_RECTANGLE, EMR_POLYGON16 and EMR_EOF."""
    records = bytearray()

    def add_rec(rec_type: int, payload: bytes):
        size = 8 + len(payload)
        # 4-byte align payload
        pad = (4 - (len(payload) % 4)) % 4
        size += pad
        records.extend(struct.pack("<II", rec_type, size) + payload + (b"\x00" * pad))

    # EMR_SETMAPMODE (17)
    add_rec(17, struct.pack("<I", 1))  # MM_TEXT
    # EMR_SELECTOBJECT (37): Stock BLACK_PEN (0x80000007)
    add_rec(37, struct.pack("<I", 0x80000007))
    # EMR_SELECTOBJECT (37): Stock LTGRAY_BRUSH (0x80000001)
    add_rec(37, struct.pack("<I", 0x80000001))
    # EMR_RECTANGLE (43): bounds left=10, top=10, right=90, bottom=90
    add_rec(43, struct.pack("<iiii", 10, 10, 90, 90))
    # EMR_ELLIPSE (42): bounds left=20, top=20, right=80, bottom=80
    add_rec(42, struct.pack("<iiii", 20, 20, 80, 80))
    # EMR_POLYGON16 (86): rclBounds (4*4), count=3, pts: (15, 15), (85, 15), (50, 85)
    poly_payload = (
        struct.pack("<iiii", 15, 15, 85, 85)
        + struct.pack("<I", 3)
        + struct.pack("<6h", 15, 15, 85, 15, 50, 85)
    )
    add_rec(86, poly_payload)
    # EMR_EOF (14): nPalEntries=0, offPalEntries=0, nSizeLast=0
    add_rec(14, struct.pack("<III", 0, 0, 0))

    # EMF Header: EMR_HEADER (type=1)
    # Header total size = 88 bytes
    header_size = 88
    total_bytes = header_size + len(records)
    num_records = 1 + 7  # header + 7 added records

    # rclBounds = (0, 0, 100, 100)
    # rclFrame = (0, 0, 2540, 2540)  # 25.4mm = 1 inch
    # dSignature = 0x464D4520 (' EMF')
    # nVersion = 0x00010000
    # nBytes = total_bytes
    # nRecords = num_records
    # nHandles = 5
    # sReserved = 0
    # nDescription = 0, offDescription = 0
    # nPalEntries = 0
    # szlDevice = (1920, 1080)
    # szlMillimeters = (508, 285)
    emf_hdr = (
        struct.pack("<II", 1, header_size)
        + struct.pack("<iiii", 0, 0, 100, 100)
        + struct.pack("<iiii", 0, 0, 2540, 2540)
        + struct.pack("<IIII", 0x464D4520, 0x00010000, total_bytes, num_records)
        + struct.pack("<HHII", 5, 0, 0, 0)
        + struct.pack("<I", 0)
        + struct.pack("<ii", 1920, 1080)
        + struct.pack("<ii", 508, 285)
    )

    return emf_hdr + bytes(records)


def test_import_metafile_player():
    from atboffice.vfs.metafile_player import (
        MetafilePlayer,
        is_emf,
        is_wmf,
    )

    assert MetafilePlayer is not None
    assert is_wmf is not None
    assert is_emf is not None


def test_format_detection():
    from atboffice.vfs.metafile_player import is_emf, is_wmf

    wmf_bytes = create_synthetic_wmf()
    emf_bytes = create_synthetic_emf()

    assert is_wmf(wmf_bytes) is True
    assert is_emf(wmf_bytes) is False

    assert is_emf(emf_bytes) is True
    assert is_wmf(emf_bytes) is False

    assert is_wmf(b"invalid data") is False
    assert is_emf(b"invalid data") is False
    assert is_wmf(b"") is False
    assert is_emf(b"") is False


def test_wmf_rendering():
    from atboffice.vfs.metafile_player import MetafilePlayer, render_metafile_to_image

    wmf_bytes = create_synthetic_wmf()

    img = render_metafile_to_image(wmf_bytes, kind="wmf", max_px=200)
    assert isinstance(img, QImage)
    assert img.width() > 0
    assert img.height() > 0
    assert not img.isNull()

    # Check player class direct invocation
    player = MetafilePlayer()
    out_img = QImage(120, 120, QImage.Format.Format_ARGB32)
    out_img.fill(0)
    p = QPainter(out_img)
    ok = player.play(wmf_bytes, p, QRectF(0, 0, 120, 120), kind="wmf")
    p.end()

    assert ok is True


def test_emf_rendering():
    from atboffice.vfs.metafile_player import render_metafile_to_image

    emf_bytes = create_synthetic_emf()

    img = render_metafile_to_image(emf_bytes, kind="emf", max_px=200)
    assert isinstance(img, QImage)
    assert img.width() > 0
    assert img.height() > 0
    assert not img.isNull()

    # Check player direct rendering to bytes (PNG)
    from atboffice.vfs.metafile_player import render_metafile_to_bytes

    png_bytes = render_metafile_to_bytes(emf_bytes, kind="emf", format="PNG", max_px=150)
    assert png_bytes is not None
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")


def test_invalid_and_corrupt_data():
    from atboffice.vfs.metafile_player import (
        MetafilePlayer,
        render_metafile_to_bytes,
        render_metafile_to_image,
    )

    assert render_metafile_to_image(b"") is None
    assert render_metafile_to_image(b"random gibberish string") is None
    assert render_metafile_to_bytes(b"short", max_px=100) is None

    player = MetafilePlayer()
    out_img = QImage(50, 50, QImage.Format.Format_ARGB32)
    p = QPainter(out_img)
    assert player.play(b"", p) is False
    assert player.play(b"truncate", p) is False
    p.end()


def test_dib_decoding_and_mask():
    from atboffice.vfs.metafile.dib import compose_mask_xor, decode_dib_to_image

    # 1. Test 24bpp DIB (BITMAPINFOHEADER)
    # 2x2 image, 24bpp, BI_RGB
    header_size = 40
    w, h = 2, 2
    bpp = 24
    stride = ((w * bpp + 31) // 32) * 4  # 8 bytes per row
    bmi = struct.pack("<iiHHIIiiII", w, h, 1, bpp, 0, stride * h, 0, 0, 0, 0)
    hdr = struct.pack("<I", header_size) + bmi
    # Row 0: Red, Green + 2 pad bytes. Row 1: Blue, White + 2 pad bytes.
    pixel_data = b"\x00\x00\xff\x00\xff\x00\x00\x00\xff\x00\x00\xff\xff\xff\x00\x00"
    dib_bytes = hdr + pixel_data
    img = decode_dib_to_image(dib_bytes, 0)
    assert img is not None
    assert img.width() == 2
    assert img.height() == 2

    # 2. Test 8bpp indexed DIB
    bpp8 = 8
    stride8 = ((w * bpp8 + 31) // 32) * 4  # 4 bytes per row
    bmi8 = struct.pack("<iiHHIIiiII", w, h, 1, bpp8, 0, stride8 * h, 0, 0, 2, 0)
    # Color 0=Black, 1=White
    pal8 = struct.pack("<4B", 0, 0, 0, 0) + struct.pack("<4B", 255, 255, 255, 0)
    pixel_data8 = b"\x00\x01\x00\x00\x01\x00\x00\x00"
    dib8_bytes = struct.pack("<I", header_size) + bmi8 + pal8 + pixel_data8
    img8 = decode_dib_to_image(dib8_bytes, 0)
    assert img8 is not None
    assert img8.width() == 2
    assert img8.height() == 2

    # 3. Test AND-mask + XOR composition
    mask_img = QImage(2, 2, QImage.Format.Format_ARGB32)
    mask_img.fill(QColor(255, 255, 255))  # White mask (transparent)
    xor_img = QImage(2, 2, QImage.Format.Format_ARGB32)
    xor_img.fill(QColor(0, 0, 0))  # Black background
    composed = compose_mask_xor(mask_img, xor_img, 2, 2, 2, 2)
    assert composed is not None
    assert composed.width() == 2
    assert composed.height() == 2


def test_wmf_without_placeable_header():
    from atboffice.vfs.metafile_player import is_wmf, render_metafile_to_image

    records = bytearray()

    def add_rec(fn: int, params: bytes):
        size_words = 3 + len(params) // 2
        records.extend(struct.pack("<IH", size_words, fn) + params)

    add_rec(0x020B, struct.pack("<hh", 0, 0))  # SETWINDOWORG
    add_rec(0x020C, struct.pack("<hh", 50, 50))  # SETWINDOWEXT
    add_rec(0x041B, struct.pack("<hhhh", 40, 40, 10, 10))  # RECTANGLE
    add_rec(0x0000, b"")  # EOF

    total_words = 9 + len(records) // 2
    wmf_hdr = struct.pack("<HHHIHIH", 1, 9, 0x0300, total_words, 1, 32, 0)
    raw_wmf = wmf_hdr + bytes(records)

    assert is_wmf(raw_wmf) is True
    img = render_metafile_to_image(raw_wmf, kind="wmf", max_px=100)
    assert img is not None
    assert img.width() > 0
    assert img.height() > 0


def test_metafile_dimensions_and_submodules():
    import atboffice.vfs.metafile.constants as constants
    import atboffice.vfs.metafile.dib as dib
    import atboffice.vfs.metafile.emf_parser as emf_parser
    import atboffice.vfs.metafile.player as player_mod
    import atboffice.vfs.metafile.state as state
    import atboffice.vfs.metafile.wmf_parser as wmf_parser
    from atboffice.vfs.metafile import (
        MetafilePlayer,
    )

    # Verify modular architecture
    assert constants is not None
    assert dib is not None
    assert emf_parser is not None
    assert player_mod is not None
    assert state is not None
    assert wmf_parser is not None

    wmf_bytes = create_synthetic_wmf()
    emf_bytes = create_synthetic_emf()

    player = MetafilePlayer()
    wmf_dims = player.get_dimensions(wmf_bytes, kind="wmf")
    assert wmf_dims is not None
    assert wmf_dims[0] > 0 and wmf_dims[1] > 0

    emf_dims = player.get_dimensions(emf_bytes, kind="emf")
    assert emf_dims is not None
    assert emf_dims[0] > 0 and emf_dims[1] > 0


def _build_emf_from_records(recs: list[tuple[int, bytes]], w: int = 200, h: int = 200) -> bytes:
    """Helper to assemble a valid 32-bit EMF stream from (rec_type, payload) tuples."""
    rec_blobs: list[bytes] = []
    for rtype, payload in recs:
        padded = payload + (b"\x00" * ((4 - len(payload) % 4) % 4))
        rec_size = 8 + len(padded)
        rec_blobs.append(struct.pack("<II", rtype, rec_size) + padded)

    eof = struct.pack("<IIIII", 14, 20, 0, 0, 20)
    hdr_size = 88
    n_bytes = hdr_size + sum(len(b) for b in rec_blobs) + len(eof)
    n_records = 1 + len(rec_blobs) + 1
    hdr = (
        struct.pack("<II", 1, hdr_size)
        + struct.pack("<iiii", 0, 0, w, h)
        + struct.pack("<iiii", 0, 0, w * 10, h * 10)
        + struct.pack("<IIII", 0x464D4520, 0x00010000, n_bytes, n_records)
        + struct.pack("<HHIII", 8, 0, 0, 0, 0)
        + struct.pack("<iiii", 1000, 1000, 100, 100)
    )
    return hdr + b"".join(rec_blobs) + eof


def test_emf_text_alignment_pixel_size_and_updatecp():
    from atboffice.vfs.metafile.player import MetafilePlayer

    recs = [
        (17, struct.pack("<I", 8)),  # SETMAPMODE MM_ANISOTROPIC
        (9, struct.pack("<ii", 200, 200)),  # SETWINDOWEXTEX
        (11, struct.pack("<ii", 200, 200)),  # SETVIEWPORTEXTEX
        # EXTCREATEFONTINDIRECTW h=-24, w=400, face="Arial"
        (
            82,
            struct.pack("<IiiiiiBBBBBBBB", 1, -24, 0, 0, 0, 400, 0, 0, 0, 0, 0, 0, 0, 0)
            + "Arial".encode("utf-16le").ljust(64, b"\x00"),
        ),
        (37, struct.pack("<I", 1)),  # SELECTOBJECT font
        (22, struct.pack("<I", 1 | 24)),  # SETTEXTALIGN TA_UPDATECP | TA_BASELINE
        (27, struct.pack("<ii", 20, 80)),  # MOVETOEX
        # EXTTEXTOUTW "AB" at current pos (x=20,y=80)
        (
            84,
            struct.pack("<iiiiIff", 0, 0, 200, 200, 1, 1.0, 1.0)
            + struct.pack("<iiIIIiiiiI", 0, 0, 2, 76, 0, 0, 0, 0, 0, 0)
            + "AB".encode("utf-16le"),
        ),
    ]
    emf_data = _build_emf_from_records(recs, 200, 200)
    player = MetafilePlayer()
    img = QImage(200, 200, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    assert player.play(emf_data, painter, QRectF(0, 0, 200, 200), kind="emf")
    painter.end()
    assert player.state.x > 20.0

    # Center-aligned text should paint pixels symmetrically around x=100
    recs_center = [
        (22, struct.pack("<I", 6 | 24)),  # TA_CENTER | TA_BASELINE
        (24, struct.pack("<I", 0x0000FF)),  # Red text
        (
            84,
            struct.pack("<iiiiIff", 0, 0, 200, 200, 1, 1.0, 1.0)
            + struct.pack("<iiIIIiiiiI", 100, 100, 4, 76, 0, 0, 0, 0, 0, 0)
            + "MMMM".encode("utf-16le"),
        ),
    ]
    emf_center = _build_emf_from_records(recs_center, 200, 200)
    img_c = QImage(200, 200, QImage.Format.Format_ARGB32)
    img_c.fill(QColor(255, 255, 255))
    p_c = QPainter(img_c)
    assert MetafilePlayer().play(emf_center, p_c, QRectF(0, 0, 200, 200), kind="emf")
    p_c.end()
    red_xs = [
        x
        for y in range(60, 120)
        for x in range(200)
        if QColor(img_c.pixel(x, y)).red() > 200 and QColor(img_c.pixel(x, y)).blue() < 50
    ]
    assert red_xs
    assert min(red_xs) < 100 < max(red_xs)


def test_emf_save_restore_dc_absolute_and_unclosed():
    from atboffice.vfs.metafile.player import MetafilePlayer

    recs = [
        (39, struct.pack("<IIII", 1, 0, 0x0000FF, 0)),  # brush 1: red
        (37, struct.pack("<I", 1)),
        (33, b""),  # SAVEDC -> #1 (red)
        (39, struct.pack("<IIII", 2, 0, 0x00FF00, 0)),  # brush 2: green
        (37, struct.pack("<I", 2)),
        (33, b""),  # SAVEDC -> #2 (green)
        (39, struct.pack("<IIII", 3, 0, 0xFF0000, 0)),  # brush 3: blue
        (37, struct.pack("<I", 3)),
        (34, struct.pack("<i", 1)),  # RESTOREDC(1) -> back to #1 (red) and clear #1,#2
        (33, b""),  # SAVEDC left intentionally unclosed
    ]
    emf_data = _build_emf_from_records(recs, 100, 100)
    player = MetafilePlayer()
    img = QImage(100, 100, QImage.Format.Format_ARGB32)
    painter = QPainter(img)
    painter.save()
    assert player.play(emf_data, painter, QRectF(0, 0, 100, 100), kind="emf")
    assert player.state.brush.color == 0x0000FF
    assert len(player.stack) == 0
    painter.restore()
    assert painter.end()


def test_emf_clip_path_extselectcliprgn_and_excludecliprect():
    from atboffice.vfs.metafile.player import MetafilePlayer

    # 1. EMR_SELECTCLIPPATH(67): clip to left half [0..100], draw full [0..200]
    recs = [
        (59, b""),  # BEGINPATH
        (43, struct.pack("<iiii", 0, 0, 100, 200)),  # RECTANGLE 0..100
        (60, b""),  # ENDPATH
        (67, struct.pack("<I", 5)),  # EMR_SELECTCLIPPATH RGN_COPY
        (29, struct.pack("<iiii", 0, 0, 40, 200)),  # EMR_EXCLUDECLIPRECT 0..40
        (39, struct.pack("<IIII", 1, 0, 0x0000FF, 0)),  # Red brush
        (37, struct.pack("<I", 1)),
        (43, struct.pack("<iiii", 0, 0, 200, 200)),  # Draw full 200x200
    ]
    img = QImage(200, 200, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    painter = QPainter(img)
    assert MetafilePlayer().play(
        _build_emf_from_records(recs, 200, 200), painter, QRectF(0, 0, 200, 200), kind="emf"
    )
    painter.end()
    assert QColor(img.pixel(20, 100)) == QColor(255, 255, 255)  # Excluded 0..40
    assert QColor(img.pixel(70, 100)) == QColor(255, 0, 0)  # Inside 40..100
    assert QColor(img.pixel(150, 100)) == QColor(255, 255, 255)  # Outside 100..200

    # 2. EMR_EXTSELECTCLIPRGN(75) with RGNDATA
    rgn_hdr = struct.pack("<IIIIiiii", 32, 1, 1, 16, 10, 10, 90, 90)
    rgn_rect = struct.pack("<iiii", 10, 10, 90, 90)
    rgn_payload = struct.pack("<II", 48, 5) + rgn_hdr + rgn_rect
    recs2 = [
        (75, rgn_payload),
        (39, struct.pack("<IIII", 1, 0, 0xFF0000, 0)),  # Blue brush
        (37, struct.pack("<I", 1)),
        (43, struct.pack("<iiii", 0, 0, 200, 200)),
    ]
    img2 = QImage(200, 200, QImage.Format.Format_ARGB32)
    img2.fill(QColor(255, 255, 255))
    p2 = QPainter(img2)
    assert MetafilePlayer().play(
        _build_emf_from_records(recs2, 200, 200), p2, QRectF(0, 0, 200, 200), kind="emf"
    )
    p2.end()
    assert QColor(img2.pixel(50, 50)) == QColor(0, 0, 255)
    assert QColor(img2.pixel(150, 150)) == QColor(255, 255, 255)


def test_wmf_excludecliprect():
    from atboffice.vfs.metafile_player import render_metafile_to_image

    records = bytearray()

    def add_rec(fn: int, params: bytes):
        size_words = 3 + len(params) // 2
        records.extend(struct.pack("<IH", size_words, fn) + params)

    add_rec(0x020B, struct.pack("<hh", 0, 0))
    add_rec(0x020C, struct.pack("<hh", 100, 100))
    add_rec(0x0415, struct.pack("<hhhh", 50, 50, 0, 0))  # EXCLUDECLIPRECT [0..50, 0..50]
    add_rec(0x02FC, struct.pack("<HHHH", 0, 0x00FF, 0x0000, 0))  # Red brush
    add_rec(0x012D, struct.pack("<H", 0))
    add_rec(0x041B, struct.pack("<hhhh", 100, 100, 0, 0))
    add_rec(0x0000, b"")

    total_words = 9 + len(records) // 2
    wmf_hdr = struct.pack("<HHHIHIH", 1, 9, 0x0300, total_words, 2, 32, 0)
    img = render_metafile_to_image(wmf_hdr + bytes(records), kind="wmf", max_px=100)
    assert img is not None
    assert img.pixelColor(25, 25).alpha() == 0
    assert QColor(img.pixel(75, 75)) == QColor(255, 0, 0)


def test_emf_alphablend_bitblt_and_gradientfill():
    from atboffice.vfs.metafile.player import MetafilePlayer

    # 1x1 32bpp DIB red pixel (B=0, G=0, R=255, A=128)
    bmi = struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 32, 0, 4, 0, 0, 0, 0)
    pix = struct.pack("<BBBB", 0, 0, 255, 128)
    off_bmi = 8 + 100  # inside record from rec start
    off_bits = off_bmi + len(bmi)
    # EMR_ALPHABLEND (114): payload size = 100 + bmi + pix
    ab_payload = (
        struct.pack("<iiii", 0, 0, 100, 100)  # bounds
        + struct.pack("<iiii", 10, 10, 40, 40)  # xDest, yDest, cxDest, cyDest
        + struct.pack("<BBBB", 0, 0, 255, 1)  # AC_SRC_OVER, alpha=255, AC_SRC_ALPHA=1
        + struct.pack("<ii", 0, 0)  # xSrc, ySrc
        + struct.pack("<ffffff", 1, 0, 0, 1, 0, 0)  # xformSrc
        + struct.pack("<IIIIII", 0, 0, off_bmi, len(bmi), off_bits, len(pix))
        + struct.pack("<ii", 1, 1)  # cxSrc, cySrc
        + bmi
        + pix
    )

    # EMR_BITBLT (76): 4x4 green DIB at (110, 10) — off_bmi = 8 + 92
    bmi_4x4 = struct.pack("<IiiHHIIiiII", 40, 4, 4, 1, 32, 0, 64, 0, 0, 0, 0)
    bb_off_bmi = 8 + 92
    bb_off_bits = bb_off_bmi + len(bmi_4x4)
    pix_g = struct.pack("<BBBB", 0, 255, 0, 255) * 16
    bb_payload = (
        struct.pack("<iiii", 0, 0, 200, 200)
        + struct.pack("<iiii", 110, 10, 4, 4)
        + struct.pack("<I", 0x00CC0020)  # SRCCOPY
        + struct.pack("<ii", 0, 0)
        + struct.pack("<ffffff", 1, 0, 0, 1, 0, 0)
        + struct.pack("<IIIIII", 0, 0, bb_off_bmi, len(bmi_4x4), bb_off_bits, len(pix_g))
        + bmi_4x4
        + pix_g
    )

    # EMR_STRETCHBLT (77): stretch 1x1 cyan DIB to 40x40 at (120, 10) — off_bmi = 8 + 100
    pix_c = struct.pack("<BBBB", 255, 255, 0, 255)
    sb_payload = (
        struct.pack("<iiii", 0, 0, 200, 200)
        + struct.pack("<iiii", 120, 10, 40, 40)
        + struct.pack("<I", 0x00CC0020)
        + struct.pack("<ii", 0, 0)
        + struct.pack("<ffffff", 1, 0, 0, 1, 0, 0)
        + struct.pack("<IIIIII", 0, 0, off_bmi, len(bmi), off_bits, len(pix_c))
        + struct.pack("<ii", 1, 1)
        + bmi
        + pix_c
    )

    # EMR_GRADIENTFILL (118): horizontal rect blue->yellow at y=100..150
    v0 = struct.pack("<iiHHHH", 10, 100, 0, 0, 0xFF00, 0)
    v1 = struct.pack("<iiHHHH", 190, 150, 0xFF00, 0xFF00, 0, 0)
    gf_rect = (
        struct.pack("<iiii", 10, 100, 190, 150)
        + struct.pack("<III", 2, 1, 0)
        + v0
        + v1
        + struct.pack("<II", 0, 1)
    )

    # EMR_GRADIENTFILL (118): triangle at y=155..195
    tv0 = struct.pack("<iiHHHH", 100, 155, 0xFF00, 0, 0, 0xFF00)
    tv1 = struct.pack("<iiHHHH", 20, 195, 0, 0xFF00, 0, 0xFF00)
    tv2 = struct.pack("<iiHHHH", 180, 195, 0, 0, 0xFF00, 0xFF00)
    gf_tri = (
        struct.pack("<iiii", 20, 155, 180, 195)
        + struct.pack("<III", 3, 1, 2)
        + tv0
        + tv1
        + tv2
        + struct.pack("<III", 0, 1, 2)
    )

    emf_data = _build_emf_from_records(
        [(114, ab_payload), (76, bb_payload), (77, sb_payload), (118, gf_rect), (118, gf_tri)],
        200,
        200,
    )
    img = QImage(200, 200, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    p = QPainter(img)
    assert MetafilePlayer().play(emf_data, p, QRectF(0, 0, 200, 200), kind="emf")
    p.end()

    ab_col = QColor(img.pixel(30, 30))
    assert ab_col.red() == 255 and 100 < ab_col.green() < 160  # Semi-transparent over white
    assert QColor(img.pixel(112, 12)) == QColor(0, 255, 0)  # BitBlt with fixed offset
    assert QColor(img.pixel(140, 30)) == QColor(0, 255, 255)  # StretchBlt with fixed offset
    left_g = QColor(img.pixel(20, 125))
    right_g = QColor(img.pixel(180, 125))
    assert left_g.blue() > right_g.blue()
    assert right_g.red() > left_g.red()
    assert QColor(img.pixel(100, 175)) != QColor(255, 255, 255)


def test_emf_comment_emfplus_only_and_malformed_logs(caplog):
    import logging

    from atboffice.vfs.metafile.player import MetafilePlayer

    # EMF+ Only comment with EmfPlusHeader (flags=0, non-dual) + EmfPlusClear(red)
    ep_hdr = struct.pack("<HHII", 0x4001, 0x0000, 12, 0)
    ep_clr = struct.pack("<HHII", 0x4009, 0x0000, 16, 4) + struct.pack("<I", 0xFFFF0000)
    comment_body = b"EMF+" + ep_hdr + ep_clr
    emf_plus = _build_emf_from_records(
        [(70, struct.pack("<I", len(comment_body)) + comment_body)], 100, 100
    )

    img = QImage(100, 100, QImage.Format.Format_ARGB32)
    img.fill(QColor(255, 255, 255))
    p = QPainter(img)
    assert MetafilePlayer().play(emf_plus, p, QRectF(0, 0, 100, 100), kind="emf")
    p.end()
    assert QColor(img.pixel(50, 50)) == QColor(255, 0, 0)

    # Truncated EMR_RECTANGLE at stream end triggers warning log instead of silent failure
    bad_emf = _build_emf_from_records([(43, b"\x01\x02")], 100, 100)[:-20]
    with caplog.at_level(logging.WARNING):
        img2 = QImage(50, 50, QImage.Format.Format_ARGB32)
        p2 = QPainter(img2)
        MetafilePlayer().play(bad_emf, p2, QRectF(0, 0, 50, 50), kind="emf")
        p2.end()
    assert any("Failed to parse EMF record" in r.message for r in caplog.records)


def test_dib_rle_bitfields_jpeg_png_alpha():
    from atboffice.vfs.metafile.dib import decode_dib_to_image

    # 1. BI_RLE8 (2x2: bottom row [1, 1], top row [2, 2])
    pal = struct.pack("<BBBBBBBBBBBB", 0, 0, 0, 0, 0, 0, 255, 0, 255, 0, 0, 0)
    rle8_bits = bytes([2, 1, 0, 0, 2, 2, 0, 1])
    hdr_rle8 = struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, 8, 1, len(rle8_bits), 0, 0, 3, 0)
    img_rle8 = decode_dib_to_image(hdr_rle8 + pal + rle8_bits, 0)
    assert img_rle8 is not None
    assert QColor(img_rle8.pixel(0, 0)) == QColor(0, 0, 255)
    assert QColor(img_rle8.pixel(0, 1)) == QColor(255, 0, 0)

    # 2. BI_RLE4 (2x2: bottom [1, 2], top [2, 1])
    rle4_bits = bytes([2, 0x12, 0, 0, 2, 0x21, 0, 1])
    hdr_rle4 = struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, 4, 2, len(rle4_bits), 0, 0, 3, 0)
    img_rle4 = decode_dib_to_image(hdr_rle4 + pal + rle4_bits, 0)
    assert img_rle4 is not None
    assert QColor(img_rle4.pixel(0, 0)) == QColor(0, 0, 255)
    assert QColor(img_rle4.pixel(1, 0)) == QColor(255, 0, 0)

    # 3. BI_BITFIELDS 16-bpp RGB565 (pure green = 0x07E0)
    hdr_565 = struct.pack("<IiiHHIIiiII", 40, 1, -1, 1, 16, 3, 4, 0, 0, 0, 0)
    masks_565 = struct.pack("<III", 0xF800, 0x07E0, 0x001F)
    pix_565 = struct.pack("<HH", 0x07E0, 0)
    img_565 = decode_dib_to_image(hdr_565 + masks_565 + pix_565, 0)
    assert img_565 is not None
    assert QColor(img_565.pixel(0, 0)) == QColor(0, 255, 0)

    # 4. BI_PNG
    from PySide6.QtCore import QBuffer, QIODevice

    png_src = QImage(4, 4, QImage.Format.Format_RGBA8888)
    png_src.fill(QColor(12, 34, 56, 200))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    png_src.save(buf, "PNG")
    png_bytes = bytes(buf.data())
    hdr_png = struct.pack("<IiiHHIIiiII", 40, 4, 4, 1, 0, 5, len(png_bytes), 0, 0, 0, 0)
    img_png = decode_dib_to_image(hdr_png + png_bytes, 0)
    assert img_png is not None
    assert img_png.size() == png_src.size()

    # 5. 32bpp alpha vs legacy BGRX
    hdr_32 = struct.pack("<IiiHHIIiiII", 40, 1, 1, 1, 32, 0, 4, 0, 0, 0, 0)
    img_legacy = decode_dib_to_image(hdr_32 + struct.pack("<BBBB", 10, 20, 30, 0), 0)
    assert img_legacy is not None and img_legacy.pixelColor(0, 0).alpha() == 255
    img_alpha = decode_dib_to_image(
        hdr_32 + struct.pack("<BBBB", 10, 20, 30, 0), 0, preserve_alpha=True
    )
    assert img_alpha is not None and img_alpha.pixelColor(0, 0).alpha() == 0


def test_corpus_emf_renders_cleanly():
    import zipfile
    from pathlib import Path

    from atboffice.vfs.metafile_player import render_metafile_to_image

    corpus_pptx = (
        Path(__file__).resolve().parent
        / "docs/full_corpus/powerpoint/libreoffice__12b5c8257d02__ole-emf_min.pptx"
    )
    if not corpus_pptx.exists():
        pytest.skip("Optional full_corpus not downloaded")
    with zipfile.ZipFile(corpus_pptx) as zf:
        emf_bytes = zf.read("ppt/media/image1.emf")
    img = render_metafile_to_image(emf_bytes, kind="emf", max_px=400)
    assert img is not None
    assert img.width() > 0 and img.height() > 0
