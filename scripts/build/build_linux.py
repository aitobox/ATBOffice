# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Linux Nuitka build and AppImage packaging script."""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
import urllib.request
from pathlib import Path

# Ensure repository root is in sys.path for direct script execution
_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from scripts.build.common import (  # noqa: E402
    ensure_bundled_cjk_fonts,
    ensure_clean_dir,
    get_artifact_name,
    get_base_nuitka_args,
    get_icon_path,
    get_nuitka_env,
    get_project_root,
)


def run_nuitka_build(output_dir: Path) -> Path:
    """Run Nuitka to build the standalone Linux binary and distribution directory."""
    ensure_bundled_cjk_fonts()
    base_args = get_base_nuitka_args(output_dir)
    env = get_nuitka_env()
    print(f"Running Nuitka Linux build:\n{' '.join(base_args)}")
    subprocess.run(base_args, check=True, env=env)

    for dist_name in ("atboffice_launcher.dist", "__main__.dist", "atboffice.dist"):
        candidate = output_dir / dist_name
        if candidate.exists():
            return candidate
    return output_dir / "atboffice_launcher.dist"


def prepare_appdir(dist_dir: Path, appdir: Path) -> Path:
    """Assemble the AppDir structure according to AppImage specifications."""
    ensure_clean_dir(appdir)

    usr_bin = appdir / "usr" / "bin"
    usr_bin.mkdir(parents=True, exist_ok=True)
    app_lib_dir = appdir / "usr" / "lib" / "atboffice"
    app_lib_dir.mkdir(parents=True, exist_ok=True)

    if dist_dir.is_dir():
        for item in dist_dir.iterdir():
            target = app_lib_dir / item.name
            if item.is_dir():
                shutil.copytree(item, target, symlinks=True)
            else:
                shutil.copy2(item, target)
    else:
        shutil.copy2(dist_dir, app_lib_dir / "atboffice.bin")

    # Rename Nuitka's compiled entry binary to atboffice.bin so it never
    # collides with the atboffice/ package-data directory in the same bundle.
    atb_bin = app_lib_dir / "atboffice.bin"
    if not atb_bin.is_file():
        for candidate_name in (
            "atboffice_launcher.bin",
            "atboffice_launcher",
            "__main__.bin",
            "__main__",
        ):
            candidate = app_lib_dir / candidate_name
            if candidate.is_file():
                candidate.rename(atb_bin)
                break

    if not atb_bin.is_file():
        raise FileNotFoundError(
            f"Could not locate standalone executable in {dist_dir} "
            "(expected atboffice.bin, atboffice_launcher.bin, "
            "atboffice_launcher, __main__.bin, or __main__)"
        )

    atb_bin.chmod(atb_bin.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    launcher = usr_bin / "atboffice"
    launcher.write_text(
        "#!/bin/sh\n"
        'HERE="$(dirname "$(readlink -f "${0}")")"\n'
        'exec "${HERE}/../lib/atboffice/atboffice.bin" "$@"\n',
        encoding="utf-8",
    )
    launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    apprun = appdir / "AppRun"
    apprun.write_text(
        "#!/bin/sh\n"
        'HERE="$(dirname "$(readlink -f "${0}")")"\n'
        'export PATH="${HERE}/usr/bin:${PATH}"\n'
        'exec "${HERE}/usr/lib/atboffice/atboffice.bin" "$@"\n',
        encoding="utf-8",
    )
    apprun.chmod(apprun.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    desktop = appdir / "atboffice.desktop"
    desktop.write_text(
        "[Desktop Entry]\n"
        "Name=ATBOffice\n"
        "Comment=ATBOffice Suite\n"
        "Exec=atboffice %F\n"
        "Icon=atboffice\n"
        "Terminal=false\n"
        "Type=Application\n"
        "Categories=Office;\n",
        encoding="utf-8",
    )

    icon_src = get_icon_path("atboffice-256.png")
    shutil.copy2(icon_src, appdir / "atboffice.png")
    shutil.copy2(icon_src, appdir / ".DirIcon")
    hicolor_dir = appdir / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps"
    hicolor_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(icon_src, hicolor_dir / "atboffice.png")

    return appdir


def get_or_download_appimagetool(custom_path: Path | None = None) -> Path:
    """Find or download appimagetool."""
    if custom_path and custom_path.exists():
        return custom_path

    which_path = shutil.which("appimagetool")
    if which_path:
        return Path(which_path)

    download_dir = get_project_root() / "build" / "tools"
    download_dir.mkdir(parents=True, exist_ok=True)
    tool_path = download_dir / "appimagetool-x86_64.AppImage"

    if not tool_path.exists():
        url = (
            "https://github.com/AppImage/appimagetool/releases/download/continuous/"
            "appimagetool-x86_64.AppImage"
        )
        print(f"Downloading appimagetool from {url}...")
        try:
            urllib.request.urlretrieve(url, tool_path)
            tool_path.chmod(tool_path.stat().st_mode | stat.S_IEXEC)
        except Exception as exc:
            raise RuntimeError(
                f"Failed to download appimagetool: {exc}. Please install appimagetool."
            ) from exc

    return tool_path


def build_linux(
    output_dir: Path,
    appimagetool_path: Path | None = None,
    version: str | None = None,
) -> Path:
    """Build standalone Linux binary, create AppDir, and package into .AppImage."""
    output_dir.mkdir(parents=True, exist_ok=True)
    nuitka_dir = output_dir / "nuitka_linux"
    ensure_clean_dir(nuitka_dir)

    dist_dir = run_nuitka_build(nuitka_dir)

    appdir = output_dir / "ATBOffice.AppDir"
    prepare_appdir(dist_dir, appdir)

    appimagetool = get_or_download_appimagetool(appimagetool_path)

    image_name = get_artifact_name("linux", "x86_64", "AppImage", version=version)
    target_image = output_dir / image_name

    env = os.environ.copy()
    env["ARCH"] = "x86_64"
    env["APPIMAGE_EXTRACT_AND_RUN"] = "1"

    cmd = [str(appimagetool), str(appdir), str(target_image)]
    print(f"Executing appimagetool:\n{' '.join(cmd)}")
    subprocess.run(cmd, check=True, env=env)

    if target_image.exists():
        target_image.chmod(target_image.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    print(f"Successfully generated Linux AppImage at: {target_image}")
    return target_image


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Linux AppImage for ATBOffice.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=get_project_root() / "dist",
        help="Directory to place the final AppImage artifact.",
    )
    parser.add_argument(
        "--appimagetool",
        type=Path,
        default=None,
        help="Path to appimagetool executable.",
    )
    parser.add_argument(
        "--version",
        type=str,
        default=None,
        help="Explicit version string for the release artifact.",
    )

    args = parser.parse_args(argv)
    build_linux(
        output_dir=args.output_dir,
        appimagetool_path=args.appimagetool,
        version=args.version,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
