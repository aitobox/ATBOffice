# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Windows Nuitka build, portable ZIP, and Inno Setup EXE installer script."""

from __future__ import annotations

import argparse
import base64
import binascii
import os
import re
import shutil
import subprocess
import sys
import tempfile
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

VALID_WINDOWS_TARGETS = ("zip", "exe", "all")
DEFAULT_ISS_SCRIPT = get_project_root() / "packaging" / "windows" / "atboffice.iss"
DEFAULT_VENDORED_ZH_ISL = get_project_root() / "packaging" / "windows" / "ChineseSimplified.isl"
DEFAULT_TIMESTAMP_URL = "http://timestamp.digicert.com"

_WINDOWS_VERSION_RE = re.compile(r"^\d+(?:\.\d+){0,3}$")


def _normalize_display_version(version: str | None) -> str:
    """Return display version string with any leading tag ``v`` before digits stripped."""
    ver = (version or get_app_version()).strip()
    if len(ver) > 1 and ver[0] in "vV" and ver[1].isdigit():
        ver = ver[1:]
    return ver


def get_installer_artifact_name(version: str | None = None) -> str:
    """Return installer filename: ``ATBOffice-<ver>-windows-x64-setup.exe``."""
    ver = _normalize_display_version(version)
    return f"ATBOffice-{ver}-windows-x64-setup.exe"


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


def find_iscc(explicit_path: Path | None = None) -> Path:
    """Locate Inno Setup 6 compiler (``ISCC.exe``).

    Search order:
      1. ``explicit_path`` argument (raises immediately if missing).
      2. ``ISCC_PATH`` environment variable.
      3. ``ISCC`` / ``iscc`` on ``PATH``.
      4. Standard Windows install directories under ``Program Files (x86)`` and ``Program Files``.
    """
    if explicit_path is not None:
        resolved = Path(explicit_path)
        if not resolved.is_file():
            raise FileNotFoundError(
                f"Specified Inno Setup compiler (ISCC.exe) not found: {resolved}"
            )
        return resolved

    env_path = os.environ.get("ISCC_PATH", "").strip()
    if env_path:
        candidate = Path(env_path)
        if candidate.is_file():
            return candidate

    for name in ("ISCC", "iscc"):
        found = shutil.which(name)
        if found:
            candidate = Path(found)
            if candidate.is_file():
                return candidate

    pf_roots: list[str] = []
    for env_key in ("ProgramFiles(x86)", "ProgramFiles"):
        val = os.environ.get(env_key, "").strip()
        if val and val not in pf_roots:
            pf_roots.append(val)
    for default_root in (r"C:\Program Files (x86)", r"C:\Program Files"):
        if default_root not in pf_roots:
            pf_roots.append(default_root)

    for root in pf_roots:
        candidate = Path(root) / "Inno Setup 6" / "ISCC.exe"
        if candidate.is_file():
            return candidate

    raise FileNotFoundError(
        "Inno Setup 6 compiler (ISCC.exe) not found. "
        "Install it with 'winget install JRSoftware.InnoSetup', set ISCC_PATH, or pass --iscc."
    )


def find_signtool() -> Path | None:
    """Locate Windows SDK ``signtool.exe``, or return None if unavailable."""
    found = shutil.which("signtool")
    if found:
        return Path(found)

    pf_x86 = os.environ.get("ProgramFiles(x86)", "").strip() or r"C:\Program Files (x86)"
    kits_bin = Path(pf_x86) / "Windows Kits" / "10" / "bin"
    if kits_bin.is_dir():
        candidates = sorted(kits_bin.glob("*/x64/signtool.exe"), reverse=True)
        if candidates:
            return candidates[0]
    return None


