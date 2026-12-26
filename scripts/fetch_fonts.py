#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Fetch and verify bundled SIL OFL 1.1 CJK font binaries from a pinned SHA-256 manifest.

Uses only the Python standard library so it can run in CI/packaging before ``pip install``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = PROJECT_ROOT / "src" / "atboffice" / "resources" / "fonts" / "cjk_manifest.json"
DEFAULT_DEST = PROJECT_ROOT / "src" / "atboffice" / "resources" / "fonts" / "cjk"
MIRROR_ENV_VAR = "ATBOFFICE_FONT_MIRROR_BASE"

_REQUIRED_KEYS = frozenset(
    {
        "id",
        "filename",
        "family",
        "style",
        "version",
        "license",
        "homepage",
        "urls",
        "archive_member",
        "size_bytes",
        "sha256",
    }
)
_BACKOFF_SECONDS = (1.0, 3.0, 5.0)
_USER_AGENT = "ATBOffice-FontFetcher/1.0"


def load_manifest(manifest_path: Path = DEFAULT_MANIFEST) -> list[dict[str, Any]]:
    """Load and validate ``cjk_manifest.json`` and return the list of font entries."""
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        raise ValueError(f"Unsupported manifest schema in {manifest_path}")
    entries = raw.get("fonts")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"Manifest {manifest_path} must contain a non-empty 'fonts' list")
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"Manifest entry {idx} is not an object")
        missing = _REQUIRED_KEYS - entry.keys()
        if missing:
            raise ValueError(f"Manifest entry {idx} missing keys: {sorted(missing)}")
        filename = entry["filename"]
        if not isinstance(filename, str) or not filename or Path(filename).name != filename:
            raise ValueError(f"Manifest entry {entry['id']!r} has invalid filename: {filename!r}")
        if not isinstance(entry["urls"], list) or not entry["urls"]:
            raise ValueError(f"Manifest entry {entry['id']!r} must provide at least one URL")
        if not isinstance(entry["size_bytes"], int) or entry["size_bytes"] <= 0:
            raise ValueError(f"Manifest entry {entry['id']!r} has invalid size_bytes")
        sha = entry["sha256"]
        if not isinstance(sha, str) or len(sha) != 64:
            raise ValueError(f"Manifest entry {entry['id']!r} has invalid sha256: {sha!r}")
    return entries


