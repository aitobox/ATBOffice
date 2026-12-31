# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Bundled metric-compatible fonts and Office-face substitutions.

Port of the original's ``public/fonts`` + ``common/core.js`` font stacks: Carlito (Calibri),
Caladea (Cambria), and Tinos (Times New Roman) ship with the app under the SIL OFL; Arial falls
back to Arimo or Liberation Sans when available. Each substitution is only installed when the
Office face itself is missing, so a real Office font is always preferred.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetricsF, QGuiApplication

from atboffice.utils.sfnt import COLLECTION, FontFormatError, rename_font

logger = logging.getLogger(__name__)

FONTS_DIR = Path(__file__).resolve().parent.parent / "resources" / "fonts"
CJK_FONTS_DIR = FONTS_DIR / "cjk"

# Exact Qt family names reported by the pinned bundled SIL OFL 1.1 CJK font binaries.
_NOTO_SANS_SC = "Noto Sans SC"
_NOTO_SERIF_SC = "Noto Serif SC"
_LXGW_WENKAI_LITE = "LXGW WenKai Lite"
_ZHUQUE_FANGSONG = "Zhuque Fangsong (technical preview)"
_SMILEY_SANS = "Smiley Sans"
_BUNDLED_CJK_ORDER: tuple[str, ...] = (
    _NOTO_SANS_SC,
    _NOTO_SERIF_SC,
    _LXGW_WENKAI_LITE,
    _ZHUQUE_FANGSONG,
    _SMILEY_SANS,
)

# Office face → metric-compatible stand-ins, in order of preference.
SUBSTITUTES: dict[str, tuple[str, ...]] = {
    "Calibri": ("Carlito",),
    "Calibri Light": ("Carlito",),
    "Aptos Narrow": ("Carlito",),  # as font_metrics.py measures it; Arial is a tenth wider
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
    "Tahoma": ("Arial", "Helvetica", "Arimo", "Liberation Sans"),
    # Drawn to the same wide proportions; Carlito, the default, sets it a fifth narrower.
    "Verdana": ("DejaVu Sans", "Bitstream Vera Sans"),
}

_registered = False
_BUNDLED_FAMILIES: set[str] = set()
_BUNDLED_CJK_FAMILIES: set[str] = set()
_SYSTEM_CJK_FAMILIES: set[str] = set()
_system_cjk_scanned = False
_SYSTEM_FALLBACK_FAMILIES: set[str] = set()
_system_fallback_scanned = False

_WINDOWS_CJK_FONT_FILES: tuple[str, ...] = (
    "msyh.ttc",
    "msyhbd.ttc",
    "msyhl.ttc",
    "msyh.ttf",
    "msyhbd.ttf",
    "simsun.ttc",
    "simsunb.ttf",
    "simhei.ttf",
    "Deng.ttf",
    "Dengb.ttf",
    "Dengl.ttf",
    "simkai.ttf",
    "KaiTi_GB2312.ttf",
    "simfang.ttf",
    "FangSong_GB2312.ttf",
    "msjh.ttc",
    "msjhbd.ttc",
    "msjhl.ttc",
    "mingliub.ttc",
    "mingliu.ttc",
    "msgothic.ttc",
    "msmincho.ttc",
    "yugothm.ttc",
    "yugothr.ttc",
    "yugothb.ttc",
    "malgun.ttf",
    "malgunbd.ttf",
    "STSONG.TTF",
    "STXIHEI.TTF",
    "STKAITI.TTF",
    "STFANGSO.TTF",
    "STXINWEI.TTF",
    "SIMYOU.TTF",
    "SIMLI.TTF",
    "seguisym.ttf",
)

_MACOS_CJK_FONT_FILES: tuple[str, ...] = (
    "PingFang.ttc",
    "STHeiti Light.ttc",
    "STHeiti Medium.ttc",
    "Songti.ttc",
    "Hiragino Sans GB.ttc",
    "Kaiti.ttc",
    "Fangsong.ttc",
    "AppleSDGothicNeo.ttc",
)

_LINUX_CJK_GLOBS: tuple[str, ...] = (
    "*CJK*",
    "*cjk*",
    "*NotoSansSC*",
    "*NotoSerifSC*",
    "*SourceHan*",
    "*wqy*",
    "*ukai*",
    "*uming*",
    "*DroidSansFallback*",
    "*SimSun*",
    "*YaHei*",
)

_WINDOWS_MONO_FONT_FILES: tuple[str, ...] = (
    "cour.ttf",
    "courbd.ttf",
    "couri.ttf",
    "courbi.ttf",
    "consola.ttf",
    "consolab.ttf",
    "consolai.ttf",
    "consolaz.ttf",
)

_WINDOWS_SCRIPT_FONT_FILES: tuple[str, ...] = (
    "tahoma.ttf",
    "tahomabd.ttf",
    "arial.ttf",
    "arialbd.ttf",
    "ariali.ttf",
    "arialbi.ttf",
    "monbaiti.ttf",
)


