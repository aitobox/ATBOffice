#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Generate a unified cross-platform latest.json manifest (and optional checksums.txt / sidecars)
for GitHub Releases auto-update.

Supported formats:
  - macOS:   .dmg (Mac App Store .pkg packages are intentionally excluded)
  - Linux:   .AppImage, .tar.gz, .deb, .rpm
  - Windows: Portable .zip, .exe

Example:
    python scripts/ci/generate_latest_json.py \
        --version 1.4.0 \
        --tag v1.4.0 \
        --repo aitobox/ATBOffice \
        --artifacts-dir release_assets \
        --notes-file dist/release_notes.md \
        --platform darwin-aarch64=*macos-arm64*.dmg \
        --platform linux-x86_64=*linux-x86_64*.AppImage \
        --platform windows-x86_64=*windows-x64*.zip \
        --output release_assets/latest.json \
        --checksums-output release_assets/checksums.txt
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

SUPPORTED_UPDATE_FORMATS: frozenset[str] = frozenset(
    {"dmg", "appimage", "tar.gz", "deb", "rpm", "zip", "exe"}
)


def compute_sha256(file_path: Path, chunk_size: int = 65536) -> str:
    """Compute SHA256 hex digest using streaming reads (safe for large installers)."""
    hasher = hashlib.sha256()
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def infer_package_format(filename: str) -> str:
    """Infer package format string from artifact filename."""
    lower = filename.lower()
    if lower.endswith(".dmg"):
        return "dmg"
    if lower.endswith(".appimage"):
        return "appimage"
    if lower.endswith((".tar.gz", ".tgz")):
        return "tar.gz"
    if lower.endswith(".deb"):
        return "deb"
    if lower.endswith(".rpm"):
        return "rpm"
    if lower.endswith(".zip"):
        return "zip"
    if lower.endswith(".exe"):
        return "exe"
    return Path(lower).suffix.lstrip(".") or "unknown"


def resolve_artifact_path(spec: str, artifacts_dir: Path | None = None) -> Path:
    """Resolve an explicit path or glob pattern (relative to artifacts_dir if given)."""
    direct = Path(spec)
    if direct.is_file():
        return direct.resolve()

    search_root = artifacts_dir.resolve() if artifacts_dir else Path.cwd()
    candidate = search_root / spec
    if candidate.is_file():
        return candidate.resolve()

    matches = sorted(p for p in search_root.glob(spec) if p.is_file())
    if not matches and "**" not in spec:
        matches = sorted(p for p in search_root.rglob(spec) if p.is_file())

    if len(matches) == 1:
        return matches[0].resolve()
    if len(matches) > 1:
        names = ", ".join(str(m.relative_to(search_root)) for m in matches)
        raise ValueError(f"Pattern '{spec}' matched multiple files under {search_root}: {names}")
    raise FileNotFoundError(f"Release artifact not found for '{spec}' (root={search_root})")


def extract_release_notes(source_path: Path, version: str, tag: str) -> str:
    """Extract the Markdown section for *version* from *source_path*, or return a fallback."""
    clean_version = _strip_leading_v(version)
    clean_tag = tag.strip() or f"v{clean_version}"
    if source_path.is_file():
        text = source_path.read_text(encoding="utf-8")
        pattern = (
            rf"(?ms)^##\s+\[?v?{re.escape(clean_version)}\]?(?:\s|\(|$).*?\n(.*?)(?=^##\s+|\Z)"
        )
        match = re.search(pattern, text)
        if match:
            extracted = match.group(1).strip()
            if extracted:
                return extracted
    return f"## Release {clean_tag}\n\nAutomated cross-platform release build."


