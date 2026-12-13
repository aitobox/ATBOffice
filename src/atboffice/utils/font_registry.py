# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Bundled metric-compatible fonts and Office-face substitutions.

Port of the original's ``public/fonts`` + ``common/core.js`` font stacks: Carlito (Calibri),
Caladea (Cambria), and Tinos (Times New Roman) ship with the app under the SIL OFL; Arial falls
back to Arimo or Liberation Sans when available. Each substitution is only installed when the
Office face itself is missing, so a real Office font is always preferred.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication

logger = logging.getLogger(__name__)

FONTS_DIR = Path(__file__).resolve().parent.parent / "resources" / "fonts"

# Office face → metric-compatible stand-ins, in order of preference.
SUBSTITUTES: dict[str, tuple[str, ...]] = {
    "Calibri": ("Carlito",),
    "Calibri Light": ("Carlito",),
    "Cambria": ("Caladea",),
    "Arial": ("Arimo", "Liberation Sans"),
    "Helvetica": ("Arial", "Arimo", "Liberation Sans"),
    "Times New Roman": ("Tinos", "Liberation Serif"),
    # LibreOffice's faces map back to the Office faces they mirror (common/core.js FONT_FALLBACK).
    "Liberation Sans": ("Arial", "Arimo", "Helvetica"),
    "Liberation Serif": ("Times New Roman", "Tinos", "Times"),
    "Liberation Mono": ("Courier New", "Cousine", "Courier"),
    "Courier New": ("Liberation Mono", "Cousine", "Courier"),
    "Consolas": ("Liberation Mono", "Cousine", "DejaVu Sans Mono"),
}

_registered = False
_BUNDLED_FAMILIES: set[str] = set()


def _should_scan_system_fonts() -> bool:
    try:
        from atboffice.core.settings import AppSettings

        return bool(AppSettings.get_instance().get_value("fonts/scan_system_fonts", True))
    except Exception:
        return True


def scan_system_fonts(force: bool = False) -> list[str]:
    """Return available font families, honoring ``fonts/scan_system_fonts`` unless forced."""
    global _AVAILABLE_FONT_FAMILIES, _AVAILABLE_FONT_FAMILIES_LOWER
    if QGuiApplication.instance() is None:
        return []
    if force or _should_scan_system_fonts():
        if force or _AVAILABLE_FONT_FAMILIES is None:
            _FONT_FAMILY_MAP.clear()
            _TEXT_FAMILIES_CACHE.clear()
            fams = list(QFontDatabase.families())
            if fams:
                _AVAILABLE_FONT_FAMILIES = set(fams)
                _AVAILABLE_FONT_FAMILIES_LOWER = {f.lower(): f for f in fams}
            return fams
        return sorted(_AVAILABLE_FONT_FAMILIES)
    return sorted(_BUNDLED_FAMILIES)


def toolbar_font_families() -> list[str]:
    """Font names for the editors' font boxes: the installed families, sorted.

    Follows ``fonts/scan_system_fonts`` like ``scan_system_fonts``; private (system UI)
    families are left out, as Office leaves them out of its font list.
    """
    families = {f for f in scan_system_fonts() if not QFontDatabase.isPrivateFamily(f)}
    return sorted(families, key=str.casefold)


def register_bundled_fonts() -> bool:
    """Load the bundled fonts and install substitutions once per process.

    Returns False (and does nothing) until a QGuiApplication exists, since the font database
    needs one.
    """
    global _registered
    if _registered:
        return True
    if QGuiApplication.instance() is None:
        return False
    for path in sorted(FONTS_DIR.glob("*.ttf")):
        fid = QFontDatabase.addApplicationFont(str(path))
        if fid < 0:
            logger.warning("Could not load bundled font %s", path.name)
        else:
            _BUNDLED_FAMILIES.update(QFontDatabase.applicationFontFamilies(fid))
    available = set(scan_system_fonts(force=False))
    for office, candidates in SUBSTITUTES.items():
        if office in available:
            continue
        found = [c for c in candidates if c in available] if available else list(candidates)
        if found:
            QFont.insertSubstitutions(office, found)
    _registered = True
    return True


