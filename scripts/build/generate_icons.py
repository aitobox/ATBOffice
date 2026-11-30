# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Deterministic icon and DMG background generator from master SVG sources."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageFilter

# Ensure repository root is in sys.path for direct script execution
_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from scripts.build.common import get_project_root  # noqa: E402

ICO_SIZES: tuple[int, ...] = (256, 128, 64, 48, 32, 24, 16)
ICONSET_SPECS: tuple[tuple[str, int], ...] = (
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
)

_QT_INITIALIZED = False


def _ensure_qt_app(project_root: Path) -> None:
    """Initialize offscreen QGuiApplication and register bundled Carlito font once."""
    global _QT_INITIALIZED
    if _QT_INITIALIZED:
        return

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QFontDatabase, QGuiApplication

    if QGuiApplication.instance() is None:
        # Hold reference on sys so Qt does not garbage-collect the app object prematurely.
        _ = QGuiApplication(sys.argv[:1])

    font_path = project_root / "src" / "atboffice" / "resources" / "fonts" / "Carlito-Bold.ttf"
    if font_path.is_file():
        QFontDatabase.addApplicationFont(str(font_path))

    _QT_INITIALIZED = True


def render_svg_to_image(
    svg_path: Path,
    width: int,
    height: int,
    *,
    project_root: Path | None = None,
) -> Image.Image:
    """Rasterize an SVG file at exact pixel dimensions into an RGBA Pillow image."""
    root = project_root or get_project_root()
    _ensure_qt_app(root)

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    renderer = QSvgRenderer(str(svg_path))
    if not renderer.isValid():
        raise ValueError(f"Invalid SVG file: {svg_path}")

    qimg = QImage(width, height, QImage.Format.Format_RGBA8888)
    qimg.fill(Qt.GlobalColor.transparent)

    painter = QPainter(qimg)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter)
    painter.end()

    raw_bytes = bytes(qimg.constBits())
    return Image.frombytes(
        "RGBA", (width, height), raw_bytes, "raw", "RGBA", qimg.bytesPerLine(), 1
    )


def compose_macos_hig_icon(master_1024: Image.Image) -> Image.Image:
    """Place master icon into Apple HIG 824x824 safe grid on 1024x1024 canvas with soft shadow."""
    canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    scaled = master_1024.resize((824, 824), Image.Resampling.LANCZOS)

    alpha = scaled.getchannel("A")
    shadow_alpha = alpha.point(lambda a: int(a * 0.24))
    shadow_layer = Image.new("RGBA", (1024, 1024), (13, 37, 76, 0))
    shadow_patch = Image.new("RGBA", (824, 824), (13, 37, 76, 255))
    shadow_patch.putalpha(shadow_alpha)
    shadow_layer.paste(shadow_patch, (100, 114))
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=18))

    canvas = Image.alpha_composite(canvas, shadow_layer)
    canvas.paste(scaled, (100, 100), scaled)
    return canvas


def build_ico(svg_path: Path, out_ico: Path, *, project_root: Path | None = None) -> None:
    """Render crisp per-size PNGs from SVG and bundle into a multi-resolution .ico file."""
    out_ico.parent.mkdir(parents=True, exist_ok=True)
    images = [
        render_svg_to_image(svg_path, size, size, project_root=project_root) for size in ICO_SIZES
    ]
    base, rest = images[0], images[1:]
    base.save(out_ico, format="ICO", append_images=rest)

    with Image.open(out_ico) as check_ico:
        embedded = set(check_ico.ico.sizes())
    expected = {(s, s) for s in ICO_SIZES}
    if not expected.issubset(embedded):
        raise RuntimeError(f"Generated ICO missing sizes: expected {expected}, got {embedded}")


def build_icns(macos_master_1024: Image.Image, out_icns: Path) -> None:
    """Create a macOS .icns bundle from the 1024x1024 HIG-padded master image."""
    out_icns.parent.mkdir(parents=True, exist_ok=True)
    iconutil_bin = Path("/usr/bin/iconutil")
    if iconutil_bin.is_file() or shutil.which("iconutil"):
        iconutil_cmd = str(iconutil_bin) if iconutil_bin.is_file() else "iconutil"
        with tempfile.TemporaryDirectory(prefix="atb_iconset_") as tmpdir:
            iconset_dir = Path(tmpdir) / "ATBOffice.iconset"
            iconset_dir.mkdir(parents=True, exist_ok=True)
            for filename, size in ICONSET_SPECS:
                resized = macos_master_1024.resize((size, size), Image.Resampling.LANCZOS)
                resized.save(iconset_dir / filename, format="PNG")
            subprocess.run(
                [iconutil_cmd, "-c", "icns", str(iconset_dir), "-o", str(out_icns)],
                check=True,
            )
        return

    macos_master_1024.save(out_icns, format="ICNS")


