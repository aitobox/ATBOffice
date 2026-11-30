# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tests for ATBOffice brand icon assets and runtime application window icon."""

from __future__ import annotations

import struct
from pathlib import Path

from atboffice.core.app import create_application
from atboffice.resources.icons import get_app_icon, get_app_icon_path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ICONS_DIR = PROJECT_ROOT / "src" / "atboffice" / "resources" / "icons"
BUILD_ASSETS_DIR = PROJECT_ROOT / "scripts" / "build" / "assets"


def _read_png_size(path: Path) -> tuple[int, int]:
    """Read (width, height) from a PNG IHDR chunk without external image dependencies."""
    data = path.read_bytes()
    assert len(data) >= 24
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert data[12:16] == b"IHDR"
    return struct.unpack(">II", data[16:24])


def _read_ico_sizes(path: Path) -> set[tuple[int, int]]:
    """Read icon directory dimensions from a Windows ICO header."""
    data = path.read_bytes()
    assert len(data) >= 6
    reserved, image_type, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0
    assert image_type == 1
    assert len(data) >= 6 + count * 16

    sizes: set[tuple[int, int]] = set()
    for i in range(count):
        raw_w, raw_h, _, _, _, _, byte_size, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + i * 16
        )
        assert byte_size > 0
        assert offset + byte_size <= len(data)
        sizes.add((raw_w or 256, raw_h or 256))
    return sizes


def test_committed_icon_assets_exist_and_have_expected_dimensions():
    expected_pngs = {
        ICONS_DIR / "atboffice-1024.png": (1024, 1024),
        ICONS_DIR / "atboffice-512.png": (512, 512),
        ICONS_DIR / "atboffice-256.png": (256, 256),
        BUILD_ASSETS_DIR / "dmg_background.png": (600, 400),
        BUILD_ASSETS_DIR / "dmg_background@2x.png": (1200, 800),
    }

    assert (ICONS_DIR / "app_icon.svg").is_file()
    assert (BUILD_ASSETS_DIR / "dmg_background.svg").is_file()

    for path, expected_size in expected_pngs.items():
        assert path.is_file(), f"Missing asset: {path}"
        assert _read_png_size(path) == expected_size


def test_windows_ico_contains_all_required_sizes():
    ico_path = get_app_icon_path("atboffice.ico")
    assert ico_path.is_file()
    sizes = _read_ico_sizes(ico_path)
    assert {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}.issubset(
        sizes
    )


def test_macos_icns_has_valid_header_and_size():
    icns_path = get_app_icon_path("atboffice.icns")
    assert icns_path.is_file()
    data = icns_path.read_bytes()
    assert data[:4] == b"icns"
    assert len(data) > 10_000


def test_runtime_get_app_icon_and_application_window_icon(qapp):
    icon = get_app_icon()
    assert not icon.isNull()

    app = create_application([])
    assert not app.windowIcon().isNull()