_CJK_FONT_FALLBACKS: dict[str, tuple[str, ...]] = {
    "宋体": ("SimSun", "Songti SC", "STSong", "SimSong", "Noto Serif CJK SC", "PingFang SC"),
    "SimSun": ("宋体", "Songti SC", "STSong", "SimSong", "Noto Serif CJK SC", "PingFang SC"),
    "新宋体": ("NSimSun", "SimSun", "Songti SC", "STSong", "Noto Serif CJK SC", "PingFang SC"),
    "NSimSun": ("新宋体", "SimSun", "Songti SC", "STSong", "Noto Serif CJK SC", "PingFang SC"),
    "黑体": ("SimHei", "Heiti SC", "STHeiti", "PingFang SC", "Noto Sans CJK SC"),
    "SimHei": ("黑体", "Heiti SC", "STHeiti", "PingFang SC", "Noto Sans CJK SC"),
    "微软雅黑": ("Microsoft YaHei", "PingFang SC", "Heiti SC", "Noto Sans CJK SC"),
    "Microsoft YaHei": ("微软雅黑", "PingFang SC", "Heiti SC", "Noto Sans CJK SC"),
    "楷体": ("KaiTi", "Kaiti SC", "STKaiti", "Songti SC", "PingFang SC"),
    "楷体_GB2312": ("KaiTi", "Kaiti SC", "STKaiti", "Songti SC", "PingFang SC"),
    "KaiTi": ("楷体", "Kaiti SC", "STKaiti", "Songti SC", "PingFang SC"),
    "仿宋": ("FangSong", "STFangsong", "Songti SC", "STSong", "PingFang SC"),
    "仿宋_GB2312": ("FangSong", "STFangsong", "Songti SC", "STSong", "PingFang SC"),
    "FangSong": ("仿宋", "STFangsong", "Songti SC", "STSong", "PingFang SC"),
    "等线": ("DengXian", "PingFang SC", "Heiti SC", "Noto Sans CJK SC"),
    "DengXian": ("等线", "PingFang SC", "Heiti SC", "Noto Sans CJK SC"),
    "华文宋体": ("STSong", "Songti SC", "SimSun", "Noto Serif CJK SC"),
    "华文黑体": ("STHeiti", "Heiti SC", "PingFang SC", "Noto Sans CJK SC"),
    "华文楷体": ("STKaiti", "Kaiti SC", "KaiTi"),
    "华文仿宋": ("STFangsong", "FangSong", "Songti SC"),
    "Tahoma": ("Arial", "Helvetica", "Arimo", "Liberation Sans"),
}

_GENERIC_CJK_FALLBACKS: tuple[str, ...] = (
    "Songti SC",
    "STSong",
    "PingFang SC",
    "SimSun",
    "Noto Serif CJK SC",
    "Noto Sans CJK SC",
    "Heiti SC",
)
_GENERIC_LATIN_FALLBACKS: tuple[str, ...] = (
    "Times New Roman",
    "Tinos",
    "Liberation Serif",
    "Arial",
    "Helvetica",
    "Arimo",
)

_AVAILABLE_FONT_FAMILIES: set[str] | None = None
_AVAILABLE_FONT_FAMILIES_LOWER: dict[str, str] = {}
_FONT_FAMILY_MAP: dict[str, str] = {}


