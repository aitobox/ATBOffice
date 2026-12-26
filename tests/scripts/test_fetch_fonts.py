# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Unit tests for scripts/fetch_fonts.py (no external network required)."""

from __future__ import annotations

import hashlib
import http.server
import io
import json
import sys
import threading
import zipfile
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts import fetch_fonts  # noqa: E402


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


class _FixtureServer:
    """Tiny local HTTP server serving in-memory bytes and counting requests."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.requests: list[str] = []
        parent = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                parent.requests.append(self.path)
                key = self.path.lstrip("/")
                if key not in parent.files:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = parent.files[key]
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args) -> None:  # noqa: A002
                return

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> _FixtureServer:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def _write_manifest(path: Path, fonts: list[dict]) -> Path:
    path.write_text(
        json.dumps({"schema_version": 1, "fonts": fonts}, indent=2),
        encoding="utf-8",
    )
    return path


def test_real_cjk_manifest_schema() -> None:
    entries = fetch_fonts.load_manifest(fetch_fonts.DEFAULT_MANIFEST)
    assert len(entries) == 7
    families = {entry["family"] for entry in entries}
    assert {
        "Noto Sans SC",
        "Noto Serif SC",
        "LXGW WenKai Lite",
        "Zhuque Fangsong (technical preview)",
        "Smiley Sans",
    } == families
    for entry in entries:
        assert entry["license"] == "SIL OFL 1.1"
        assert entry["size_bytes"] > 0
        assert len(entry["sha256"]) == 64
        int(entry["sha256"], 16)


def test_fetch_direct_and_zip_and_idempotent_skip(tmp_path: Path) -> None:
    raw_font = b"FAKE-TTF-DIRECT" * 10
    zip_font = b"FAKE-TTF-ZIPPED" * 12
    zip_payload = _make_zip_bytes({"Font-Regular.ttf": zip_font})

    with _FixtureServer({"direct.ttf": raw_font, "pkg.zip": zip_payload}) as srv:
        manifest = _write_manifest(
            tmp_path / "manifest.json",
            [
                {
                    "id": "direct",
                    "filename": "Direct-Regular.ttf",
                    "family": "Direct",
                    "style": "Regular",
                    "version": "1.0",
                    "license": "SIL OFL 1.1",
                    "homepage": "https://example.invalid",
                    "urls": [f"{srv.base_url}/direct.ttf"],
                    "archive_member": None,
                    "size_bytes": len(raw_font),
                    "sha256": hashlib.sha256(raw_font).hexdigest(),
                },
                {
                    "id": "zipped",
                    "filename": "Zipped-Regular.ttf",
                    "family": "Zipped",
                    "style": "Regular",
                    "version": "1.0",
                    "license": "SIL OFL 1.1",
                    "homepage": "https://example.invalid",
                    "urls": [f"{srv.base_url}/pkg.zip"],
                    "archive_member": "Font-Regular.ttf",
                    "size_bytes": len(zip_font),
                    "sha256": hashlib.sha256(zip_font).hexdigest(),
                },
            ],
        )
        dest = tmp_path / "out"
        assert fetch_fonts.main(["--manifest", str(manifest), "--dest", str(dest), "--verify"]) == 1

        assert fetch_fonts.main(["--manifest", str(manifest), "--dest", str(dest)]) == 0
        assert (dest / "Direct-Regular.ttf").read_bytes() == raw_font
        assert (dest / "Zipped-Regular.ttf").read_bytes() == zip_font
        assert len(srv.requests) == 2

        # Second run is idempotent and performs zero downloads.
        assert fetch_fonts.main(["--manifest", str(manifest), "--dest", str(dest)]) == 0
        assert len(srv.requests) == 2
        assert fetch_fonts.main(["--manifest", str(manifest), "--dest", str(dest), "--verify"]) == 0


def test_fetch_rejects_sha256_mismatch_and_cleans_temp(tmp_path: Path) -> None:
    payload = b"CORRUPT-DATA"
    with _FixtureServer({"bad.ttf": payload}) as srv:
        manifest = _write_manifest(
            tmp_path / "manifest.json",
            [
                {
                    "id": "bad",
                    "filename": "Bad.ttf",
                    "family": "Bad",
                    "style": "Regular",
                    "version": "1.0",
                    "license": "SIL OFL 1.1",
                    "homepage": "https://example.invalid",
                    "urls": [f"{srv.base_url}/bad.ttf"],
                    "archive_member": None,
                    "size_bytes": len(payload),
                    "sha256": "0" * 64,
                }
            ],
        )
        dest = tmp_path / "out"
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            fetch_fonts.fetch_fonts(manifest, dest)
        assert not (dest / "Bad.ttf").exists()
        assert list(dest.glob("*.tmp")) == []


def test_fetch_rejects_zip_slip(tmp_path: Path) -> None:
    evil_payload = _make_zip_bytes({"../evil.ttf": b"EVIL"})
    with _FixtureServer({"evil.zip": evil_payload}) as srv:
        manifest = _write_manifest(
            tmp_path / "manifest.json",
            [
                {
                    "id": "evil",
                    "filename": "Evil.ttf",
                    "family": "Evil",
                    "style": "Regular",
                    "version": "1.0",
                    "license": "SIL OFL 1.1",
                    "homepage": "https://example.invalid",
                    "urls": [f"{srv.base_url}/evil.zip"],
                    "archive_member": "../evil.ttf",
                    "size_bytes": 4,
                    "sha256": hashlib.sha256(b"EVIL").hexdigest(),
                }
            ],
        )
        dest = tmp_path / "out"
        with pytest.raises(ValueError, match="Unsafe archive member"):
            fetch_fonts.fetch_fonts(manifest, dest)
        assert not (tmp_path / "evil.ttf").exists()
        assert not (dest / "Evil.ttf").exists()


def test_fetch_honors_mirror_base_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = b"MIRROR-FONT-BYTES"
    with _FixtureServer({"Mirrored-Regular.ttf": data}) as srv:
        monkeypatch.setenv(fetch_fonts.MIRROR_ENV_VAR, srv.base_url)
        manifest = _write_manifest(
            tmp_path / "manifest.json",
            [
                {
                    "id": "mirror",
                    "filename": "Mirrored-Regular.ttf",
                    "family": "Mirrored",
                    "style": "Regular",
                    "version": "1.0",
                    "license": "SIL OFL 1.1",
                    "homepage": "https://example.invalid",
                    "urls": ["http://127.0.0.1:1/unreachable.ttf"],
                    "archive_member": None,
                    "size_bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            ],
        )
        dest = tmp_path / "out"
        fetch_fonts.fetch_fonts(manifest, dest)
        assert (dest / "Mirrored-Regular.ttf").read_bytes() == data
        assert srv.requests == ["/Mirrored-Regular.ttf"]


def test_verify_detects_corruption(tmp_path: Path) -> None:
    data = b"GOOD-FONT"
    dest = tmp_path / "out"
    dest.mkdir()
    target = dest / "Good.ttf"
    target.write_bytes(b"BAD!-FONT")
    manifest = _write_manifest(
        tmp_path / "manifest.json",
        [
            {
                "id": "good",
                "filename": "Good.ttf",
                "family": "Good",
                "style": "Regular",
                "version": "1.0",
                "license": "SIL OFL 1.1",
                "homepage": "https://example.invalid",
                "urls": ["https://example.invalid/Good.ttf"],
                "archive_member": None,
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        ],
    )
    issues = fetch_fonts.verify_fonts(manifest, dest)
    assert len(issues) == 1
    assert "SHA256_MISMATCH" in issues[0]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file permission bits")
def test_fetch_fonts_sets_world_readable_mode_and_repairs_stale_cache(tmp_path: Path) -> None:
    import os
    import stat

    data = b"WORLD-READABLE-FONT" * 4
    with _FixtureServer({"font.ttf": data}) as srv:
        manifest = _write_manifest(
            tmp_path / "manifest.json",
            [
                {
                    "id": "perm",
                    "filename": "Perm-Regular.ttf",
                    "family": "Perm",
                    "style": "Regular",
                    "version": "1.0",
                    "license": "SIL OFL 1.1",
                    "homepage": "https://example.invalid",
                    "urls": [f"{srv.base_url}/font.ttf"],
                    "archive_member": None,
                    "size_bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            ],
        )
        dest = tmp_path / "out"
        fetch_fonts.fetch_fonts(manifest, dest)
        target = dest / "Perm-Regular.ttf"
        assert stat.S_IMODE(target.stat().st_mode) == 0o644

        # Simulate a stale CI cache hit containing a 0600 file.
        os.chmod(target, 0o600)
        fetch_fonts.fetch_fonts(manifest, dest)
        assert stat.S_IMODE(target.stat().st_mode) == 0o644
        assert len(srv.requests) == 1
