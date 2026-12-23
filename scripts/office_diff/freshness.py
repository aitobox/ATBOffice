# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Tell results of the current code from older ones, and broken sources from lost parts (#841).

Pictures and action-suite files are kept between runs because they are slow to make. Each
set has a stamp of the code that made it; with other code the set is made again.
"""

from __future__ import annotations

import hashlib
import subprocess
import zipfile
import zlib
from pathlib import Path

#: Code that decides what ATBOffice draws and saves, and the scripts that drive it.
_CODE = ("src", "scripts")


def code_fingerprint(repo: Path) -> str:
    """The commit of ``repo`` plus a hash of its uncommitted code; "" outside Git."""

    def git(*args: str) -> bytes:
        return subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, check=True, timeout=60
        ).stdout

    try:
        head = git("rev-parse", "HEAD").decode().strip()
        digest = hashlib.sha256(git("diff", "HEAD", "--", *_CODE))
        new = git("ls-files", "-z", "--others", "--exclude-standard", "--", *_CODE)
        for name in sorted(filter(None, new.decode("utf-8", "replace").split("\0"))):
            path = repo / name
            digest.update(name.encode("utf-8"))
            if path.is_file():
                digest.update(path.read_bytes())
    except (OSError, subprocess.SubprocessError):
        return ""
    return f"{head}-{digest.hexdigest()[:16]}"


def is_fresh(stamp: Path, fingerprint: str) -> bool:
    """Whether ``stamp`` was written by the code ``fingerprint`` stands for."""
    try:
        return bool(fingerprint) and stamp.read_text(encoding="utf-8").strip() == fingerprint
    except OSError:
        return False


def write_stamp(stamp: Path, fingerprint: str) -> None:
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(fingerprint + "\n", encoding="utf-8")


def unreadable_parts(archive: Path) -> set[str]:
    """Parts of a ZIP package that are damaged in the file itself (bad CRC, broken stream).

    No program can keep them, so a save without them has lost nothing.
    """
    bad: set[str] = set()
    try:
        with zipfile.ZipFile(archive) as zf:
            for entry in zf.infolist():
                try:
                    zf.read(entry)
                except (zipfile.BadZipFile, zlib.error, EOFError, OSError):
                    bad.add(entry.filename)
                except (RuntimeError, NotImplementedError):
                    continue  # encrypted or an unknown compression: not known to be damaged
    except (OSError, zipfile.BadZipFile):
        return set()
    return bad