def resolve_font_family(family: str) -> str:
    """Resolve a requested font family to an installed family to avoid Qt's slow alias scan."""
    global _AVAILABLE_FONT_FAMILIES, _AVAILABLE_FONT_FAMILIES_LOWER
    cached = _FONT_FAMILY_MAP.get(family)
    if cached is not None:
        return cached
    if QGuiApplication.instance() is None:
        return family

    if not _should_scan_system_fonts():
        # System font scanning is disabled: only resolve bundled fonts & static substitution tables.
        if family in _BUNDLED_FAMILIES:
            _FONT_FAMILY_MAP[family] = family
            return family
        for table in (SUBSTITUTES, _CJK_FONT_FALLBACKS):
            candidates = table.get(family)
            if candidates:
                for cand in candidates:
                    if not _BUNDLED_FAMILIES or cand in _BUNDLED_FAMILIES:
                        return cand
        return family

    if _AVAILABLE_FONT_FAMILIES is None:
        fams = QFontDatabase.families()
        if not fams:
            return family
        _AVAILABLE_FONT_FAMILIES = set(fams)
        _AVAILABLE_FONT_FAMILIES_LOWER = {f.lower(): f for f in fams}

    available = _AVAILABLE_FONT_FAMILIES
    if family in available:
        _FONT_FAMILY_MAP[family] = family
        return family

    for table in (SUBSTITUTES, _CJK_FONT_FALLBACKS):
        candidates = table.get(family)
        if candidates:
            for cand in candidates:
                if cand in available:
                    _FONT_FAMILY_MAP[family] = cand
                    return cand

    lower_match = _AVAILABLE_FONT_FAMILIES_LOWER.get(family.lower())
    if lower_match is not None:
        _FONT_FAMILY_MAP[family] = lower_match
        return lower_match

    is_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in family)
    fallback_list = _GENERIC_CJK_FALLBACKS if is_cjk else _GENERIC_LATIN_FALLBACKS
    for cand in fallback_list:
        if cand in available:
            _FONT_FAMILY_MAP[family] = cand
            return cand

    _FONT_FAMILY_MAP[family] = family
    return family


# Per-script glyph fallbacks, tried in order for characters the requested face lacks.
# Office swaps in a face that has the script (Arabic text in a Latin face, dingbats from a
# mapped Wingdings bullet); Qt only does that when the platform font database offers
# system fallback, which the offscreen and some embedded platforms do not.
_SCRIPT_FALLBACK_PREFS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Arabic",
        (
            "Arial",
            "Times New Roman",
            "Tahoma",
            "Segoe UI",
            "Geeza Pro",
            "Noto Naskh Arabic",
            "Noto Sans Arabic",
            "DejaVu Sans",
        ),
    ),
    (
        "Hebrew",
        ("Arial", "Times New Roman", "Segoe UI", "Arial Hebrew", "Noto Sans Hebrew", "DejaVu Sans"),
    ),
    (
        "SimplifiedChinese",
        (
            "Microsoft YaHei",
            "SimSun",
            "PingFang SC",
            "Songti SC",
            "Noto Sans CJK SC",
            "Noto Serif CJK SC",
            "WenQuanYi Zen Hei",
        ),
    ),
    ("Japanese", ("Yu Gothic", "MS Gothic", "Hiragino Sans", "Noto Sans CJK JP")),
    ("Korean", ("Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans CJK KR")),
    ("Thai", ("Tahoma", "Leelawadee UI", "Thonburi", "Noto Sans Thai")),
)
# Faces with the dingbats and geometric shapes that Symbol/Wingdings bullets map to.
_SYMBOL_FALLBACKS: tuple[str, ...] = (
    "Segoe UI Symbol",
    "Apple Symbols",
    "Noto Sans Symbols2",
    "Noto Sans Symbols",
    "DejaVu Sans",
    "Symbola",
    "Arial Unicode MS",
)
# Symbol-encoded faces have the Symbol writing system but no real Unicode glyphs.
_SYMBOL_ENCODED = ("symbol", "wingdings", "webdings", "marlett", "ms outlook", "bookshelf")

_glyph_fallbacks: tuple[str, ...] | None = None


def glyph_fallback_families() -> tuple[str, ...]:
    """Installed families to fall back to, one per script plus symbol faces, in order.

    Empty until a QGuiApplication exists. The result is cached for the process.
    """
    global _glyph_fallbacks
    if _glyph_fallbacks is not None:
        return _glyph_fallbacks
    if QGuiApplication.instance() is None:
        return ()
    register_bundled_fonts()
    try:
        all_families = set(QFontDatabase.families())
    except Exception:
        logger.exception("Could not list font families for glyph fallback")
        return ()
    out: list[str] = []

    def _usable(fam: str) -> bool:
        low = fam.lower()
        return not QFontDatabase.isPrivateFamily(fam) and not any(k in low for k in _SYMBOL_ENCODED)

    for ws_name, prefs in _SCRIPT_FALLBACK_PREFS:
        ws = getattr(QFontDatabase.WritingSystem, ws_name, None)
        if ws is None:
            continue
        supporting = set(QFontDatabase.families(ws))
        pick = next((f for f in prefs if f in supporting and _usable(f)), None)
        if pick is None:
            pick = next((f for f in sorted(supporting, key=str.casefold) if _usable(f)), None)
        if pick and pick not in out:
            out.append(pick)
    for fam in _SYMBOL_FALLBACKS:
        if fam in all_families and fam not in out:
            out.append(fam)
    _glyph_fallbacks = tuple(out)
    return _glyph_fallbacks


