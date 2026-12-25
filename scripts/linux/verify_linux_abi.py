#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Check that every ELF file in a Linux Nuitka bundle fits the release's host ABI floor.

    python3 scripts/linux/verify_linux_abi.py --arch x86_64 build/linux/atboffice.dist
    python3 scripts/linux/verify_linux_abi.py --arch arm64 build/linux/atboffice.dist

For every ELF executable and shared library under the bundle, ``readelf`` must show:
1. The ELF machine of the target architecture (``EM_X86_64`` or ``EM_AARCH64``).
2. No required ``GLIBC_*`` version above the floor (2.28 on x86_64, 2.31 on arm64).
3. No required ``GLIBCXX_*`` version above the floor (3.4.25 on x86_64, 3.4.28 on arm64).
4. Every ``DT_NEEDED`` library either inside the bundle or in ``HOST_ALLOWED_LIBS``.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ArchSpec:
    name: str
    machine: str
    max_glibc: tuple[int, ...]
    max_glibcxx: tuple[int, ...]


ARCH_SPECS: dict[str, ArchSpec] = {
    "x86_64": ArchSpec("x86_64", "EM_X86_64", (2, 28), (3, 4, 25)),
    "arm64": ArchSpec("arm64", "EM_AARCH64", (2, 31), (3, 4, 28)),
}

_MACHINE_NAMES: dict[str, str] = {
    "advanced micro devices x86-64": "EM_X86_64",
    "aarch64": "EM_AARCH64",
    "intel 80386": "EM_386",
    "arm": "EM_ARM",
    "risc-v": "EM_RISCV",
    "powerpc64": "EM_PPC64",
    "ibm s/390": "EM_S390",
}

HOST_ALLOWED_LIBS: frozenset[str] = frozenset(
    {
        "libc.so.6",
        "libm.so.6",
        "libdl.so.2",
        "libpthread.so.0",
        "librt.so.1",
        "libutil.so.1",
        "libresolv.so.2",
        "libanl.so.1",
        "libnsl.so.1",
        "libcrypt.so.1",
        "ld-linux-x86-64.so.2",
        "ld-linux-aarch64.so.1",
        "libstdc++.so.6",
        "libgcc_s.so.1",
        "libGL.so.1",
        "libEGL.so.1",
        "libOpenGL.so.0",
        "libGLX.so.0",
        "libGLdispatch.so.0",
        "libGLESv2.so.2",
        "libgbm.so.1",
        "libdrm.so.2",
        "libfontconfig.so.1",
        "libfreetype.so.6",
        "libdbus-1.so.3",
        "libxkbcommon.so.0",
        "libxkbcommon-x11.so.0",
        "libX11.so.6",
        "libX11-xcb.so.1",
        "libXext.so.6",
        "libXrender.so.1",
        "libXrandr.so.2",
        "libXau.so.6",
        "libXdmcp.so.6",
        "libxcb.so.1",
        "libxcb-xkb.so.1",
        "libxcb-render.so.0",
        "libxcb-shm.so.0",
        "libxcb-sync.so.1",
        "libxcb-xfixes.so.0",
        "libxcb-randr.so.0",
        "libxcb-glx.so.0",
        "libxcb-dri2.so.0",
        "libxcb-dri3.so.0",
        "libxcb-present.so.0",
        "libwayland-client.so.0",
        "libwayland-cursor.so.0",
        "libwayland-egl.so.1",
        "libglib-2.0.so.0",
        "libgthread-2.0.so.0",
        "libgobject-2.0.so.0",
        "libgio-2.0.so.0",
        "libz.so.1",
        "libuuid.so.1",
        "liblzma.so.5",
        "libpulse.so.0",
        "libgssapi_krb5.so.2",
    }
)