def read_release_notes(
    notes_file: Path | None,
    *,
    release_notes_source: Path | None = None,
    version: str = "",
    tag: str = "",
    notes_output: Path | None = None,
) -> str:
    """Read release notes from notes_file, source changelog, or $RUNNER_TEMP backup."""
    notes_content = ""
    if notes_file and notes_file.is_file():
        notes_content = notes_file.read_text(encoding="utf-8").strip()
    elif release_notes_source is not None:
        notes_content = extract_release_notes(release_notes_source, version, tag)
    else:
        runner_temp = os.environ.get("RUNNER_TEMP")
        if runner_temp:
            backup = Path(runner_temp) / "release_notes.md"
            if backup.is_file():
                notes_content = backup.read_text(encoding="utf-8").strip()

    if not notes_content:
        runner_temp = os.environ.get("RUNNER_TEMP")
        if runner_temp:
            backup = Path(runner_temp) / "release_notes.md"
            if backup.is_file():
                notes_content = backup.read_text(encoding="utf-8").strip()

    if notes_output is not None:
        notes_output.parent.mkdir(parents=True, exist_ok=True)
        notes_output.write_text(notes_content + ("\n" if notes_content else ""), encoding="utf-8")
        runner_temp = os.environ.get("RUNNER_TEMP")
        if runner_temp:
            backup = Path(runner_temp) / "release_notes.md"
            backup.write_text(notes_content + ("\n" if notes_content else ""), encoding="utf-8")

    return notes_content


def write_missing_sha256_sidecars(
    platform_files: dict[str, Path],
    checksums_by_name: dict[str, str],
) -> list[Path]:
    """Write ``<artifact>.sha256`` next to any resolved artifact that lacks one."""
    written: list[Path] = []
    seen: set[Path] = set()
    for artifact_path in platform_files.values():
        resolved = artifact_path.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        sidecar = resolved.with_name(resolved.name + ".sha256")
        if not sidecar.exists():
            digest = checksums_by_name[resolved.name]
            sidecar.write_text(f"{digest}  {resolved.name}\n", encoding="utf-8")
            written.append(sidecar)
    return written


def _strip_leading_v(raw_version: str) -> str:
    cleaned = raw_version.strip()
    if len(cleaned) > 1 and cleaned[0] in "vV" and cleaned[1].isdigit():
        return cleaned[1:]
    return cleaned