def sha256_file(path: Path) -> str:
    """Compute the lowercase hex SHA-256 digest of ``path``."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_fonts(
    manifest_path: Path = DEFAULT_MANIFEST,
    dest_dir: Path = DEFAULT_DEST,
) -> list[str]:
    """Verify all manifest fonts exist under ``dest_dir`` with exact size and SHA-256."""
    entries = load_manifest(manifest_path)
    issues: list[str] = []
    for entry in entries:
        target = dest_dir / entry["filename"]
        if not target.is_file():
            issues.append(f"MISSING {entry['filename']}")
            continue
        actual_size = target.stat().st_size
        if actual_size != entry["size_bytes"]:
            issues.append(
                f"SIZE_MISMATCH {entry['filename']}: "
                f"expected {entry['size_bytes']}, got {actual_size}"
            )
            continue
        actual_sha = sha256_file(target)
        if actual_sha != entry["sha256"].lower():
            issues.append(
                f"SHA256_MISMATCH {entry['filename']}: "
                f"expected {entry['sha256'].lower()}, got {actual_sha}"
            )
    return issues


def _safe_extract_zip_member(zip_path: Path, member: str) -> bytes:
    """Extract a single named member from a ZIP archive, rejecting path traversal."""
    norm = PurePosixPath(member)
    if norm.is_absolute() or ".." in norm.parts or "\\" in member or not norm.parts:
        raise ValueError(f"Unsafe archive member path: {member!r}")
    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        if member not in names:
            raise ValueError(f"Archive {zip_path.name} missing expected member {member!r}")
        info = zf.getinfo(member)
        member_path = PurePosixPath(info.filename)
        if member_path.is_absolute() or ".." in member_path.parts or "\\" in info.filename:
            raise ValueError(f"Unsafe zip entry name: {info.filename!r}")
        return zf.read(info)


def _download_bytes(urls: list[str], *, timeout: float = 60.0, retries: int = 3) -> bytes:
    """Download content from the first working URL in ``urls`` with retries and backoff."""
    last_error: Exception | None = None
    for url in urls:
        for attempt in range(1, retries + 1):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return resp.read()
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
                print(
                    f"  attempt {attempt}/{retries} failed for {url}: {exc}",
                    file=sys.stderr,
                )
                if attempt < retries:
                    delay = _BACKOFF_SECONDS[min(attempt - 1, len(_BACKOFF_SECONDS) - 1)]
                    time.sleep(delay)
    raise RuntimeError(f"Failed to download from all URLs {urls}: {last_error}")


def _resolve_urls(entry: dict[str, Any], mirror_base: str | None) -> list[str]:
    """Build candidate download URLs, honoring ``ATBOFFICE_FONT_MIRROR_BASE`` when set."""
    urls = list(entry["urls"])
    if mirror_base:
        base = mirror_base.rstrip("/")
        mirror_url = f"{base}/{entry['filename']}"
        return [mirror_url, *urls]
    return urls


def fetch_fonts(
    manifest_path: Path = DEFAULT_MANIFEST,
    dest_dir: Path = DEFAULT_DEST,
    *,
    force: bool = False,
    mirror_base: str | None = None,
) -> None:
    """Download missing or invalid fonts and atomically verify them into ``dest_dir``."""
    entries = load_manifest(manifest_path)
    dest_dir.mkdir(parents=True, exist_ok=True)
    effective_mirror = mirror_base if mirror_base is not None else os.environ.get(MIRROR_ENV_VAR)

    for entry in entries:
        filename = entry["filename"]
        target = dest_dir / filename
        expected_size = entry["size_bytes"]
        expected_sha = entry["sha256"].lower()

        if (
            not force
            and target.is_file()
            and target.stat().st_size == expected_size
            and sha256_file(target) == expected_sha
        ):
            # Repair stale 0600 files from earlier mkstemp-based CI caches.
            if os.name == "posix" and (target.stat().st_mode & 0o444) != 0o444:
                os.chmod(target, 0o644)
            print(f"[ok] {filename} (already verified)")
            continue

        urls = _resolve_urls(entry, effective_mirror)
        print(f"[fetch] {filename} ({entry['version']})...")
        payload = _download_bytes(urls)

        tmp_archive_path: Path | None = None
        tmp_font_path: Path | None = None
        try:
            archive_member = entry.get("archive_member")
            if archive_member:
                fd_arc, arc_name = tempfile.mkstemp(
                    prefix=".font_arc_", suffix=".tmp", dir=dest_dir
                )
                tmp_archive_path = Path(arc_name)
                with os.fdopen(fd_arc, "wb") as fh:
                    fh.write(payload)
                font_bytes = _safe_extract_zip_member(tmp_archive_path, archive_member)
            else:
                font_bytes = payload

            actual_size = len(font_bytes)
            if actual_size != expected_size:
                raise ValueError(
                    f"Size mismatch for {filename}: expected {expected_size}, got {actual_size}"
                )
            actual_sha = hashlib.sha256(font_bytes).hexdigest()
            if actual_sha != expected_sha:
                raise ValueError(
                    f"SHA-256 mismatch for {filename}: expected {expected_sha}, got {actual_sha}"
                )

            fd_out, out_name = tempfile.mkstemp(prefix=".font_out_", suffix=".tmp", dir=dest_dir)
            tmp_font_path = Path(out_name)
            with os.fdopen(fd_out, "wb") as fh:
                fh.write(font_bytes)
            if os.name == "posix":
                os.chmod(tmp_font_path, 0o644)
            os.replace(tmp_font_path, target)
            tmp_font_path = None
            print(f"[ok] {filename} ({actual_size} bytes, sha256 verified)")
        finally:
            if tmp_archive_path is not None and tmp_archive_path.exists():
                tmp_archive_path.unlink(missing_ok=True)
            if tmp_font_path is not None and tmp_font_path.exists():
                tmp_font_path.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch and verify bundled SIL OFL 1.1 CJK font binaries."
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify local fonts against the manifest without downloading.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download all fonts even if local files match the manifest.",
    )
    parser.add_argument(
        "--dest",
        type=Path,
        default=DEFAULT_DEST,
        help="Destination directory for fetched font files.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST,
        help="Path to the font manifest JSON file.",
    )
    args = parser.parse_args(argv)

    if args.verify:
        issues = verify_fonts(manifest_path=args.manifest, dest_dir=args.dest)
        if issues:
            for issue in issues:
                print(issue, file=sys.stderr)
            print(
                f"Run 'python scripts/fetch_fonts.py' to populate {args.dest}.",
                file=sys.stderr,
            )
            return 1
        print(f"All bundled CJK fonts verified in {args.dest}.")
        return 0

    try:
        fetch_fonts(
            manifest_path=args.manifest,
            dest_dir=args.dest,
            force=args.force,
        )
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
