# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Windows Nuitka build and portable ZIP packaging script."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

# Ensure repository root is in sys.path for direct script execution
_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from scripts.build.common import (  # noqa: E402
    check_mcp_server,
    ensure_bundled_cjk_fonts,
    ensure_clean_dir,
    get_app_version,
    get_artifact_name,
    get_base_nuitka_args,
    get_icon_path,
    get_nuitka_env,
    get_project_root,
)

_WINDOWS_VERSION_RE = re.compile(r"^\d+(?:\.\d+){0,3}$")


def _parse_windows_version(raw_version: str) -> str | None:
    """Parse a Windows numeric version (1-4 dot-separated uint16 values) or return None."""
    ver = raw_version.strip()
    if len(ver) > 1 and ver[0] in "vV" and ver[1].isdigit():
        ver = ver[1:]
    if not _WINDOWS_VERSION_RE.fullmatch(ver):
        return None
    parts = [int(part) for part in ver.split(".")]
    if any(part < 0 or part > 65535 for part in parts):
        return None
    return ".".join(str(part) for part in parts)


def _resolve_windows_version(version: str | None) -> str:
    """Resolve a Nuitka-compatible Windows numeric version string."""
    if version:
        parsed = _parse_windows_version(version)
        if parsed is not None:
            return parsed

    fallback = _parse_windows_version(get_app_version())
    if fallback is not None:
        return fallback
    return "0.1.0"


def run_nuitka_build(output_dir: Path, version: str | None = None) -> Path:
    """Run Nuitka to build the standalone Windows executable and distribution directory."""
    ensure_bundled_cjk_fonts()
    base_args = get_base_nuitka_args(output_dir)
    ico_path = get_icon_path("atboffice.ico")
    win_version = _resolve_windows_version(version)
    windows_args = [
        # No console window of its own, but standard streams it is started with
        # are used: an MCP client talks to `atboffice.exe --mcp` through pipes.
        "--windows-console-mode=attach",
        f"--windows-icon-from-ico={ico_path}",
        "--windows-product-name=ATBOffice",
        "--windows-company-name=ATBOffice",
        "--windows-file-description=ATBOffice Suite",
        f"--windows-product-version={win_version}",
        f"--windows-file-version={win_version}",
    ]
    cmd = base_args + windows_args
    env = get_nuitka_env()
    print(f"Running Nuitka Windows build:\n{' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True, env=env)

    dist_dir = output_dir / "atboffice_launcher.dist"
    for dist_name in ("atboffice_launcher.dist", "__main__.dist", "atboffice.dist"):
        candidate = output_dir / dist_name
        if candidate.exists():
            dist_dir = candidate
            break

    atb_exe = dist_dir / "atboffice.exe"
    if not atb_exe.is_file():
        for exe_name in ("atboffice_launcher.exe", "__main__.exe"):
            candidate_exe = dist_dir / exe_name
            if candidate_exe.is_file():
                candidate_exe.rename(atb_exe)
                break

    return dist_dir


def package_portable_zip(dist_dir: Path, zip_path: Path) -> Path:
    """Compress the standalone distribution folder into a portable zip archive."""
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    if zip_path.exists():
        zip_path.unlink()

    print(f"Archiving {dist_dir} into {zip_path}...")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(dist_dir):
            for file in files:
                file_path = Path(root) / file
                rel_path = file_path.relative_to(dist_dir)
                # Nest under ATBOffice/ folder inside zip using POSIX forward slashes
                arcname = (Path("ATBOffice") / rel_path).as_posix()
                zf.write(file_path, arcname=arcname)

    print(f"Successfully created portable ZIP archive: {zip_path}")
    return zip_path


def build_windows(
    output_dir: Path,
    version: str | None = None,
    *,
    check_mcp: bool = False,
) -> Path:
    """Build standalone Windows distribution and package into portable .zip.

    ``check_mcp`` runs the result as an MCP server first, as release builds do.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    nuitka_dir = output_dir / "nuitka_windows"
    ensure_clean_dir(nuitka_dir)

    dist_dir = run_nuitka_build(nuitka_dir, version=version)
    if check_mcp:
        check_mcp_server(dist_dir / "atboffice.exe")

    zip_name = get_artifact_name("windows", "x64", "zip", version=version)
    target_zip = output_dir / zip_name
    package_portable_zip(dist_dir, target_zip)

    return target_zip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Windows portable ZIP for ATBOffice.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=get_project_root() / "dist",
        help="Directory to place the final ZIP artifact.",
    )
    parser.add_argument(
        "--version",
        type=str,
        default=None,
        help="Explicit version string for the release artifact.",
    )

    parser.add_argument(
        "--check-mcp",
        action="store_true",
        help="Fail unless the built application answers as an MCP server over pipes.",
    )

    args = parser.parse_args(argv)
    build_windows(
        output_dir=args.output_dir,
        version=args.version,
        check_mcp=args.check_mcp,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
