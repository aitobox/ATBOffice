# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""macOS Nuitka build, codesigning, DMG packaging, and Apple notarization script."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, NamedTuple

# Ensure repository root is in sys.path for direct script execution
_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from scripts.build.common import (  # noqa: E402
    ensure_bundled_cjk_fonts,
    ensure_clean_dir,
    get_app_version,
    get_artifact_name,
    get_base_nuitka_args,
    get_build_asset_path,
    get_icon_path,
    get_nuitka_env,
    get_project_root,
)

MACOS_BUNDLE_IDENTIFIER = "com.aitobox.atboffice"
DEFAULT_ENTITLEMENTS_PATH = Path(__file__).resolve().parent / "entitlements.plist"
MAS_ENTITLEMENTS_PATH = Path(__file__).resolve().parent / "entitlements_mas.plist"
MAS_INHERIT_ENTITLEMENTS_PATH = Path(__file__).resolve().parent / "entitlements_mas_inherit.plist"
MAS_APP_CATEGORY = "public.app-category.productivity"
MAS_MIN_SYSTEM_VERSION_FLOOR = "12.0"
MAS_DISTRIBUTION_CHANNEL_KEY = "ATBOfficeDistributionChannel"
MACOS_BUNDLE_DEVELOPMENT_REGION = "zh_CN"
MACOS_BUNDLE_LOCALIZATIONS = ["zh_CN", "zh_TW", "en", "ja", "ko", "fr", "de", "es", "ru"]
VALID_MACOS_TARGETS = ("dmg", "mas-pkg", "all")