def build_manifest(
    *,
    version: str,
    tag: str,
    repo: str,
    platform_files: dict[str, Path],
    notes: str = "",
    pub_date: str | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Build latest.json manifest dict and deduplicated filename -> sha256 map."""
    clean_version = _strip_leading_v(version)
    clean_tag = tag.strip() or f"v{clean_version}"
    clean_repo = repo.strip().strip("/")
    timestamp = pub_date or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    if not clean_version:
        raise ValueError("version must not be empty")
    if "/" not in clean_repo:
        raise ValueError(f"repo must be in 'owner/repo' format, got: {repo!r}")
    if not platform_files:
        raise ValueError("At least one --platform <key>=<file> entry is required")

    sha_cache: dict[Path, str] = {}
    checksums_by_name: dict[str, str] = {}
    platforms_payload: dict[str, dict[str, str]] = {}

    for platform_key, artifact_path in platform_files.items():
        resolved = artifact_path.resolve()
        if not resolved.is_file():
            raise FileNotFoundError(f"Artifact for '{platform_key}' does not exist: {resolved}")

        filename = resolved.name
        pkg_format = infer_package_format(filename)
        if pkg_format not in SUPPORTED_UPDATE_FORMATS:
            raise ValueError(
                f"Unsupported auto-update artifact format '{pkg_format}' for '{platform_key}' "
                f"({filename}); expected one of {sorted(SUPPORTED_UPDATE_FORMATS)}"
            )

        digest = sha_cache.get(resolved)
        if digest is None:
            digest = compute_sha256(resolved)
            sha_cache[resolved] = digest

        checksums_by_name[filename] = digest
        encoded_name = quote(filename)
        download_url = (
            f"https://github.com/{clean_repo}/releases/download/{clean_tag}/{encoded_name}"
        )

        entry: dict[str, str] = {
            "checksum": digest,
            "url": download_url,
            "format": pkg_format,
        }
        sig_path = resolved.with_name(filename + ".sig")
        if sig_path.is_file():
            entry["sig_url"] = (
                f"https://github.com/{clean_repo}/releases/download/"
                f"{clean_tag}/{quote(sig_path.name)}"
            )

        platforms_payload[platform_key] = entry

    manifest: dict[str, Any] = {
        "version": clean_version,
        "notes": notes,
        "pub_date": timestamp,
        "release_url": f"https://github.com/{clean_repo}/releases/tag/{clean_tag}",
        "platforms": platforms_payload,
    }
    return manifest, checksums_by_name


def parse_platform_arg(raw: str) -> tuple[str, str]:
    """Parse '<platform_key>=<path_or_glob>' CLI argument."""
    if "=" not in raw:
        raise argparse.ArgumentTypeError(f"Expected '<platform_key>=<file>', got: {raw!r}")
    key, spec = raw.split("=", 1)
    key = key.strip()
    spec = spec.strip()
    if not key or not spec:
        raise argparse.ArgumentTypeError(f"Empty platform key or file in: {raw!r}")
    return key, spec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate unified cross-platform latest.json for GitHub Releases auto-update."
    )
    parser.add_argument(
        "--version", required=True, help="Semantic version without leading v (e.g. 1.4.0)"
    )
    parser.add_argument("--tag", default="", help="GitHub Release tag (defaults to v<version>)")
    parser.add_argument("--repo", required=True, help="GitHub repository in 'owner/repo' format")
    parser.add_argument(
        "--artifacts-dir",
        type=Path,
        default=None,
        help="Optional root directory for resolving relative paths or glob patterns",
    )
    parser.add_argument(
        "--notes-file",
        type=Path,
        default=None,
        help=(
            "Path to extracted Markdown release notes (falls back to $RUNNER_TEMP/release_notes.md)"
        ),
    )
    parser.add_argument(
        "--release-notes-source",
        type=Path,
        default=None,
        help="Path to full changelog Markdown to extract version-specific notes from",
    )
    parser.add_argument(
        "--notes-output",
        type=Path,
        default=None,
        help="Optional path to write extracted release notes (backed up to $RUNNER_TEMP)",
    )
    parser.add_argument(
        "--platform",
        action="append",
        required=True,
        type=parse_platform_arg,
        metavar="KEY=FILE",
        help=(
            "Repeatable platform-to-artifact mapping, e.g. "
            "--platform darwin-aarch64=ATBOffice-1.4.0-macos-arm64.dmg. "
            "Same file may be mapped to multiple keys."
        ),
    )
    parser.add_argument(
        "--optional-platform",
        action="append",
        default=[],
        type=parse_platform_arg,
        metavar="KEY=FILE",
        help="Repeatable optional platform-to-artifact mapping (skipped cleanly if absent)",
    )
    parser.add_argument(
        "--write-sidecars",
        action="store_true",
        help="Write missing <artifact>.sha256 sidecar files next to resolved artifacts",
    )
    parser.add_argument("--pub-date", default=None, help="Optional ISO 8601 UTC timestamp override")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("dist/latest.json"),
        help="Output path for latest.json (default: dist/latest.json)",
    )
    parser.add_argument(
        "--checksums-output",
        type=Path,
        default=None,
        help="Optional output path for SHA256 checksums.txt",
    )

    args = parser.parse_args(argv)

    platform_files: dict[str, Path] = {}
    for key, spec in args.platform:
        platform_files[key] = resolve_artifact_path(spec, args.artifacts_dir)

    for key, spec in args.optional_platform:
        try:
            platform_files[key] = resolve_artifact_path(spec, args.artifacts_dir)
        except FileNotFoundError:
            print(f"[SKIP] Optional platform '{key}' artifact not found for pattern '{spec}'")

    clean_version = _strip_leading_v(args.version)
    clean_tag = args.tag.strip() or f"v{clean_version}"
    notes = read_release_notes(
        args.notes_file,
        release_notes_source=args.release_notes_source,
        version=clean_version,
        tag=clean_tag,
        notes_output=args.notes_output,
    )
    manifest, checksums_by_name = build_manifest(
        version=clean_version,
        tag=clean_tag,
        repo=args.repo,
        platform_files=platform_files,
        notes=notes,
        pub_date=args.pub_date,
    )

    if args.write_sidecars:
        sidecars = write_missing_sha256_sidecars(platform_files, checksums_by_name)
        for sidecar in sidecars:
            print(f"[OK] Wrote sidecar {sidecar.name}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"[OK] Generated {args.output} ({len(manifest['platforms'])} platform entries)")

    if args.checksums_output:
        args.checksums_output.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"{digest}  {name}" for name, digest in sorted(checksums_by_name.items())]
        args.checksums_output.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"[OK] Generated {args.checksums_output} ({len(lines)} checksums)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
