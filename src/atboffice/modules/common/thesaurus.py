# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Shared offline WordNet thesaurus engine (`.vibeoffice/common/dict/en.thes`)."""

from __future__ import annotations

import bisect
import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

DEFAULT_THESAURUS_PATH: Path = (
    Path(__file__).resolve().parents[2] / "resources" / "dict" / "en.thes"
)
_OUR_RE = re.compile(r"our\b")
_OR_RE = re.compile(r"or\b")
_RE_SUFFIX_RE = re.compile(r"([bcdfghjklmnpqrstvwxz])re\b")
_ER_SUFFIX_RE = re.compile(r"([bcdfghjklmnpqrstvwxz])er\b")


def _alt_dialect_forms(word: str) -> list[str]:
    """Generate simple UK<->US spelling equivalents for fallback lookup."""
    w = word.lower()
    alts: list[str] = []
    if w.endswith("our"):
        alts.append(w[:-3] + "or")
    elif w.endswith("or") and len(w) > 4:
        alts.append(w[:-2] + "our")
    if w.endswith("ise"):
        alts.append(w[:-3] + "ize")
    elif w.endswith("ize"):
        alts.append(w[:-3] + "ise")
    if w.endswith("yse"):
        alts.append(w[:-3] + "yze")
    elif w.endswith("yze"):
        alts.append(w[:-3] + "yse")
    if w.endswith("re") and len(w) > 3:
        alts.append(w[:-2] + "er")
    elif w.endswith("er") and len(w) > 4:
        alts.append(w[:-2] + "re")
    return alts


_DOUBLED_ED_RE = re.compile(r"([b-df-hj-np-tv-z])\1ed$")
_DOUBLED_ING_RE = re.compile(r"([b-df-hj-np-tv-z])\1ing$")

POS_ABBR: dict[str, str] = {
    "noun": "n.",
    "verb": "v.",
    "adj": "adj.",
    "adv": "adv.",
}


@dataclass(frozen=True)
class ThesaurusSense:
    """One grammatical part-of-speech sense group and its synonyms."""

    pos: str
    synonyms: tuple[str, ...]


@dataclass(frozen=True)
class ThesaurusEntry:
    """Structured thesaurus lookup result for a headword or stemmed base form."""

    head: str
    from_base: bool
    senses: tuple[ThesaurusSense, ...]
    antonyms: tuple[str, ...]


def _stem_candidates(word: str) -> list[str]:
    """Generate ordered lowercase candidate headwords matching `.vibeoffice` rules."""
    w = str(word).strip().lower().replace("\u2019", "'")
    if not w:
        return []
    tries: list[str] = [w]

    def _add(cand: str) -> None:
        if cand and len(cand) > 1 and cand not in tries:
            tries.append(cand)

    if w.endswith("'s"):
        _add(w[:-2])
    if w.endswith("ies"):
        _add(w[:-3] + "y")
    if w.endswith("es"):
        _add(w[:-2])
    if w.endswith("s"):
        _add(w[:-1])
    if w.endswith("ied"):
        _add(w[:-3] + "y")
    if w.endswith("ed"):
        _add(w[:-2])
    if w.endswith("d"):
        _add(w[:-1])
    if _DOUBLED_ED_RE.search(w):
        _add(_DOUBLED_ED_RE.sub(r"\1", w))
    if w.endswith("ing"):
        _add(w[:-3])
        _add(w[:-3] + "e")
    if _DOUBLED_ING_RE.search(w):
        _add(_DOUBLED_ING_RE.sub(r"\1", w))
    if w.endswith("ily"):
        _add(w[:-3] + "y")
    if w.endswith("ly"):
        _add(w[:-2])
    if w.endswith("ier"):
        _add(w[:-3] + "y")
    if w.endswith("er"):
        _add(w[:-2])
    if w.endswith("iest"):
        _add(w[:-4] + "y")
    if w.endswith("est"):
        _add(w[:-3])

    return tries


def _parse_entry_line(line: str, from_base: bool) -> ThesaurusEntry:
    """Parse ``head|pos:syn1,syn2;...|ant1,ant2`` into a ``ThesaurusEntry``."""
    parts = line.split("|")
    head = parts[0] if parts else ""
    senses_raw = parts[1] if len(parts) > 1 else ""
    ants_raw = parts[2] if len(parts) > 2 else ""

    senses: list[ThesaurusSense] = []
    for chunk in senses_raw.split(";"):
        if not chunk:
            continue
        sep = chunk.find(":")
        if sep < 0:
            continue
        pos = chunk[:sep].strip()
        syns = tuple(s.strip() for s in chunk[sep + 1 :].split(",") if s.strip())
        if syns:
            senses.append(ThesaurusSense(pos=pos, synonyms=syns))

    ants = tuple(a.strip() for a in ants_raw.split(",") if a.strip()) if ants_raw else ()
    return ThesaurusEntry(head=head, from_base=from_base, senses=tuple(senses), antonyms=ants)