def _windows_font_dirs() -> list[Path]:
    """Return existing Windows font directories."""
    windir = Path(os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows")
    font_dirs = [windir / "Fonts"]
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        font_dirs.append(Path(local_app_data) / "Microsoft" / "Windows" / "Fonts")
    return [d for d in font_dirs if d.is_dir()]


def _has_cjk_families() -> bool:
    """Return True when QFontDatabase already exposes a non-bundled Simplified Chinese face."""
    if QGuiApplication.instance() is None:
        return False
    cjk = set(QFontDatabase.families(QFontDatabase.WritingSystem.SimplifiedChinese))
    return bool(cjk - _BUNDLED_CJK_FAMILIES)


def bundled_cjk_families() -> tuple[str, ...]:
    """Return registered bundled CJK font families in curated display order."""
    ordered = [f for f in _BUNDLED_CJK_ORDER if f in _BUNDLED_CJK_FAMILIES]
    # Some systems list a face by its full name too ("Smiley Sans Oblique"): the same font.
    aliases = tuple(f"{f} " for f in ordered)
    extras = sorted(
        (f for f in _BUNDLED_CJK_FAMILIES - set(ordered) if not f.startswith(aliases)),
        key=str.casefold,
    )
    return tuple([*ordered, *extras])


def _iter_font_files(directory: Path) -> list[Path]:
    """Return sorted ``.ttf`` and ``.otf`` font files directly inside ``directory``."""
    if not directory.is_dir():
        return []
    return sorted(
        p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in {".ttf", ".otf"}
    )


def _platform_cjk_font_paths() -> list[Path]:
    """Collect existing system CJK font files for platforms/QPA backends without enumeration."""
    paths: list[Path] = []
    seen: set[Path] = set()

    def _add(path: Path) -> None:
        if path not in seen and path.is_file():
            seen.add(path)
            paths.append(path)

    if sys.platform == "win32":
        font_dirs = _windows_font_dirs()
        for font_dir in font_dirs:
            for filename in _WINDOWS_CJK_FONT_FILES:
                _add(font_dir / filename)
        if not paths:
            for font_dir in font_dirs:
                for pat in ("*cjk*.tt*", "*cjk*.otf", "*yahei*.tt*", "*simsun*.tt*", "*noto*sc*.*"):
                    for match in sorted(font_dir.glob(pat)):
                        _add(match)
        return paths

    if sys.platform == "darwin":
        font_dirs = [
            Path("/System/Library/Fonts"),
            Path("/System/Library/Fonts/Supplemental"),
            Path("/Library/Fonts"),
            Path.home() / "Library" / "Fonts",
        ]
        for font_dir in font_dirs:
            if not font_dir.is_dir():
                continue
            for filename in _MACOS_CJK_FONT_FILES:
                _add(font_dir / filename)
        return paths

    font_dirs = [
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        Path.home() / ".local" / "share" / "fonts",
        Path.home() / ".fonts",
    ]
    for font_dir in font_dirs:
        if not font_dir.is_dir():
            continue
        for pat in _LINUX_CJK_GLOBS:
            for match in sorted(font_dir.rglob(pat)):
                if match.suffix.lower() in {".ttf", ".ttc", ".otf"}:
                    _add(match)
    return paths


def _invalidate_font_caches() -> None:
    """Clear derived font lookup caches after new families are registered."""
    global _AVAILABLE_FONT_FAMILIES, _AVAILABLE_FONT_FAMILIES_LOWER, _glyph_fallbacks
    _AVAILABLE_FONT_FAMILIES = None
    _AVAILABLE_FONT_FAMILIES_LOWER = {}
    _FONT_FAMILY_MAP.clear()
    _WORKSHEET_FAMILIES.clear()
    _TEXT_FAMILIES_CACHE.clear()
    _glyph_fallbacks = None
    _GLYPH_CACHE.clear()


@dataclass
class _EmbeddedFont:
    """A font of an open document, registered under the name the document uses."""

    family: str
    font_id: int
    families: list[str]
    users: int = 1


_EMBEDDED: dict[str, _EmbeddedFont] = {}


def embedded_family(family: str) -> str | None:
    """The registered family of the embedded font a document calls ``family``, if any."""
    name = family.casefold()
    for font in _EMBEDDED.values():
        if font.family.casefold() == name:
            return family if family in font.families else font.families[0]
    return None


def register_embedded_font(family: str, style: str, font: bytes) -> str | None:
    """Make ``font`` available as ``family``; the key for :func:`release_embedded_font`.

    None when the family is installed, as the installed face is the complete one, when Qt
    cannot read the font, or without a QGuiApplication. ``style`` is "Regular", "Bold",
    "Italic" or "Bold Italic".
    """
    if QGuiApplication.instance() is None:
        return None
    digest = hashlib.sha256(font).hexdigest()
    key = f"{family.casefold()}/{style}/{digest}"
    known = _EMBEDDED.get(key)
    if known is not None:
        known.users += 1
        return key
    if embedded_family(family) is None and family.casefold() in {
        name.casefold() for name in QFontDatabase.families()
    }:
        return None
    if font[:4] != COLLECTION:
        try:
            font = rename_font(font, family, style, f"Embedded-{digest[:16]}")
        except FontFormatError as exc:
            logger.warning("Embedded font %s is not used: %s", family, exc)
            return None
    font_id = QFontDatabase.addApplicationFontFromData(QByteArray(font))
    families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    if not families:
        logger.warning("Embedded font %s is not used: Qt cannot read it", family)
        if font_id >= 0:
            QFontDatabase.removeApplicationFont(font_id)
        return None
    _EMBEDDED[key] = _EmbeddedFont(family, font_id, families)
    _invalidate_font_caches()
    return key


def release_embedded_font(key: str) -> None:
    """Give up one use of a registered font; the last one removes it."""
    font = _EMBEDDED.get(key)
    if font is None:
        return
    font.users -= 1
    if font.users > 0:
        return
    del _EMBEDDED[key]
    if QGuiApplication.instance() is not None:
        QFontDatabase.removeApplicationFont(font.font_id)
    _invalidate_font_caches()


def _ensure_system_cjk_fonts(*, force: bool = False) -> list[str]:
    """Register system CJK fonts when QFontDatabase lacks CJK families (e.g. Windows offscreen)."""
    global _system_cjk_scanned
    if QGuiApplication.instance() is None:
        return []
    if _has_cjk_families():
        return sorted(_SYSTEM_CJK_FAMILIES)
    if _system_cjk_scanned and not force:
        return sorted(_SYSTEM_CJK_FAMILIES)
    _system_cjk_scanned = True
    added = False
    for path in _platform_cjk_font_paths():
        fid = QFontDatabase.addApplicationFont(str(path))
        if fid < 0:
            logger.debug("Could not load system CJK font %s", path)
            continue
        fams = QFontDatabase.applicationFontFamilies(fid)
        if fams:
            _SYSTEM_CJK_FAMILIES.update(fams)
            added = True
    if added:
        _invalidate_font_caches()
    return sorted(_SYSTEM_CJK_FAMILIES)


def _has_mono_families(families: set[str]) -> bool:
    """Return True when QFontDatabase already exposes at least one known monospace face."""
    return any(f in families for f in _DESIGN_FALLBACKS["mono"])


def _has_arabic_families() -> bool:
    """Return True when QFontDatabase already exposes at least one Arabic face."""
    if QGuiApplication.instance() is None:
        return False
    return bool(QFontDatabase.families(QFontDatabase.WritingSystem.Arabic))


def _ensure_system_fallback_fonts(*, force: bool = False) -> list[str]:
    """Register system monospace and script fallback fonts when QFontDatabase lacks them."""
    global _system_fallback_scanned
    if QGuiApplication.instance() is None:
        return []
    installed = set(QFontDatabase.families())
    need_mono = not _has_mono_families(installed)
    need_arabic = not _has_arabic_families()
    if not need_mono and not need_arabic:
        return sorted(_SYSTEM_FALLBACK_FAMILIES)
    if _system_fallback_scanned and not force:
        return sorted(_SYSTEM_FALLBACK_FAMILIES)
    _system_fallback_scanned = True
    if sys.platform != "win32":
        return sorted(_SYSTEM_FALLBACK_FAMILIES)

    filenames: list[str] = []
    if need_mono:
        filenames.extend(_WINDOWS_MONO_FONT_FILES)
    if need_arabic:
        filenames.extend(_WINDOWS_SCRIPT_FONT_FILES)

    added = False
    seen: set[Path] = set()
    for font_dir in _windows_font_dirs():
        for filename in filenames:
            path = font_dir / filename
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            fid = QFontDatabase.addApplicationFont(str(path))
            if fid < 0:
                logger.debug("Could not load system fallback font %s", path)
                continue
            fams = QFontDatabase.applicationFontFamilies(fid)
            if fams:
                _SYSTEM_FALLBACK_FAMILIES.update(fams)
                added = True
    if added:
        _invalidate_font_caches()
    return sorted(_SYSTEM_FALLBACK_FAMILIES)


def _installed_cjk_fallbacks(available: set[str]) -> list[str]:
    """Return installed Simplified Chinese fallback faces in preference order."""
    out = [f for f in _GENERIC_CJK_FALLBACKS if f in available]
    if QGuiApplication.instance() is None:
        return out
    try:
        cjk_faces = QFontDatabase.families(QFontDatabase.WritingSystem.SimplifiedChinese)
    except Exception:
        cjk_faces = []
    is_private = getattr(QFontDatabase, "isPrivateFamily", None)
    seen = set(out)
    for fam in cjk_faces:
        if fam in available and fam not in seen and not (callable(is_private) and is_private(fam)):
            seen.add(fam)
            out.append(fam)
    return out


def _install_substitutions(available: set[str]) -> None:
    """Install QFont substitutions for missing Office and CJK font names."""
    cjk_fallback = _installed_cjk_fallbacks(available) if available else []
    for table in (SUBSTITUTES, _CJK_FONT_FALLBACKS):
        for office, candidates in table.items():
            if office in available:
                continue
            found = [c for c in candidates if c in available] if available else list(candidates)
            if not found and table is _CJK_FONT_FALLBACKS and cjk_fallback:
                found = list(cjk_fallback)
            if found:
                QFont.removeSubstitutions(office)
                QFont.insertSubstitutions(office, found)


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
            _ensure_system_cjk_fonts(force=force)
            _ensure_system_fallback_fonts(force=force)
            _FONT_FAMILY_MAP.clear()
            _TEXT_FAMILIES_CACHE.clear()
            fams = list(QFontDatabase.families())
            if fams:
                _AVAILABLE_FONT_FAMILIES = set(fams)
                _AVAILABLE_FONT_FAMILIES_LOWER = {f.lower(): f for f in fams}
            if force and fams:
                _install_substitutions(set(fams))
            return fams
        return sorted(_AVAILABLE_FONT_FAMILIES)
    return sorted(_BUNDLED_FAMILIES)


def toolbar_font_families() -> list[str]:
    """Font names for the editors' font boxes: the installed families, sorted.

    Follows ``fonts/scan_system_fonts`` like ``scan_system_fonts``; private (system UI)
    families are left out, as Office leaves them out of its font list.
    """
    names = scan_system_fonts()
    if names and _should_scan_system_fonts():
        # The platform adds the faces it falls back to as text needs them (macOS does), so
        # ask for the installed families now, not as they were when first listed.
        names = QFontDatabase.families()
    families = {f for f in names if not QFontDatabase.isPrivateFamily(f)}
    return sorted(families, key=str.casefold)


#: Font box fallbacks, in order, when the document gives no font (issue #726).
DEFAULT_TOOLBAR_FONTS: tuple[str, ...] = ("Arial", "Calibri", "Tahoma", "Microsoft YaHei")


def default_toolbar_font(families: list[str]) -> str:
    """The font a font box shows before any text is selected.

    The installed list is sorted, so on Windows its first entry is the bitmap
    font ``8514oem``. Prefer a common text font; otherwise the first family
    whose name starts with a letter.
    """
    present = {f.casefold(): f for f in families}
    for name in DEFAULT_TOOLBAR_FONTS:
        if name.casefold() in present:
            return present[name.casefold()]
    for fam in families:
        if fam[:1].isalpha():
            return fam
    return families[0] if families else DEFAULT_TOOLBAR_FONTS[0]


def register_bundled_fonts() -> bool:
    """Load the bundled fonts and install substitutions once per process.

    Returns False (and does nothing) until a QGuiApplication exists, since the font database
    needs one. Native system CJK fonts are discovered *before* optional fetched CJK fonts are
    registered so host Office fonts always keep precedence when present.
    """
    global _registered
    if _registered:
        return True
    if QGuiApplication.instance() is None:
        return False
    for path in _iter_font_files(FONTS_DIR):
        fid = QFontDatabase.addApplicationFont(str(path))
        if fid < 0:
            logger.warning("Could not load bundled font %s", path.name)
        else:
            _BUNDLED_FAMILIES.update(QFontDatabase.applicationFontFamilies(fid))
    if _should_scan_system_fonts():
        _ensure_system_cjk_fonts()
        _ensure_system_fallback_fonts()
    cjk_dir = FONTS_DIR / "cjk"
    cjk_files = _iter_font_files(cjk_dir)
    if cjk_files:
        added_cjk = False
        for path in cjk_files:
            fid = QFontDatabase.addApplicationFont(str(path))
            if fid < 0:
                logger.warning("Could not load bundled CJK font %s", path.name)
            else:
                fams = QFontDatabase.applicationFontFamilies(fid)
                _BUNDLED_FAMILIES.update(fams)
                _BUNDLED_CJK_FAMILIES.update(fams)
                added_cjk = True
        if added_cjk:
            _invalidate_font_caches()
    else:
        logger.debug("Optional bundled CJK fonts directory not populated: %s", cjk_dir)
    available = set(scan_system_fonts(force=False)) | _BUNDLED_FAMILIES
    _install_substitutions(available)
    _registered = True
    return True


_CJK_FONT_FALLBACKS: dict[str, tuple[str, ...]] = {
    "宋体": (
        "SimSun",
        "Songti SC",
        "STSong",
        "SimSong",
        _NOTO_SERIF_SC,
        "Noto Serif CJK SC",
        "PingFang SC",
        "Microsoft YaHei",
    ),
    "SimSun": (
        "宋体",
        "Songti SC",
        "STSong",
        "SimSong",
        _NOTO_SERIF_SC,
        "Noto Serif CJK SC",
        "PingFang SC",
        "Microsoft YaHei",
    ),
    "新宋体": (
        "NSimSun",
        "SimSun",
        "Songti SC",
        "STSong",
        _NOTO_SERIF_SC,
        "Noto Serif CJK SC",
        "PingFang SC",
        "Microsoft YaHei",
    ),
    "NSimSun": (
        "新宋体",
        "SimSun",
        "Songti SC",
        "STSong",
        _NOTO_SERIF_SC,
        "Noto Serif CJK SC",
        "PingFang SC",
        "Microsoft YaHei",
    ),
    "黑体": (
        "SimHei",
        "Heiti SC",
        "STHeiti",
        "PingFang SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
    ),
    "SimHei": (
        "黑体",
        "Heiti SC",
        "STHeiti",
        "PingFang SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
    ),
    "微软雅黑": (
        "Microsoft YaHei",
        "PingFang SC",
        "Heiti SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "SimHei",
    ),
    "Microsoft YaHei": (
        "微软雅黑",
        "PingFang SC",
        "Heiti SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "SimHei",
    ),
    "微软雅黑 Light": (
        "Microsoft YaHei",
        "PingFang SC",
        "Heiti SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "SimHei",
    ),
    "Microsoft YaHei UI": (
        "Microsoft YaHei",
        "PingFang SC",
        "Heiti SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
    ),
    "楷体": (
        "KaiTi",
        "Kaiti SC",
        "STKaiti",
        _LXGW_WENKAI_LITE,
        "Songti SC",
        "PingFang SC",
        "SimSun",
        _NOTO_SERIF_SC,
        "Noto Serif CJK SC",
    ),
    "楷体_GB2312": (
        "KaiTi_GB2312",
        "KaiTi",
        "Kaiti SC",
        "STKaiti",
        _LXGW_WENKAI_LITE,
        "Songti SC",
        "PingFang SC",
        "SimSun",
    ),
    "KaiTi": (
        "楷体",
        "Kaiti SC",
        "STKaiti",
        _LXGW_WENKAI_LITE,
        "Songti SC",
        "PingFang SC",
        "SimSun",
        _NOTO_SERIF_SC,
        "Noto Serif CJK SC",
    ),
    "仿宋": (
        "FangSong",
        "STFangsong",
        _ZHUQUE_FANGSONG,
        "Songti SC",
        "STSong",
        "PingFang SC",
        "SimSun",
        _NOTO_SERIF_SC,
        "Noto Serif CJK SC",
    ),
    "仿宋_GB2312": (
        "FangSong_GB2312",
        "FangSong",
        "STFangsong",
        _ZHUQUE_FANGSONG,
        "Songti SC",
        "STSong",
        "PingFang SC",
        "SimSun",
    ),
    "FangSong": (
        "仿宋",
        "STFangsong",
        _ZHUQUE_FANGSONG,
        "Songti SC",
        "STSong",
        "PingFang SC",
        "SimSun",
        _NOTO_SERIF_SC,
        "Noto Serif CJK SC",
    ),
    "等线": (
        "DengXian",
        "PingFang SC",
        "Heiti SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "SimHei",
    ),
    "等线 Light": (
        "DengXian",
        "PingFang SC",
        "Heiti SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "SimHei",
    ),
    "DengXian": (
        "等线",
        "PingFang SC",
        "Heiti SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "SimHei",
    ),
    "DengXian Light": (
        "DengXian",
        "PingFang SC",
        "Heiti SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "SimHei",
    ),
    "华文宋体": ("STSong", "Songti SC", "SimSun", _NOTO_SERIF_SC, "Noto Serif CJK SC"),
    "华文黑体": (
        "STHeiti",
        "Heiti SC",
        "PingFang SC",
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "SimHei",
        "Microsoft YaHei",
    ),
    "华文细黑": ("STXihei", "Heiti SC", _NOTO_SANS_SC, "Microsoft YaHei", "SimHei"),
    "华文楷体": ("STKaiti", "Kaiti SC", "KaiTi", _LXGW_WENKAI_LITE, "SimSun"),
    "华文仿宋": ("STFangsong", "FangSong", _ZHUQUE_FANGSONG, "Songti SC", "SimSun"),
    "华文新魏": ("STXinwei", "SimSun", "Songti SC", "KaiTi"),
    "幼圆": ("YouYuan", "Microsoft YaHei", "PingFang SC", "SimHei"),
    "隶书": ("LiSu", "SimSun", "KaiTi"),
    "思源宋体": (_NOTO_SERIF_SC, "Noto Serif CJK SC", "SimSun", "Songti SC", "STSong"),
    "思源宋体 CN": (_NOTO_SERIF_SC, "Noto Serif CJK SC", "SimSun", "Songti SC", "STSong"),
    "思源宋体 CN Light": (_NOTO_SERIF_SC, "Noto Serif CJK SC", "SimSun", "Songti SC", "STSong"),
    "思源宋体 CN Medium": (_NOTO_SERIF_SC, "Noto Serif CJK SC", "SimSun", "Songti SC", "STSong"),
    "思源宋体 CN SemiBold": (_NOTO_SERIF_SC, "Noto Serif CJK SC", "SimSun", "Songti SC", "STSong"),
    "思源宋体 CN Heavy": (_NOTO_SERIF_SC, "Noto Serif CJK SC", "SimSun", "Songti SC", "STSong"),
    "思源黑体": (_NOTO_SANS_SC, "Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "PingFang SC"),
    "思源黑体 CN": (_NOTO_SANS_SC, "Noto Sans CJK SC", "Microsoft YaHei", "SimHei", "PingFang SC"),
    "思源黑体 CN Normal": (
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "SimHei",
        "PingFang SC",
    ),
    "思源黑体 CN Light": (
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "SimHei",
        "PingFang SC",
    ),
    "思源黑体 CN Medium": (
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "SimHei",
        "PingFang SC",
    ),
    "思源黑体 CN Bold": (
        _NOTO_SANS_SC,
        "Noto Sans CJK SC",
        "Microsoft YaHei",
        "SimHei",
        "PingFang SC",
    ),
    "霞鹜文楷": (_LXGW_WENKAI_LITE, "LXGW WenKai", "KaiTi", "Kaiti SC", "STKaiti"),
    "霞鹜文楷轻便版": (_LXGW_WENKAI_LITE, "LXGW WenKai", "KaiTi", "Kaiti SC", "STKaiti"),
    "朱雀仿宋": (_ZHUQUE_FANGSONG, "FangSong", "STFangsong", "Songti SC"),
    "Zhuque Fangsong": (_ZHUQUE_FANGSONG, "FangSong", "STFangsong", "Songti SC"),
    "得意黑": (_SMILEY_SANS, _NOTO_SANS_SC, "Noto Sans CJK SC"),
    "新細明體": ("PMingLiU", "PMingLiU-ExtB", "MingLiU-ExtB", "SimSun"),
    "細明體": ("MingLiU", "MingLiU-ExtB", "SimSun"),
    "ＭＳ 明朝": ("MS Mincho", "MS Gothic", "SimSun"),
    "ＭＳ ゴシック": ("MS Gothic", "Microsoft YaHei"),
    "游ゴシック": ("Yu Gothic", "MS Gothic", "Microsoft YaHei"),
    "游ゴシック Light": ("Yu Gothic", "MS Gothic", "Microsoft YaHei"),
}

_GENERIC_CJK_FALLBACKS: tuple[str, ...] = (
    "Songti SC",
    "STSong",
    "PingFang SC",
    "SimSun",
    "Microsoft YaHei",
    "SimHei",
    _NOTO_SERIF_SC,
    _NOTO_SANS_SC,
    _LXGW_WENKAI_LITE,
    _ZHUQUE_FANGSONG,
    "Noto Serif CJK SC",
    "Noto Sans CJK SC",
    "Heiti SC",
    "WenQuanYi Zen Hei",
    "WenQuanYi Micro Hei",
    "Source Han Serif SC",
    "Source Han Sans SC",
    "AR PL UMing CN",
    "AR PL UKai CN",
    "Droid Sans Fallback",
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
_WORKSHEET_FAMILIES: dict[str, str] = {}


def _is_cjk_family_name(family: str) -> bool:
    return any(
        "\u3040" <= ch <= "\u30ff"
        or "\u3400" <= ch <= "\u9fff"
        or "\uac00" <= ch <= "\ud7af"
        or "\uf900" <= ch <= "\ufaff"
        for ch in family
    )


# Parts of the names of Chinese faces without serifs: 黑体, 雅黑, 圆体, 等线...
_CJK_SANS_NAME_PARTS = ("黑", "圆", "圓", "等线", "等線", "sans", "gothic")


#: Narrow Office faces. What Qt puts in the place of a missing one is wider, and cuts off
#: text that fits its column in Excel (#1259); Carlito is the narrowest bundled face.
_NARROW_WORKSHEET_FACES = frozenset(
    {"tw cen mt", "tw cen mt condensed", "tw cen mt condensed extra bold", "futura lt bt"}
)


def worksheet_family(family: str) -> str:
    """``family``, or its stand-in in cells where this system does not have it.

    Excel shows a Chinese face it neither has nor knows in SimSun, not in a sans face
    (#1028). A narrow Latin face gets a narrow one.
    """
    known = _WORKSHEET_FAMILIES.get(family)
    if known is None:
        if _is_missing_narrow_face(family):
            known = "Carlito"
        else:
            known = "宋体" if _is_missing_chinese_face(family) else family
        if QGuiApplication.instance() is not None:
            _WORKSHEET_FAMILIES[family] = known
    return known


def _is_missing_narrow_face(family: str) -> bool:
    return (
        family.casefold() in _NARROW_WORKSHEET_FACES
        and QGuiApplication.instance() is not None
        and not QFontDatabase.hasFamily(family)
        and not (_EMBEDDED and embedded_family(family) is not None)
        and QFontDatabase.hasFamily("Carlito")
    )


def _is_missing_chinese_face(family: str) -> bool:
    if (
        not any("\u3400" <= ch <= "\u9fff" for ch in family)
        or family in SUBSTITUTES
        or family in _CJK_FONT_FALLBACKS
        or any(part in family.casefold() for part in _CJK_SANS_NAME_PARTS)
        or (_EMBEDDED and embedded_family(family) is not None)
        or QGuiApplication.instance() is None
        or QFontDatabase.hasFamily(family)
    ):
        return False
    # An installed face may be listed under its English name only; Qt still finds it.
    # A missing one gets what any unknown name gets.
    unknown = QFontInfo(QFont("atboffice no such face")).family()
    return QFontInfo(QFont(family)).family() == unknown


def resolve_font_family(family: str) -> str:
    """Resolve a requested font family to an installed family to avoid Qt's slow alias scan."""
    global _AVAILABLE_FONT_FAMILIES, _AVAILABLE_FONT_FAMILIES_LOWER
    cached = _FONT_FAMILY_MAP.get(family)
    if cached is not None:
        return cached
    if QGuiApplication.instance() is None:
        return family
    embedded = embedded_family(family) if _EMBEDDED else None
    if embedded is not None:
        _FONT_FAMILY_MAP[family] = embedded
        return embedded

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

    is_cjk = _is_cjk_family_name(family) or family in _CJK_FONT_FALLBACKS
    fallback_list = _installed_cjk_fallbacks(available) if is_cjk else _GENERIC_LATIN_FALLBACKS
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
            _NOTO_SANS_SC,
            _NOTO_SERIF_SC,
            "Noto Sans CJK SC",
            "Noto Serif CJK SC",
            "WenQuanYi Zen Hei",
        ),
    ),
    ("Japanese", ("Yu Gothic", "MS Gothic", "Hiragino Sans", "Noto Sans CJK JP")),
    ("Korean", ("Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans CJK KR")),
    ("Thai", ("Tahoma", "Leelawadee UI", "Thonburi", "Noto Sans Thai")),
)
# Faces for traditional Mongolian (#1266), a script Qt's font database does not know.
_MONGOLIAN_FALLBACKS: tuple[str, ...] = ("Mongolian Baiti", "Noto Sans Mongolian")
# Faces with the dingbats and geometric shapes that Symbol/Wingdings bullets map to.
_SYMBOL_FALLBACKS: tuple[str, ...] = (
    "Segoe UI Symbol",
    "Apple Symbols",
    "Noto Sans Symbols2",
    "Noto Sans Symbols",
    "DejaVu Sans",
    "Symbola",
    "Arial Unicode MS",
    # Webdings pictographs (#753) live in the emoji faces where no Symbol face has them.
    "Segoe UI Emoji",
    "Apple Color Emoji",
    "Noto Color Emoji",
    "Noto Emoji",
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
    mongolian = next((f for f in _MONGOLIAN_FALLBACKS if f in all_families), None)
    if mongolian and mongolian not in out:
        out.append(mongolian)
    for fam in _SYMBOL_FALLBACKS:
        if fam in all_families and fam not in out:
            out.append(fam)
    _glyph_fallbacks = tuple(out)
    return _glyph_fallbacks


def with_glyph_fallbacks(font: QFont) -> QFont:
    """Give ``font`` the per-script fallback faces after its own families (in place).

    Each own family is followed by its substitutes (Times New Roman -> Tinos, Courier
    New -> Liberation Mono, 宋体 -> a serif CJK face): Qt applies substitutions to a
    lone family but not to the members of a family list, so without them a missing
    Office face would fall through to the first fallback, a sans face.
    """
    own: list[str] = []
    for fam in list(font.families()) or [font.family()]:
        for name in (fam, *QFont.substitutes(fam)):
            if name not in own:
                own.append(name)
    extra = [f for f in glyph_fallback_families() if f not in own]
    if extra or len(own) > len(font.families() or [font.family()]):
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
    "fangsong",
    "仿宋",
    "kai",
    "楷",
    "wenkai",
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

_TEXT_FAMILIES_CACHE: dict[tuple[str, str], tuple[str, ...]] = {}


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


#: Font family classes of a document's font table that Word replaces with Times New Roman.
_SERIF_CLASSES = frozenset({"roman", "decorative"})
#: Casefolded family name -> design, from the font tables of the documents opened so far.
_DECLARED_DESIGNS: dict[str, str] = {}


def declare_font_classes(classes: Mapping[str, str]) -> list[str]:
    """Take note of the ``w:family`` classes a document states for its fonts (#895).

    A face that is not installed and whose name says nothing, such as Algerian, then
    falls back to a serif face when it is "roman" or "decorative". The names stay known
    for the process, until a document says otherwise. Returns the names whose stand-in changed.
    """
    changed = []
    for name, family_class in classes.items():
        key = name.casefold()
        said = key in _DECLARED_DESIGNS or any(h in key for h in ("sans", *_MONO_NAME_HINTS))
        if family_class in _SERIF_CLASSES and not said and font_design(name) != "serif":
            _DECLARED_DESIGNS[key] = "serif"
            changed.append(name)
        elif family_class not in _SERIF_CLASSES and _DECLARED_DESIGNS.pop(key, None):
            changed.append(name)  # this document knows the face better than an earlier one
    return changed


def document_font_design(family: str) -> str:
    """:func:`font_design` with what the font tables of documents said, for document text."""
    return _DECLARED_DESIGNS.get((family or "").casefold()) or font_design(family)


def document_font_families(family: str) -> list[str]:
    """:func:`text_font_families` with what the font tables of documents said."""
    return text_font_families(family, document_font_design(family))


def text_font_families(family: str, design: str | None = None) -> list[str]:
    """``family`` followed by installed stand-ins of the same design and script fallbacks.

    Used as a text format's family list so a face that isn't installed falls back to a
    face of the same kind (Courier New to a monospace face, Calibri to Carlito) instead of
    the platform default, and characters it lacks still find a face with the script.
    ``design`` left out is read from the name.
    """
    design = design or font_design(family)
    cached = _TEXT_FAMILIES_CACHE.get((family, design))
    if cached is not None:
        return list(cached)
    out = [family] if family else []
    has_app = QGuiApplication.instance() is not None
    if has_app and family:
        available = set(scan_system_fonts()) | _BUNDLED_FAMILIES
        candidates = [
            *SUBSTITUTES.get(family, ()),
            *_CJK_FONT_FALLBACKS.get(family, ()),
            *_DESIGN_FALLBACKS[design],
        ]
        embedded = embedded_family(family) if _EMBEDDED else None
        if embedded is not None:
            available.add(embedded)
            candidates.insert(0, embedded)
        elif family not in available:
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
        _TEXT_FAMILIES_CACHE[(family, design)] = tuple(out)
    return out


#: Sans faces that PowerPoint 2010 shows in Courier New where they are not installed (#863).
_COURIER_STAND_IN = ("poppins",)
#: Sans faces it shows in Arial, not the narrower Calibri or Carlito (#915).
_ARIAL_STAND_IN = ("tw cen mt", "arial black")


def slide_font_families(family: str) -> list[str]:
    """:func:`text_font_families` with the stand-ins PowerPoint picks, for slide text."""
    out = text_font_families(family)
    if QGuiApplication.instance() is None or embedded_family(family) is not None:
        return out
    name = family.casefold()
    stand_in = (
        "Courier New"
        if name.startswith(_COURIER_STAND_IN)
        else "Arial"
        if name.startswith(_ARIAL_STAND_IN)
        else None
    )
    if stand_in is None:
        return out
    # Ahead of every other stand-in, also of one that is in the list already (#952).
    first = [f for f in text_font_families(stand_in)[:2] if f not in out[:1]]
    return [*out[:1], *first, *(f for f in out[1:] if f not in first)]


# Display faces whose characters fill much less of the em square than the text face that
# stands in for them: how large to draw the stand-in, so that lettering placed character
# by character does not collide. Measured on PowerPoint's own rendering of the face.
_STAND_IN_SCALE: dict[str, float] = {
    "胡晓波骚包体": 0.72,
}


def stand_in_scale(family: str | None) -> float:
    """Size factor for the face drawn in place of ``family``; 1.0 when it is installed."""
    scale = _STAND_IN_SCALE.get(family or "", 1.0)
    if scale == 1.0 or QGuiApplication.instance() is None or embedded_family(family or ""):
        return 1.0
    return 1.0 if family in set(scan_system_fonts()) | _BUNDLED_FAMILIES else scale


#: How much wider than bold Arial, in percent, black faces of the same height are.
_STAND_IN_STRETCH: dict[str, int] = {"arial black": 113}
#: Faces with the widths of Arial.
_ARIAL_WIDTHS = frozenset({"Arial", "Arimo", "Liberation Sans", "Helvetica"})


def stand_in_stretch(family: str | None) -> int:
    """Width in percent for the face drawn in place of ``family``; 100 when it is installed."""
    stretch = _STAND_IN_STRETCH.get((family or "").casefold(), 100)
    if stretch == 100 or QGuiApplication.instance() is None or embedded_family(family or ""):
        return 100
    available = {name.casefold() for name in scan_system_fonts()}
    if (family or "").casefold() in available:
        return 100
    return stretch if _ARIAL_WIDTHS.intersection(slide_font_families(family or "")[1:2]) else 100


_GLYPH_CACHE: dict[tuple[str, int], bool] = {}


def can_draw_char(ch: str, family: str) -> bool:
    """True when ``family`` or one of its installed stand-ins has a glyph for ``ch``.

    Without a QGuiApplication nothing can be checked, so the answer is True.
    """
    if not ch or QGuiApplication.instance() is None:
        return True
    key = (family, ord(ch[0]))
    cached = _GLYPH_CACHE.get(key)
    if cached is not None:
        return cached
    found = False
    for fam in text_font_families(family):
        try:
            if QFontMetricsF(QFont(fam)).inFontUcs4(ord(ch[0])):
                found = True
                break
        except Exception:
            logger.exception("Could not check %r for U+%04X", fam, ord(ch[0]))
    _GLYPH_CACHE[key] = found
    return found


def font_style_hint(family: str, design: str | None = None) -> QFont.StyleHint:
    """The QFont style hint matching ``family``'s design (see :func:`font_design`)."""
    design = design or font_design(family)
    if design == "mono":
        return QFont.StyleHint.TypeWriter
    if design == "serif":
        return QFont.StyleHint.Serif
    return QFont.StyleHint.SansSerif
