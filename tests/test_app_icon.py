"""Tests for ATBOffice brand icon assets and runtime application window icon."""

from __future__ import annotations

from pathlib import Path

from PIL import Image

from atboffice.core.app import create_application
from atboffice.resources.icons import get_app_icon, get_app_icon_path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ICONS_DIR = PROJECT_ROOT / "src" / "atboffice" / "resources" / "icons"
BUILD_ASSETS_DIR = PROJECT_ROOT / "scripts" / "build" / "assets"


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
        with Image.open(path) as img:
            assert img.size == expected_size


def test_windows_ico_contains_all_required_sizes():
    ico_path = get_app_icon_path("atboffice.ico")
    assert ico_path.is_file()
    with Image.open(ico_path) as ico_img:
        sizes = set(ico_img.ico.sizes())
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