_MACHO_MAGICS = {
    b"\xfe\xed\xfa\xce",
    b"\xce\xfa\xed\xfe",
    b"\xfe\xed\xfa\xcf",
    b"\xcf\xfa\xed\xfe",
}
_FAT_MACHO_BE_MAGICS = {b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"}
_FAT_MACHO_LE_MAGICS = {b"\xbe\xba\xfe\xca", b"\xbf\xba\xfe\xca"}
_NESTED_BUNDLE_SUFFIXES = {".framework", ".app", ".xpc", ".appex", ".plugin", ".bundle"}
_EXECUTABLE_BUNDLE_SUFFIXES = {".app", ".xpc", ".appex"}
_LIBRARY_SUFFIXES = {".dylib", ".so"}
_BUNDLE_VERSION_RE = re.compile(r"^\d+(?:\.\d+){0,2}$")
_DEVELOPER_ID_PREFIXES = ("Developer ID Application:",)
_MAS_APP_IDENTITY_PREFIXES = (
    "Apple Distribution:",
    "3rd Party Mac Developer Application:",
)
_MAS_INSTALLER_IDENTITY_PREFIXES = (
    "3rd Party Mac Developer Installer:",
    "Mac Installer Distribution:",
)


class KeychainContext(NamedTuple):
    keychain_path: Path
    keychain_password: str
    identity: str
    mas_app_identity: str | None = None
    mas_installer_identity: str | None = None


def _codesign_bin() -> str:
    """Return Apple's system codesign path when present to avoid conda shims."""
    system_codesign = Path("/usr/bin/codesign")
    return str(system_codesign) if system_codesign.exists() else "codesign"


def _xattr_bin() -> str:
    """Return Apple's system xattr path when present."""
    system_xattr = Path("/usr/bin/xattr")
    return str(system_xattr) if system_xattr.exists() else "xattr"


def _productbuild_bin() -> str:
    """Return Apple's system productbuild path when present."""
    system_productbuild = Path("/usr/bin/productbuild")
    return str(system_productbuild) if system_productbuild.exists() else "productbuild"


def _pkgutil_bin() -> str:
    """Return Apple's system pkgutil path when present."""
    system_pkgutil = Path("/usr/sbin/pkgutil")
    return str(system_pkgutil) if system_pkgutil.exists() else "pkgutil"


def _otool_bin() -> str:
    """Return Apple's system otool path when present."""
    system_otool = Path("/usr/bin/otool")
    return str(system_otool) if system_otool.exists() else "otool"


def _normalize_bundle_version(raw_version: str) -> str:
    ver = raw_version.strip()
    if len(ver) > 1 and ver[0] in "vV" and ver[1].isdigit():
        ver = ver[1:]
    return ver


def _resolve_macos_bundle_version(version: str | None) -> str:
    """Resolve a numeric CFBundleShortVersionString-compatible version string."""
    if version:
        candidate = _normalize_bundle_version(version)
        if _BUNDLE_VERSION_RE.fullmatch(candidate):
            return candidate

    fallback = _normalize_bundle_version(get_app_version())
    if _BUNDLE_VERSION_RE.fullmatch(fallback):
        return fallback
    return "0.1.0"


def _is_macho_file(path: Path) -> bool:
    """Return True if path is a regular Mach-O or universal fat Mach-O file."""
    if path.is_symlink() or not path.is_file():
        return False

    try:
        with path.open("rb") as fh:
            header = fh.read(8)
    except OSError:
        return False

    if len(header) < 4:
        return False

    magic = header[:4]
    if magic in _MACHO_MAGICS:
        return True

    if len(header) == 8 and magic in _FAT_MACHO_BE_MAGICS:
        nfat_arch = struct.unpack(">I", header[4:8])[0]
        return 1 <= nfat_arch <= 20

    if len(header) == 8 and magic in _FAT_MACHO_LE_MAGICS:
        nfat_arch = struct.unpack("<I", header[4:8])[0]
        return 1 <= nfat_arch <= 20

    return False


def _ensure_writable(path: Path) -> None:
    """Ensure the owner write bit is set so codesign can embed signatures."""
    if path.is_symlink() or not path.exists():
        return
    mode = path.stat().st_mode
    if not (mode & stat.S_IWUSR):
        path.chmod(mode | stat.S_IWUSR)


def _get_bundle_main_executable(app_path: Path) -> Path | None:
    """Return the main executable path declared in Contents/Info.plist, if any."""
    info_plist = app_path / "Contents" / "Info.plist"
    if not info_plist.is_file():
        return None
    try:
        data = plistlib.loads(info_plist.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return None
    if isinstance(data, dict):
        executable_name = data.get("CFBundleExecutable")
        if isinstance(executable_name, str) and executable_name:
            return app_path / "Contents" / "MacOS" / executable_name
    return None


def _merge_into_resources(src: Path, dst: Path, *, src_root: Path, dst_root: Path) -> None:
    """Move src into dst under Contents/Resources, preserving relative symlinks."""
    if src.is_symlink():
        raw_target = os.readlink(src)
        if os.path.isabs(raw_target):
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists() and not dst.is_symlink():
                dst.symlink_to(raw_target)
            src.unlink()
            return

        resolved = Path(os.path.normpath(os.path.join(src.parent, raw_target)))
        if resolved == dst:
            # Nuitka already relocated this subtree to dst under Contents/Resources.
            src.unlink()
            return

        try:
            rel_to_src_root = resolved.relative_to(src_root)
            target_after_move = dst_root / rel_to_src_root
        except ValueError:
            target_after_move = resolved

        new_rel_target = os.path.relpath(target_after_move, start=dst.parent)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists() and not dst.is_symlink():
            dst.symlink_to(new_rel_target)
        src.unlink()
        return

    if src.is_dir():
        if dst.is_symlink():
            dst.unlink()
        dst.mkdir(parents=True, exist_ok=True)
        for child in sorted(src.iterdir()):
            _merge_into_resources(
                child,
                dst / child.name,
                src_root=src_root,
                dst_root=dst_root,
            )
        src.rmdir()
        return

    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    src.rename(dst)


def relocate_macos_bundle_resources(app_path: Path) -> None:
    """Relocate non-executable directories and data files from Contents/MacOS to Contents/Resources.

    macOS codesign rejects any non-Mach-O file or subdirectory under Contents/MacOS/
    as an unsigned subcomponent unless relocated to Contents/Resources/ and symlinked.
    """
    macos_dir = app_path / "Contents" / "MacOS"
    resources_dir = app_path / "Contents" / "Resources"
    if not macos_dir.is_dir():
        return

    main_exec = _get_bundle_main_executable(app_path)
    for entry in sorted(macos_dir.iterdir()):
        if entry.is_symlink():
            continue
        if main_exec is not None and entry == main_exec:
            continue
        if entry.is_file() and _is_macho_file(entry):
            continue

        resources_dir.mkdir(parents=True, exist_ok=True)
        dst = resources_dir / entry.name
        _merge_into_resources(entry, dst, src_root=entry, dst_root=dst)
        entry.symlink_to(Path("..") / "Resources" / entry.name)


def _discover_signing_targets(app_path: Path) -> tuple[list[Path], list[Path]]:
    """Discover nested Mach-O binaries and sub-bundles sorted deepest-first."""
    main_exec = _get_bundle_main_executable(app_path)
    macho_files: list[Path] = []
    nested_bundles: list[Path] = []

    for root, dirnames, filenames in os.walk(app_path, topdown=True, followlinks=False):
        root_path = Path(root)
        kept_dirs: list[str] = []
        for dirname in dirnames:
            if dirname == "_CodeSignature":
                continue
            dir_path = root_path / dirname
            if dir_path.is_symlink():
                continue
            kept_dirs.append(dirname)
            if dir_path.suffix.lower() in _NESTED_BUNDLE_SUFFIXES:
                nested_bundles.append(dir_path)
        dirnames[:] = kept_dirs

        for filename in filenames:
            file_path = root_path / filename
            if main_exec is not None and file_path == main_exec:
                continue
            if _is_macho_file(file_path):
                macho_files.append(file_path)

    macho_files.sort(key=lambda p: (-len(p.parts), str(p)))
    nested_bundles.sort(key=lambda p: (-len(p.parts), str(p)))
    return macho_files, nested_bundles


def _find_first_identity(identities_out: str, prefixes: tuple[str, ...]) -> str | None:
    """Return the first quoted identity matching any prefix in priority order."""
    for prefix in prefixes:
        for line in identities_out.splitlines():
            if prefix in line:
                start = line.find('"')
                end = line.rfind('"')
                if start != -1 and end != -1 and end > start:
                    return line[start + 1 : end]
    return None


def setup_temp_keychain() -> KeychainContext | None:
    """Create a temporary macOS keychain and import signing certificates.

    Returns:
        KeychainContext if credentials exist, None otherwise.
    """
    p12_base64 = os.environ.get("MAC_CERTS_P12_BASE64")
    p12_password = os.environ.get("MAC_CERTS_PASSWORD")

    if not p12_base64 or not p12_password:
        return None

    temp_dir = Path(tempfile.mkdtemp(prefix="atb_keychain_"))
    keychain_path = temp_dir / "build.keychain"
    keychain_password = "temp_build_password_123"

    try:
        # Create temp keychain
        subprocess.run(
            ["security", "create-keychain", "-p", keychain_password, str(keychain_path)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["security", "set-keychain-settings", "-lut", "21600", str(keychain_path)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["security", "unlock-keychain", "-p", keychain_password, str(keychain_path)],
            check=True,
            capture_output=True,
        )

        # Decode p12
        p12_file = temp_dir / "certificate.p12"
        p12_file.write_bytes(base64.b64decode("".join(p12_base64.split())))

        # Import p12 into keychain
        subprocess.run(
            [
                "security",
                "import",
                str(p12_file),
                "-k",
                str(keychain_path),
                "-P",
                p12_password,
                "-T",
                "/usr/bin/codesign",
                "-T",
                "/usr/bin/productsign",
                "-T",
                "/usr/bin/productbuild",
            ],
            check=True,
            capture_output=True,
        )

        # Allow codesign/productbuild access without prompts
        subprocess.run(
            [
                "security",
                "set-key-partition-list",
                "-S",
                "apple-tool:,apple:,codesign:",
                "-s",
                "-k",
                keychain_password,
                str(keychain_path),
            ],
            check=True,
            capture_output=True,
        )

        # Add to keychain search list safely (handling paths with spaces)
        current_list = [
            line.strip().strip('"')
            for line in subprocess.run(
                ["security", "list-keychains", "-d", "user"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.splitlines()
            if line.strip()
        ]

        if str(keychain_path) not in current_list:
            subprocess.run(
                ["security", "list-keychains", "-d", "user", "-s", str(keychain_path)]
                + current_list,
                check=True,
                capture_output=True,
            )

        # Find code-signing identities (Developer ID Application & Apple Distribution)
        codesign_identities_out = subprocess.run(
            ["security", "find-identity", "-v", "-p", "codesigning", str(keychain_path)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout

        identity = _find_first_identity(codesign_identities_out, _DEVELOPER_ID_PREFIXES) or "-"
        mas_app_identity = _find_first_identity(codesign_identities_out, _MAS_APP_IDENTITY_PREFIXES)

        # Installer certificates do not satisfy -p codesigning; query without policy filter.
        all_identities_out = subprocess.run(
            ["security", "find-identity", "-v", str(keychain_path)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        mas_installer_identity = _find_first_identity(
            all_identities_out, _MAS_INSTALLER_IDENTITY_PREFIXES
        )

        return KeychainContext(
            keychain_path=keychain_path,
            keychain_password=keychain_password,
            identity=identity,
            mas_app_identity=mas_app_identity,
            mas_installer_identity=mas_installer_identity,
        )

    except Exception as exc:
        print(f"Warning: Failed to set up temporary keychain: {exc}", file=sys.stderr, flush=True)
        cleanup_temp_keychain(keychain_path)
        return None


def cleanup_temp_keychain(keychain_path: Path | None) -> None:
    """Delete the temporary keychain and its directory."""
    if not keychain_path or not keychain_path.exists():
        return
    try:
        subprocess.run(["security", "delete-keychain", str(keychain_path)], capture_output=True)
    except Exception:
        pass
    try:
        if keychain_path.parent.exists():
            shutil.rmtree(keychain_path.parent, ignore_errors=True)
    except Exception:
        pass


def run_nuitka_build(output_dir: Path, version: str | None = None) -> Path:
    """Run Nuitka to build the standalone macOS app bundle."""
    ensure_bundled_cjk_fonts()
    base_args = get_base_nuitka_args(output_dir)
    bundle_version = _resolve_macos_bundle_version(version)
    # Keep Nuitka's default executable name (atboffice_launcher) inside Contents/MacOS/:
    # setting --output-filename=ATBOffice collides with Contents/MacOS/atboffice
    # package data on case-insensitive APFS volumes.
    macos_args = [
        "--macos-create-app-bundle",
        "--macos-app-name=ATBOffice",
        f"--macos-signed-app-name={MACOS_BUNDLE_IDENTIFIER}",
        f"--macos-app-version={bundle_version}",
        "--macos-app-mode=gui",
        "--macos-target-arch=arm64",
        f"--macos-app-icon={get_icon_path('atboffice.icns')}",
    ]
    cmd = base_args + macos_args
    env = get_nuitka_env()
    print(f"Running Nuitka macOS build:\n{' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True, env=env)

    app_path = output_dir / "ATBOffice.app"
    if not app_path.exists():
        for bundle_name in ("atboffice_launcher.app", "__main__.app"):
            alt_app = output_dir / bundle_name
            if alt_app.exists():
                alt_app.rename(app_path)
                break
    return app_path


def decode_provisioning_profile(encoded: str | None = None) -> bytes | None:
    """Decode MAC_PROVISION_PROFILE_BASE64 into raw provisioning profile bytes."""
    raw = encoded if encoded is not None else os.environ.get("MAC_PROVISION_PROFILE_BASE64")
    if raw is None:
        return None
    compact = "".join(raw.split())
    if not compact:
        return None
    try:
        decoded = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise RuntimeError(f"Invalid MAC_PROVISION_PROFILE_BASE64 payload: {exc}") from exc
    if not decoded:
        raise RuntimeError("Decoded MAC_PROVISION_PROFILE_BASE64 payload is empty.")
    return decoded


def embed_provisioning_profile(app_path: Path, profile_bytes: bytes) -> Path:
    """Write ``Contents/embedded.provisionprofile`` inside ``app_path``."""
    if not profile_bytes:
        raise ValueError("Provisioning profile bytes cannot be empty.")
    profile_path = app_path / "Contents" / "embedded.provisionprofile"
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_path.write_bytes(profile_bytes)
    return profile_path


def _extract_profile_app_entitlements(profile_path: Path) -> dict[str, str]:
    """Extract app/team identifier entitlements from an embedded CMS provisioning profile."""
    if not profile_path.is_file():
        return {}
    try:
        result = subprocess.run(
            ["security", "cms", "-D", "-i", str(profile_path)],
            check=False,
            capture_output=True,
        )
    except OSError:
        return {}
    if result.returncode != 0 or not result.stdout:
        return {}
    try:
        payload = plistlib.loads(result.stdout)
    except (plistlib.InvalidFileException, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    entitlements = payload.get("Entitlements")
    if not isinstance(entitlements, dict):
        return {}

    extracted: dict[str, str] = {}
    for key in ("com.apple.application-identifier", "com.apple.developer.team-identifier"):
        val = entitlements.get(key)
        if isinstance(val, str) and val.strip():
            extracted[key] = val.strip()
    return extracted


def _build_mas_main_entitlements(
    app_path: Path,
    base_entitlements_path: Path,
    temp_dir: Path,
) -> Path:
    """Create a temporary MAS main-app entitlements plist merged with profile identifiers."""
    if base_entitlements_path.is_file():
        data = plistlib.loads(base_entitlements_path.read_bytes())
        if not isinstance(data, dict):
            data = {}
    else:
        data = {}

    profile_entitlements = _extract_profile_app_entitlements(
        app_path / "Contents" / "embedded.provisionprofile"
    )
    team_id = profile_entitlements.get("com.apple.developer.team-identifier") or (
        os.environ.get("APPLE_TEAM_ID", "").strip()
    )
    app_id = profile_entitlements.get("com.apple.application-identifier")
    if not app_id and team_id:
        app_id = f"{team_id}.{MACOS_BUNDLE_IDENTIFIER}"

    if app_id:
        data["com.apple.application-identifier"] = app_id
    if team_id:
        data["com.apple.developer.team-identifier"] = team_id

    merged_path = temp_dir / "entitlements_mas_merged.plist"
    merged_path.write_bytes(plistlib.dumps(data))
    return merged_path


def _parse_version_tuple(ver: str) -> tuple[int, int, int]:
    """Parse a 1..3-part numeric version string into a 3-tuple for comparison."""
    parts = [int(p) for p in ver.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def _normalize_min_macos_version(ver: str) -> str:
    """Ensure a macOS version string has at least major.minor components."""
    return ver if "." in ver else f"{ver}.0"


def _parse_otool_minos_versions(otool_output: str) -> list[str]:
    """Extract Mach-O minimum macOS versions from ``otool -l`` output."""
    versions: list[str] = []
    current_cmd: str | None = None
    for raw_line in otool_output.splitlines():
        line = raw_line.strip()
        if line.startswith("cmd "):
            current_cmd = line[4:].strip()
            continue
        if current_cmd == "LC_BUILD_VERSION" and line.startswith("minos "):
            candidate = line[6:].strip()
            if _BUNDLE_VERSION_RE.fullmatch(candidate):
                versions.append(_normalize_min_macos_version(candidate))
        elif current_cmd == "LC_VERSION_MIN_MACOSX" and line.startswith("version "):
            candidate = line[8:].strip()
            if _BUNDLE_VERSION_RE.fullmatch(candidate):
                versions.append(_normalize_min_macos_version(candidate))
    return versions


def detect_min_macos_version(
    app_path: Path,
    floor: str = MAS_MIN_SYSTEM_VERSION_FLOOR,
) -> str:
    """Return max(floor, max Mach-O minos) across binaries in ``app_path``."""
    best = _normalize_min_macos_version(floor)
    best_tuple = _parse_version_tuple(best)

    macho_files, _ = _discover_signing_targets(app_path)
    main_exec = _get_bundle_main_executable(app_path)
    if main_exec is not None and _is_macho_file(main_exec):
        macho_files.append(main_exec)

    if not macho_files:
        return best

    otool = _otool_bin()
    chunk_size = 100
    for idx in range(0, len(macho_files), chunk_size):
        chunk = macho_files[idx : idx + chunk_size]
        try:
            res = subprocess.run(
                [otool, "-l", *[str(path) for path in chunk]],
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError:
            return best
        if res.returncode != 0 and not res.stdout:
            continue
        for candidate in _parse_otool_minos_versions(res.stdout):
            cand_tuple = _parse_version_tuple(candidate)
            if cand_tuple > best_tuple:
                best = candidate
                best_tuple = cand_tuple

    return best


def _resolve_mas_build_number(build_number: str | None, fallback_version: str) -> str:
    """Validate and resolve a MAS-compliant CFBundleVersion (1..3 dot-separated integers)."""
    if build_number is None or not build_number.strip():
        return fallback_version
    candidate = build_number.strip()
    if not _BUNDLE_VERSION_RE.fullmatch(candidate):
        raise ValueError(
            f"Invalid macOS CFBundleVersion '{build_number}': "
            "must be 1 to 3 dot-separated non-negative integers (e.g. '42' or '1.2.3')."
        )
    return candidate


def patch_bundle_localizations(app_path: Path) -> dict[str, Any]:
    """Ensure ``Contents/Info.plist`` declares supported localizations for macOS native UI."""
    info_plist = app_path / "Contents" / "Info.plist"
    if not info_plist.is_file() and not (app_path / "Contents").is_dir():
        return {}
    data: dict[str, Any] = {}
    if info_plist.is_file():
        loaded = plistlib.loads(info_plist.read_bytes())
        if isinstance(loaded, dict):
            data = loaded
    data["CFBundleDevelopmentRegion"] = MACOS_BUNDLE_DEVELOPMENT_REGION
    data["CFBundleLocalizations"] = list(MACOS_BUNDLE_LOCALIZATIONS)
    info_plist.parent.mkdir(parents=True, exist_ok=True)
    info_plist.write_bytes(plistlib.dumps(data))
    return data


def patch_mas_info_plist(
    app_path: Path,
    version: str | None = None,
    build_number: str | None = None,
) -> dict[str, Any]:
    """Patch ``Contents/Info.plist`` on the MAS staging copy with App Store metadata."""
    info_plist = app_path / "Contents" / "Info.plist"
    data: dict[str, Any] = {}
    if info_plist.is_file():
        loaded = plistlib.loads(info_plist.read_bytes())
        if isinstance(loaded, dict):
            data = loaded

    short_version = _resolve_macos_bundle_version(version)
    bundle_version = _resolve_mas_build_number(build_number, short_version)

    min_floor = MAS_MIN_SYSTEM_VERSION_FLOOR
    existing_min = data.get("LSMinimumSystemVersion")
    if isinstance(existing_min, str) and _BUNDLE_VERSION_RE.fullmatch(existing_min.strip()):
        existing_norm = _normalize_min_macos_version(existing_min.strip())
        if _parse_version_tuple(existing_norm) > _parse_version_tuple(min_floor):
            min_floor = existing_norm

    min_system_version = detect_min_macos_version(app_path, floor=min_floor)

    data["CFBundleIdentifier"] = MACOS_BUNDLE_IDENTIFIER
    data["CFBundleShortVersionString"] = short_version
    data["CFBundleVersion"] = bundle_version
    data["LSApplicationCategoryType"] = MAS_APP_CATEGORY
    data["LSMinimumSystemVersion"] = min_system_version
    data[MAS_DISTRIBUTION_CHANNEL_KEY] = "mas"
    data["CFBundleDevelopmentRegion"] = MACOS_BUNDLE_DEVELOPMENT_REGION
    data["CFBundleLocalizations"] = list(MACOS_BUNDLE_LOCALIZATIONS)

    info_plist.parent.mkdir(parents=True, exist_ok=True)
    info_plist.write_bytes(plistlib.dumps(data))
    return data


def _normalize_bundle_permissions(app_path: Path) -> None:
    """Ensure every directory and file in ``app_path`` is readable by non-root users.

    Mac App Store rejects installer packages containing root-only files (ITMS-90255)
    because ``productbuild`` installs files owned by ``root:wheel``.
    """
    if os.name != "posix":
        return

    for path in (app_path, *app_path.rglob("*")):
        if path.is_symlink():
            continue
        try:
            mode = stat.S_IMODE(path.stat().st_mode)
        except OSError:
            continue
        if path.is_dir():
            desired = mode | 0o755
        else:
            desired = mode | 0o444
            if mode & stat.S_IXUSR:
                desired |= 0o111
        if desired != mode:
            path.chmod(desired)


def sign_app_bundle(
    app_path: Path,
    identity: str = "-",
    keychain_path: Path | None = None,
    entitlements_path: Path | None = None,
    *,
    mode: str = "developer-id",
    nested_entitlements_path: Path | None = None,
) -> None:
    """Codesign the macOS app bundle inside-out for Developer ID or Mac App Store."""
    if mode not in ("developer-id", "mas"):
        raise ValueError(f"Unsupported signing mode '{mode}'; expected 'developer-id' or 'mas'.")

    _normalize_bundle_permissions(app_path)

    if mode == "mas":
        resolved_entitlements = (
            entitlements_path if entitlements_path is not None else MAS_ENTITLEMENTS_PATH
        )
        resolved_nested_entitlements = (
            nested_entitlements_path
            if nested_entitlements_path is not None
            else MAS_INHERIT_ENTITLEMENTS_PATH
        )
    else:
        resolved_entitlements = (
            entitlements_path if entitlements_path is not None else DEFAULT_ENTITLEMENTS_PATH
        )
        resolved_nested_entitlements = resolved_entitlements

    codesign = _codesign_bin()

    def _run_codesign(target: Path, *, ent_file: Path | None) -> None:
        cmd = [codesign, "--force"]
        if identity != "-":
            if mode == "developer-id":
                cmd.extend(["--options", "runtime", "--timestamp"])
            else:
                cmd.append("--timestamp")
            if ent_file is not None and ent_file.exists():
                cmd.extend(["--entitlements", str(ent_file)])
            if keychain_path and keychain_path.exists():
                cmd.extend(["--keychain", str(keychain_path)])
        cmd.extend(["--sign", identity, str(target)])
        subprocess.run(cmd, check=True)

    print(f"Signing app bundle ({mode}) inside-out with identity '{identity}'...", flush=True)
    subprocess.run([_xattr_bin(), "-cr", str(app_path)], check=True)
    relocate_macos_bundle_resources(app_path)

    macho_files, nested_bundles = _discover_signing_targets(app_path)
    print(
        f"Signing {len(macho_files)} nested Mach-O files and "
        f"{len(nested_bundles)} nested bundles...",
        flush=True,
    )

    temp_dir_ctx: tempfile.TemporaryDirectory[str] | None = None
    try:
        main_entitlements = resolved_entitlements
        if mode == "mas" and identity != "-":
            temp_dir_ctx = tempfile.TemporaryDirectory(prefix="atb_mas_ent_")
            main_entitlements = _build_mas_main_entitlements(
                app_path,
                resolved_entitlements,
                Path(temp_dir_ctx.name),
            )

        for macho_file in macho_files:
            _ensure_writable(macho_file)
            is_library = macho_file.suffix.lower() in _LIBRARY_SUFFIXES
            _run_codesign(
                macho_file,
                ent_file=None if is_library else resolved_nested_entitlements,
            )

        for bundle in nested_bundles:
            is_exec_bundle = bundle.suffix.lower() in _EXECUTABLE_BUNDLE_SUFFIXES
            _run_codesign(
                bundle,
                ent_file=resolved_nested_entitlements if is_exec_bundle else None,
            )

        main_exec = _get_bundle_main_executable(app_path)
        if main_exec is not None:
            _ensure_writable(main_exec)

        _run_codesign(app_path, ent_file=main_entitlements)
    finally:
        if temp_dir_ctx is not None:
            temp_dir_ctx.cleanup()

    print("Verifying app bundle signature...", flush=True)
    subprocess.run(
        [codesign, "--verify", "--deep", "--strict", "--verbose=2", str(app_path)],
        check=True,
    )


def create_mas_pkg(
    app_path: Path,
    pkg_output_path: Path,
    installer_identity: str | None = None,
    keychain_path: Path | None = None,
) -> Path:
    """Package and optionally sign a Mac App Store ``.pkg`` via ``productbuild``."""
    pkg_output_path.parent.mkdir(parents=True, exist_ok=True)
    if pkg_output_path.exists():
        pkg_output_path.unlink()

    cmd = [
        _productbuild_bin(),
        "--component",
        str(app_path),
        "/Applications",
    ]
    if installer_identity:
        cmd.extend(["--sign", installer_identity])
        if keychain_path and keychain_path.exists():
            cmd.extend(["--keychain", str(keychain_path)])
    cmd.append(str(pkg_output_path))

    print(f"Creating MAS installer package at {pkg_output_path}...", flush=True)
    subprocess.run(cmd, check=True)

    if not pkg_output_path.is_file() or pkg_output_path.stat().st_size == 0:
        raise RuntimeError(f"MAS PKG creation produced missing or empty file: {pkg_output_path}")

    if installer_identity:
        print("Verifying MAS installer package signature...", flush=True)
        subprocess.run(
            [_pkgutil_bin(), "--check-signature", str(pkg_output_path)],
            check=True,
        )

    return pkg_output_path


def build_dmg_settings(app_path: Path) -> dict[str, Any]:
    """Build headless dmgbuild settings for a styled drag-to-Applications DMG."""
    return {
        "format": "UDZO",
        "files": [str(app_path)],
        "symlinks": {"Applications": "/Applications"},
        "icon": str(get_icon_path("atboffice.icns")),
        "background": str(get_build_asset_path("dmg_background.png")),
        "window_rect": ((200, 120), (600, 400)),
        "default_view": "icon-view",
        "icon_size": 128,
        "text_size": 13,
        "icon_locations": {
            app_path.name: (165, 200),
            "Applications": (435, 200),
        },
        "hide_extensions": [app_path.name],
    }


def _invoke_dmgbuild(dmg_output_path: Path, volume_name: str, settings: dict[str, Any]) -> None:
    """Invoke dmgbuild lazily so non-macOS test environments can import build_macos."""
    try:
        import dmgbuild
    except ImportError as exc:
        raise RuntimeError(
            "dmgbuild is required to create the styled macOS DMG. "
            "Install it with: pip install dmgbuild"
        ) from exc

    dmgbuild.build_dmg(
        filename=str(dmg_output_path),
        volume_name=volume_name,
        settings_file=None,
        settings=settings,
        lookForHiDPI=True,
    )


def create_dmg(app_path: Path, dmg_output_path: Path) -> Path:
    """Package the .app bundle into a styled .dmg image using dmgbuild."""
    dmg_output_path.parent.mkdir(parents=True, exist_ok=True)
    if dmg_output_path.exists():
        dmg_output_path.unlink()

    settings = build_dmg_settings(app_path)
    print(f"Creating styled DMG at {dmg_output_path}...", flush=True)
    _invoke_dmgbuild(dmg_output_path, "ATBOffice", settings)

    if not dmg_output_path.is_file() or dmg_output_path.stat().st_size == 0:
        raise RuntimeError(f"DMG creation produced missing or empty file: {dmg_output_path}")
    return dmg_output_path


def notarize_and_staple(dmg_path: Path) -> None:
    """Notarize the DMG with Apple Notary Service and staple the ticket."""
    apple_id = os.environ.get("APPLE_ID")
    apple_password = os.environ.get("APPLE_PASSWORD")
    apple_team_id = os.environ.get("APPLE_TEAM_ID")

    if not apple_id or not apple_password or not apple_team_id:
        print("Apple credentials missing; skipping notarization.", flush=True)
        return

    print("Submitting DMG to Apple Notary Service (this may take a few minutes)...", flush=True)
    notary_cmd = [
        "xcrun",
        "notarytool",
        "submit",
        str(dmg_path),
        "--apple-id",
        apple_id,
        "--password",
        apple_password,
        "--team-id",
        apple_team_id,
        "--wait",
        "--output-format",
        "json",
    ]
    result = subprocess.run(notary_cmd, capture_output=True, text=True, check=False)

    payload: dict[str, object] = {}
    if result.stdout and result.stdout.strip():
        try:
            parsed = json.loads(result.stdout)
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            pass

    submission_id = payload.get("id")
    status = payload.get("status")
    print(f"Notarization result: id={submission_id}, status={status}", flush=True)

    if result.returncode != 0 or status != "Accepted":
        if result.stderr and result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr, flush=True)
        if not payload and result.stdout and result.stdout.strip():
            print(result.stdout.strip(), file=sys.stderr, flush=True)

        if submission_id:
            print(
                f"Fetching Apple notarization log for submission {submission_id}...",
                file=sys.stderr,
                flush=True,
            )
            log_res = subprocess.run(
                [
                    "xcrun",
                    "notarytool",
                    "log",
                    str(submission_id),
                    "--apple-id",
                    apple_id,
                    "--password",
                    apple_password,
                    "--team-id",
                    apple_team_id,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if log_res.stdout and log_res.stdout.strip():
                print(log_res.stdout.strip(), file=sys.stderr, flush=True)
            if log_res.stderr and log_res.stderr.strip():
                print(log_res.stderr.strip(), file=sys.stderr, flush=True)

        raise RuntimeError(
            f"Apple notarization failed for {dmg_path.name} (id={submission_id}, status={status})."
        )

    print("Stapling notarization ticket to DMG...", flush=True)
    subprocess.run(["xcrun", "stapler", "staple", str(dmg_path)], check=True)
    print("Validating stapled DMG...", flush=True)
    subprocess.run(["xcrun", "stapler", "validate", str(dmg_path)], check=True)


def _build_dmg_variant(
    raw_app_bundle: Path,
    staging_dir: Path,
    output_dir: Path,
    *,
    keychain_ctx: KeychainContext | None,
    skip_signing: bool,
    skip_notarize: bool,
    version: str | None,
) -> Path:
    """Clone raw app bundle and produce the signed & notarized DMG artifact."""
    ensure_clean_dir(staging_dir)
    dmg_app = staging_dir / raw_app_bundle.name
    shutil.copytree(raw_app_bundle, dmg_app, symlinks=True)
    patch_bundle_localizations(dmg_app)

    if not skip_signing:
        identity = keychain_ctx.identity if keychain_ctx else "-"
        keychain_path = keychain_ctx.keychain_path if keychain_ctx else None
        sign_app_bundle(
            dmg_app,
            identity=identity,
            keychain_path=keychain_path,
            mode="developer-id",
        )

    dmg_name = get_artifact_name("macos", "arm64", "dmg", version=version)
    dmg_path = output_dir / dmg_name
    create_dmg(dmg_app, dmg_path)

    if not skip_signing and keychain_ctx and keychain_ctx.identity != "-":
        codesign = _codesign_bin()
        subprocess.run(
            [
                codesign,
                "--force",
                "--timestamp",
                "--sign",
                keychain_ctx.identity,
                "--keychain",
                str(keychain_ctx.keychain_path),
                str(dmg_path),
            ],
            check=True,
        )
        subprocess.run(
            [codesign, "--verify", "--verbose=2", str(dmg_path)],
            check=True,
        )

    if not skip_notarize:
        notarize_and_staple(dmg_path)

    print(f"Successfully generated macOS DMG at: {dmg_path}", flush=True)
    return dmg_path


def _build_mas_pkg_variant(
    raw_app_bundle: Path,
    staging_dir: Path,
    output_dir: Path,
    *,
    keychain_ctx: KeychainContext | None,
    profile_bytes: bytes | None,
    skip_signing: bool,
    version: str | None,
    build_number: str | None,
) -> Path:
    """Clone raw app bundle and produce the Mac App Store ``.pkg`` artifact."""
    ensure_clean_dir(staging_dir)
    mas_app = staging_dir / raw_app_bundle.name
    shutil.copytree(raw_app_bundle, mas_app, symlinks=True)

    patch_mas_info_plist(mas_app, version=version, build_number=build_number)
    if profile_bytes is not None:
        embed_provisioning_profile(mas_app, profile_bytes)

    if not skip_signing:
        mas_app_identity = (
            keychain_ctx.mas_app_identity if keychain_ctx and keychain_ctx.mas_app_identity else "-"
        )
        keychain_path = keychain_ctx.keychain_path if keychain_ctx else None
        sign_app_bundle(
            mas_app,
            identity=mas_app_identity,
            keychain_path=keychain_path,
            mode="mas",
        )

    pkg_name = get_artifact_name("macos", "arm64-mas", "pkg", version=version)
    pkg_path = output_dir / pkg_name
    installer_identity = (
        keychain_ctx.mas_installer_identity
        if not skip_signing and keychain_ctx and keychain_ctx.mas_installer_identity
        else None
    )
    keychain_path = keychain_ctx.keychain_path if keychain_ctx else None
    create_mas_pkg(
        mas_app,
        pkg_path,
        installer_identity=installer_identity,
        keychain_path=keychain_path,
    )

    print(f"Successfully generated macOS MAS PKG at: {pkg_path}", flush=True)
    return pkg_path


def build_macos_targets(
    output_dir: Path,
    target: str = "dmg",
    skip_signing: bool = False,
    skip_notarize: bool = False,
    strict_signing: bool = False,
    version: str | None = None,
    build_number: str | None = None,
) -> dict[str, Path]:
    """Compile once with Nuitka and build requested macOS targets (dmg, mas-pkg, or all)."""
    if target not in VALID_MACOS_TARGETS:
        raise ValueError(f"Invalid macOS target '{target}'; expected one of {VALID_MACOS_TARGETS}.")

    build_dmg = target in ("dmg", "all")
    build_mas = target in ("mas-pkg", "all")

    if build_mas:
        short_version = _resolve_macos_bundle_version(version)
        _resolve_mas_build_number(build_number, short_version)

    output_dir.mkdir(parents=True, exist_ok=True)
    nuitka_dir = output_dir / "nuitka_macos"
    ensure_clean_dir(nuitka_dir)

    keychain_ctx: KeychainContext | None = None
    try:
        profile_bytes = decode_provisioning_profile() if build_mas else None

        if not skip_signing:
            keychain_ctx = setup_temp_keychain()
            if strict_signing:
                if not keychain_ctx:
                    raise RuntimeError(
                        "Signing secrets (MAC_CERTS_P12_BASE64 / MAC_CERTS_PASSWORD) or "
                        "certificates missing, but --strict-signing was specified."
                    )
                if build_dmg and keychain_ctx.identity == "-":
                    raise RuntimeError(
                        "Signing secrets (MAC_CERTS_P12_BASE64 / MAC_CERTS_PASSWORD) or "
                        "Developer ID certificate missing, but --strict-signing was specified."
                    )
                if build_mas and not keychain_ctx.mas_app_identity:
                    raise RuntimeError(
                        "Mac App Store distribution certificate "
                        "(Apple Distribution / 3rd Party Mac Developer Application) missing, "
                        "but --strict-signing was specified."
                    )
                if build_mas and not keychain_ctx.mas_installer_identity:
                    raise RuntimeError(
                        "Mac App Store installer certificate "
                        "(3rd Party Mac Developer Installer / Mac Installer Distribution) missing, "
                        "but --strict-signing was specified."
                    )

        if build_mas and strict_signing and not skip_signing and profile_bytes is None:
            raise RuntimeError(
                "MAC_PROVISION_PROFILE_BASE64 is missing, but --strict-signing was specified."
            )

        if (
            build_dmg
            and not skip_notarize
            and strict_signing
            and not (
                os.environ.get("APPLE_ID")
                and os.environ.get("APPLE_PASSWORD")
                and os.environ.get("APPLE_TEAM_ID")
            )
        ):
            raise RuntimeError("Apple credentials missing, but --strict-signing was specified.")

        raw_app_bundle = run_nuitka_build(nuitka_dir, version=version)

        artifacts: dict[str, Path] = {}
        if build_dmg:
            artifacts["dmg"] = _build_dmg_variant(
                raw_app_bundle,
                nuitka_dir / "staging_dmg",
                output_dir,
                keychain_ctx=keychain_ctx,
                skip_signing=skip_signing,
                skip_notarize=skip_notarize,
                version=version,
            )

        if build_mas:
            artifacts["mas-pkg"] = _build_mas_pkg_variant(
                raw_app_bundle,
                nuitka_dir / "staging_mas",
                output_dir,
                keychain_ctx=keychain_ctx,
                profile_bytes=profile_bytes,
                skip_signing=skip_signing,
                version=version,
                build_number=build_number,
            )

        return artifacts

    finally:
        if keychain_ctx:
            cleanup_temp_keychain(keychain_ctx.keychain_path)


def build_macos(
    output_dir: Path,
    skip_signing: bool = False,
    skip_notarize: bool = False,
    strict_signing: bool = False,
    version: str | None = None,
    target: str = "dmg",
    build_number: str | None = None,
) -> Path:
    """Build, sign, and package macOS artifact(s), returning the primary artifact path."""
    artifacts = build_macos_targets(
        output_dir=output_dir,
        target=target,
        skip_signing=skip_signing,
        skip_notarize=skip_notarize,
        strict_signing=strict_signing,
        version=version,
        build_number=build_number,
    )
    return artifacts["dmg"] if "dmg" in artifacts else artifacts["mas-pkg"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build macOS DMG and/or Mac App Store PKG for ATBOffice."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=get_project_root() / "dist",
        help="Directory to place the final package artifact(s).",
    )
    parser.add_argument(
        "--target",
        choices=VALID_MACOS_TARGETS,
        default="dmg",
        help="macOS package target to build (dmg, mas-pkg, or all).",
    )
    parser.add_argument(
        "--skip-signing",
        action="store_true",
        help="Skip codesigning (or use ad-hoc signing).",
    )
    parser.add_argument(
        "--skip-notarize",
        action="store_true",
        help="Skip Apple notarization step.",
    )
    parser.add_argument(
        "--strict-signing",
        action="store_true",
        help="Fail build if required Apple certificates or credentials are missing.",
    )
    parser.add_argument(
        "--version",
        type=str,
        default=None,
        help="Explicit version string for the release artifact.",
    )
    parser.add_argument(
        "--build-number",
        type=str,
        default=None,
        help="Numeric CFBundleVersion override for Mac App Store builds.",
    )

    args = parser.parse_args(argv)
    build_macos_targets(
        output_dir=args.output_dir,
        target=args.target,
        skip_signing=args.skip_signing,
        skip_notarize=args.skip_notarize,
        strict_signing=args.strict_signing,
        version=args.version,
        build_number=args.build_number,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
