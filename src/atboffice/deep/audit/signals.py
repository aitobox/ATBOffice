# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""What two applications kept of a document, as numbers that can be compared (#1009).

The feature counts of :mod:`atboffice.deep.audit` say how many elements a package has. That
is no use for formatting: an application may join equal runs. So a run property counts the
characters it covers here, and text and cells count too.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from lxml import etree

from atboffice.deep.audit.core import load_package_xml
from atboffice.deep.audit.excel import extract_excel_features
from atboffice.deep.audit.presentation import extract_presentation_features
from atboffice.deep.audit.word import extract_word_features

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_W_STRICT = "{http://purl.oclc.org/ooxml/wordprocessingml/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_STORY = re.compile(r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml$")
_SHEET = re.compile(r"xl/worksheets/[^/]+\.xml$")
_SLIDE = re.compile(r"ppt/slides/[^/]+\.xml$")

#: Signals that are damage: more of them is worse.
DAMAGE = frozenset({"“Bookmark not defined” errors"})

_RUN_SIGNALS = {
    "lang": "characters with a language (w:lang)",
    "rtl": "right-to-left characters (w:rtl)",
    "kern": "characters with kerning (w:kern)",
    "spacing": "characters with spacing (w:spacing)",
    "em": "characters with emphasis marks (w:em)",
}
_PARAGRAPH_SIGNALS = {
    "bidi": "right-to-left paragraphs (w:bidi)",
    "pageBreakBefore": "page breaks before (w:pageBreakBefore)",
}


def _roots(source: Path | bytes, parts: re.Pattern[str]) -> Iterator[Any]:
    parser = etree.XMLParser(recover=True, huge_tree=True, resolve_entities=False)
    with zipfile.ZipFile(io.BytesIO(source) if isinstance(source, bytes) else source) as package:
        for name in package.namelist():
            if parts.match(name):
                root = etree.fromstring(package.read(name), parser)
                if root is not None:
                    yield root


def _local(element: Any) -> str:
    return etree.QName(element).localname if isinstance(element.tag, str) else ""


def _is_off(element: Any) -> bool:
    value = next((v for k, v in element.attrib.items() if k.endswith("}val")), "1")
    return value in ("0", "false", "off", "none")


def _word(source: Path | bytes) -> Counter[str]:
    found: Counter[str] = Counter()
    for root in _roots(source, _STORY):
        for branch in list(root.iter(_FALLBACK)):
            branch.getparent().remove(branch)
        for run in root.iter(f"{_W}r", f"{_W_STRICT}r"):
            text = "".join(t.text or "" for t in run if _local(t) in ("t", "delText"))
            found["text characters"] += len("".join(text.split()))
            found["“Bookmark not defined” errors"] += text.count("Bookmark not defined")
            look = next((c for c in run if _local(c) == "rPr"), None)
            for prop in look if look is not None and text else ():
                label = _RUN_SIGNALS.get(_local(prop))
                if label is not None and not _is_off(prop):
                    found[label] += len(text)
        for props in root.iter(f"{_W}pPr", f"{_W_STRICT}pPr"):
            for prop in props:
                label = _PARAGRAPH_SIGNALS.get(_local(prop))
                if label is not None and not _is_off(prop):
                    found[label] += 1
        found["inline drawings (wp:inline)"] += sum(1 for _ in root.iter("{*}inline"))
    return found


def _excel(source: Path | bytes) -> Counter[str]:
    found: Counter[str] = Counter()
    for root in _roots(source, _SHEET):
        for cell in root.iter("{*}c"):
            kinds = {_local(child) for child in cell}
            found["cells with a value"] += "v" in kinds or "is" in kinds
            found["cells with a formula"] += "f" in kinds
        found["conditional format rules"] += sum(1 for _ in root.iter("{*}cfRule"))
        found["validation rules"] += sum(1 for _ in root.iter("{*}dataValidation"))
    return found


def _powerpoint(source: Path | bytes) -> Counter[str]:
    found: Counter[str] = Counter()
    for root in _roots(source, _SLIDE):
        for branch in list(root.iter(_FALLBACK)):
            branch.getparent().remove(branch)
        for text in root.iter("{*}t"):
            found["text characters"] += len("".join((text.text or "").split()))
    return found


_READERS = {
    "word": (_word, extract_word_features),
    "excel": (_excel, extract_excel_features),
    "powerpoint": (_powerpoint, extract_presentation_features),
}


def package_signals(app: str, source: Path | bytes) -> dict[str, int]:
    """Every count for the OOXML package ``source`` of ``app`` ("word", "excel", ...)."""
    signals, features = _READERS[app]
    names, files = load_package_xml(source)
    counts = Counter({name: int(count) for name, count in features(names, files).items()})
    counts.update(signals(source))
    counts["media files"] = sum(1 for n in names if "/media/" in n)
    return {name: count for name, count in counts.items() if count}


def is_lost(name: str, original: int | None, ours: int, theirs: int) -> bool:
    """Whether LibreOffice (``theirs``) keeps some of what ATBOffice (``ours``) drops.

    ``original`` is None for a source that is no OOXML package; LibreOffice is the measure
    of what an ``.xls`` holds.
    """
    if name in DAMAGE:
        return ours > max(original or 0, theirs)
    return ours < theirs and (original is None or ours < original)
