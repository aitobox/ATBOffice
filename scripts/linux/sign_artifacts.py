#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Write SHA-256 checksums and optional Ed25519 signatures for release artifacts.

Zero application imports (stdlib + optional ``cryptography`` only), so it runs inside
minimal CI containers without Qt or desktop runtime libraries.

Usage:
    python3 scripts/linux/sign_artifacts.py build/linux/out
    python3 scripts/linux/sign_artifacts.py --require-key build/linux/out
    python3 scripts/linux/sign_artifacts.py --keygen
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

ARTIFACT_SUFFIXES = (".AppImage", ".deb", ".rpm", ".tar.gz")
KEY_ENV = "LINUX_UPDATE_SIGNING_KEY"


def compute_file_sha256(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(chunk_size), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_signed_message(filename: str, sha256_hex: str) -> bytes:
    """Canonical message bytes signed with Ed25519: ``'<filename>\\n<sha256-hex>\\n'``."""
    return f"{filename}\n{sha256_hex.lower()}\n".encode()


def _import_ed25519():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError as exc:
        raise RuntimeError(
            "Install 'cryptography' to generate or verify Ed25519 signatures."
        ) from exc
    return serialization, Ed25519PrivateKey


def _raw_public_hex(private_key) -> str:
    serialization, _ = _import_ed25519()
    return (
        private_key.public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        .hex()
    )


def load_private_key(seed_hex: str):
    _, Ed25519PrivateKey = _import_ed25519()
    seed_hex = seed_hex.strip()
    if len(seed_hex) != 64:
        raise ValueError(f"{KEY_ENV} must be 64 hex digits")
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(seed_hex))


def artifacts_in(directory: Path) -> list[Path]:
    return sorted(
        p for p in directory.iterdir() if p.is_file() and p.name.endswith(ARTIFACT_SUFFIXES)
    )


def sign_directory(directory: Path, private_key) -> list[Path]:
    """Write ``<artifact>.sha256`` (and ``<artifact>.sig`` when key provided)."""
    written: list[Path] = []
    for artifact in artifacts_in(directory):
        sha256_hex = compute_file_sha256(artifact)
        checksum = artifact.with_name(artifact.name + ".sha256")
        checksum.write_text(f"{sha256_hex}  {artifact.name}\n", encoding="utf-8")
        written.append(checksum)
        if private_key is not None:
            signature = private_key.sign(build_signed_message(artifact.name, sha256_hex))
            sig_path = artifact.with_name(artifact.name + ".sig")
            sig_path.write_text(signature.hex() + "\n", encoding="utf-8")
            written.append(sig_path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("artifact_dir", nargs="?", type=Path, help="directory of release artifacts")
    parser.add_argument(
        "--keygen", action="store_true", help="print a new Ed25519 key pair and exit"
    )
    parser.add_argument(
        "--require-key", action="store_true", help=f"fail when {KEY_ENV} is not set"
    )
    args = parser.parse_args(argv)

    if args.keygen:
        serialization, Ed25519PrivateKey = _import_ed25519()
        private_key = Ed25519PrivateKey.generate()
        seed = private_key.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )
        print(f"{KEY_ENV}={seed.hex()}")
        print(f"LINUX_UPDATE_PUBLIC_KEY_HEX={_raw_public_hex(private_key)}")
        return 0

    if args.artifact_dir is None or not args.artifact_dir.is_dir():
        parser.error("provide the directory containing the release artifacts")

    seed_hex = os.environ.get(KEY_ENV, "").strip()
    if not seed_hex and args.require_key:
        print(
            f"Error: {KEY_ENV} is not set; refusing to publish unsigned artifacts.",
            file=sys.stderr,
        )
        return 1

    try:
        private_key = load_private_key(seed_hex) if seed_hex else None
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if not artifacts_in(args.artifact_dir):
        print(f"Error: No release artifacts found in {args.artifact_dir}.", file=sys.stderr)
        return 1

    written = sign_directory(args.artifact_dir, private_key)
    for path in written:
        print(f"wrote {path.name}")
    if private_key is None:
        print(f"Warning: {KEY_ENV} is not set; wrote checksums only, no signatures.")
    else:
        print(f"Signed with public key {_raw_public_hex(private_key)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