OPTIONAL_PLUGIN_HOST_LIBS: dict[str, frozenset[str]] = {
    "libqgtk3.so": frozenset(
        {
            "libgtk-3.so.0",
            "libgdk-3.so.0",
            "libpangocairo-1.0.so.0",
            "libpango-1.0.so.0",
            "libatk-1.0.so.0",
            "libcairo-gobject.so.2",
            "libcairo.so.2",
            "libgdk_pixbuf-2.0.so.0",
            "libharfbuzz.so.0",
        }
    ),
    "libcupsprintersupport.so": frozenset({"libcups.so.2"}),
    "libgstreamermediaplugin.so": frozenset(
        {
            "libgstreamer-1.0.so.0",
            "libgstbase-1.0.so.0",
            "libgstvideo-1.0.so.0",
            "libgstgl-1.0.so.0",
            "libgstphotography-1.0.so.0",
            "libgstapp-1.0.so.0",
            "libgstallocators-1.0.so.0",
            "libgstpbutils-1.0.so.0",
        }
    ),
    "libffmpegmediaplugin.so": frozenset(
        {
            "libavformat.so.58",
            "libavformat.so.59",
            "libavformat.so.60",
            "libavformat.so.61",
            "libavcodec.so.58",
            "libavcodec.so.59",
            "libavcodec.so.60",
            "libavcodec.so.61",
            "libswresample.so.3",
            "libswresample.so.4",
            "libswresample.so.5",
            "libswscale.so.5",
            "libswscale.so.6",
            "libswscale.so.7",
            "libswscale.so.8",
            "libavutil.so.56",
            "libavutil.so.57",
            "libavutil.so.58",
            "libavutil.so.59",
        }
    ),
}

_NEEDED_RE = re.compile(r"\(NEEDED\)\s+Shared library:\s+\[([^\]]+)\]")
_VERSION_NAME_RE = re.compile(r"\bName:\s+(\S+)")
_VERSION_SECTION_RE = re.compile(r"^Version (?:symbols|definition|needs) section", re.MULTILINE)


@dataclass
class ElfFacts:
    path: str
    machine: str | None
    needed: list[str] = field(default_factory=list)
    versions: set[str] = field(default_factory=set)


def version_tuple(version: str) -> tuple[int, ...]:
    _, _, number = version.rpartition("_")
    parts: list[int] = []
    for piece in number.split("."):
        if not piece.isdigit():
            break
        parts.append(int(piece))
    return tuple(parts)


def format_version(version: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in version)


def parse_readelf_machine(header_text: str) -> str | None:
    for line in header_text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key.strip() == "Machine":
            description = value.strip()
            return _MACHINE_NAMES.get(description.lower(), description)
    return None


def parse_readelf_needed(dynamic_text: str) -> list[str]:
    return _NEEDED_RE.findall(dynamic_text)


def parse_readelf_symbol_versions(version_text: str) -> set[str]:
    versions: set[str] = set()
    sections = _VERSION_SECTION_RE.split(version_text)
    headers = _VERSION_SECTION_RE.findall(version_text)
    for header, body in zip(headers, sections[1:], strict=True):
        if header.startswith("Version needs section"):
            versions.update(_VERSION_NAME_RE.findall(body))
    return versions


def _max_version(versions: set[str], prefix: str) -> tuple[str, tuple[int, ...]] | None:
    best: tuple[str, tuple[int, ...]] | None = None
    for version in versions:
        if not version.startswith(prefix + "_"):
            continue
        number = version_tuple(version)
        if number and (best is None or number > best[1]):
            best = (version, number)
    return best


def check_bundle_elf_facts(
    facts: list[ElfFacts],
    arch: str,
    bundled_names: set[str],
    *,
    max_glibc: tuple[int, ...] | None = None,
    max_glibcxx: tuple[int, ...] | None = None,
    host_allowed: frozenset[str] = HOST_ALLOWED_LIBS,
    optional_plugin_host_allowed: dict[str, frozenset[str]] = OPTIONAL_PLUGIN_HOST_LIBS,
) -> list[str]:
    spec = ARCH_SPECS[arch]
    glibc_ceiling = max_glibc or spec.max_glibc
    glibcxx_ceiling = max_glibcxx or spec.max_glibcxx
    violations: list[str] = []
    for item in facts:
        if item.machine != spec.machine:
            violations.append(
                f"{item.path}: ELF machine {item.machine or 'unknown'}, expected {spec.machine}"
            )
        for prefix, ceiling in (("GLIBC", glibc_ceiling), ("GLIBCXX", glibcxx_ceiling)):
            highest = _max_version(item.versions, prefix)
            if highest is not None and highest[1] > ceiling:
                violations.append(
                    f"{item.path}: needs {highest[0]}, above the {arch} floor "
                    f"{prefix}_{format_version(ceiling)}"
                )
        plugin_allowed = optional_plugin_host_allowed.get(Path(item.path).name, frozenset())
        for library in item.needed:
            if (
                library not in bundled_names
                and library not in host_allowed
                and library not in plugin_allowed
            ):
                violations.append(
                    f"{item.path}: needs {library}, which is neither bundled nor a host library"
                )
    return violations