def generate_all_assets(project_root: Path | None = None) -> dict[str, Path]:
    """Generate all committed PNG, ICO, ICNS, and DMG background assets from SVG sources."""
    root = project_root or get_project_root()
    icons_dir = root / "src" / "atboffice" / "resources" / "icons"
    assets_dir = root / "scripts" / "build" / "assets"
    icons_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    app_svg = icons_dir / "app_icon.svg"
    dmg_svg = assets_dir / "dmg_background.svg"

    master_1024 = render_svg_to_image(app_svg, 1024, 1024, project_root=root)
    png_1024 = icons_dir / "atboffice-1024.png"
    master_1024.save(png_1024, format="PNG", optimize=True)

    png_512 = icons_dir / "atboffice-512.png"
    master_1024.resize((512, 512), Image.Resampling.LANCZOS).save(
        png_512, format="PNG", optimize=True
    )

    png_256 = icons_dir / "atboffice-256.png"
    master_1024.resize((256, 256), Image.Resampling.LANCZOS).save(
        png_256, format="PNG", optimize=True
    )

    out_ico = icons_dir / "atboffice.ico"
    build_ico(app_svg, out_ico, project_root=root)

    macos_master = compose_macos_hig_icon(master_1024)
    out_icns = icons_dir / "atboffice.icns"
    build_icns(macos_master, out_icns)

    dmg_1x = assets_dir / "dmg_background.png"
    dmg_2x = assets_dir / "dmg_background@2x.png"
    render_svg_to_image(dmg_svg, 600, 400, project_root=root).save(
        dmg_1x, format="PNG", optimize=True
    )
    render_svg_to_image(dmg_svg, 1200, 800, project_root=root).save(
        dmg_2x, format="PNG", optimize=True
    )

    return {
        "png_1024": png_1024,
        "png_512": png_512,
        "png_256": png_256,
        "ico": out_ico,
        "icns": out_icns,
        "dmg_1x": dmg_1x,
        "dmg_2x": dmg_2x,
    }


def write_preview_sheet(
    master_1024_path: Path,
    svg_path: Path,
    preview_out: Path,
    *,
    project_root: Path | None = None,
) -> Path:
    """Create a multi-scale light/dark preview sheet for visual quality inspection."""
    preview_out.parent.mkdir(parents=True, exist_ok=True)
    sheet = Image.new("RGBA", (960, 620), (242, 244, 248, 255))

    with Image.open(master_1024_path) as raw_master:
        master = raw_master.convert("RGBA")

    macos_hig = compose_macos_hig_icon(master)
    sheet.paste(master.resize((220, 220), Image.Resampling.LANCZOS), (40, 30), mask=None)
    # Composite cleanly over light backdrop
    top_light = Image.new("RGBA", (960, 280), (242, 244, 248, 255))
    top_light.alpha_composite(master.resize((220, 220), Image.Resampling.LANCZOS), (60, 30))
    top_light.alpha_composite(macos_hig.resize((220, 220), Image.Resampling.LANCZOS), (330, 30))
    sheet.paste(top_light, (0, 0))

    # Multi-scale strips (180, 60, 32, 16) on light and dark backgrounds
    scales = (180, 60, 32, 16)
    light_strip = Image.new("RGBA", (960, 210), (242, 244, 248, 255))
    dark_strip = Image.new("RGBA", (960, 210), (30, 34, 42, 255))

    x_cursor = 60
    for size in scales:
        rendered = render_svg_to_image(svg_path, size, size, project_root=project_root)
        y_pos = (210 - size) // 2
        light_strip.alpha_composite(rendered, (x_cursor, y_pos))
        dark_strip.alpha_composite(rendered, (x_cursor, y_pos))
        x_cursor += size + 70

    sheet.paste(light_strip, (0, 240))
    sheet.paste(dark_strip, (0, 430))
    sheet.save(preview_out, format="PNG")
    return preview_out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate ATBOffice icons and DMG assets.")
    parser.add_argument(
        "--preview",
        type=Path,
        default=None,
        help="Optional output path for multi-scale visual inspection sheet.",
    )
    args = parser.parse_args(argv)

    root = get_project_root()
    outputs = generate_all_assets(root)
    for key, path in outputs.items():
        print(f"Generated {key}: {path}")

    if args.preview is not None:
        preview_path = write_preview_sheet(
            outputs["png_1024"],
            root / "src" / "atboffice" / "resources" / "icons" / "app_icon.svg",
            args.preview,
            project_root=root,
        )
        print(f"Generated preview: {preview_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
