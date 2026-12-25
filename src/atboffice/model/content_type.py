# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What format an Office or OpenDocument file really has, whatever it is called (#1005).

Files get the wrong extension: an ODF text saved as ``.docx``, an Excel 2007 workbook named
``.xls``. A ZIP package says what it is in its ``mimetype`` entry (ODF) or in the content type
of its main part (OOXML); an OLE2 file in the names of its streams.
"""

from __future__ import annotations

import functools
import logging
import os
import re
import zipfile
import zlib
from pathlib import Path

logger = logging.getLogger(__name__)

_ZIP, _OLE = b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

#: Extensions of one format. Between a document, its template and its macro-enabled form the
#: name is right.
_FAMILIES: tuple[frozenset[str], ...] = (
    frozenset({".docx", ".docm", ".dotx", ".dotm"}),
    frozenset({".xlsx", ".xlsm", ".xltx", ".xltm"}),
    frozenset({".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm"}),
    frozenset({".doc", ".dot"}),
    frozenset({".xls", ".xlt"}),
    frozenset({".ppt", ".pps", ".pot"}),
    frozenset({".odt"}),
    frozenset({".ods"}),
    frozenset({".odp"}),
)
#: OpenDocument formats, which no editor of the suite reads.
ODF_EXTENSIONS: frozenset[str] = frozenset({".odt", ".ods", ".odp"})

_ODF_TYPES = {"text": ".odt", "spreadsheet": ".ods", "presentation": ".odp"}
_OLE_TYPES = {"word97": ".doc", "excel97": ".xls", "powerpoint97": ".ppt"}

#: What reading a damaged ZIP file raises
_DAMAGED = (
    OSError,
    EOFError,
    ValueError,
    RuntimeError,
    zlib.error,
    zipfile.BadZipFile,
)

# The main part of an OOXML package, by its content type
_MAIN_PART = re.compile(
    rb"application/vnd\.(?:openxmlformats-officedocument\.(wordprocessingml|spreadsheetml|"
    rb"presentationml)\.(document|template|sheet|presentation|slideshow)|"
    rb"ms-(word|excel|powerpoint)\.(document|template|sheet|presentation|slideshow)"
    rb"\.macroEnabled(?:Template)?)\.main\+xml",
    re.IGNORECASE,
)
_OOXML_TYPES = {
    b"wordprocessingml": (".docx", ".dotx"),
    b"word": (".docm", ".dotm"),
    b"spreadsheetml": (".xlsx", ".xltx"),
    b"excel": (".xlsm", ".xltm"),
    b"presentationml": (".pptx", ".potx"),
    b"powerpoint": (".pptm", ".potm"),
}


def _package_extension(path: Path) -> str | None:
    try:
        with zipfile.ZipFile(path) as package:
            names = set(package.namelist())
            if "mimetype" in names:
                kind = package.read("mimetype")[:200].decode("ascii", "replace")
                found = re.match(r"application/vnd\.oasis\.opendocument\.([a-z]+)", kind)
                return _ODF_TYPES.get(found.group(1)) if found else None
            if "[Content_Types].xml" not in names:
                return None
            types = package.read("[Content_Types].xml")
    except _DAMAGED:
        logger.debug("%s is no readable ZIP package", path, exc_info=True)
        return None
    main = _MAIN_PART.search(types.replace(b"\0", b""))
    if main is None:
        return None
    plain, template = _OOXML_TYPES[(main.group(1) or main.group(3)).lower()]
    return template if b"template" in main.group(0).lower() else plain


@functools.lru_cache(maxsize=64)
def _extension_of(path: Path, _size: int, _modified: int) -> str | None:
    try:
        with open(path, "rb") as handle:
            head = handle.read(8)
    except OSError:
        logger.debug("Could not read %s to detect its format", path, exc_info=True)
        return None
    if head.startswith(_ZIP):
        return _package_extension(path)
    if head == _OLE:
        from atboffice.vfs.crypto import detect_ole_format

        return _OLE_TYPES.get(detect_ole_format(path))
    return None


def content_extension(path: str | Path) -> str | None:
    """The extension that fits the content of ``path``.

    None when the content does not say: no such file, plain text or markup, an encrypted
    package, or a ZIP file that is no document.
    """
    target = Path(path)
    try:
        stat = os.stat(target)
    except OSError:
        return None
    return _extension_of(target, stat.st_size, stat.st_mtime_ns)


def mismatched_extension(path: str | Path) -> str | None:
    """The extension ``path`` should have, or None when its name fits the content."""
    target = Path(path)
    named = target.suffix.lower()
    family = next((f for f in _FAMILIES if named in f), None)
    if family is None:
        return None
    found = content_extension(target)
    return None if found is None or found in family else found
