# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Device-Independent Bitmap (DIB) decoder and raster operations."""

from __future__ import annotations

import logging
import struct

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from .constants import (
    BI_ALPHABITFIELDS,
    BI_BITFIELDS,
    BI_JPEG,
    BI_PNG,
    BI_RGB,
    BI_RLE4,
    BI_RLE8,
)

logger = logging.getLogger(__name__)


def _mask_shift_max(mask: int) -> tuple[int, int]:
    """Return `(right_shift, max_value)` for a contiguous bitfield channel mask."""
    if mask == 0:
        return 0, 0
    shift = (mask & -mask).bit_length() - 1
    shifted = mask >> shift
    max_val = (1 << shifted.bit_length()) - 1
    return shift, max_val


def _sample_bitfield(val: int, mask: int, shift: int, max_val: int) -> int:
    """Extract and scale an 8-bit channel from a pixel word using its mask."""
    if max_val <= 0:
        return 0
    return (((val & mask) >> shift) * 255) // max_val


def _decode_rle(
    data: bytes,
    start: int,
    limit: int,
    w: int,
    ah: int,
    is_rle4: bool,
) -> bytearray:
    """Decode BI_RLE8 or BI_RLE4 compressed scanlines into top-down stream indices."""
    indices = bytearray(w * ah)
    pos = start
    x = 0
    y = 0

    while pos + 1 < limit and y < ah:
        count = data[pos]
        val = data[pos + 1]
        pos += 2

        if count > 0:
            if is_rle4:
                hi = (val >> 4) & 0x0F
                lo = val & 0x0F
                for i in range(count):
                    if 0 <= x < w and 0 <= y < ah:
                        indices[y * w + x] = lo if (i & 1) else hi
                    x += 1
            else:
                for _ in range(count):
                    if 0 <= x < w and 0 <= y < ah:
                        indices[y * w + x] = val
                    x += 1
        elif val == 0:
            # End of scanline
            x = 0
            y += 1
        elif val == 1:
            # End of bitmap
            break
        elif val == 2:
            # Delta (dx, dy)
            if pos + 1 >= limit:
                break
            x += data[pos]
            y += data[pos + 1]
            pos += 2
        else:
            # Absolute mode: val >= 3 literal pixels, padded to 16-bit word boundary
            n = val
            if is_rle4:
                nbytes = (n + 1) // 2
                for i in range(n):
                    bpos = pos + (i >> 1)
                    if bpos >= limit:
                        break
                    bval = data[bpos]
                    pix = (bval & 0x0F) if (i & 1) else (bval >> 4)
                    if 0 <= x < w and 0 <= y < ah:
                        indices[y * w + x] = pix
                    x += 1
                pos += nbytes + (nbytes & 1)
            else:
                for i in range(n):
                    if pos + i >= limit:
                        break
                    if 0 <= x < w and 0 <= y < ah:
                        indices[y * w + x] = data[pos + i]
                    x += 1
                pos += n + (n & 1)

    return indices