def sign_windows_binary(target_path: Path) -> bool:
    """Optionally Authenticode-sign ``target_path`` using ``WINDOWS_CERT_PFX_BASE64``.

    Returns True if signing ran successfully, or False if certificate secrets are unset.
    """
    pfx_b64 = os.environ.get("WINDOWS_CERT_PFX_BASE64", "").strip()
    pfx_password = os.environ.get("WINDOWS_CERT_PASSWORD", "").strip()
    if not pfx_b64 or not pfx_password:
        print(
            f"[INFO] WINDOWS_CERT_PFX_BASE64/WINDOWS_CERT_PASSWORD not set; "
            f"skipping Authenticode signing for {target_path.name}.",
            flush=True,
        )
        return False

    signtool = find_signtool()
    if signtool is None:
        raise FileNotFoundError(
            "signtool.exe not found, but Windows signing secrets are configured."
        )

    compact_b64 = "".join(pfx_b64.split())
    try:
        pfx_bytes = base64.b64decode(compact_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise RuntimeError(f"Invalid WINDOWS_CERT_PFX_BASE64 payload: {exc}") from exc

    timestamp_url = os.environ.get("WINDOWS_TIMESTAMP_URL", "").strip() or DEFAULT_TIMESTAMP_URL
    with tempfile.TemporaryDirectory(prefix="atboffice_sign_") as tmp_dir:
        pfx_path = Path(tmp_dir) / "codesign.pfx"
        pfx_path.write_bytes(pfx_bytes)
        cmd = [
            str(signtool),
            "sign",
            "/f",
            str(pfx_path),
            "/p",
            pfx_password,
            "/fd",
            "SHA256",
            "/tr",
            timestamp_url,
            "/td",
            "SHA256",
            str(target_path),
        ]
        print(f"Signing {target_path.name} with signtool...", flush=True)
        subprocess.run(cmd, check=True)
    return True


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


def package_inno_installer(
    dist_dir: Path,
    output_dir: Path,
    *,
    version: str | None = None,
    iscc_path: Path | None = None,
    iss_script: Path | None = None,
) -> Path:
    """Compile an Inno Setup 6 ``-setup.exe`` installer from ``dist_dir``."""
    iscc = find_iscc(iscc_path)
    script_path_abs = (Path(iss_script) if iss_script is not None else DEFAULT_ISS_SCRIPT).resolve()
    if not script_path_abs.is_file():
        raise FileNotFoundError(f"Inno Setup script not found: {script_path_abs}")

    # Inno Setup resolves relative paths against the .iss script directory rather than cwd.
    dist_dir_abs = Path(dist_dir).resolve()
    output_dir_abs = Path(output_dir).resolve()
    output_dir_abs.mkdir(parents=True, exist_ok=True)
    display_version = _normalize_display_version(version)
    numeric_version = _resolve_windows_version(version)
    ico_path_abs = get_icon_path("atboffice.ico").resolve()
    license_path_abs = (get_project_root() / "LICENSE").resolve()
    exe_name = get_installer_artifact_name(version)
    output_base = Path(exe_name).stem

    # Prefer Inno Setup's bundled Simplified Chinese translation (6.5+),
    # otherwise fall back to the 6.0-compatible copy vendored in packaging/windows/.
    bundled_zh_isl = iscc.parent / "Languages" / "ChineseSimplified.isl"
    if bundled_zh_isl.is_file():
        zh_isl_value = r"compiler:Languages\ChineseSimplified.isl"
    else:
        zh_isl_value = str(DEFAULT_VENDORED_ZH_ISL.resolve())

    cmd = [
        str(iscc),
        "/Q",
        f"/DMyAppVersion={display_version}",
        f"/DMyAppVersionNumeric={numeric_version}",
        f"/DMyDistDir={dist_dir_abs}",
        f"/DMyOutputDir={output_dir_abs}",
        f"/DMyOutputBaseFilename={output_base}",
        f"/DMyIconFile={ico_path_abs}",
        f"/DMyLicenseFile={license_path_abs}",
        f"/DChineseSimplifiedIsl={zh_isl_value}",
        str(script_path_abs),
    ]
    print(f"Building Inno Setup installer:\n{' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True)

    target_exe = output_dir_abs / exe_name
    if not target_exe.is_file():
        raise RuntimeError(f"Inno Setup finished but expected installer not found: {target_exe}")

    print(f"Successfully created Inno Setup installer: {target_exe}")
    return target_exe


def build_windows_targets(
    output_dir: Path,
    version: str | None = None,
    *,
    target: str = "zip",
    check_mcp: bool = False,
    iscc_path: Path | None = None,
) -> dict[str, Path]:
    """Build standalone Windows distribution once and package requested target(s).

    ``target`` may be ``"zip"``, ``"exe"``, or ``"all"``.
    ``check_mcp`` runs the built executable as an MCP server before packaging.
    """
    if target not in VALID_WINDOWS_TARGETS:
        raise ValueError(
            f"Unsupported Windows target {target!r}; expected one of {VALID_WINDOWS_TARGETS}."
        )

    build_zip = target in ("zip", "all")
    build_exe = target in ("exe", "all")

    # Fail fast before a lengthy Nuitka compilation if Inno Setup is missing.
    resolved_iscc: Path | None = None
    if build_exe:
        resolved_iscc = find_iscc(iscc_path)

    output_dir.mkdir(parents=True, exist_ok=True)
    nuitka_dir = output_dir / "nuitka_windows"
    ensure_clean_dir(nuitka_dir)

    dist_dir = run_nuitka_build(nuitka_dir, version=version)
    if check_mcp:
        check_mcp_server(dist_dir / "atboffice.exe")

    sign_windows_binary(dist_dir / "atboffice.exe")

    artifacts: dict[str, Path] = {}
    if build_zip:
        zip_name = get_artifact_name("windows", "x64", "zip", version=version)
        target_zip = output_dir / zip_name
        artifacts["zip"] = package_portable_zip(dist_dir, target_zip)

    if build_exe:
        target_exe = package_inno_installer(
            dist_dir,
            output_dir,
            version=version,
            iscc_path=resolved_iscc,
        )
        sign_windows_binary(target_exe)
        artifacts["exe"] = target_exe

    return artifacts


def build_windows(
    output_dir: Path,
    version: str | None = None,
    *,
    target: str = "zip",
    check_mcp: bool = False,
    iscc_path: Path | None = None,
) -> Path:
    """Build standalone Windows distribution and package requested artifact(s).

    Returns the portable ZIP path when built, otherwise the setup EXE path.
    """
    artifacts = build_windows_targets(
        output_dir=output_dir,
        version=version,
        target=target,
        check_mcp=check_mcp,
        iscc_path=iscc_path,
    )
    return artifacts["zip"] if "zip" in artifacts else artifacts["exe"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build Windows portable ZIP and/or Inno Setup EXE installer for ATBOffice."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=get_project_root() / "dist",
        help="Directory to place the final artifact(s).",
    )
    parser.add_argument(
        "--version",
        type=str,
        default=None,
        help="Explicit version string for the release artifact.",
    )
    parser.add_argument(
        "--target",
        choices=VALID_WINDOWS_TARGETS,
        default="zip",
        help="Windows package target to build (zip, exe, or all).",
    )
    parser.add_argument(
        "--iscc",
        type=Path,
        default=None,
        help="Custom path to Inno Setup ISCC.exe.",
    )
    parser.add_argument(
        "--check-mcp",
        action="store_true",
        help="Fail unless the built application answers as an MCP server over pipes.",
    )

    args = parser.parse_args(argv)
    build_windows_targets(
        output_dir=args.output_dir,
        version=args.version,
        target=args.target,
        check_mcp=args.check_mcp,
        iscc_path=args.iscc,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