class ThesaurusEngine:
    """Thread-safe lazy-loading WordNet English thesaurus engine."""

    _instance: ThesaurusEngine | None = None

    def __init__(self, dict_path: Path | None = None) -> None:
        self._dict_path = Path(dict_path) if dict_path is not None else DEFAULT_THESAURUS_PATH
        self._lock = threading.Lock()
        self._data: dict[str, str] | None = None
        self._keys: list[str] | None = None
        self._gb_words: set[str] | None = None
        self._us_words: set[str] | None = None

    def _ensure_variant_words(self) -> tuple[set[str], set[str]]:
        if self._gb_words is not None and self._us_words is not None:
            return self._gb_words, self._us_words
        dict_dir = self._dict_path.parent
        gb: set[str] = set()
        us: set[str] = set()
        for target, fname in ((gb, "en_GB.words"), (us, "en_US.words")):
            p = dict_dir / fname
            if p.exists():
                try:
                    for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                        w = ln.strip().lower()
                        if w:
                            target.add(w)
                except OSError:
                    logger.debug("Could not read word list %s", p, exc_info=True)
        self._gb_words = gb
        self._us_words = us
        return gb, us

    def _order_for_variant(self, entry: ThesaurusEntry, variant: str) -> ThesaurusEntry:
        gb, us = self._ensure_variant_words()
        if not gb and not us:
            return entry
        prefer_gb = variant.lower() in ("en_gb", "uk", "thesaurusuk")
        pref_set = gb if prefer_gb else us
        other_set = us if prefer_gb else gb

        def _score(w: str) -> int:
            lw = w.lower()
            in_pref = lw in pref_set
            in_other = lw in other_set
            if in_pref and not in_other:
                return 0  # Variant-specific preferred word first
            if in_pref:
                return 1
            if not in_other:
                return 2
            return 3  # Other-variant-only word last

        def _reorder(words: tuple[str, ...]) -> tuple[str, ...]:
            return tuple(sorted(words, key=lambda w: _score(w)))

        senses = tuple(
            ThesaurusSense(pos=s.pos, synonyms=_reorder(s.synonyms)) for s in entry.senses
        )
        return ThesaurusEntry(
            head=entry.head,
            from_base=entry.from_base,
            senses=senses,
            antonyms=_reorder(entry.antonyms),
        )

    @classmethod
    def get_instance(cls) -> ThesaurusEngine:
        """Return shared process-wide thesaurus engine."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls) -> None:
        """Reset singleton instance (useful for clean unit testing)."""
        cls._instance = None

    @property
    def is_loaded(self) -> bool:
        """Return whether the thesaurus dictionary has been parsed into memory."""
        return self._data is not None

    def ensure_loaded(self) -> None:
        """Load ``en.thes`` on demand once, raising ``OSError`` if missing/unreadable."""
        if self._data is not None:
            return
        with self._lock:
            if self._data is not None:
                return
            try:
                text = self._dict_path.read_text(encoding="utf-8")
            except OSError:
                logger.exception("Failed to load thesaurus dictionary from %s", self._dict_path)
                raise
            mapping: dict[str, str] = {}
            for line in text.splitlines():
                if not line:
                    continue
                sep = line.find("|")
                if sep <= 0:
                    continue
                mapping[line[:sep].lower()] = line
            self._data = mapping
            self._keys = sorted(mapping.keys())

    def lookup(self, word: str, *, variant: str = "en_US") -> ThesaurusEntry | None:
        """Look up ``word`` or base form, ordered for ``variant`` (``en_US``/``en_GB``)."""
        self.ensure_loaded()
        assert self._data is not None
        candidates = _stem_candidates(word)
        if not candidates:
            return None
        query = candidates[0]
        extended = list(candidates)
        for cand in candidates[:2]:
            for alt in _alt_dialect_forms(cand):
                if alt not in extended:
                    extended.append(alt)
        for cand in extended:
            line = self._data.get(cand)
            if line is not None:
                entry = _parse_entry_line(line, from_base=(cand != query))
                return self._order_for_variant(entry, variant)
        return None

    def near(self, word: str, limit: int = 12) -> list[str]:
        """Return up to ``limit`` alphabetically adjacent headwords around ``word``."""
        self.ensure_loaded()
        assert self._keys is not None
        if not self._keys or limit <= 0:
            return []
        w = str(word).strip().lower()
        idx = bisect.bisect_left(self._keys, w)
        start = max(0, idx - limit // 2)
        if start + limit > len(self._keys):
            start = max(0, len(self._keys) - limit)
        return self._keys[start : start + limit]


def get_thesaurus_engine() -> ThesaurusEngine:
    """Convenience accessor for the shared ``ThesaurusEngine`` singleton."""
    return ThesaurusEngine.get_instance()
