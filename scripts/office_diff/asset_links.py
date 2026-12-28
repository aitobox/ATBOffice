#!/usr/bin/env python3
# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial
"""Pure-stdlib CDN URL mapping and asset classification for ``atb-office-anything-diff``.

Files under ``tests/docs/`` are mirrored to ``DOCS_CDN_BASE`` and cited directly via HTTPS
URLs so reports and issues do not require committing or uploading large sample documents.
Generated artifacts outside ``tests/docs/`` (modified repro files, step/edit-mode diff
screenshots) are classified as ``generated_local`` with upload policy
``agent_assets_branch`` for opt-in attachment via ``_agent-assets``.
"""

from __future__ import annotations

import os
import posixpath
from pathlib import Path
from typing import Any
from urllib.parse import quote

DOCS_CDN_BASE = "https://storage.aitobox.com/@s/atbcenter/ATBOffice/docs"
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_DOCS_REL_PREFIX = "tests/docs"


def _normalize_slashes(raw: str) -> str:
    return raw.replace("\\", "/").strip()


def _is_windows_abs(norm: str) -> bool:
    return len(norm) >= 3 and norm[0].isalpha() and norm[1] == ":" and norm[2] == "/"


def _relative_to_docs(path: str | Path, repo_root: Path) -> str | None:
    """Return POSIX relative path inside ``tests/docs/``, or ``None`` if outside."""
    raw = _normalize_slashes(str(path))
    if not raw:
        return None

    rel: str | None = None
    docs_root_norm = _normalize_slashes(str(repo_root / "tests" / "docs")).rstrip("/")

    # Match configured repo_root/tests/docs (case-insensitive on Windows paths).
    if _is_windows_abs(raw) and _is_windows_abs(docs_root_norm):
        raw_cmp = raw.lower()
        root_cmp = docs_root_norm.lower()
        if raw_cmp == root_cmp:
            return None
        if raw_cmp.startswith(root_cmp + "/"):
            rel = raw[len(docs_root_norm) + 1 :]
    elif raw.startswith(docs_root_norm + "/"):
        rel = raw[len(docs_root_norm) + 1 :]

    if rel is None:
        # Handle relative paths like "tests/docs/..." or "./tests/docs/..." or
        # cross-host absolute paths containing "/tests/docs/".
        stripped = raw
        while stripped.startswith("./"):
            stripped = stripped[2:]
        stripped_cmp = (
            stripped.lower() if (_is_windows_abs(stripped) or os.name == "nt") else stripped
        )
        if stripped_cmp.startswith(_DOCS_REL_PREFIX + "/"):
            rel = stripped[len(_DOCS_REL_PREFIX) + 1 :]
        elif not _is_windows_abs(stripped) and not stripped.startswith("/"):
            # Plain relative path that does not start with tests/docs/
            return None
        else:
            marker = f"/{_DOCS_REL_PREFIX}/"
            idx = stripped_cmp.find(marker)
            if idx < 0:
                return None
            rel = stripped[idx + len(marker) :]

    # Normalize "." and reject ".." traversal escaping tests/docs/.
    segments: list[str] = []
    for part in rel.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if not segments:
                return None
            segments.pop()
            continue
        segments.append(part)

    if not segments:
        return None

    normalized = posixpath.normpath("/".join(segments))
    if normalized in ("", ".") or normalized.startswith("../") or normalized == "..":
        return None
    return normalized


def to_docs_cdn_url(path: str | Path, *, repo_root: Path | None = None) -> str | None:
    """Convert a path under ``tests/docs/`` to its percent-encoded CDN URL.

    Returns ``None`` if ``path`` lies outside ``tests/docs/`` or attempts path traversal.
    """
    root = repo_root if repo_root is not None else _REPO_ROOT
    rel = _relative_to_docs(path, root)
    if rel is None:
        return None
    encoded = "/".join(quote(seg, safe="-_.~") for seg in rel.split("/"))
    return f"{DOCS_CDN_BASE}/{encoded}"


def classify_asset(path: str | Path, *, repo_root: Path | None = None) -> dict[str, Any]:
    """Classify an asset as CDN-hosted sample or generated local artifact."""
    cdn_url = to_docs_cdn_url(path, repo_root=repo_root)
    if cdn_url is not None:
        return {
            "kind": "cdn",
            "cdn_url": cdn_url,
            "upload_policy": "link_cdn_only",
            "local_path": str(path),
        }
    return {
        "kind": "generated_local",
        "cdn_url": None,
        "upload_policy": "agent_assets_branch",
        "local_path": str(path),
    }


def format_doc_markdown_link(
    path: str | Path, *, label: str | None = None, repo_root: Path | None = None
) -> str:
    """Render a Markdown CDN link when ``path`` is under ``tests/docs/``, else inline code."""
    cdn_url = to_docs_cdn_url(path, repo_root=repo_root)
    if cdn_url is not None:
        display = label if label is not None else _normalize_slashes(str(path)).rsplit("/", 1)[-1]
        return f"[`{display}`]({cdn_url})"
    return f"`{path}`"