def with_glyph_fallbacks(font: QFont) -> QFont:
    """Give ``font`` the per-script fallback faces after its own families (in place)."""
    own = list(font.families()) or [font.family()]
    extra = [f for f in glyph_fallback_families() if f not in own]
    if extra:
        font.setFamilies([*own, *extra])
    return font


# Words in a family name that tell its design apart when the face itself isn't installed.
_MONO_NAME_HINTS = (
    "mono",
    "courier",
    "consolas",
    "menlo",
    "monaco",
    "typewriter",
    "console",
    "code",
    "fixed",
)
_SERIF_NAME_HINTS = (
    "times",
    "cambria",
    "georgia",
    "garamond",
    "antiqua",
    "palatino",
    "baskerville",
    "bodoni",
    "caslon",
    "century",
    "minion",
    "constantia",
    "rockwell",
    "song",
    "mincho",
    "batang",
    "宋",
    "明",
)
# Installed stand-ins per design, metric-compatible Office clones first.
_DESIGN_FALLBACKS: dict[str, tuple[str, ...]] = {
    "mono": (
        "Courier New",
        "Liberation Mono",
        "Cousine",
        "DejaVu Sans Mono",
        "Menlo",
        "Consolas",
        "Courier",
    ),
    "serif": (
        "Times New Roman",
        "Tinos",
        "Liberation Serif",
        "Caladea",
        "DejaVu Serif",
        "Times",
    ),
    "sans": (
        "Calibri",
        "Carlito",
        "Arial",
        "Liberation Sans",
        "Arimo",
        "Helvetica",
        "Segoe UI",
        "DejaVu Sans",
    ),
}

_TEXT_FAMILIES_CACHE: dict[str, tuple[str, ...]] = {}


def font_design(family: str) -> str:
    """Guess whether ``family`` is a "mono", "serif" or "sans" design from its name.

    Office's theme and UI faces (Calibri, Segoe, Poppins, ...) are sans, so an unknown
    name is taken as sans rather than the serif a bare platform fallback tends to give.
    """
    low = (family or "").casefold()
    if "sans" in low:
        return "mono" if "mono" in low else "sans"
    if any(h in low for h in _MONO_NAME_HINTS):
        return "mono"
    if "serif" in low or any(h in low for h in _SERIF_NAME_HINTS):
        return "serif"
    return "sans"


def text_font_families(family: str) -> list[str]:
    """``family`` followed by installed stand-ins of the same design and script fallbacks.

    Used as a text format's family list so a face that isn't installed falls back to a
    face of the same kind (Courier New to a monospace face, Calibri to Carlito) instead of
    the platform default, and characters it lacks still find a face with the script.
    """
    cached = _TEXT_FAMILIES_CACHE.get(family)
    if cached is not None:
        return list(cached)
    out = [family] if family else []
    has_app = QGuiApplication.instance() is not None
    if has_app and family:
        available = set(scan_system_fonts()) | _BUNDLED_FAMILIES
        candidates = [*SUBSTITUTES.get(family, ()), *_DESIGN_FALLBACKS[font_design(family)]]
        if family not in available:
            lower_match = _AVAILABLE_FONT_FAMILIES_LOWER.get(family.casefold())
            if lower_match:
                candidates.insert(0, lower_match)
        for cand in candidates:
            if cand in available and cand not in out:
                out.append(cand)
                break
    for fam in glyph_fallback_families():
        if fam not in out:
            out.append(fam)
    if has_app:
        _TEXT_FAMILIES_CACHE[family] = tuple(out)
    return out


def font_style_hint(family: str) -> QFont.StyleHint:
    """The QFont style hint matching ``family``'s design (see :func:`font_design`)."""
    design = font_design(family)
    if design == "mono":
        return QFont.StyleHint.TypeWriter
    if design == "serif":
        return QFont.StyleHint.Serif
    return QFont.StyleHint.SansSerif