def is_elf_file(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with path.open("rb") as handle:
            return handle.read(4) == b"\x7fELF"
    except OSError:
        return False


def _readelf(readelf: str, flag: str, path: Path) -> str:
    result = subprocess.run(
        [readelf, "-W", flag, str(path)],
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    return result.stdout


def collect_elf_facts(dist_dir: Path, readelf: str = "readelf") -> list[ElfFacts]:
    facts: list[ElfFacts] = []
    for path in sorted(dist_dir.rglob("*")):
        if not is_elf_file(path):
            continue
        facts.append(
            ElfFacts(
                path=str(path.relative_to(dist_dir)),
                machine=parse_readelf_machine(_readelf(readelf, "-h", path)),
                needed=parse_readelf_needed(_readelf(readelf, "-d", path)),
                versions=parse_readelf_symbol_versions(_readelf(readelf, "-V", path)),
            )
        )
    return facts


def bundled_library_names(dist_dir: Path) -> set[str]:
    return {path.name for path in dist_dir.rglob("*") if path.is_file() or path.is_symlink()}


def _parse_ceiling(value: str) -> tuple[int, ...]:
    version = version_tuple(value)
    if not version:
        raise argparse.ArgumentTypeError(f"not a version: {value!r}")
    return version


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--arch", choices=sorted(ARCH_SPECS), required=True)
    parser.add_argument(
        "--max-glibc", type=_parse_ceiling, default=None, help="override the GLIBC ceiling"
    )
    parser.add_argument(
        "--max-glibcxx", type=_parse_ceiling, default=None, help="override the GLIBCXX ceiling"
    )
    parser.add_argument("dist_dir", type=Path)
    args = parser.parse_args(argv)

    dist_dir: Path = args.dist_dir
    if not dist_dir.is_dir():
        print(f"Error: {dist_dir} is not a directory.", file=sys.stderr)
        return 2
    if not any(is_elf_file(path) for path in dist_dir.rglob("*")):
        print(f"Error: no ELF files found in {dist_dir}.", file=sys.stderr)
        return 1
    readelf = os.environ.get("READELF") or shutil.which("readelf")
    if not readelf:
        print("Error: readelf is required (install binutils).", file=sys.stderr)
        return 2

    spec = ARCH_SPECS[args.arch]
    facts = collect_elf_facts(dist_dir, readelf)
    if not facts:
        print(f"Error: no ELF files found in {dist_dir}.", file=sys.stderr)
        return 1
    violations = check_bundle_elf_facts(
        facts,
        args.arch,
        bundled_library_names(dist_dir),
        max_glibc=args.max_glibc,
        max_glibcxx=args.max_glibcxx,
    )

    glibc_floor = format_version(args.max_glibc or spec.max_glibc)
    glibcxx_floor = format_version(args.max_glibcxx or spec.max_glibcxx)
    all_versions = set().union(*(item.versions for item in facts))
    highest_glibc = _max_version(all_versions, "GLIBC")
    highest_glibcxx = _max_version(all_versions, "GLIBCXX")
    print(f"ELF ABI check for {args.arch} ({spec.machine}) in {dist_dir}")
    print(f"  ELF files checked : {len(facts)}")
    print(
        f"  Highest GLIBC     : {highest_glibc[0] if highest_glibc else 'none'} "
        f"(floor GLIBC_{glibc_floor})"
    )
    print(
        f"  Highest GLIBCXX   : {highest_glibcxx[0] if highest_glibcxx else 'none'} "
        f"(floor GLIBCXX_{glibcxx_floor})"
    )
    if violations:
        print(f"{len(violations)} ABI violation(s):", file=sys.stderr)
        for message in violations:
            print(f"   - {message}", file=sys.stderr)
        return 1
    print("Every ELF file fits the host ABI floor.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