def decode_dib_to_image(
    data: bytes,
    off: int,
    bits_off: int | None = None,
    usage: int = 0,
    end: int | None = None,
    ext_pal: list[list[int]] | None = None,
    preserve_alpha: bool = False,
) -> QImage | None:
    """Decode a Windows Device-Independent Bitmap (DIB) structure to a QImage."""
    try:
        if off + 4 > len(data):
            return None
        hs = struct.unpack_from("<I", data, off)[0]

        size_img = 0
        if hs == 12:
            # BITMAPCOREHEADER (OS/2 / Windows 2.x)
            if off + 12 > len(data):
                return None
            w, h_raw, _planes, bpp = struct.unpack_from("<HHhH", data, off + 4)
            h = int(h_raw)
            comp = BI_RGB
            clr_used = 0
            pal_entry_size = 3
        else:
            # BITMAPINFOHEADER (Windows 3.x / NT) or BITMAPV2/V3/V4/V5
            if off + 40 > len(data):
                return None
            (
                w,
                h,
                _planes,
                bpp,
                comp,
                size_img,
                _xpels,
                _ypels,
                clr_used,
                _clr_important,
            ) = struct.unpack_from("<iiHHIIiiII", data, off + 4)
            pal_entry_size = 4

        if comp in (BI_JPEG, BI_PNG):
            bits = bits_off if bits_off is not None else (off + hs)
            data_end = min(len(data), end) if end is not None else len(data)
            if size_img > 0:
                data_end = min(data_end, bits + size_img)
            if bits >= data_end:
                return None
            img = QImage.fromData(data[bits:data_end])
            if img.isNull():
                return None
            return img.convertToFormat(QImage.Format.Format_RGBA8888)

        if not (w > 0) or not h or abs(h) > 20000 or w > 20000:
            return None
        if comp not in (BI_RGB, BI_RLE8, BI_RLE4, BI_BITFIELDS, BI_ALPHABITFIELDS):
            return None

        # Extract BI_BITFIELDS / BI_ALPHABITFIELDS channel masks
        r_mask, g_mask, b_mask, a_mask = 0x00FF0000, 0x0000FF00, 0x000000FF, 0
        extra_masks = 0
        if comp in (BI_BITFIELDS, BI_ALPHABITFIELDS):
            if hs == 40:
                need = 16 if comp == BI_ALPHABITFIELDS else 12
                if off + 40 + need > len(data):
                    return None
                r_mask, g_mask, b_mask = struct.unpack_from("<III", data, off + 40)
                if comp == BI_ALPHABITFIELDS:
                    a_mask = struct.unpack_from("<I", data, off + 52)[0]
                extra_masks = need
            elif hs >= 52 and off + 52 <= len(data):
                r_mask, g_mask, b_mask = struct.unpack_from("<III", data, off + 40)
                if hs >= 56 and off + 56 <= len(data):
                    a_mask = struct.unpack_from("<I", data, off + 52)[0]
        elif comp == BI_RGB and bpp == 16:
            # Default 16-bpp BI_RGB uses X1R5G5B5
            r_mask, g_mask, b_mask, a_mask = 0x7C00, 0x03E0, 0x001F, 0

        r_sh, r_max = _mask_shift_max(r_mask)
        g_sh, g_max = _mask_shift_max(g_mask)
        b_sh, b_max = _mask_shift_max(b_mask)
        a_sh, a_max = _mask_shift_max(a_mask)

        n_pal = (clr_used or (1 << bpp)) if bpp <= 8 else 0
        pal_off = off + hs + extra_masks
        ah = abs(h)
        stride = ((w * bpp + 31) // 32) * 4

        # Check if color table is omitted (uncompressed formats only)
        no_table = (
            comp in (BI_RGB, BI_BITFIELDS, BI_ALPHABITFIELDS)
            and bits_off is None
            and end is not None
            and (pal_off + n_pal * pal_entry_size + stride * ah > end)
            and (pal_off + stride * ah <= end)
        )

        pal: list[list[int]] = []
        for i in range(n_pal):
            if no_table or usage == 1:
                q = ext_pal[i] if (ext_pal and i < len(ext_pal)) else [i, i, i]
                pal.append(q[:3])
                continue
            p = pal_off + i * pal_entry_size
            if p + 3 <= len(data):
                b = data[p]
                g = data[p + 1]
                r = data[p + 2]
                pal.append([r, g, b])
            else:
                pal.append([i, i, i])

        table_bytes = 0 if no_table else n_pal * pal_entry_size
        bits = bits_off if bits_off is not None else (pal_off + table_bytes)
        if (
            comp in (BI_RGB, BI_BITFIELDS, BI_ALPHABITFIELDS)
            and bits + stride * ah > len(data) + stride
        ):
            return None

        out_buf = bytearray(w * ah * 4)

        if comp in (BI_RLE8, BI_RLE4):
            limit = min(len(data), end) if end is not None else len(data)
            if size_img > 0:
                limit = min(limit, bits + size_img)
            rle_indices = _decode_rle(data, bits, limit, w, ah, is_rle4=(comp == BI_RLE4))
            for stream_row in range(ah):
                out_row = (ah - 1 - stream_row) if h > 0 else stream_row
                in_row_off = stream_row * w
                out_row_off = out_row * w * 4
                for col in range(w):
                    idx = rle_indices[in_row_off + col]
                    q = pal[idx] if idx < len(pal) else [0, 0, 0]
                    o = out_row_off + col * 4
                    out_buf[o] = q[0]
                    out_buf[o + 1] = q[1]
                    out_buf[o + 2] = q[2]
                    out_buf[o + 3] = 255
            return QImage(bytes(out_buf), w, ah, w * 4, QImage.Format.Format_RGBA8888).copy()

        has_nonzero_alpha = False
        for row in range(ah):
            sy = (ah - 1 - row) if h > 0 else row
            rp = bits + sy * stride
            out_row_off = row * w * 4

            if bpp == 24:
                for col in range(w):
                    p = rp + col * 3
                    if p + 3 <= len(data):
                        b = data[p]
                        g = data[p + 1]
                        r = data[p + 2]
                    else:
                        r = g = b = 0
                    o = out_row_off + col * 4
                    out_buf[o] = r
                    out_buf[o + 1] = g
                    out_buf[o + 2] = b
                    out_buf[o + 3] = 255
            elif bpp == 32:
                use_masks = comp in (BI_BITFIELDS, BI_ALPHABITFIELDS)
                for col in range(w):
                    p = rp + col * 4
                    if p + 4 <= len(data):
                        if use_masks:
                            v = struct.unpack_from("<I", data, p)[0]
                            r = _sample_bitfield(v, r_mask, r_sh, r_max)
                            g = _sample_bitfield(v, g_mask, g_sh, g_max)
                            b = _sample_bitfield(v, b_mask, b_sh, b_max)
                            a = _sample_bitfield(v, a_mask, a_sh, a_max) if a_mask else data[p + 3]
                        else:
                            b = data[p]
                            g = data[p + 1]
                            r = data[p + 2]
                            a = data[p + 3]
                        if a != 0:
                            has_nonzero_alpha = True
                    else:
                        r = g = b = a = 0
                    o = out_row_off + col * 4
                    out_buf[o] = r
                    out_buf[o + 1] = g
                    out_buf[o + 2] = b
                    out_buf[o + 3] = a
            elif bpp == 16:
                for col in range(w):
                    p = rp + col * 2
                    if p + 2 <= len(data):
                        v = data[p] | (data[p + 1] << 8)
                        r = _sample_bitfield(v, r_mask, r_sh, r_max)
                        g = _sample_bitfield(v, g_mask, g_sh, g_max)
                        b = _sample_bitfield(v, b_mask, b_sh, b_max)
                        a = _sample_bitfield(v, a_mask, a_sh, a_max) if a_mask else 255
                    else:
                        r = g = b = 0
                        a = 255
                    o = out_row_off + col * 4
                    out_buf[o] = r
                    out_buf[o + 1] = g
                    out_buf[o + 2] = b
                    out_buf[o + 3] = a
            elif bpp == 8:
                for col in range(w):
                    idx = data[rp + col] if (rp + col < len(data)) else 0
                    q = pal[idx] if idx < len(pal) else [0, 0, 0]
                    o = out_row_off + col * 4
                    out_buf[o] = q[0]
                    out_buf[o + 1] = q[1]
                    out_buf[o + 2] = q[2]
                    out_buf[o + 3] = 255
            elif bpp == 4:
                for col in range(w):
                    byte_val = data[rp + (col >> 1)] if (rp + (col >> 1) < len(data)) else 0
                    idx = (byte_val & 0x0F) if (col & 1) else (byte_val >> 4)
                    q = pal[idx] if idx < len(pal) else [0, 0, 0]
                    o = out_row_off + col * 4
                    out_buf[o] = q[0]
                    out_buf[o + 1] = q[1]
                    out_buf[o + 2] = q[2]
                    out_buf[o + 3] = 255
            elif bpp == 1:
                for col in range(w):
                    byte_val = data[rp + (col >> 3)] if (rp + (col >> 3) < len(data)) else 0
                    idx = (byte_val >> (7 - (col & 7))) & 1
                    q = pal[idx] if idx < len(pal) else [0, 0, 0]
                    o = out_row_off + col * 4
                    out_buf[o] = q[0]
                    out_buf[o + 1] = q[1]
                    out_buf[o + 2] = q[2]
                    out_buf[o + 3] = 255

        if bpp == 32 and not preserve_alpha and a_mask == 0 and not has_nonzero_alpha:
            # Legacy BGRX 32-bpp DIBs leave the 4th byte zero; treat as opaque.
            for o in range(3, len(out_buf), 4):
                out_buf[o] = 255

        img = QImage(bytes(out_buf), w, ah, w * 4, QImage.Format.Format_RGBA8888).copy()
        return img
    except Exception:
        logger.warning("Failed to decode DIB image at offset %d", off, exc_info=True)
        return None


def crop_image_to(
    src: QImage,
    sx: int,
    sy: int,
    sw: int,
    sh: int,
    target_w: int,
    target_h: int,
) -> QImage:
    """Crop a sub-rectangle from source image and scale to target dimensions."""
    src_w = src.width()
    src_h = src.height()
    safe_sx = max(0, sx)
    safe_sy = max(0, sy)
    safe_sw = max(1, min(abs(sw) or src_w, src_w - safe_sx))
    safe_sh = max(1, min(abs(sh) or src_h, src_h - safe_sy))

    cropped = src.copy(safe_sx, safe_sy, safe_sw, safe_sh)
    if cropped.width() == target_w and cropped.height() == target_h:
        return cropped
    return cropped.scaled(target_w, target_h)


def compose_mask_paint(
    mask_img: QImage,
    sprite: QImage,
    mask_rect: tuple[int, int, int, int],
    sprite_rect: tuple[int, int, int, int],
) -> QImage:
    """Compose a GDI SRCAND mask and SRCPAINT sprite into an image with transparency.

    Where the mask is white the picture below shows, where it is black the sprite does.
    The rectangles are the ``x, y, width, height`` each blit takes from its bitmap.
    """
    tw = max(abs(sprite_rect[2]) or sprite.width(), abs(mask_rect[2]) or mask_img.width())
    th = max(abs(sprite_rect[3]) or sprite.height(), abs(mask_rect[3]) or mask_img.height())
    alpha = crop_image_to(mask_img, *mask_rect, tw, th).convertToFormat(
        QImage.Format.Format_Grayscale8
    )
    # Only black and white: a grey pixel counts as the nearer of the two.
    alpha = alpha.convertToFormat(
        QImage.Format.Format_Mono, Qt.ImageConversionFlag.ThresholdDither
    ).convertToFormat(QImage.Format.Format_Grayscale8)
    alpha.invertPixels()
    out = crop_image_to(sprite, *sprite_rect, tw, th).convertToFormat(QImage.Format.Format_RGB32)
    out.setAlphaChannel(alpha)
    return out


def compose_mask_xor(
    mask_img: QImage,
    xor_img: QImage,
    sw: int,
    sh: int,
    msw: int,
    msh: int,
) -> QImage:
    """Compose GDI AND-mask + XOR-image pair into a 32-bit transparent RGBA image."""
    tw = max(abs(sw) or xor_img.width(), abs(msw) or mask_img.width())
    th = max(abs(sh) or xor_img.height(), abs(msh) or mask_img.height())

    fmt = QImage.Format.Format_RGBA8888
    mc = crop_image_to(mask_img, 0, 0, msw, msh, tw, th).convertToFormat(fmt)
    xc = crop_image_to(xor_img, 0, 0, sw, sh, tw, th).convertToFormat(fmt)

    mc_bytes = bytearray(mc.constBits().tobytes())
    xc_bytes = bytearray(xc.constBits().tobytes())

    total_pixels = tw * th
    for i in range(total_pixels):
        o = i * 4
        m_r, m_g, m_b = mc_bytes[o], mc_bytes[o + 1], mc_bytes[o + 2]
        x_r, x_g, x_b = xc_bytes[o], xc_bytes[o + 1], xc_bytes[o + 2]

        mask_dark = (m_r + m_g + m_b) < 384
        xor_black = (x_r + x_g + x_b) < 24

        xc_bytes[o + 3] = 255 if (mask_dark or not xor_black) else 0

    return QImage(bytes(xc_bytes), tw, th, tw * 4, QImage.Format.Format_RGBA8888).copy()
