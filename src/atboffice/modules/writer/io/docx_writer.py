# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""ECMA-376 WordprocessingML writer for DOCX and DOCM files."""

from __future__ import annotations

import copy
import io
import json
import logging
from dataclasses import fields, replace
from functools import lru_cache
from operator import attrgetter
from pathlib import Path
from typing import Any

from atboffice.modules.writer.io.comment_marks import LIFT, lift_comment_marks
from atboffice.modules.writer.io.docx_reader import (
    _CELL_BORDER_SIDES,
    ASIAN_TYPOGRAPHY_TAGS,
    THEME_FONT_SLOTS,
    comments_signature,
    normalize_strict_namespaces,
    parse_doc_grid,
)
from atboffice.modules.writer.io.drawing_patch import (
    NS_WP14,
    luminance_element,
    patch_drawing_geometry,
)
from atboffice.modules.writer.io.markup_compat import apply_ignorable, read_ignorable, story_element
from atboffice.modules.writer.io.move_marks import finish_moves
from atboffice.modules.writer.io.object_parts import (
    CT_THEME,
    build_group,
    build_object,
    is_new_object,
    picture_was_changed,
    relink_picture,
    sync_theme_rel,
    theme_part,
)
from atboffice.modules.writer.io.sources_part import sync_sources_rel, write_sources
from atboffice.modules.writer.io.text_link_xml import patch_text_link, write_text_link
from atboffice.modules.writer.models.asian_layout import EqItem
from atboffice.modules.writer.models.document import (
    BookmarkEndItem,
    BookmarkStartItem,
    BreakItem,
    CommentRangeEnd,
    CommentRangeStart,
    CommentRefItem,
    Document,
    FieldBeginItem,
    FieldEndItem,
    FieldSeparateItem,
    MoveRangeItem,
    NoteRefItem,
    Paragraph,
    PermissionMarkItem,
    RubyItem,
    RunItem,
    SdtEndItem,
    SdtStartItem,
    Story,
    SymbolItem,
    TabItem,
    Table,
    TextItem,
    sections,
)
from atboffice.modules.writer.models.drawing import (
    ChartItem,
    DrawingObject,
    PictureItem,
    ShapeItem,
    WrapMode,
    WrapSide,
)
from atboffice.modules.writer.models.merge_rules import NESTED_RE, has_nested_field
from atboffice.modules.writer.models.omml import OfficeMathItem, serialize_omml
from atboffice.modules.writer.models.picture_style import color_mode
from atboffice.modules.writer.models.properties import (
    DocGridProperties,
    ParagraphProperties,
    RunProperties,
    SectionProperties,
    TableProperties,
    pt_to_dxa,
)
from atboffice.modules.writer.models.protection import PROTECTION
from atboffice.modules.writer.models.styles import (
    Style,
    builtin_styles,
    resolve_p_props_readonly,
)
from atboffice.modules.writer.models.table_look import look_attrs
from atboffice.modules.writer.models.text_effects import W14_ORDER
from atboffice.modules.writer.models.text_links import saved_links
from atboffice.utils.gc_pause import paused_gc
from atboffice.vfs import etree as ET
from atboffice.vfs.opc import (
    NS_RELATIONSHIPS,
    PackageWriter,
    Relationship,
    SourcePackage,
    get_rels_path,
    resolve_part_uri,
)
from atboffice.vfs.order import enforce_schema_order
from atboffice.vfs.strict_ooxml import percentages_to_strict, restore_strict, to_strict
from atboffice.vfs.xml_tree import serialize_xml

logger = logging.getLogger(__name__)

# Standard Namespaces
NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
NS_WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
NS_XML = "http://www.w3.org/XML/1998/namespace"
NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
NS_W14 = "http://schemas.microsoft.com/office/word/2010/wordml"

CT_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
CT_DOCM = "application/vnd.ms-word.document.macroEnabled.main+xml"
CT_DOTX = "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml"
CT_DOTM = "application/vnd.ms-word.template.macroEnabledTemplate.main+xml"
#: Main document content type for each package format.
MAIN_CONTENT_TYPES = {"docm": CT_DOCM, "dotx": CT_DOTX, "dotm": CT_DOTM}
#: Package format a target extension asks for (.docx keeps what the source was).
_EXT_FORMATS = {".docm": "docm", ".dotx": "dotx", ".dotm": "dotm"}
CT_STYLES = "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"
CT_SETTINGS = "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"
CT_FONTS = "application/vnd.openxmlformats-officedocument.wordprocessingml.fontTable+xml"
CT_HEADER = "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"
CT_FOOTER = "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"
CT_COMMENTS = "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
CT_FOOTNOTES = "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"
CT_ENDNOTES = "application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml"
CT_NUMBERING = "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"
CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
CT_XML = "application/xml"

REL_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
REL_STYLES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"
REL_SETTINGS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings"
REL_FONTS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable"
REL_HEADER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"
REL_FOOTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer"
REL_HYPERLINK = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
REL_COMMENTS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
REL_COMMENTS_EXT = "http://schemas.microsoft.com/office/2011/relationships/commentsExtended"
REL_FOOTNOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes"
REL_ENDNOTES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes"
REL_NUMBERING = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering"
REL_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"


def _set_effect_extent(eff: ET.Element, item: Any) -> None:
    """Write ``wp:effectExtent``: the stored extent, widened to cover a rotation (#567)."""
    from atboffice.modules.writer.layout.wrap import wrap_pad

    left, top, right, bottom = wrap_pad(item)
    eff.set("l", _pt_to_emu(left))
    eff.set("t", _pt_to_emu(top))
    eff.set("r", _pt_to_emu(right))
    eff.set("b", _pt_to_emu(bottom))


_IMAGE_MIME_TYPES: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "webp": "image/webp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "emf": "image/x-emf",
    "wmf": "image/x-wmf",
}

# Register standard prefixes with ElementTree
ET.register_namespace("w", NS_W)
ET.register_namespace("r", NS_R)
ET.register_namespace("m", NS_M)
ET.register_namespace("wp", NS_WP)
ET.register_namespace("a", NS_A)
ET.register_namespace("pic", NS_PIC)
ET.register_namespace("wps", NS_WPS)
ET.register_namespace("wpg", "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup")
ET.register_namespace("mc", NS_MC)
ET.register_namespace("v", "urn:schemas-microsoft-com:vml")
ET.register_namespace("o", "urn:schemas-microsoft-com:office:office")
ET.register_namespace("w10", "urn:schemas-microsoft-com:office:word")
ET.register_namespace("w14", NS_W14)
ET.register_namespace("w15", "http://schemas.microsoft.com/office/word/2012/wordml")


def _is_header_kind(kind: str | None) -> bool:
    """True for a header story; the editor names it ``hdr`` and the reader ``header``."""
    return kind in ("header", "hdr")


def _xml_num_id(num_id: object) -> str:
    """``w:numId`` as Word reads it: a decimal number, ``0`` meaning no list.

    The built-in List Bullet and List Number styles carry the placeholder ids
    ``__bul``/``__num``, which no numbering definition backs (Quire shows no label
    for them). Written as is they make ``styles.xml`` invalid and Word refuses the
    file (#752), so they are saved as ``0``, which Word also shows without a label.
    """
    text = str(num_id).strip()
    return text if text.isdigit() else "0"


def _repair_num_ids(xml: bytes) -> bytes:
    """``xml`` with every non-numeric ``w:numId`` saved as ``0`` (see :func:`_xml_num_id`).

    Files an earlier Quire saved carry ``__bul``/``__num`` in ``styles.xml``; the part is
    otherwise copied untouched, so this repairs them on the next save. Returns ``xml``
    itself when there is nothing to repair.
    """
    if b"numId" not in xml or b'"__' not in xml:
        return xml
    root = ET.fromstring(xml)
    changed = False
    for el in root.iter(_w("numId")):
        val = el.get(_w("val"))
        if val is not None and _xml_num_id(val) != val:
            el.set(_w("val"), "0")
            changed = True
    return serialize_xml(root, standalone=True) if changed else xml


def _hf_reference_kinds(doc: Document) -> dict[str, str]:
    """``{story id: "hdr" | "ftr"}`` from the sections that reference each story.

    How a section references a story decides whether it is saved as ``<w:hdr>`` or
    ``<w:ftr>``: a ``headerReference`` whose relationship targets a footer part makes
    Word refuse the file (#752).
    """
    kinds: dict[str, str] = {}
    for entry in sections(doc):
        refs = getattr(entry["sect"], "refs", None) or {}
        for kind in ("hdr", "ftr"):
            for rid in (refs.get(kind) or {}).values():
                kinds.setdefault(rid, kind)
    return kinds


# What ``_build_r_pr`` reads. The other fields are written around the run.
_R_PR_VALUES = attrgetter(
    *(f.name for f in fields(RunProperties) if f.name not in ("link", "ins", "del_rev"))
)


_DEFAULT_CELL_MAR = TableProperties().cell_mar


@lru_cache(maxsize=2048)
def _w(tag: str) -> str:
    """Helper to return Clark notation for WordprocessingML tag."""
    return f"{{{NS_W}}}{tag}"


def _r(tag: str) -> str:
    """Helper to return Clark notation for Relationship tag."""
    return f"{{{NS_R}}}{tag}"


def _wp(tag: str) -> str:
    """Helper to return Clark notation for WordprocessingDrawing tag."""
    return f"{{{NS_WP}}}{tag}"


def _a(tag: str) -> str:
    """Helper to return Clark notation for DrawingML main tag."""
    return f"{{{NS_A}}}{tag}"


def _pic(tag: str) -> str:
    """Helper to return Clark notation for DrawingML picture tag."""
    return f"{{{NS_PIC}}}{tag}"


def _wps(tag: str) -> str:
    """Helper to return Clark notation for WordprocessingShape tag."""
    return f"{{{NS_WPS}}}{tag}"


def _pt_to_emu(pt: float) -> str:
    """Convert points to EMU integer string (1 pt = 12700 EMU)."""
    return str(int(round(float(pt) * 12700)))


def _border_effects(border: Any) -> tuple[str, ...]:
    """The effect attributes that are on for a border: ``shadow`` and ``frame`` (#1047)."""
    return tuple(name for name in ("shadow", "frame") if getattr(border, name, False))


def _set_border_effects(elem: ET.Element, border: Any) -> None:
    for name in _border_effects(border):
        elem.set(_w(name), "1")


def _clean_hex(color_val: str | None) -> str | None:
    """Convert '#RRGGBB' to 'RRGGBB' or preserve 'auto'."""
    if not color_val or color_val.lower() == "auto":
        return "auto" if color_val else None
    return color_val.lstrip("#").upper()


# CT_Settings child order (ECMA-376 Part 1, 17.15.1.78), up to the elements written here.
_SETTINGS_ORDER = (
    "writeProtection",
    "view",
    "zoom",
    "removePersonalInformation",
    "removeDateAndTime",
    "doNotDisplayPageBoundaries",
    "displayBackgroundShape",
    "printPostScriptOverText",
    "printFractionalCharacterWidth",
    "printFormsData",
    "embedTrueTypeFonts",
    "embedSystemFonts",
    "saveSubsetFonts",
    "saveFormsData",
    "mirrorMargins",
    "alignBordersAndEdges",
    "bordersDoNotSurroundHeader",
    "bordersDoNotSurroundFooter",
    "gutterAtTop",
    "hideSpellingErrors",
    "hideGrammaticalErrors",
    "activeWritingStyle",
    "proofState",
    "formsDesign",
    "attachedTemplate",
    "linkStyles",
    "stylePaneFormatFilter",
    "stylePaneSortMethod",
    "documentType",
    "mailMerge",
    "revisionView",
    "trackRevisions",
    "doNotTrackMoves",
    "doNotTrackFormatting",
    "documentProtection",
    "autoFormatOverride",
    "styleLockTheme",
    "styleLockQFSet",
    "defaultTabStop",
    "autoHyphenation",
    "consecutiveHyphenLimit",
    "hyphenationZone",
    "doNotHyphenateCaps",
    "showEnvelope",
    "summaryLength",
    "clickAndTypeStyle",
    "defaultTableStyle",
    "evenAndOddHeaders",
)
# Page Setup toggles kept in settings.xml (#579).
_ON_OFF_SETTINGS = (
    "mirrorMargins",
    "gutterAtTop",
    "evenAndOddHeaders",
    "displayBackgroundShape",
)


def _set_on_off_setting(root: ET.Element, name: str, on: bool) -> None:
    """Add or remove an ST_OnOff settings element, keeping CT_Settings order."""
    existing = root.find(_w(name))
    if not on:
        if existing is not None:
            root.remove(existing)
        return
    if existing is not None:
        existing.attrib.pop(_w("val"), None)
        return
    rank = _SETTINGS_ORDER.index(name)
    el = ET.Element(_w(name))
    for i, child in enumerate(root):
        local = ET.QName(child).localname if isinstance(child.tag, str) else ""
        if local not in _SETTINGS_ORDER[: rank + 1]:
            root.insert(i, el)
            return
    root.append(el)


def _same_change(a: Any, b: Any) -> bool:
    """True for one tracked change; moved text next to an insertion is another."""
    return bool(a == b and getattr(a, "move", False) == getattr(b, "move", False))


class DocxWriter:
    """Serializes Quire Document into ECMA-376 compliant DOCX or DOCM packages."""

    def __init__(self, doc: Document) -> None:
        # w:ins / w:del ids must be unique in the package; edits made with Track Changes
        # share one stamp per author and minute, so every element gets its own id (#518).
        self._rev_seq = 0
        self.doc = doc
        # Linked text boxes: id(box) -> (chain id, place in it) (#897).
        self._text_links = saved_links(doc)
        self.doc_format = getattr(doc, "_doc_format", "docx")
        self.source_pkg: SourcePackage | None = getattr(doc, "_source_pkg", None)
        self.rels: list[Relationship] = []
        self._next_r_id = 1
        self._main_path: str = doc.keep.get("main_part") or "word/document.xml"
        self._added_media: dict[str, tuple[bytes, str]] = {}
        self.sources_part: str | None = None  # set when the sources have to be written
        self._next_drawing_id = 1
        self._used_drawing_ids: set[int] = set()
        self._built_r_pr: dict[tuple[Any, ...], ET.Element] = {}
        self._built_tc_borders: dict[tuple[Any, ...], ET.Element] = {}

    def _gen_r_id(self) -> str:
        r_id = f"rId{self._next_r_id}"
        self._next_r_id += 1
        return r_id

    def _alloc_drawing_id(self, preferred: int = 0) -> int:
        if preferred and preferred > 0 and preferred not in self._used_drawing_ids:
            self._used_drawing_ids.add(preferred)
            return preferred
        while self._next_drawing_id in self._used_drawing_ids:
            self._next_drawing_id += 1
        did = self._next_drawing_id
        self._used_drawing_ids.add(did)
        self._next_drawing_id += 1
        return did

    def _comments_part_path(self) -> str:
        return self.doc.keep.get("comments_part") or resolve_part_uri(
            self._main_path, "comments.xml"
        )

    def _are_comments_unchanged(self) -> bool:
        if self.source_pkg is None or "comments_snapshot" not in self.doc.keep:
            return False
        comments_part = self._comments_part_path()
        if not self.source_pkg.has_part(comments_part):
            return False
        return comments_signature(self.doc.comments) == self.doc.keep["comments_snapshot"]

    @paused_gc()
    def write(self, target: str | Path | io.BytesIO | None = None) -> bytes:
        """Serialize Document and write to file path, BytesIO, or return bytes."""
        if isinstance(target, (str, Path)):
            # Saving as a template or macro-enabled file sets its main content type
            # (#755); vbaProject.bin and other untouched parts are carried as they are.
            wanted = _EXT_FORMATS.get(Path(target).suffix.lower())
            if wanted is not None:
                self.doc_format = wanted
        if self.source_pkg is not None:
            data = self._write_incremental()
        else:
            data = self._write_new()

        if target is not None:
            if isinstance(target, (str, Path)):
                Path(target).write_bytes(data)
            elif hasattr(target, "write"):
                target.write(data)
        return data

    def _write_incremental(self) -> bytes:
        """Losslessly update existing package carrying untouched parts byte-for-byte."""
        assert self.source_pkg is not None
        writer = PackageWriter(self.source_pkg)

        # Build document and relationships
        doc_xml, doc_rels, hf_id_map = self._build_document_and_rels()

        main_path = self._main_path
        main_rels_path = get_rels_path(main_path)

        ct = MAIN_CONTENT_TYPES.get(self.doc_format, CT_DOCX)
        writer.replace_part(main_path, doc_xml, ct)
        writer.replace_part(main_rels_path, doc_rels, CT_RELS)

        # Write headers/footers if present in doc.hf
        for old_id, story in self.doc.hf.items():
            new_id = hf_id_map.get(old_id)
            rel = next((r for r in self.rels if r.id == new_id), None)
            if rel:
                part_path = resolve_part_uri(main_path, rel.target)
                hf_xml = self._build_hf_part(writer, story, part_path, rel.type == REL_HEADER)
                part_ct = CT_HEADER if rel.type == REL_HEADER else CT_FOOTER
                if self.source_pkg.has_part(part_path):
                    writer.replace_part(part_path, hf_xml, part_ct)
                else:
                    writer.add_part(part_path, hf_xml, part_ct)

        # styles.xml: edit the original in place; carried untouched when unchanged.
        styles_path = self.doc.keep.get("styles_part") or resolve_part_uri(main_path, "styles.xml")
        if self.source_pkg.has_part(styles_path) and "styles_snapshot" in self.doc.keep:
            original = self.source_pkg.read_part(styles_path)
            styles_xml = _repair_num_ids(self._patch_styles_xml(original))
            if styles_xml is not original:
                writer.replace_part(styles_path, styles_xml, CT_STYLES)
        else:
            writer.replace_part(styles_path, self._build_styles_xml(), CT_STYLES)

        theme = theme_part(self)
        if theme is not None:
            if self.source_pkg.has_part(theme[0]):
                writer.replace_part(*theme, CT_THEME)
            else:
                writer.add_part(*theme, CT_THEME)

        write_sources(self, writer)

        # Added media parts (newly inserted pictures without raw_xml)
        for part_path, (media_bytes, media_ct) in self._added_media.items():
            writer.add_part(part_path, media_bytes, media_ct)

        # footnotes.xml / endnotes.xml / numbering.xml when present
        self._write_notes_and_numbering_parts(writer, incremental=True)

        # settings.xml: update in place when watermark/autoHyphenation is set
        settings_path = self.doc.keep.get("settings_part") or resolve_part_uri(
            main_path, "settings.xml"
        )
        if self._needs_settings_sync():
            if self.source_pkg.has_part(settings_path):
                patched = self._patch_settings_xml(self.source_pkg.read_part(settings_path))
                writer.replace_part(settings_path, patched, CT_SETTINGS)
            else:
                writer.add_part(settings_path, self._build_settings_xml(), CT_SETTINGS)

        # comments.xml: preserve byte-for-byte when unchanged, update/add/delete otherwise.
        comments_part = self._comments_part_path()
        if not self._are_comments_unchanged():
            if self.doc.comments:
                cm_rel = next((r for r in self.rels if r.type == REL_COMMENTS), None)
                target_cm = resolve_part_uri(main_path, cm_rel.target) if cm_rel else comments_part
                comments_xml = self._build_comments_xml(target_cm)
                if self.source_pkg.has_part(target_cm):
                    writer.replace_part(target_cm, comments_xml, CT_COMMENTS)
                else:
                    writer.add_part(target_cm, comments_xml, CT_COMMENTS)
            else:
                if self.source_pkg.has_part(comments_part):
                    writer.delete_part(comments_part)
                for r in self.source_pkg.get_relationships(main_path):
                    if r.type == REL_COMMENTS_EXT:
                        ext_part = resolve_part_uri(main_path, r.target)
                        if self.source_pkg.has_part(ext_part):
                            writer.delete_part(ext_part)
                default_ext = resolve_part_uri(main_path, "commentsExtended.xml")
                if self.source_pkg.has_part(default_ext):
                    writer.delete_part(default_ext)

        original = self.source_pkg.strict_original
        if original is not None:
            restore_strict(writer, original, self.source_pkg, percentages=True)
            # A body an earlier version left Transitional is made Strict like the rest (#1319).
            body = to_strict(percentages_to_strict(writer.read_part(main_path)))
            writer.set_content(main_path, body)
        return writer.to_bytes()

    def _write_new(self) -> bytes:
        """Create a fresh OPC package according to ECMA-376."""
        writer = PackageWriter()

        # Build document and relationships
        doc_xml, doc_rels, hf_id_map = self._build_document_and_rels()

        main_ct = MAIN_CONTENT_TYPES.get(self.doc_format, CT_DOCX)
        writer.add_part("word/document.xml", doc_xml, main_ct)
        writer.add_part("word/_rels/document.xml.rels", doc_rels, CT_RELS)

        # Add headers / footers
        for old_id, story in self.doc.hf.items():
            new_id = hf_id_map.get(old_id)
            rel = next((r for r in self.rels if r.id == new_id), None)
            if rel:
                part_path = resolve_part_uri("word/document.xml", rel.target)
                hf_xml = self._build_hf_part(writer, story, part_path, rel.type == REL_HEADER)
                part_ct = CT_HEADER if rel.type == REL_HEADER else CT_FOOTER
                writer.add_part(part_path, hf_xml, part_ct)

        theme = theme_part(self)
        if theme is not None:
            writer.add_part(*theme, CT_THEME)

        write_sources(self, writer)

        # Added media parts
        for part_path, (media_bytes, media_ct) in self._added_media.items():
            writer.add_part(part_path, media_bytes, media_ct)

        # Comments, footnotes, endnotes, numbering parts when present
        if self.doc.comments:
            writer.add_part(
                "word/comments.xml", self._build_comments_xml("word/comments.xml"), CT_COMMENTS
            )
        self._write_notes_and_numbering_parts(writer, incremental=False)

        # Add styles, settings, fontTable
        writer.add_part("word/styles.xml", self._build_styles_xml(), CT_STYLES)
        writer.add_part("word/settings.xml", self._build_settings_xml(), CT_SETTINGS)
        writer.add_part("word/fontTable.xml", self._build_fonts_xml(), CT_FONTS)

        # Add root _rels/.rels
        root_rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            f'  <Relationship Id="rId1" Type="{REL_DOC}" Target="word/document.xml"/>\n'
            "</Relationships>"
        ).encode()
        writer.add_part("_rels/.rels", root_rels_xml, CT_RELS)

        return writer.to_bytes()

    def _sync_comments_rels(self) -> None:
        """Ensure document relationships match current ``doc.comments`` state."""
        if self._are_comments_unchanged():
            return
        if self.doc.comments:
            if not any(r.type == REL_COMMENTS for r in self.rels):
                self.rels.append(
                    Relationship(id=self._gen_r_id(), type=REL_COMMENTS, target="comments.xml")
                )
        else:
            self.rels = [r for r in self.rels if r.type not in (REL_COMMENTS, REL_COMMENTS_EXT)]

    def _hyperlink_rel_id(self, url: str) -> str:
        """The id of an external hyperlink relationship to ``url``, added when missing.

        Reusing the relationship the source package (or an earlier link) already has
        keeps every save from adding another copy of each link's relationship (#752).
        """
        for rel in self.rels:
            if (
                rel.type == REL_HYPERLINK
                and rel.target == url
                and (rel.target_mode or "").lower() == "external"
            ):
                return rel.id
        r_id = self._gen_r_id()
        self.rels.append(
            Relationship(id=r_id, type=REL_HYPERLINK, target=url, target_mode="External")
        )
        return r_id

    def _build_document_and_rels(self) -> tuple[bytes, bytes, dict[str, str]]:
        """Build <w:document> XML and word/_rels/document.xml.rels XML."""
        self.rels = []
        self._added_media = {}
        self._next_drawing_id = 1
        self._used_drawing_ids = set()
        existing_styles_id = None
        existing_settings_id = None
        existing_fonts_id = None

        existing_hf_rels: dict[str, Relationship] = {}
        if self.source_pkg is not None:
            standard: set[tuple[str, str]] = set()
            for r in self.source_pkg.get_relationships(self._main_path):
                if r.type in (REL_STYLES, REL_SETTINGS, REL_FONTS):
                    # Earlier versions related these parts of a Strict file twice (#1319).
                    if (r.type, r.target) in standard:
                        continue
                    standard.add((r.type, r.target))
                if r.type == REL_STYLES:
                    existing_styles_id = r.id
                elif r.type == REL_SETTINGS:
                    existing_settings_id = r.id
                elif r.type == REL_FONTS:
                    existing_fonts_id = r.id
                elif r.type in (REL_HEADER, REL_FOOTER):
                    existing_hf_rels[r.id] = r
                    continue
                self.rels.append(r)

        max_id = 0
        for r in self.rels:
            if r.id.startswith("rId") and r.id[3:].isdigit():
                max_id = max(max_id, int(r.id[3:]))
        for r_id in existing_hf_rels:
            if r_id.startswith("rId") and r_id[3:].isdigit():
                max_id = max(max_id, int(r_id[3:]))
        self._next_r_id = max_id + 1

        # Add or preserve standard relationships
        if existing_styles_id:
            r_styles = existing_styles_id
        else:
            r_styles = self._gen_r_id()
            self.rels.append(Relationship(id=r_styles, type=REL_STYLES, target="styles.xml"))

        if not existing_settings_id:
            r_settings = self._gen_r_id()
            self.rels.append(Relationship(id=r_settings, type=REL_SETTINGS, target="settings.xml"))

        if not existing_fonts_id:
            r_fonts = self._gen_r_id()
            self.rels.append(Relationship(id=r_fonts, type=REL_FONTS, target="fontTable.xml"))

        # Map header/footer relationships (preserve original targets and IDs if present in
        # source_pkg)
        hf_id_map: dict[str, str] = {}
        hdr_idx = 1
        ftr_idx = 1
        used_targets = {r.target for r in existing_hf_rels.values()}

        def is_taken(target: str) -> bool:
            if target in used_targets:
                return True
            part = resolve_part_uri(self._main_path, target)  # a target can be absolute too
            return self.source_pkg is not None and self.source_pkg.has_part(part)

        ref_kinds = _hf_reference_kinds(self.doc)
        for old_id, story in self.doc.hf.items():
            is_hdr = ref_kinds.get(old_id, "hdr" if _is_header_kind(story.kind) else "ftr") == "hdr"
            rel_type = REL_HEADER if is_hdr else REL_FOOTER
            if old_id in existing_hf_rels:
                orig_rel = existing_hf_rels[old_id]
                new_id = orig_rel.id
                target_name = orig_rel.target
            else:
                new_id = self._gen_r_id()
                if is_hdr:
                    while is_taken(f"header{hdr_idx}.xml"):
                        hdr_idx += 1
                    target_name = f"header{hdr_idx}.xml"
                    used_targets.add(target_name)
                    hdr_idx += 1
                else:
                    while is_taken(f"footer{ftr_idx}.xml"):
                        ftr_idx += 1
                    target_name = f"footer{ftr_idx}.xml"
                    used_targets.add(target_name)
                    ftr_idx += 1
            self.rels.append(Relationship(id=new_id, type=rel_type, target=target_name))
            hf_id_map[old_id] = new_id

        # Build Document XML
        root = self._story_root("document", self._main_path)
        conformance = self.doc.keep.get("conformance")
        if conformance and self.source_pkg is not None and self.source_pkg.strict_original:
            root.set(_w("conformance"), conformance)

        # Serialize document background if preserved
        bg_info = self.doc.keep.get("background")
        if bg_info and self.doc.background != bg_info.get("fill"):
            bg_info = None  # Page Color replaced or removed the source's background (#871)
        if bg_info is None and getattr(self.doc.background, "kind", "") == "solid":
            color = _clean_hex(self.doc.background.color)
            if color:
                ET.SubElement(root, _w("background")).set(_w("color"), color)
        if bg_info:
            raw_xml = bg_info.get("raw_xml")
            if raw_xml:
                try:
                    norm_raw = normalize_strict_namespaces(raw_xml) or raw_xml
                    bg_el = ET.fromstring(norm_raw)
                    root.append(bg_el)
                except Exception:
                    bg_el = ET.SubElement(root, _w("background"))
                    for k, v in bg_info.get("attrib", {}).items():
                        bg_el.set(k if k.startswith("{") else _w(k), v)
            else:
                bg_el = ET.SubElement(root, _w("background"))
                for k, v in bg_info.get("attrib", {}).items():
                    bg_el.set(k if k.startswith("{") else _w(k), v)

        body = ET.SubElement(root, _w("body"))

        # Serialize main story blocks with block SDT wrapping
        self._serialize_block_sequence(body, self.doc.main.blocks, hf_id_map)
        if self.doc.main.blocks and isinstance(self.doc.main.blocks[-1], Table):
            ET.SubElement(body, _w("p"))  # Word needs a paragraph after the last table

        # Trailing section properties
        sect_elem = self._serialize_sect_pr(self.doc.sect, hf_id_map)
        body.append(sect_elem)

        doc_xml = self._story_xml(root, self._main_path)

        self._sync_comments_rels()
        self._sync_notes_and_numbering_rels()
        sync_theme_rel(self)
        sync_sources_rel(self)

        rels_xml = self._build_rels_xml(self.rels)
        return doc_xml, rels_xml, hf_id_map

    @staticmethod
    def _build_rels_xml(rels: list[Relationship]) -> bytes:
        """Serialize the relationships of a part."""
        # Word wants the namespace to be the default one, without a prefix (#1319).
        rels_elem = ET.Element(
            f"{{{NS_RELATIONSHIPS}}}Relationships", nsmap={None: NS_RELATIONSHIPS}
        )
        for r in rels:
            r_elem = ET.SubElement(rels_elem, f"{{{NS_RELATIONSHIPS}}}Relationship")
            r_elem.set("Id", r.id)
            r_elem.set("Type", r.type)
            r_elem.set("Target", r.target)
            if r.target_mode != "Internal":
                r_elem.set("TargetMode", r.target_mode)

        return serialize_xml(rels_elem, standalone=True)

    def _serialize_block_sequence(
        self,
        container: ET.Element,
        blocks: list[Paragraph | Table],
        hf_id_map: dict[str, str] | None = None,
    ) -> None:
        """Serialize a sequence of Paragraph/Table blocks with stack-based SDT wrapping."""
        # Stack entries: (sdt_elem, current_content_elem, control_dict)
        stack: list[tuple[ET.Element | None, ET.Element, dict[str, Any] | None]] = [
            (None, container, None)
        ]

        for block in blocks:
            pr = block.p_pr if isinstance(block, Paragraph) else block.tbl_pr
            for ctrl in getattr(pr, "sdts", []):
                shell_xml = ctrl.get("shell_xml")
                if shell_xml:
                    try:
                        sdt_elem = ET.fromstring(shell_xml)
                        sc = sdt_elem.find(f"{{{NS_W}}}sdtContent")
                        if sc is None:
                            sc = ET.SubElement(sdt_elem, _w("sdtContent"))
                        stack.append((sdt_elem, sc, ctrl))
                    except Exception:
                        logger.debug(
                            "Stored content control XML is malformed; writing content only",
                            exc_info=True,
                        )

            _, curr_content, _ = stack[-1]

            if isinstance(block, Table):
                tbl_elem = self._serialize_table(block, hf_id_map)
                curr_content.append(tbl_elem)
            else:
                p_elem = self._serialize_paragraph(block, hf_id_map)
                curr_content.append(p_elem)

            for key in getattr(pr, "sdte", []):
                if len(stack) > 1 and stack[-1][2] and stack[-1][2].get("key") == key:
                    finished_sdt, _, _ = stack.pop()
                    if finished_sdt is not None:
                        stack[-1][1].append(finished_sdt)

        while len(stack) > 1:
            finished_sdt, _, _ = stack.pop()
            if finished_sdt is not None:
                stack[-1][1].append(finished_sdt)

        if container.tag != _w("tc"):  # a cell's marks may belong outside its table
            lift_comment_marks(container)

    def _serialize_paragraph(
        self, p: Paragraph, hf_id_map: dict[str, str] | None = None
    ) -> ET.Element:
        """Serialize a Paragraph into <w:p> with schema-ordered properties."""
        p_elem = ET.Element(_w("p"))

        # Paragraph Properties
        p_pr_elem = ET.Element(_w("pPr"))
        self._populate_p_pr(p_pr_elem, p.p_pr, p)

        if p.sect is not None:
            sect_elem = self._serialize_sect_pr(p.sect, hf_id_map)
            p_pr_elem.append(sect_elem)

        # Enforce strict schema ordering on pPr
        if len(p_pr_elem) > 0:
            enforce_schema_order(p_pr_elem, "wordprocessingml_ppr", skip_ordered=True)
            p_elem.append(p_pr_elem)

        # Runs & Inline Items
        self._serialize_runs_sequence(p_elem, p.runs)

        return p_elem

    def _is_right_to_left(self, p_pr: ParagraphProperties, p: Paragraph | None) -> bool:
        """The direction set in ``p_pr``, or else in the style of its paragraph ``p`` (#1107)."""
        if p_pr.bidi is None and p is not None and p_pr is p.p_pr:
            return bool(resolve_p_props_readonly(self.doc, p).bidi)
        return bool(p_pr.bidi)

    def _populate_p_pr(
        self, p_pr_elem: ET.Element, p_pr: ParagraphProperties, p: Paragraph | None = None
    ) -> None:
        """Add child elements to <w:pPr>."""
        if p_pr.style and p_pr.style != "Normal":
            p_style = ET.SubElement(p_pr_elem, _w("pStyle"))
            p_style.set(_w("val"), p_pr.style)

        # An explicit "off" overrides the style, so it is written too (#1000).
        for tag, on, off in (
            ("keepNext", p_pr.keep_next, p_pr.keep_next_off),
            ("keepLines", p_pr.keep_lines, p_pr.keep_lines_off),
            ("pageBreakBefore", p_pr.page_break_before, p_pr.page_break_before_off),
        ):
            if on:
                ET.SubElement(p_pr_elem, _w(tag))
            elif off:
                ET.SubElement(p_pr_elem, _w(tag)).set(_w("val"), "0")

        if getattr(p_pr, "frame_pr", None) is not None:
            fp = ET.SubElement(p_pr_elem, _w("framePr"))
            seen_locals = set()
            for k, v in p_pr.frame_pr.items():
                if "}" in k:
                    local = k.split("}", 1)[-1]
                elif ":" in k:
                    local = k.split(":", 1)[-1]
                else:
                    local = k
                if local in seen_locals:
                    continue
                seen_locals.add(local)
                fp.set(_w(local), str(v))

        if not p_pr.widow_control:
            widow = ET.SubElement(p_pr_elem, _w("widowControl"))
            widow.set(_w("val"), "0")
        elif p_pr.widow_control_explicit:
            ET.SubElement(p_pr_elem, _w("widowControl"))

        if p_pr.num:
            num_pr = ET.SubElement(p_pr_elem, _w("numPr"))
            ilvl = ET.SubElement(num_pr, _w("ilvl"))
            ilvl.set(_w("val"), str(p_pr.num.lvl))
            num_id = ET.SubElement(num_pr, _w("numId"))
            num_id.set(_w("val"), _xml_num_id(p_pr.num.id))

        if p_pr.borders:
            bdr_elem = ET.SubElement(p_pr_elem, _w("pBdr"))
            for side in ("top", "left", "bottom", "right", "between", "bar"):
                bp = p_pr.borders.get(side)
                if bp is not None:
                    b_el = ET.SubElement(bdr_elem, _w(side))
                    b_el.set(_w("val"), bp.val)
                    b_el.set(_w("sz"), str(int(round(bp.sz * 8.0))))
                    b_el.set(_w("space"), str(int(round(bp.space))))
                    b_el.set(_w("color"), _clean_hex(bp.color) or "auto")
                    _set_border_effects(b_el, bp)

        if p_pr.shd is not None:
            _write_shd(p_pr_elem, p_pr.shd)

        if p_pr.tabs:
            tabs_elem = ET.SubElement(p_pr_elem, _w("tabs"))
            for t in sorted(p_pr.tabs, key=lambda x: x.pos):
                tab = ET.SubElement(tabs_elem, _w("tab"))
                tab.set(_w("val"), t.align)
                tab.set(_w("pos"), str(pt_to_dxa(t.pos)))
                if t.leader and t.leader != "none":
                    tab.set(_w("leader"), t.leader)

        # Asian typography, in CT_PPrBase order between w:tabs and w:snapToGrid.
        for tag, attr in ASIAN_TYPOGRAPHY_TAGS.items():
            val = getattr(p_pr, attr, None)
            if val is not None:
                el = ET.SubElement(p_pr_elem, _w(tag))
                if not val:
                    el.set(_w("val"), "0")

        for tag, val in (("bidi", p_pr.bidi), ("adjustRightInd", p_pr.adjust_right_ind)):
            if val is not None:
                el = ET.SubElement(p_pr_elem, _w(tag))
                if not val:
                    el.set(_w("val"), "0")

        if p_pr.snap_to_grid is not None:
            snap_elem = ET.SubElement(p_pr_elem, _w("snapToGrid"))
            if not p_pr.snap_to_grid:
                snap_elem.set(_w("val"), "0")

        # Spacing
        sp = p_pr.sp
        # An explicit zero (or "off") overrides the style, so it is written too (#926).
        sp_attrs: dict[str, str] = {}
        if sp.before or sp.before_explicit:
            sp_attrs["before"] = str(pt_to_dxa(sp.before))
        if sp.after or sp.after_explicit:
            sp_attrs["after"] = str(pt_to_dxa(sp.after))
        if sp.before_auto or sp.before_auto_explicit:
            sp_attrs["beforeAutospacing"] = "1" if sp.before_auto else "0"
        if sp.after_auto or sp.after_auto_explicit:
            sp_attrs["afterAutospacing"] = "1" if sp.after_auto else "0"
        if sp.line != 1.0 or sp.line_rule != "auto" or sp.line_explicit:
            line_val = round(sp.line * 240) if sp.line_rule == "auto" else pt_to_dxa(sp.line)
            sp_attrs["line"] = str(line_val)
            sp_attrs["lineRule"] = sp.line_rule
        elif sp.line_rule_explicit:
            sp_attrs["lineRule"] = sp.line_rule
        if sp_attrs:
            sp_elem = ET.SubElement(p_pr_elem, _w("spacing"))
            for name, value in sp_attrs.items():
                sp_elem.set(_w(name), value)

        # Indent
        ind = p_pr.ind
        if (
            ind.left
            or ind.right
            or ind.first_line
            or ind.left_explicit
            or ind.right_explicit
            or ind.first_line_explicit
            or ind.first_line_chars_zero
        ):
            ind_elem = ET.SubElement(p_pr_elem, _w("ind"))
            if ind.left or ind.left_explicit:
                ind_elem.set(_w("left"), str(pt_to_dxa(ind.left)))
            if ind.right or ind.right_explicit:
                ind_elem.set(_w("right"), str(pt_to_dxa(ind.right)))
            if ind.first_line > 0 or (ind.first_line_explicit and not ind.first_line):
                ind_elem.set(_w("firstLine"), str(pt_to_dxa(ind.first_line)))
            elif ind.first_line < 0:
                ind_elem.set(_w("hanging"), str(pt_to_dxa(-ind.first_line)))
            elif ind.first_line_chars_zero:
                ind_elem.set(_w("firstLineChars"), "0")

        if p_pr.contextual is not None:
            ctx_elem = ET.SubElement(p_pr_elem, _w("contextualSpacing"))
            if not p_pr.contextual:
                ctx_elem.set(_w("val"), "0")

        # Alignment
        # An explicit "left" overrides the style, so it is written too (#983).
        if p_pr.jc and (p_pr.jc != "left" or p_pr.jc_explicit):
            src = p_pr.jc_src
            jc = p_pr.jc
            if src and src[0] == jc:
                jc = src[1]
            elif jc in ("left", "right") and self._is_right_to_left(p_pr, p):
                # Word swaps left and right in a right-to-left paragraph
                jc = {"left": "end", "right": "start"}[jc]
            ET.SubElement(p_pr_elem, _w("jc")).set(_w("val"), jc)

        # Outline Level
        if p_pr.outline_level is not None:
            lvl_elem = ET.SubElement(p_pr_elem, _w("outlineLvl"))
            lvl_elem.set(_w("val"), str(p_pr.outline_level))

        _write_cnf_style(p_pr_elem, p_pr.cnf)
        p_pr_elem.extend(ET.fromstring(xml) for xml in p_pr.kept_xml)

        # Check for paragraph mark styling and revisions in pPr/rPr
        mark_ins = getattr(p, "mark_ins", None) if p else None
        mark_del = getattr(p, "mark_del", None) if p else None
        p_r_pr = getattr(p, "r_pr", None) if p else None
        has_r_pr = (
            mark_ins is not None
            or mark_del is not None
            or (
                p_r_pr
                and (
                    p_r_pr.style
                    or p_r_pr.font != "Times New Roman"
                    or p_r_pr.b
                    or p_r_pr.i
                    or p_r_pr.color
                )
            )
        )
        if has_r_pr:
            r_pr_elem = ET.Element(_w("rPr"))
            if mark_ins is not None:
                ins = ET.SubElement(r_pr_elem, _w("moveTo" if mark_ins.move else "ins"))
                ins.set(_w("id"), self._rev_id())
                ins.set(_w("author"), mark_ins.author)
                if mark_ins.date:
                    ins.set(_w("date"), mark_ins.date)
            if mark_del is not None:
                del_elem = ET.SubElement(r_pr_elem, _w("moveFrom" if mark_del.move else "del"))
                del_elem.set(_w("id"), self._rev_id())
                del_elem.set(_w("author"), mark_del.author)
                if mark_del.date:
                    del_elem.set(_w("date"), mark_del.date)
            if p_r_pr:
                self._populate_r_pr(r_pr_elem, p_r_pr)
            if len(r_pr_elem):
                p_pr_elem.append(r_pr_elem)

        if p_pr.chg is not None:  # tracked formatting change (#1001)
            chg = ET.SubElement(p_pr_elem, _w("pPrChange"))
            chg.set(_w("id"), self._rev_id())
            chg.set(_w("author"), p_pr.chg.author or "Author")
            if p_pr.chg.date:
                chg.set(_w("date"), p_pr.chg.date)
            old = ParagraphProperties()
            for key, value in (p_pr.chg.old or {}).items():
                if hasattr(old, key) and key not in ("chg", "sdts", "sdte"):
                    setattr(old, key, value)
            old_elem = ET.SubElement(chg, _w("pPr"))
            self._populate_p_pr(old_elem, old)
            enforce_schema_order(old_elem, "wordprocessingml_ppr", skip_ordered=True)

    def _serialize_runs_sequence(self, p_elem: ET.Element, runs: list[RunItem]) -> None:
        """Serialize inline runs handling inline SDTs, links, and revisions."""
        i = 0
        while i < len(runs):
            item = runs[i]
            # 1. Inline SDT Start
            if getattr(item, "t", "") == "sdts" or isinstance(item, SdtStartItem):
                ctrl = getattr(item, "control", {}) or {}
                key = ctrl.get("key")
                end_idx = -1
                for j in range(i + 1, len(runs)):
                    if (
                        getattr(runs[j], "t", "") == "sdte" or isinstance(runs[j], SdtEndItem)
                    ) and getattr(runs[j], "key", "") == key:
                        end_idx = j
                        break
                if end_idx != -1:
                    shell_xml = ctrl.get("shell_xml")
                    if shell_xml:
                        try:
                            sdt_elem = ET.fromstring(shell_xml)
                            sc = sdt_elem.find(f"{{{NS_W}}}sdtContent")
                            if sc is None:
                                sc = ET.SubElement(sdt_elem, _w("sdtContent"))
                            self._serialize_runs_sequence(sc, runs[i + 1 : end_idx])
                            p_elem.append(sdt_elem)
                            i = end_idx + 1
                            continue
                        except Exception:
                            logger.debug(
                                "Stored content control XML is malformed; writing content only",
                                exc_info=True,
                            )
                i += 1
                continue

            if getattr(item, "t", "") == "sdte" or isinstance(item, SdtEndItem):
                i += 1
                continue

            # 2. Check for PictureItem with raw_xml
            if isinstance(item, PictureItem) and item.raw_xml:
                try:
                    elem = self._stored_drawing(item)
                    if (
                        elem.tag.endswith("AlternateContent")
                        or elem.tag.endswith("drawing")
                        or elem.tag.endswith("pict")
                        or elem.tag.endswith("object")
                    ):
                        self._drawing_run(p_elem, item).append(elem)
                    else:
                        p_elem.append(elem)
                    i += 1
                    continue
                except Exception:
                    logger.debug(
                        "Stored drawing XML is malformed; writing it from the model", exc_info=True
                    )

            # 3. Group consecutive items sharing link, ins, del_rev
            raw_link = getattr(item.r_pr, "link", None) if hasattr(item, "r_pr") else None
            # Links derived from complex HYPERLINK fields keep their original fldChar
            # structure rather than also being wrapped in <w:hyperlink>.
            link_info = (
                None if (isinstance(raw_link, dict) and raw_link.get("from_field")) else raw_link
            )
            ins_info = getattr(item.r_pr, "ins", None) if hasattr(item, "r_pr") else None
            del_info = getattr(item.r_pr, "del_rev", None) if hasattr(item, "r_pr") else None

            j = i + 1
            if link_info or ins_info or del_info:
                while j < len(runs):
                    next_item = runs[j]
                    if getattr(next_item, "t", "") in ("sdts", "sdte") or isinstance(
                        next_item, (SdtStartItem, SdtEndItem)
                    ):
                        break
                    if isinstance(next_item, PictureItem) and next_item.raw_xml:
                        break
                    n_r = getattr(next_item, "r_pr", None)
                    n_raw_link = getattr(n_r, "link", None) if n_r else None
                    n_link = (
                        None
                        if (isinstance(n_raw_link, dict) and n_raw_link.get("from_field"))
                        else n_raw_link
                    )
                    n_ins = getattr(n_r, "ins", None) if n_r else None
                    n_del = getattr(n_r, "del_rev", None) if n_r else None
                    if (
                        n_link != link_info
                        or not _same_change(n_ins, ins_info)
                        or not _same_change(n_del, del_info)
                    ):
                        break
                    j += 1

            target_container = p_elem
            if link_info and isinstance(link_info, dict):
                url = link_info.get("url", "")
                anchor = link_info.get("anchor", "")
                h_elem = ET.SubElement(target_container, _w("hyperlink"))
                if url:
                    h_elem.set(_r("id"), self._hyperlink_rel_id(url))
                if anchor:
                    h_elem.set(_w("anchor"), anchor)
                if link_info.get("tooltip"):
                    h_elem.set(_w("tooltip"), link_info["tooltip"])
                target_container = h_elem

            if ins_info:
                ins_elem = ET.SubElement(target_container, _w("moveTo" if ins_info.move else "ins"))
                ins_elem.set(_w("id"), self._rev_id())
                ins_elem.set(_w("author"), ins_info.author)
                if ins_info.date:
                    ins_elem.set(_w("date"), ins_info.date)
                target_container = ins_elem
            if del_info:
                # Text inserted and then deleted is <w:ins><w:del><w:r><w:delText>;
                # a <w:delText> directly under <w:ins> makes Word refuse the file (#752).
                del_elem = ET.SubElement(
                    target_container, _w("moveFrom" if del_info.move else "del")
                )
                del_elem.set(_w("id"), self._rev_id())
                del_elem.set(_w("author"), del_info.author)
                if del_info.date:
                    del_elem.set(_w("date"), del_info.date)
                target_container = del_elem

            # Moved text stays w:t; only deleted text is w:delText.
            is_del = bool(del_info) and not del_info.move
            for k in range(i, j):
                self._serialize_run_item(target_container, runs[k], is_del=is_del)

            i = j

    def _drawing_run(self, parent: ET.Element, item: RunItem) -> ET.Element:
        """A new ``<w:r>`` for a drawing, with the formatting its run had (#983)."""
        r_elem = ET.SubElement(parent, _w("r"))
        r_pr = getattr(item, "r_pr", None)
        if r_pr is not None:
            r_pr_elem = ET.Element(_w("rPr"))
            self._populate_r_pr(r_pr_elem, r_pr)
            self._finish_r_pr(r_elem, r_pr_elem)
        return r_elem

    def _serialize_run_item(self, parent: ET.Element, item: RunItem, is_del: bool = False) -> None:
        """Serialize a RunItem into corresponding XML elements under <w:p> or wrapper."""
        if isinstance(item, OfficeMathItem):
            math_elem = serialize_omml(item)
            parent.append(math_elem)
            return

        if isinstance(item, BookmarkStartItem):
            bm_s = ET.SubElement(parent, _w("bookmarkStart"))
            bm_s.set(_w("id"), str(item.bookmark_id))
            bm_s.set(_w("name"), item.name)
            _finish_bookmark(bm_s, item)
            return

        if isinstance(item, BookmarkEndItem):
            bm_e = ET.SubElement(parent, _w("bookmarkEnd"))
            bm_e.set(_w("id"), str(item.bookmark_id))
            _finish_bookmark(bm_e, item)
            return

        if isinstance(item, MoveRangeItem):
            mark = ET.SubElement(
                parent, _w(f"{item.side}Range{'Start' if item.is_start else 'End'}")
            )
            for name, value in item.attrs.items():
                mark.set(_w(name), value)
            if item.lift:
                mark.set(LIFT, str(item.lift))
            return

        if isinstance(item, PermissionMarkItem):
            mark = ET.SubElement(parent, _w("permStart" if item.is_start else "permEnd"))
            for name, value in item.attrs.items():
                mark.set(_w(name), value)
            if item.lift:
                mark.set(LIFT, str(item.lift))
            return

        if isinstance(item, CommentRangeStart):
            cm_s = ET.SubElement(parent, _w("commentRangeStart"))
            cm_s.set(_w("id"), str(item.comment_id))
            if item.lift:
                cm_s.set(LIFT, str(item.lift))
            return

        if isinstance(item, CommentRangeEnd):
            cm_e = ET.SubElement(parent, _w("commentRangeEnd"))
            cm_e.set(_w("id"), str(item.comment_id))
            if item.lift:
                cm_e.set(LIFT, str(item.lift))
            return

        if getattr(item, "t", "") == "textbox" and not isinstance(item, PictureItem):
            from atboffice.modules.writer.layout.shape_text import shape_view

            drawing_el = self._build_shape_drawing_elem(shape_view(item))
            self._drawing_run(parent, item).append(drawing_el)
            return

        if isinstance(item, PictureItem):
            if item.raw_xml:
                try:
                    elem = self._stored_drawing(item)
                    if (
                        elem.tag.endswith("AlternateContent")
                        or elem.tag.endswith("drawing")
                        or elem.tag.endswith("pict")
                        or elem.tag.endswith("object")
                    ):
                        if parent.tag.endswith(("ins", "del", "moveFrom", "moveTo", "hyperlink")):
                            self._drawing_run(parent, item).append(elem)
                        else:
                            parent.append(elem)
                    else:
                        parent.append(elem)
                    return
                except Exception:
                    logger.debug(
                        "Stored drawing XML is malformed; writing it from the model", exc_info=True
                    )
            if isinstance(item, ShapeItem):
                self._drawing_run(parent, item).append(self._build_shape_drawing_elem(item))
                return
            if not isinstance(item, ChartItem):
                drawing_el = self._build_picture_drawing_elem(item)
                if drawing_el is not None:
                    self._drawing_run(parent, item).append(drawing_el)
            return

        if isinstance(item, EqItem):
            self._serialize_eq(parent, item, is_del)
            return

        r_elem = ET.SubElement(parent, _w("r"))
        r_pr_elem = ET.Element(_w("rPr"))
        if hasattr(item, "r_pr") and item.r_pr:
            self._populate_r_pr(r_pr_elem, item.r_pr)

        self._finish_r_pr(r_elem, r_pr_elem)

        if isinstance(item, TextItem):
            t_tag = _w("delText") if is_del else _w("t")
            t_elem = ET.SubElement(r_elem, t_tag)
            text = item.text
            t_elem.text = text
            if text.startswith(" ") or text.endswith(" ") or "  " in text or "\n" in text:
                t_elem.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")

        elif isinstance(item, TabItem):
            ptab = getattr(item, "ptab", None)
            if ptab:
                pt_el = ET.SubElement(r_elem, _w("ptab"))
                pt_el.set(_w("alignment"), str(ptab.get("alignment") or "left"))
                pt_el.set(_w("relativeTo"), str(ptab.get("relativeTo") or "margin"))
                pt_el.set(_w("leader"), str(ptab.get("leader") or "none"))
            else:
                ET.SubElement(r_elem, _w("tab"))

        elif isinstance(item, BreakItem):
            br_elem = ET.SubElement(r_elem, _w("br"))
            if item.break_type and item.break_type != "line":
                br_elem.set(_w("type"), item.break_type)

        elif isinstance(item, SymbolItem):
            sym = ET.SubElement(r_elem, _w("sym"))
            sym.set(_w("font"), item.font)
            code = hex(ord(item.char))[2:].upper() if item.char else "0020"
            sym.set(_w("char"), f"F0{code}" if len(code) <= 2 else code)

        elif isinstance(item, FieldBeginItem):
            fc = ET.SubElement(r_elem, _w("fldChar"))
            fc.set(_w("fldCharType"), "begin")
            if getattr(item, "locked", False):
                fc.set(_w("fldLock"), "1")
            if getattr(item, "dirty", False):
                fc.set(_w("dirty"), "1")
            ff_data = getattr(item, "ff_data", None)
            if isinstance(ff_data, dict) and ff_data:
                self._serialize_ff_data(fc, ff_data)
            parts: list[tuple[str, RunProperties | None]] = [(item.instr, None)]
            if item.instr_parts and "".join(t for t, _ in item.instr_parts) == item.instr:
                parts = list(item.instr_parts)
            for text, part_pr in parts:
                r_instr = ET.Element(_w("r"))
                if part_pr is not None:
                    part_pr_elem = ET.Element(_w("rPr"))
                    self._populate_r_pr(part_pr_elem, part_pr)
                    self._finish_r_pr(r_instr, part_pr_elem)
                if not text:
                    if len(r_instr) > 0:
                        parent.append(r_instr)
                    continue
                # A merge field in braces in the code of a rule is a field of its own.
                nested = NESTED_RE if has_nested_field(item.instr) else None
                for i, code in enumerate(nested.split(text) if nested else [text]):
                    marks = ("begin", "", "end") if i % 2 else ("",)
                    for mark in marks:
                        if not (mark or code):
                            continue
                        part = copy.copy(r_instr)
                        if mark:
                            ET.SubElement(part, _w("fldChar")).set(_w("fldCharType"), mark)
                        else:
                            instr_elem = ET.SubElement(part, _w("instrText"))
                            instr_elem.set(
                                "{http://www.w3.org/XML/1998/namespace}space", "preserve"
                            )
                            instr_elem.text = f" {code} " if i % 2 else code
                        parent.append(part)

        elif isinstance(item, FieldSeparateItem):
            fc = ET.SubElement(r_elem, _w("fldChar"))
            fc.set(_w("fldCharType"), "separate")

        elif isinstance(item, FieldEndItem):
            fc = ET.SubElement(r_elem, _w("fldChar"))
            fc.set(_w("fldCharType"), "end")

        elif isinstance(item, NoteRefItem):
            tag = "endnoteReference" if item.kind == "en" else "footnoteReference"
            ref = ET.SubElement(r_elem, _w(tag))
            ref.set(_w("id"), str(item.note_id))
            if item.custom_mark:
                ref.set(_w("customMarkFollows"), "1")
                mark = ET.SubElement(r_elem, _w("t"))
                mark.text = item.custom_mark

        elif isinstance(item, CommentRefItem):
            ref = ET.SubElement(r_elem, _w("commentReference"))
            ref.set(_w("id"), str(item.comment_id))

        elif isinstance(item, RubyItem):
            ruby_el = ET.SubElement(r_elem, _w("ruby"))
            ruby_pr = ET.SubElement(ruby_el, _w("rubyPr"))
            pr_map = item.pr or {}
            if pr_map:
                for k, v in pr_map.items():
                    sub = ET.SubElement(ruby_pr, _w(k))
                    sub.set(_w("val"), str(v))
            else:
                ET.SubElement(ruby_pr, _w("rubyAlign")).set(_w("val"), "distributeSpace")
            rt_el = ET.SubElement(ruby_el, _w("rt"))
            rt_r = ET.SubElement(rt_el, _w("r"))
            rt_rpr = ET.Element(_w("rPr"))
            if item.rt_r_pr:
                self._populate_r_pr(rt_rpr, item.rt_r_pr)
            self._finish_r_pr(rt_r, rt_rpr)
            rt_t = ET.SubElement(rt_r, _w("t"))
            rt_t.text = item.rt or ""
            base_el = ET.SubElement(ruby_el, _w("rubyBase"))
            base_r = ET.SubElement(base_el, _w("r"))
            base_rpr = ET.Element(_w("rPr"))
            if item.base_r_pr:
                self._populate_r_pr(base_rpr, item.base_r_pr)
            self._finish_r_pr(base_r, base_rpr)
            base_t = ET.SubElement(base_r, _w("t"))
            base_t.text = item.base or ""

    @staticmethod
    def _finish_r_pr(run: ET.Element, r_pr_elem: ET.Element) -> None:
        """Put the filled w:rPr into ``run``."""
        enforce_schema_order(r_pr_elem, "wordprocessingml_rpr", skip_ordered=True)
        if len(r_pr_elem) > 0:
            run.insert(0, r_pr_elem)

    def _serialize_eq(self, parent: ET.Element, item: EqItem, is_del: bool) -> None:
        """Write an EQ field: every piece of its code is a run with its own formatting."""

        def run(r_pr: RunProperties) -> ET.Element:
            r_elem = ET.SubElement(parent, _w("r"))
            r_pr_elem = ET.Element(_w("rPr"))
            self._populate_r_pr(r_pr_elem, r_pr)
            self._finish_r_pr(r_elem, r_pr_elem)
            return r_elem

        ET.SubElement(run(item.r_pr), _w("fldChar")).set(_w("fldCharType"), "begin")
        for text, r_pr in item.parts:
            code = ET.SubElement(run(r_pr), _w("delInstrText" if is_del else "instrText"))
            code.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            code.text = text
        ET.SubElement(run(item.r_pr), _w("fldChar")).set(_w("fldCharType"), "end")

    def _serialize_ff_data(self, fc_elem: ET.Element, ff: dict[str, Any]) -> None:
        """Serialize form-field ``<w:ffData>`` inside ``<w:fldChar w:fldCharType="begin">``."""
        ffd = ET.SubElement(fc_elem, _w("ffData"))
        if ff.get("name"):
            nm = ET.SubElement(ffd, _w("name"))
            nm.set(_w("val"), str(ff["name"]))
        ET.SubElement(ffd, _w("enabled"))
        if ff.get("help"):
            hlp = ET.SubElement(ffd, _w("helpText"))
            hlp.set(_w("type"), "text")
            hlp.set(_w("val"), str(ff["help"]))
        if ff.get("status"):
            st = ET.SubElement(ffd, _w("statusText"))
            st.set(_w("type"), "text")
            st.set(_w("val"), str(ff["status"]))
        ff_type = ff.get("type")
        if ff_type == "checkbox":
            cb = ET.SubElement(ffd, _w("checkBox"))
            if ff.get("size") is not None:
                sz = ET.SubElement(cb, _w("size"))
                sz.set(_w("val"), str(int(round(float(ff["size"]) * 2.0))))
            else:
                ET.SubElement(cb, _w("sizeAuto"))
            df = ET.SubElement(cb, _w("default"))
            df.set(_w("val"), "1" if ff.get("default") else "0")
            if "checked" in ff:
                ck = ET.SubElement(cb, _w("checked"))
                ck.set(_w("val"), "1" if ff.get("checked") else "0")
        elif ff_type == "text":
            ti = ET.SubElement(ffd, _w("textInput"))
            if ff.get("text_type") and ff["text_type"] != "regular":
                ty = ET.SubElement(ti, _w("type"))
                ty.set(_w("val"), str(ff["text_type"]))
            if ff.get("default"):
                df = ET.SubElement(ti, _w("default"))
                df.set(_w("val"), str(ff["default"]))
            if ff.get("max_length"):
                ml = ET.SubElement(ti, _w("maxLength"))
                ml.set(_w("val"), str(int(ff["max_length"])))
            if ff.get("format"):
                fm = ET.SubElement(ti, _w("format"))
                fm.set(_w("val"), str(ff["format"]))
        elif ff_type == "dropdown":
            dd = ET.SubElement(ffd, _w("ddList"))
            if ff.get("result") is not None:
                res = ET.SubElement(dd, _w("result"))
                res.set(_w("val"), str(int(ff["result"])))
            for entry in ff.get("entries") or ():
                le = ET.SubElement(dd, _w("listEntry"))
                le.set(_w("val"), str(entry))

    def _populate_r_pr(self, r_pr_elem: ET.Element, r_pr: RunProperties) -> None:
        """Add child formatting elements to <w:rPr>.

        A document has few different run formats and many runs, so each one is built once and
        copied (#960). Formatting that holds more than plain values is built every time.
        """
        key = _R_PR_VALUES(r_pr)
        try:
            built = self._built_r_pr.get(key)
        except TypeError:  # a part that cannot be hashed: a border, a tracked change, ...
            self._build_r_pr(r_pr_elem, r_pr)
            return
        if built is None:
            built = ET.Element(_w("rPr"))
            self._build_r_pr(built, r_pr)
            self._built_r_pr[key] = built
        r_pr_elem.extend(copy.copy(built))

    def _build_r_pr(self, r_pr_elem: ET.Element, r_pr: RunProperties) -> None:
        if r_pr.style:
            r_style = ET.SubElement(r_pr_elem, _w("rStyle"))
            r_style.set(_w("val"), r_pr.style)

        # Only the slots that are set: naming the default face in another one would override
        # the face it inherits (#958).
        fonts: dict[str, str | None] = {}
        if r_pr.font_explicit or r_pr.font != "Times New Roman":
            src = r_pr.font_src
            same = src is not None and src[0] == r_pr.font
            fonts["ascii"], fonts["hAnsi"] = src[1:] if src and same else (r_pr.font, r_pr.font)
        if r_pr.font_ea_explicit or r_pr.font_ea != "SimSun":
            fonts["eastAsia"] = r_pr.font_ea
        if r_pr.font_cs_explicit or r_pr.font_cs != "Times New Roman":
            fonts["cs"] = r_pr.font_cs
        fonts["hint"] = r_pr.font_hint
        if r_pr.font_theme is not None:
            # Theme fonts stay bound to the theme until the person picks another face.
            faces, read = r_pr.font_theme
            now = (r_pr.font, r_pr.font_ea, r_pr.font_cs)
            for (_name, slots), face, was in zip(THEME_FONT_SLOTS, now, faces):
                if face == was:
                    fonts.update({slot: None for slot in slots})
                    fonts.update({slot: value for slot, value in read if slot in slots})
        if any(fonts.values()):
            r_fonts = ET.SubElement(r_pr_elem, _w("rFonts"))
            for slot, face in fonts.items():
                if face:
                    r_fonts.set(_w(slot), face)

        for on, off, tag in (
            (r_pr.b, r_pr.b_off, "b"),
            (r_pr.b_cs, r_pr.b_cs is False, "bCs"),
            (r_pr.i, r_pr.i_off, "i"),
            (r_pr.i_cs, r_pr.i_cs is False, "iCs"),
            (r_pr.caps, r_pr.caps_off, "caps"),
            (r_pr.small_caps, r_pr.small_caps_off, "smallCaps"),
        ):
            if on:
                ET.SubElement(r_pr_elem, _w(tag))
            elif off:
                ET.SubElement(r_pr_elem, _w(tag)).set(_w("val"), "0")

        if r_pr.strike:
            ET.SubElement(r_pr_elem, _w("strike"))
        elif r_pr.strike_off:
            ET.SubElement(r_pr_elem, _w("strike")).set(_w("val"), "0")

        if r_pr.dstrike:
            ET.SubElement(r_pr_elem, _w("dstrike"))
        elif r_pr.dstrike_off:
            ET.SubElement(r_pr_elem, _w("dstrike")).set(_w("val"), "0")

        if r_pr.no_proof is not None:
            proof_elem = ET.SubElement(r_pr_elem, _w("noProof"))
            if not r_pr.no_proof:
                proof_elem.set(_w("val"), "0")

        clean_col = _clean_hex(r_pr.color)
        color_src = r_pr.color_src
        if color_src is not None and color_src[0] == r_pr.color:
            col_elem = ET.SubElement(r_pr_elem, _w("color"))
            for name, value in color_src[1]:
                col_elem.set(_w(name), value)
        elif clean_col and clean_col != "auto":
            col_elem = ET.SubElement(r_pr_elem, _w("color"))
            col_elem.set(_w("val"), clean_col)

        if r_pr.spacing or r_pr.spacing_explicit:
            sp_elem = ET.SubElement(r_pr_elem, _w("spacing"))
            sp_elem.set(_w("val"), str(pt_to_dxa(r_pr.spacing)))

        w_scale = getattr(r_pr, "w_scale", 100)
        if w_scale != 100 or getattr(r_pr, "w_scale_explicit", False):
            w_elem = ET.SubElement(r_pr_elem, _w("w"))
            w_elem.set(_w("val"), str(int(w_scale)))

        pos_pt = getattr(r_pr, "position", 0.0)
        if pos_pt or r_pr.position_explicit:
            pos_elem = ET.SubElement(r_pr_elem, _w("position"))
            pos_elem.set(_w("val"), str(int(round(pos_pt * 2.0))))

        if getattr(r_pr, "vanish", False):
            ET.SubElement(r_pr_elem, _w("vanish"))
        elif getattr(r_pr, "vanish_off", False):
            ET.SubElement(r_pr_elem, _w("vanish")).set(_w("val"), "0")

        if r_pr.web_hidden is not None:
            web_elem = ET.SubElement(r_pr_elem, _w("webHidden"))
            if not r_pr.web_hidden:
                web_elem.set(_w("val"), "0")

        if r_pr.kern is not None:
            kern_elem = ET.SubElement(r_pr_elem, _w("kern"))
            kern_elem.set(_w("val"), str(round(r_pr.kern * 2)))

        if r_pr.sz != 12.0 or r_pr.sz_explicit:
            sz_elem = ET.SubElement(r_pr_elem, _w("sz"))
            sz_elem.set(_w("val"), str(round(r_pr.sz * 2)))

        if r_pr.sz_cs:
            sz_cs = ET.SubElement(r_pr_elem, _w("szCs"))
            sz_cs.set(_w("val"), str(round(r_pr.sz_cs * 2)))

        if r_pr.highlight:
            hl_elem = ET.SubElement(r_pr_elem, _w("highlight"))
            hl_elem.set(_w("val"), r_pr.highlight)

        for tag, attrs in (("fitText", r_pr.fit_text), ("eastAsianLayout", r_pr.ea_layout)):
            if attrs:
                elem = ET.SubElement(r_pr_elem, _w(tag))
                for name, value in attrs.items():
                    elem.set(_w(name), str(value))

        if r_pr.bdr is not None and r_pr.bdr.val not in ("none", "nil"):
            bdr_elem = ET.SubElement(r_pr_elem, _w("bdr"))
            bdr_elem.set(_w("val"), r_pr.bdr.val)
            bdr_elem.set(_w("sz"), str(int(round(r_pr.bdr.sz * 8.0))))
            bdr_elem.set(_w("space"), str(int(round(r_pr.bdr.space or 0.0))))
            bdr_elem.set(_w("color"), _clean_hex(r_pr.bdr.color) or "auto")
            _set_border_effects(bdr_elem, r_pr.bdr)

        if r_pr.u and (r_pr.u != "none" or r_pr.u_explicit):
            u_elem = ET.SubElement(r_pr_elem, _w("u"))
            u_elem.set(_w("val"), r_pr.u)
            if r_pr.u_color_src is not None and r_pr.u_color_src[0] == r_pr.u_color:
                for name, value in r_pr.u_color_src[1]:
                    u_elem.set(_w(name), value)
            elif r_pr.u_color:
                u_elem.set(_w("color"), _clean_hex(r_pr.u_color) or "auto")

        if r_pr.shd is not None:
            _write_shd(r_pr_elem, r_pr.shd)

        if r_pr.vert and (r_pr.vert != "baseline" or r_pr.vert_explicit):
            vert_elem = ET.SubElement(r_pr_elem, _w("vertAlign"))
            vert_elem.set(_w("val"), r_pr.vert)

        if r_pr.rtl:
            ET.SubElement(r_pr_elem, _w("rtl"))
        elif r_pr.rtl_off:
            ET.SubElement(r_pr_elem, _w("rtl")).set(_w("val"), "0")

        r_pr_elem.extend(ET.fromstring(xml) for xml in r_pr.kept_xml)

        # Only the languages that are set; the others come from the styles (#983).
        langs = {
            "val": r_pr.lang if r_pr.lang_explicit or r_pr.lang != "en-US" else None,
            "eastAsia": r_pr.lang_ea if r_pr.lang_ea_explicit or r_pr.lang_ea != "zh-CN" else None,
            "bidi": r_pr.lang_bidi,
        }
        if any(langs.values()):
            lang_elem = ET.SubElement(r_pr_elem, _w("lang"))
            for name, value in langs.items():
                if value:
                    lang_elem.set(_w(name), value)

        for name in W14_ORDER if r_pr.w14 else ():
            if r_pr.w14.get(name):  # type: ignore[union-attr]
                r_pr_elem.append(ET.fromstring(r_pr.w14[name]))  # type: ignore[index]

        if r_pr.chg is not None:  # tracked formatting change (#518)
            chg = ET.SubElement(r_pr_elem, _w("rPrChange"))
            chg.set(_w("id"), self._rev_id())
            chg.set(_w("author"), r_pr.chg.author or "Author")
            if r_pr.chg.date:
                chg.set(_w("date"), r_pr.chg.date)
            old = RunProperties()
            for key, value in (r_pr.chg.old or {}).items():
                if hasattr(old, key) and key not in ("ins", "del_rev", "chg"):
                    setattr(old, key, value)
            old_elem = ET.SubElement(chg, _w("rPr"))
            self._populate_r_pr(old_elem, old)
            enforce_schema_order(old_elem, "wordprocessingml_rpr", skip_ordered=True)

    def _tc_borders_element(self, borders: dict[str, Any]) -> ET.Element:
        """``<w:tcBorders>``; cells share few sets of borders, so each is built once (#960)."""
        sides = tuple(
            [
                (side, bp.val, bp.sz, bp.color, _border_effects(bp))
                for side in _CELL_BORDER_SIDES
                if (bp := borders.get(side)) is not None
            ]
        )
        built = self._built_tc_borders.get(sides)
        if built is None:
            built = ET.Element(_w("tcBorders"))
            for side, val, sz, color, effects in sides:
                b_el = ET.SubElement(built, _w(side))
                b_el.set(_w("val"), val)
                b_el.set(_w("sz"), str(int(round(sz * 8.0))))
                b_el.set(_w("space"), "0")
                b_el.set(_w("color"), _clean_hex(color) or "auto")
                for name in effects:
                    b_el.set(_w(name), "1")
            self._built_tc_borders[sides] = built
        return copy.copy(built)

    def _serialize_table(self, tbl: Table, hf_id_map: dict[str, str] | None = None) -> ET.Element:
        """Serialize Table into <w:tbl>."""
        tbl_elem = ET.Element(_w("tbl"))

        # Table Properties
        tbl_pr_elem = ET.SubElement(tbl_elem, _w("tblPr"))
        if tbl.tbl_pr.style and tbl.tbl_pr.style != "TableNormal":
            st_elem = ET.SubElement(tbl_pr_elem, _w("tblStyle"))
            st_elem.set(_w("val"), tbl.tbl_pr.style)

        if tbl.tbl_pr.tblp is not None:
            tblp_elem = ET.SubElement(tbl_pr_elem, _w("tblpPr"))
            for key, val in tbl.tbl_pr.tblp.items():
                tblp_elem.set(_w(key), val)
        if tbl.tbl_pr.overlap:
            ET.SubElement(tbl_pr_elem, _w("tblOverlap")).set(_w("val"), tbl.tbl_pr.overlap)

        if tbl.tbl_pr.bidi_visual is not None:
            bidi_elem = ET.SubElement(tbl_pr_elem, _w("bidiVisual"))
            if not tbl.tbl_pr.bidi_visual:
                bidi_elem.set(_w("val"), "0")

        if tbl.tbl_pr.jc and tbl.tbl_pr.jc != "left":
            jc_elem = ET.SubElement(tbl_pr_elem, _w("jc"))
            jc_elem.set(_w("val"), tbl.tbl_pr.jc)

        if tbl.tbl_pr.w or tbl.tbl_pr.w_explicit:
            _write_width(tbl_pr_elem, "tblW", tbl.tbl_pr.w, tbl.tbl_pr.w_type)

        if tbl.tbl_pr.cell_spacing > 0:
            sp_elem = ET.SubElement(tbl_pr_elem, _w("tblCellSpacing"))
            sp_elem.set(_w("w"), str(pt_to_dxa(tbl.tbl_pr.cell_spacing)))
            sp_elem.set(_w("type"), "dxa")

        # Table Indent (w:tblInd)
        if tbl.tbl_pr.ind is not None:
            ind_elem = ET.SubElement(tbl_pr_elem, _w("tblInd"))
            ind_elem.set(_w("w"), str(pt_to_dxa(tbl.tbl_pr.ind)))
            ind_elem.set(_w("type"), "dxa")

        if tbl.tbl_pr.layout == "fixed":
            ET.SubElement(tbl_pr_elem, _w("tblLayout")).set(_w("type"), "fixed")

        # Table Cell Margins (w:tblCellMar)
        # Only margins that are set: the default ones would override the style's (#983).
        cell_mar = tbl.tbl_pr.cell_mar
        if cell_mar and (tbl.tbl_pr.cell_mar_explicit or cell_mar != _DEFAULT_CELL_MAR):
            mar_elem = ET.SubElement(tbl_pr_elem, _w("tblCellMar"))
            for side, tag_name in (
                ("t", "top"),
                ("l", "left"),
                ("b", "bottom"),
                ("r", "right"),
            ):
                if side in tbl.tbl_pr.cell_mar:
                    side_elem = ET.SubElement(mar_elem, _w(tag_name))
                    side_elem.set(_w("w"), str(pt_to_dxa(tbl.tbl_pr.cell_mar[side])))
                    side_elem.set(_w("type"), "dxa")

        # Table Borders (w:tblBorders)
        if tbl.tbl_pr.borders:
            bds_elem = ET.SubElement(tbl_pr_elem, _w("tblBorders"))
            for b_tag in ("top", "left", "bottom", "right", "insideH", "insideV"):
                if b_tag in tbl.tbl_pr.borders:
                    bp = tbl.tbl_pr.borders[b_tag]
                    b_el = ET.SubElement(bds_elem, _w(b_tag))
                    b_el.set(_w("val"), bp.val)
                    b_el.set(_w("sz"), str(int(round(bp.sz * 8.0))))
                    b_el.set(_w("space"), "0")
                    b_el.set(_w("color"), _clean_hex(bp.color) or "auto")
                    _set_border_effects(b_el, bp)

        # Table Shading (w:shd)
        tbl_shd = getattr(tbl.tbl_pr, "shd", None)
        if _has_shd(tbl_shd):
            _write_shd(tbl_pr_elem, tbl_shd)

        # Band sizes (w:tblStyleRowBandSize / w:tblStyleColBandSize)
        row_band = int(getattr(tbl.tbl_pr, "row_band", 1) or 1)
        if row_band != 1:
            rb_el = ET.SubElement(tbl_pr_elem, _w("tblStyleRowBandSize"))
            rb_el.set(_w("val"), str(row_band))
        col_band = int(getattr(tbl.tbl_pr, "col_band", 1) or 1)
        if col_band != 1:
            cb_el = ET.SubElement(tbl_pr_elem, _w("tblStyleColBandSize"))
            cb_el.set(_w("val"), str(col_band))

        # Table Look (w:tblLook)
        look = look_attrs(tbl.tbl_pr.look, tbl.tbl_pr.look_src)
        if look:
            look_el = ET.SubElement(tbl_pr_elem, _w("tblLook"))
            for name, value in look.items():
                look_el.set(_w(name), value)

        tbl_pr_elem.extend(ET.fromstring(xml) for xml in tbl.tbl_pr.kept_xml)

        # CT_TblPrBase is a sequence: Word rejects a part whose tblCellMar comes
        # before tblBorders (#752).
        enforce_schema_order(tbl_pr_elem, "wordprocessingml_tblpr", skip_ordered=True)

        # Table Grid
        if tbl.grid:
            grid_elem = ET.SubElement(tbl_elem, _w("tblGrid"))
            for col_w in tbl.grid:
                col_elem = ET.SubElement(grid_elem, _w("gridCol"))
                col_elem.set(_w("w"), str(pt_to_dxa(col_w)))

        # Rows
        row_stack: list[tuple[ET.Element | None, ET.Element, dict[str, Any] | None]] = [
            (None, tbl_elem, None)
        ]
        for row in tbl.rows:
            tr_pr = row.tr_pr
            for ctrl in getattr(tr_pr, "sdts", []):
                shell_xml = ctrl.get("shell_xml")
                if shell_xml:
                    try:
                        sdt_elem = ET.fromstring(shell_xml)
                        sc = sdt_elem.find(f"{{{NS_W}}}sdtContent")
                        if sc is None:
                            sc = ET.SubElement(sdt_elem, _w("sdtContent"))
                        row_stack.append((sdt_elem, sc, ctrl))
                    except Exception:
                        logger.debug(
                            "Stored content control XML is malformed; writing content only",
                            exc_info=True,
                        )

            _, curr_row_container, _ = row_stack[-1]
            tr_elem = ET.SubElement(curr_row_container, _w("tr"))
            grid_before = int(getattr(tr_pr, "grid_before", 0) or 0)
            grid_after = int(getattr(tr_pr, "grid_after", 0) or 0)
            if (
                tr_pr.h is not None
                or tr_pr.tbl_header
                or tr_pr.cant_split
                or grid_before > 0
                or grid_after > 0
                or tr_pr.w_before is not None
                or tr_pr.w_after is not None
                or tr_pr.cnf
                or tr_pr.ins is not None
                or tr_pr.del_rev is not None
            ):
                tr_pr_elem = ET.SubElement(tr_elem, _w("trPr"))
                _write_cnf_style(tr_pr_elem, tr_pr.cnf)
                if grid_before > 0:
                    gb_el = ET.SubElement(tr_pr_elem, _w("gridBefore"))
                    gb_el.set(_w("val"), str(grid_before))
                if grid_after > 0:
                    ga_el = ET.SubElement(tr_pr_elem, _w("gridAfter"))
                    ga_el.set(_w("val"), str(grid_after))
                for tag, width, w_type in (
                    ("wBefore", tr_pr.w_before, tr_pr.w_before_type),
                    ("wAfter", tr_pr.w_after, tr_pr.w_after_type),
                ):
                    if width is not None:
                        _write_width(tr_pr_elem, tag, width, w_type)
                if tr_pr.h is not None:
                    h_elem = ET.SubElement(tr_pr_elem, _w("trHeight"))
                    h_elem.set(_w("val"), str(pt_to_dxa(tr_pr.h)))
                    h_elem.set(_w("hRule"), tr_pr.h_rule)
                if tr_pr.tbl_header:
                    ET.SubElement(tr_pr_elem, _w("tblHeader"))
                if tr_pr.cant_split:
                    ET.SubElement(tr_pr_elem, _w("cantSplit"))
                # CT_TrPr: the revisions of the row follow all its other properties (#1174).
                for tag, stamp in (("ins", tr_pr.ins), ("del", tr_pr.del_rev)):
                    if stamp is not None:
                        rev_elem = ET.SubElement(tr_pr_elem, _w(tag))
                        rev_elem.set(_w("id"), self._rev_id())
                        rev_elem.set(_w("author"), stamp.author)
                        if stamp.date:
                            rev_elem.set(_w("date"), stamp.date)

            # Cells
            cell_stack: list[tuple[ET.Element | None, ET.Element, dict[str, Any] | None]] = [
                (None, tr_elem, None)
            ]
            for cell in row.cells:
                tc_pr = cell.tc_pr
                for ctrl in getattr(tc_pr, "sdts", []):
                    shell_xml = ctrl.get("shell_xml")
                    if shell_xml:
                        try:
                            sdt_elem = ET.fromstring(shell_xml)
                            sc = sdt_elem.find(f"{{{NS_W}}}sdtContent")
                            if sc is None:
                                sc = ET.SubElement(sdt_elem, _w("sdtContent"))
                            cell_stack.append((sdt_elem, sc, ctrl))
                        except Exception:
                            logger.debug(
                                "Stored content control XML is malformed; writing content only",
                                exc_info=True,
                            )

                _, curr_cell_container, _ = cell_stack[-1]
                tc_elem = ET.SubElement(curr_cell_container, _w("tc"))
                tc_pr_elem = ET.SubElement(tc_elem, _w("tcPr"))
                _write_cnf_style(tc_pr_elem, tc_pr.cnf)

                if tc_pr.w or tc_pr.w_explicit:
                    _write_width(tc_pr_elem, "tcW", tc_pr.w, tc_pr.w_type)

                if tc_pr.grid_span > 1:
                    gs = ET.SubElement(tc_pr_elem, _w("gridSpan"))
                    gs.set(_w("val"), str(tc_pr.grid_span))

                if tc_pr.v_merge:
                    vm = ET.SubElement(tc_pr_elem, _w("vMerge"))
                    if tc_pr.v_merge != "continue":
                        vm.set(_w("val"), tc_pr.v_merge)

                if tc_pr.v_align and tc_pr.v_align != "top":
                    va = ET.SubElement(tc_pr_elem, _w("vAlign"))
                    va.set(_w("val"), tc_pr.v_align)

                if _has_shd(tc_pr.shd):
                    _write_shd(tc_pr_elem, tc_pr.shd)

                for tag, flag in (("noWrap", tc_pr.no_wrap), ("hideMark", tc_pr.hide_mark)):
                    if flag is not None:
                        flag_elem = ET.SubElement(tc_pr_elem, _w(tag))
                        if not flag:
                            flag_elem.set(_w("val"), "0")

                if tc_pr.text_direction:
                    dir_elem = ET.SubElement(tc_pr_elem, _w("textDirection"))
                    dir_elem.set(_w("val"), tc_pr.text_direction)

                # Cell Margins (w:tcMar)
                if tc_pr.tc_mar:
                    mar_elem = ET.SubElement(tc_pr_elem, _w("tcMar"))
                    for side, tag_name in (
                        ("t", "top"),
                        ("l", "left"),
                        ("b", "bottom"),
                        ("r", "right"),
                    ):
                        if side in tc_pr.tc_mar:
                            side_elem = ET.SubElement(mar_elem, _w(tag_name))
                            side_elem.set(_w("w"), str(pt_to_dxa(tc_pr.tc_mar[side])))
                            side_elem.set(_w("type"), "dxa")

                # Cell Borders (w:tcBorders)
                if tc_pr.borders:
                    tc_pr_elem.append(self._tc_borders_element(tc_pr.borders))

                enforce_schema_order(tc_pr_elem, "wordprocessingml_tcpr", skip_ordered=True)

                # Cell Blocks
                self._serialize_block_sequence(tc_elem, cell.blocks, hf_id_map)

                for key in getattr(tc_pr, "sdte", []):
                    if (
                        len(cell_stack) > 1
                        and cell_stack[-1][2]
                        and cell_stack[-1][2].get("key") == key
                    ):
                        finished_sdt, _, _ = cell_stack.pop()
                        if finished_sdt is not None:
                            cell_stack[-1][1].append(finished_sdt)

            while len(cell_stack) > 1:
                finished_sdt, _, _ = cell_stack.pop()
                if finished_sdt is not None:
                    cell_stack[-1][1].append(finished_sdt)

            for key in getattr(tr_pr, "sdte", []):
                if len(row_stack) > 1 and row_stack[-1][2] and row_stack[-1][2].get("key") == key:
                    finished_sdt, _, _ = row_stack.pop()
                    if finished_sdt is not None:
                        row_stack[-1][1].append(finished_sdt)

        while len(row_stack) > 1:
            finished_sdt, _, _ = row_stack.pop()
            if finished_sdt is not None:
                row_stack[-1][1].append(finished_sdt)

        return tbl_elem

    def _serialize_sect_pr(
        self, sect: SectionProperties, hf_id_map: dict[str, str] | None = None
    ) -> ET.Element:
        """Serialize SectionProperties into <w:sectPr>."""
        sect_elem = ET.Element(_w("sectPr"))

        # Headers & Footers
        if hf_id_map:
            for h_type, old_id in sect.refs.get("hdr", {}).items():
                if old_id in hf_id_map:
                    hdr_ref = ET.SubElement(sect_elem, _w("headerReference"))
                    hdr_ref.set(_w("type"), h_type)
                    hdr_ref.set(_r("id"), hf_id_map[old_id])

            for f_type, old_id in sect.refs.get("ftr", {}).items():
                if old_id in hf_id_map:
                    ftr_ref = ET.SubElement(sect_elem, _w("footerReference"))
                    ftr_ref.set(_w("type"), f_type)
                    ftr_ref.set(_r("id"), hf_id_map[old_id])

        if sect.sect_type and (sect.sect_type != "nextPage" or sect.sect_type_explicit):
            type_elem = ET.SubElement(sect_elem, _w("type"))
            type_elem.set(_w("val"), sect.sect_type)

        # Page Size
        pg_sz = ET.SubElement(sect_elem, _w("pgSz"))
        pg_sz.set(_w("w"), str(pt_to_dxa(sect.pg_w)))
        pg_sz.set(_w("h"), str(pt_to_dxa(sect.pg_h)))
        if sect.orient == "landscape":
            pg_sz.set(_w("orient"), "landscape")
        code = sect.paper_code()
        if code:
            pg_sz.set(_w("code"), code)

        # Page Margins
        pg_mar = ET.SubElement(sect_elem, _w("pgMar"))
        pg_mar.set(_w("top"), str(pt_to_dxa(sect.mt)))
        pg_mar.set(_w("right"), str(pt_to_dxa(sect.mr)))
        pg_mar.set(_w("bottom"), str(pt_to_dxa(sect.mb)))
        pg_mar.set(_w("left"), str(pt_to_dxa(sect.ml)))
        pg_mar.set(_w("header"), str(pt_to_dxa(sect.hdr)))
        pg_mar.set(_w("footer"), str(pt_to_dxa(sect.ftr)))
        pg_mar.set(_w("gutter"), str(pt_to_dxa(sect.gutter or 0.0)))  # required by the schema

        # Page borders (w:pgBorders, between pgMar and cols in schema order)
        if sect.pg_borders:
            pb_elem = ET.SubElement(sect_elem, _w("pgBorders"))
            pb_elem.set(_w("offsetFrom"), sect.pg_borders_offset_from or "text")
            if sect.pg_borders_display:
                pb_elem.set(_w("display"), sect.pg_borders_display)
            if sect.pg_borders_z_order:
                pb_elem.set(_w("zOrder"), sect.pg_borders_z_order)
            for side in ("top", "left", "bottom", "right"):
                bp = sect.pg_borders.get(side)
                if bp is not None:
                    b_el = ET.SubElement(pb_elem, _w(side))
                    b_el.set(_w("val"), bp.val)
                    b_el.set(_w("sz"), str(int(round(bp.sz * 8.0))))
                    b_el.set(_w("space"), str(int(round(bp.space))))
                    b_el.set(_w("color"), _clean_hex(bp.color) or "auto")
                    _set_border_effects(b_el, bp)

        # Line numbers (w:lnNumType, after pgBorders)
        ln_num = getattr(sect, "ln_num", None)
        if ln_num is not None:
            ln_elem = ET.SubElement(sect_elem, _w("lnNumType"))
            for key in ("countBy", "start", "distance", "restart"):
                if ln_num.get(key) not in (None, ""):
                    ln_elem.set(_w(key), str(ln_num[key]))

        # Page numbers (w:pgNumType, after lnNumType)
        num = sect.pg_num
        num_attrs = {
            "fmt": num.fmt if num.fmt_explicit or num.fmt != "decimal" else None,
            "start": num.start,
            "chapStyle": num.chap_style,
            "chapSep": num.chap_sep,
        }
        if sect.pg_num_explicit or any(v is not None for v in num_attrs.values()):
            num_elem = ET.SubElement(sect_elem, _w("pgNumType"))
            for key, value in num_attrs.items():
                if value is not None:
                    num_elem.set(_w(key), str(value))

        # Columns
        cols = sect.cols
        cols_elem = ET.SubElement(sect_elem, _w("cols"))
        if cols.num > 1:
            cols_elem.set(_w("num"), str(cols.num))
        cols_elem.set(_w("space"), str(pt_to_dxa(cols.space)))
        if cols.sep:
            cols_elem.set(_w("sep"), "1")
        if not cols.equal_width:
            cols_elem.set(_w("equalWidth"), "0")
            for index, width in enumerate(cols.widths):
                col_elem = ET.SubElement(cols_elem, _w("col"))
                col_elem.set(_w("w"), str(pt_to_dxa(width)))
                gap = cols.spaces[index] if index < len(cols.spaces) else cols.space
                col_elem.set(_w("space"), str(pt_to_dxa(gap)))

        if sect.form_prot is not None:
            prot_elem = ET.SubElement(sect_elem, _w("formProt"))
            if not sect.form_prot:
                prot_elem.set(_w("val"), "0")

        if sect.v_align and (sect.v_align != "top" or sect.v_align_explicit):
            ET.SubElement(sect_elem, _w("vAlign")).set(_w("val"), sect.v_align)

        if sect.title_pg:
            ET.SubElement(sect_elem, _w("titlePg"))

        if sect.text_direction:
            ET.SubElement(sect_elem, _w("textDirection")).set(_w("val"), sect.text_direction)

        if sect.rtl_gutter:
            ET.SubElement(sect_elem, _w("rtlGutter"))

        # Document grid, last of the elements written here in schema order
        grid_attrs = _doc_grid_attrs(sect.doc_grid)
        if grid_attrs is not None:
            grid_elem = ET.SubElement(sect_elem, _w("docGrid"))
            for name, value in grid_attrs.items():
                grid_elem.set(_w(name), value)

        for xml in sect.kept_xml.values():
            sect_elem.append(ET.fromstring(xml))
        enforce_schema_order(sect_elem, "wordprocessingml_sectpr", skip_ordered=True)
        return sect_elem

    def _story_root(self, tag: str, part_path: str) -> ET.Element:
        """The root of a rebuilt story part, with the ignorable prefixes the source declared."""
        ignorable = self.doc.keep.get("mc_ignorable") or {}
        return story_element(_w(tag), ignorable.get(part_path))

    def _story_xml(self, root: ET.Element, part_path: str) -> bytes:
        """Serialize a story part with ``mc:Ignorable`` back on its root (#867)."""
        finish_moves(root, self._rev_id)
        ignorable = self.doc.keep.get("mc_ignorable") or {}
        apply_ignorable(root, ignorable.get(part_path))  # hoists the namespaces
        return serialize_xml(root, standalone=True, hoisted=True)

    def _build_hf_part(
        self, writer: PackageWriter, story: Story, part_path: str, header: bool
    ) -> bytes:
        """The XML of a header or footer; its relationships go to ``writer`` when they are new.

        A header has relationships of its own, so its pictures and links are not related
        to the document. A copy of a story starts from those of the part it was read from.
        """
        pkg = self.source_pkg
        is_new = pkg is None or not pkg.has_part(part_path)
        source_part = story.source_part if is_new else part_path
        known = pkg.get_relationships(source_part) if pkg is not None and source_part else []
        document = self.rels, self._next_r_id
        self.rels = list(known)
        numbers = [int(n) for r in known if (n := r.id.removeprefix("rId")).isdecimal()]
        self._next_r_id = max(numbers, default=0) + 1
        try:
            xml = self._build_hf_xml(story, part_path, header=header)
            rels = [
                self._rel_seen_from(part_path, source_part if i < len(known) else None, r)
                for i, r in enumerate(self.rels)
            ]
        finally:
            self.rels, self._next_r_id = document
        if len(rels) > (0 if is_new else len(known)):
            writer.replace_part(get_rels_path(part_path), self._build_rels_xml(rels), CT_RELS)
        return xml

    def _rel_seen_from(self, part_path: str, owner: str | None, rel: Relationship) -> Relationship:
        """``rel`` of ``owner`` (None: the document) for a part that can be in another folder."""
        owner = owner or self._main_path
        if rel.is_external or rel.target.startswith(("/", "#")):
            return rel
        if owner.rpartition("/")[0] == part_path.rpartition("/")[0]:
            return rel
        return replace(rel, target=f"/{resolve_part_uri(owner, rel.target)}")

    def _build_hf_xml(self, story: Story, part_path: str, header: bool | None = None) -> bytes:
        """Serialize a header or footer story to XML.

        ``header`` follows the part's relationship type, so the root element always
        matches the relationship that points at it.
        """
        is_header = _is_header_kind(story.kind) if header is None else header
        root_tag = "hdr" if is_header else "ftr"
        source_part = story.source_part or part_path
        root = self._story_root(root_tag, source_part)

        self._serialize_block_sequence(root, story.blocks, None)

        return self._story_xml(root, source_part)

    def _style_element(self, st: Style) -> ET.Element:
        """Serialize one style definition as ``<w:style>``."""
        s_elem = ET.Element(_w("style"))
        s_elem.set(_w("type"), st.style_type)
        s_elem.set(_w("styleId"), st.id)
        if st.is_default:
            s_elem.set(_w("default"), "1")

        name = ET.SubElement(s_elem, _w("name"))
        name.set(_w("val"), st.name)

        if st.based_on:
            based = ET.SubElement(s_elem, _w("basedOn"))
            based.set(_w("val"), st.based_on)

        if st.next_style:
            nxt = ET.SubElement(s_elem, _w("next"))
            nxt.set(_w("val"), st.next_style)

        p_pr_elem = ET.Element(_w("pPr"))
        self._populate_p_pr(p_pr_elem, st.p_pr)
        if len(p_pr_elem) > 0:
            enforce_schema_order(p_pr_elem, "wordprocessingml_ppr", skip_ordered=True)
            s_elem.append(p_pr_elem)

        r_pr_elem = ET.Element(_w("rPr"))
        self._populate_r_pr(r_pr_elem, st.r_pr)
        if len(r_pr_elem) > 0:
            enforce_schema_order(r_pr_elem, "wordprocessingml_rpr", skip_ordered=True)
            s_elem.append(r_pr_elem)

        if st.style_type == "table":
            st_tbl_pr = self._serialize_style_tbl_pr(st.tbl_pr)
            if st_tbl_pr is not None:
                s_elem.append(st_tbl_pr)
            st_tc_pr = self._serialize_style_tc_pr(st.tc_pr)
            if st_tc_pr is not None:
                s_elem.append(st_tc_pr)
            for cond_type, cond_entry in (getattr(st, "cond", None) or {}).items():
                if not cond_entry:
                    continue
                cond_el = ET.Element(_w("tblStylePr"))
                cond_el.set(_w("type"), str(cond_type))
                if cond_entry.get("p_pr") is not None:
                    cp = ET.Element(_w("pPr"))
                    self._populate_p_pr(cp, cond_entry["p_pr"])
                    if len(cp) > 0:
                        enforce_schema_order(cp, "wordprocessingml_ppr", skip_ordered=True)
                        cond_el.append(cp)
                if cond_entry.get("r_pr") is not None:
                    cr = ET.Element(_w("rPr"))
                    self._populate_r_pr(cr, cond_entry["r_pr"])
                    if len(cr) > 0:
                        enforce_schema_order(cr, "wordprocessingml_rpr", skip_ordered=True)
                        cond_el.append(cr)
                if cond_entry.get("tbl_pr"):
                    ctbl = self._serialize_style_tbl_pr(cond_entry["tbl_pr"])
                    if ctbl is not None:
                        cond_el.append(ctbl)
                if cond_entry.get("tc_pr"):
                    ctc = self._serialize_style_tc_pr(cond_entry["tc_pr"])
                    if ctc is not None:
                        cond_el.append(ctc)
                if len(cond_el) > 0:
                    s_elem.append(cond_el)
        return s_elem

    def _serialize_style_tbl_pr(self, tbl_pr: dict[str, Any] | None) -> ET.Element | None:
        """Serialize a table-style ``tbl_pr`` dict into ``<w:tblPr>``."""
        if not tbl_pr:
            return None
        el = ET.Element(_w("tblPr"))
        row_band = tbl_pr.get("row_band")
        if row_band and int(row_band) != 1:
            rb = ET.SubElement(el, _w("tblStyleRowBandSize"))
            rb.set(_w("val"), str(int(row_band)))
        col_band = tbl_pr.get("col_band")
        if col_band and int(col_band) != 1:
            cb = ET.SubElement(el, _w("tblStyleColBandSize"))
            cb.set(_w("val"), str(int(col_band)))
        if tbl_pr.get("jc"):
            jc = ET.SubElement(el, _w("jc"))
            jc.set(_w("val"), str(tbl_pr["jc"]))
        if tbl_pr.get("ind") is not None:
            ind = ET.SubElement(el, _w("tblInd"))
            ind.set(_w("w"), str(pt_to_dxa(float(tbl_pr["ind"]))))
            ind.set(_w("type"), "dxa")
        bds = tbl_pr.get("borders") or {}
        if bds:
            bds_el = ET.SubElement(el, _w("tblBorders"))
            for b_tag in ("top", "left", "bottom", "right", "insideH", "insideV"):
                if b_tag in bds:
                    bp = bds[b_tag]
                    b_el = ET.SubElement(bds_el, _w(b_tag))
                    b_el.set(_w("val"), bp.val)
                    b_el.set(_w("sz"), str(int(round(bp.sz * 8.0))))
                    b_el.set(_w("space"), "0")
                    b_el.set(_w("color"), _clean_hex(bp.color) or "auto")
                    _set_border_effects(b_el, bp)
        shd = tbl_pr.get("shd")
        if shd and (shd.fill != "auto" or shd.val != "clear" or shd.theme_attrs):
            shd_el = ET.SubElement(el, _w("shd"))
            shd_el.set(_w("val"), shd.val)
            shd_el.set(_w("color"), _clean_hex(shd.color) or "auto")
            shd_el.set(_w("fill"), _clean_hex(shd.fill) or "auto")
            for k, v in (shd.theme_attrs or {}).items():
                shd_el.set(_w(k), str(v))
        mar = tbl_pr.get("cell_mar") or {}
        if mar:
            mar_el = ET.SubElement(el, _w("tblCellMar"))
            for side, tag_name in (("t", "top"), ("l", "left"), ("b", "bottom"), ("r", "right")):
                if side in mar:
                    s_el = ET.SubElement(mar_el, _w(tag_name))
                    s_el.set(_w("w"), str(pt_to_dxa(float(mar[side]))))
                    s_el.set(_w("type"), "dxa")
        return el if len(el) > 0 else None

    def _serialize_style_tc_pr(self, tc_pr: dict[str, Any] | None) -> ET.Element | None:
        """Serialize a table-style ``tc_pr`` dict into ``<w:tcPr>``."""
        if not tc_pr:
            return None
        el = ET.Element(_w("tcPr"))
        bds = tc_pr.get("borders") or {}
        if bds:
            bds_el = ET.SubElement(el, _w("tcBorders"))
            for b_tag in (
                "top",
                "left",
                "bottom",
                "right",
                "insideH",
                "insideV",
                "tl2br",
                "tr2bl",
            ):
                if b_tag in bds:
                    bp = bds[b_tag]
                    b_el = ET.SubElement(bds_el, _w(b_tag))
                    b_el.set(_w("val"), bp.val)
                    b_el.set(_w("sz"), str(int(round(bp.sz * 8.0))))
                    b_el.set(_w("space"), "0")
                    b_el.set(_w("color"), _clean_hex(bp.color) or "auto")
                    _set_border_effects(b_el, bp)
        shd = tc_pr.get("shd")
        if shd and (shd.fill != "auto" or shd.val != "clear" or shd.theme_attrs):
            shd_el = ET.SubElement(el, _w("shd"))
            shd_el.set(_w("val"), shd.val)
            shd_el.set(_w("color"), _clean_hex(shd.color) or "auto")
            shd_el.set(_w("fill"), _clean_hex(shd.fill) or "auto")
            for k, v in (shd.theme_attrs or {}).items():
                shd_el.set(_w(k), str(v))
        mar = tc_pr.get("tc_mar") or {}
        if mar:
            mar_el = ET.SubElement(el, _w("tcMar"))
            for side, tag_name in (("t", "top"), ("l", "left"), ("b", "bottom"), ("r", "right")):
                if side in mar:
                    s_el = ET.SubElement(mar_el, _w(tag_name))
                    s_el.set(_w("w"), str(pt_to_dxa(float(mar[side]))))
                    s_el.set(_w("type"), "dxa")
        if tc_pr.get("v_align"):
            va = ET.SubElement(el, _w("vAlign"))
            va.set(_w("val"), str(tc_pr["v_align"]))
        return el if len(el) > 0 else None

    def _patch_styles_xml(self, original: bytes) -> bytes:
        """Apply style edits to the original styles.xml.

        Styles that still equal their loaded state keep their original element, with
        every property the model does not represent. Edited styles are rewritten, new
        ones appended and deleted ones removed. ``latentStyles`` and ``docDefaults`` are
        always carried. Returns ``original`` itself when nothing changed.
        """
        snapshot: dict[str, Style] = self.doc.keep.get("styles_snapshot") or {}
        current = {k: v for k, v in (self.doc.styles or {}).items() if isinstance(v, Style)}
        changed_ids = [k for k, st in current.items() if snapshot.get(k) != st]
        removed_ids = [k for k in snapshot if k not in current]
        if not changed_ids and not removed_ids:
            return original

        root = ET.fromstring(original)
        by_id = {el.get(_w("styleId")): el for el in root if el.tag == _w("style")}
        for s_id in removed_ids:
            el = by_id.get(s_id)
            if el is not None:
                root.remove(el)
        for s_id in changed_ids:
            new_el = self._style_element(current[s_id])
            old_el = by_id.get(s_id)
            if old_el is not None:
                root.replace(old_el, new_el)
            elif s_id in snapshot or not current[s_id].builtin:
                root.append(new_el)
        apply_ignorable(root, read_ignorable(root))
        return serialize_xml(root, standalone=True)

    def _build_styles_xml(self) -> bytes:
        """Serialize styles into word/styles.xml."""
        root = ET.Element(_w("styles"))

        # docDefaults
        doc_defaults = ET.SubElement(root, _w("docDefaults"))
        r_pr_def_parent = ET.SubElement(doc_defaults, _w("rPrDefault"))
        r_pr_def = ET.SubElement(r_pr_def_parent, _w("rPr"))
        r_fonts = ET.SubElement(r_pr_def, _w("rFonts"))
        r_fonts.set(_w("ascii"), "Times New Roman")
        r_fonts.set(_w("hAnsi"), "Times New Roman")
        r_fonts.set(_w("eastAsia"), "SimSun")
        r_fonts.set(_w("cs"), "Times New Roman")
        lang = ET.SubElement(r_pr_def, _w("lang"))
        lang.set(_w("val"), "en-US")
        lang.set(_w("eastAsia"), "zh-CN")
        def_r_pr = (getattr(self.doc, "defaults", None) or {}).get("r_pr")
        def_sz = def_r_pr.sz if def_r_pr is not None else 12.0
        sz = ET.SubElement(r_pr_def, _w("sz"))
        sz.set(_w("val"), str(round(def_sz * 2)))

        # Styles
        styles_dict = self.doc.styles or builtin_styles()
        for st in styles_dict.values():
            if isinstance(st, Style):
                root.append(self._style_element(st))

        apply_ignorable(root, None)
        return serialize_xml(root, standalone=True)

    def _needs_settings_sync(self) -> bool:
        settings = getattr(self.doc, "settings", None) or {}
        return bool(
            settings.get("watermark")
            or settings.get("autoHyphenation")
            or settings.get("displayBackgroundShape")
            or self._protection_changed()
        )

    def _protection_changed(self) -> bool:
        now = (getattr(self.doc, "settings", None) or {}).get(PROTECTION)
        return bool(now != self.doc.keep.get("protection_src"))

    def _apply_settings_to_root(self, root: ET.Element) -> None:
        settings = getattr(self.doc, "settings", None) or {}
        for name in _ON_OFF_SETTINGS:
            if name in settings:
                _set_on_off_setting(root, name, bool(settings[name]))
        if self._protection_changed():
            _set_on_off_setting(root, PROTECTION, False)
            if isinstance(settings.get(PROTECTION), dict):
                _set_on_off_setting(root, PROTECTION, True)
                for name, value in settings[PROTECTION].items():
                    root.find(_w(PROTECTION)).set(_w(name), str(value))
        if settings.get("autoHyphenation"):
            if root.find(_w("autoHyphenation")) is None:
                ET.SubElement(root, _w("autoHyphenation"))
        wm = settings.get("watermark")
        doc_vars = root.find(_w("docVars"))
        if isinstance(wm, dict) and wm:
            if doc_vars is None:
                doc_vars = ET.SubElement(root, _w("docVars"))
            target_var = None
            for dv in doc_vars.findall(_w("docVar")):
                if dv.get(_w("name")) == "atb_watermark":
                    target_var = dv
                    break
            if target_var is None:
                target_var = ET.SubElement(doc_vars, _w("docVar"))
                target_var.set(_w("name"), "atb_watermark")
            target_var.set(_w("val"), json.dumps(wm, ensure_ascii=False, separators=(",", ":")))
        elif doc_vars is not None:
            for dv in list(doc_vars.findall(_w("docVar"))):
                if dv.get(_w("name")) == "atb_watermark":
                    doc_vars.remove(dv)

    def _patch_settings_xml(self, original: bytes) -> bytes:
        root = ET.fromstring(original)
        self._apply_settings_to_root(root)
        return serialize_xml(root, standalone=True)

    def _build_settings_xml(self) -> bytes:
        """Serialize settings into word/settings.xml."""
        root = ET.Element(_w("settings"))
        zoom = ET.SubElement(root, _w("zoom"))
        zoom.set(_w("percent"), "100")
        tab = ET.SubElement(root, _w("defaultTabStop"))
        tab.set(_w("val"), "720")
        self._apply_settings_to_root(root)
        return serialize_xml(root, standalone=True)

    def _build_fonts_xml(self) -> bytes:
        """Serialize fonts into word/fontTable.xml."""
        root = ET.Element(_w("fonts"))
        classes = self.doc.props.get("font_classes", {})
        fonts = self.doc.props.get("fonts", ["Times New Roman", "Arial", "SimSun", "Calibri"])
        for font_name in fonts:
            f_elem = ET.SubElement(root, _w("font"))
            f_elem.set(_w("name"), font_name)
            if font_name in classes:
                ET.SubElement(f_elem, _w("family")).set(_w("val"), classes[font_name])
        return serialize_xml(root, standalone=True)

    def _build_drawing_container(
        self, item: DrawingObject, doc_id: int, name: str, descr: str
    ) -> tuple[ET.Element, ET.Element]:
        """Build ``<w:drawing>`` wrapper and return ``(drawing, graphicData)``."""
        drawing_el = ET.Element(_w("drawing"))
        cx = _pt_to_emu(max(1.0, float(item.width)))
        cy = _pt_to_emu(max(1.0, float(item.height)))
        fp = item.float_pr
        if fp is not None:
            container = ET.SubElement(drawing_el, _wp("anchor"))
            container.set("distT", _pt_to_emu(fp.dist.top))
            container.set("distB", _pt_to_emu(fp.dist.bottom))
            container.set("distL", _pt_to_emu(fp.dist.left))
            container.set("distR", _pt_to_emu(fp.dist.right))
            container.set("simplePos", "1" if fp.use_simple_pos else "0")
            container.set("relativeHeight", str(max(0, int(fp.z_index))))
            behind = bool(fp.behind or fp.wrap == WrapMode.BEHIND)
            container.set("behindDoc", "1" if behind else "0")
            container.set("locked", "1" if fp.locked else "0")
            container.set("layoutInCell", "1" if fp.layout_in_cell else "0")
            container.set("allowOverlap", "1" if fp.allow_overlap else "0")

            simple_pos = ET.SubElement(container, _wp("simplePos"))
            simple_pos.set("x", _pt_to_emu(fp.simple_pos[0]))
            simple_pos.set("y", _pt_to_emu(fp.simple_pos[1]))

            pos_h = ET.SubElement(container, _wp("positionH"))
            pos_h.set("relativeFrom", fp.pos_h.rel or "column")
            if fp.pos_h.align:
                al = ET.SubElement(pos_h, _wp("align"))
                al.text = fp.pos_h.align
            elif fp.pos_h.percent is not None:
                pct = ET.SubElement(pos_h, f"{{{NS_WP14}}}pctPosHOffset", nsmap={"wp14": NS_WP14})
                pct.text = str(int(round(fp.pos_h.percent * 1000)))
            else:
                off = ET.SubElement(pos_h, _wp("posOffset"))
                off.text = _pt_to_emu(fp.pos_h.offset)

            pos_v = ET.SubElement(container, _wp("positionV"))
            pos_v.set("relativeFrom", fp.pos_v.rel or "paragraph")
            if fp.pos_v.align:
                al = ET.SubElement(pos_v, _wp("align"))
                al.text = fp.pos_v.align
            elif fp.pos_v.percent is not None:
                pct = ET.SubElement(pos_v, f"{{{NS_WP14}}}pctPosVOffset", nsmap={"wp14": NS_WP14})
                pct.text = str(int(round(fp.pos_v.percent * 1000)))
            else:
                off = ET.SubElement(pos_v, _wp("posOffset"))
                off.text = _pt_to_emu(fp.pos_v.offset)

            ext = ET.SubElement(container, _wp("extent"))
            ext.set("cx", cx)
            ext.set("cy", cy)
            _set_effect_extent(ET.SubElement(container, _wp("effectExtent")), item)

            wrap_side = {
                WrapSide.LEFT: "left",
                WrapSide.RIGHT: "right",
                WrapSide.LARGEST: "largest",
                WrapSide.BOTH: "bothSides",
            }.get(fp.side, "bothSides")
            if fp.wrap == WrapMode.SQUARE:
                w_el = ET.SubElement(container, _wp("wrapSquare"))
                w_el.set("wrapText", wrap_side)
            elif fp.wrap in (WrapMode.TIGHT, WrapMode.THROUGH):
                tag = "wrapTight" if fp.wrap == WrapMode.TIGHT else "wrapThrough"
                w_el = ET.SubElement(container, _wp(tag))
                w_el.set("wrapText", wrap_side)
                poly = fp.wrap_polygon or [(0, 0), (0, 1), (1, 1), (1, 0), (0, 0)]
                poly_el = ET.SubElement(w_el, _wp("wrapPolygon"))
                poly_el.set("edited", "1" if fp.wrap_polygon_edited else "0")
                for i, (px, py) in enumerate(poly):
                    pt_el = ET.SubElement(poly_el, _wp("start" if i == 0 else "lineTo"))
                    pt_el.set("x", str(int(round(px * 21600))))
                    pt_el.set("y", str(int(round(py * 21600))))
            elif fp.wrap == WrapMode.TOP_BOTTOM:
                ET.SubElement(container, _wp("wrapTopAndBottom"))
            else:
                ET.SubElement(container, _wp("wrapNone"))
        else:
            container = ET.SubElement(drawing_el, _wp("inline"))
            container.set("distT", "0")
            container.set("distB", "0")
            container.set("distL", "0")
            container.set("distR", "0")
            ext = ET.SubElement(container, _wp("extent"))
            ext.set("cx", cx)
            ext.set("cy", cy)
            _set_effect_extent(ET.SubElement(container, _wp("effectExtent")), item)

        doc_pr = ET.SubElement(container, _wp("docPr"))
        doc_pr.set("id", str(doc_id))
        doc_pr.set("name", name)
        if item.hidden:
            doc_pr.set("hidden", "1")
        if descr:
            doc_pr.set("descr", descr)
        ET.SubElement(container, _wp("cNvGraphicFramePr"))
        graphic = ET.SubElement(container, _a("graphic"))
        graphic_data = ET.SubElement(graphic, _a("graphicData"))
        if fp is not None:  # wp14:sizeRelH / sizeRelV follow a:graphic
            for tag, pct_tag, rel in (
                ("sizeRelH", "pctWidth", fp.size_rel_h),
                ("sizeRelV", "pctHeight", fp.size_rel_v),
            ):
                if rel is None:
                    continue
                el = ET.SubElement(container, f"{{{NS_WP14}}}{tag}", nsmap={"wp14": NS_WP14})
                el.set("relativeFrom", rel[0])
                pct = ET.SubElement(el, f"{{{NS_WP14}}}{pct_tag}")
                pct.text = str(int(round(rel[1] * 100000)))
        return drawing_el, graphic_data

    def _stored_drawing(self, item: PictureItem) -> ET.Element:
        """The XML ``item`` was read with, brought up to date with the model."""
        assert item.raw_xml is not None
        elem = ET.fromstring(normalize_strict_namespaces(item.raw_xml) or item.raw_xml)
        patch_drawing_geometry(elem, item)
        if isinstance(item, ShapeItem) and not item.children:
            patch_text_link(elem, self._text_links.get(id(item)))
        if isinstance(item, ShapeItem) and getattr(item, "_story_edited", False):
            self._sync_txbx_content(elem, item)
        if picture_was_changed(item):
            relink_picture(self, elem, item)
        return elem

    def _rev_id(self) -> str:
        self._rev_seq += 1
        return str(self._rev_seq)

    def _sync_txbx_content(self, elem: Any, item: ShapeItem) -> None:
        """Rewrite every ``w:txbxContent`` of a loaded shape from its edited story (#513).

        Both the DrawingML text box and its VML fallback carry the text, so both are
        replaced; everything else in the shape's verbatim XML is kept.
        """
        if item.story is None:
            return
        blocks = list(item.story.blocks) or [Paragraph()]
        for content in list(elem.iter(_w("txbxContent"))):
            for child in list(content):
                content.remove(child)
            self._serialize_block_sequence(content, blocks)

    def _build_shape_drawing_elem(self, item: ShapeItem) -> ET.Element:
        """Build ``<w:drawing>`` containing ``<wps:wsp>`` for a newly created ``ShapeItem``."""
        if item.children:
            return build_group(self, item)
        doc_id = self._alloc_drawing_id(int(getattr(item, "id", 0) or 0))
        name = item.name or f"Shape {doc_id}"
        descr = getattr(item, "alt_text", "") or ""
        drawing_el, graphic_data = self._build_drawing_container(item, doc_id, name, descr)
        graphic_data.set("uri", NS_WPS)

        cx = _pt_to_emu(max(1.0, float(item.width)))
        cy = _pt_to_emu(max(1.0, float(item.height)))

        wsp = ET.SubElement(graphic_data, _wps("wsp"))
        c_nv_pr = ET.SubElement(wsp, _wps("cNvPr"))
        c_nv_pr.set("id", str(doc_id))
        c_nv_pr.set("name", name)

        c_nv_sp_pr = ET.SubElement(wsp, _wps("cNvSpPr"))
        if item.story is not None or item.chain is not None:
            c_nv_sp_pr.set("txBox", "1")

        sp_pr = ET.SubElement(wsp, _wps("spPr"))
        xfrm = ET.SubElement(sp_pr, _a("xfrm"))
        if item.rotation:
            xfrm.set("rot", str(int(round(float(item.rotation) * 60000))))
        if item.flip_h:
            xfrm.set("flipH", "1")
        if item.flip_v:
            xfrm.set("flipV", "1")
        off = ET.SubElement(xfrm, _a("off"))
        off.set("x", "0")
        off.set("y", "0")
        ext = ET.SubElement(xfrm, _a("ext"))
        ext.set("cx", cx)
        ext.set("cy", cy)

        if (item.geometry == "custom" or item.custom_path) and getattr(item, "custom_path", None):
            self._write_cust_geom(sp_pr, item)
        else:
            prst_geom = ET.SubElement(sp_pr, _a("prstGeom"))
            prst_geom.set("prst", item.geometry or "rect")
            av_lst = ET.SubElement(prst_geom, _a("avLst"))
            for k, v in (getattr(item, "adjustments", None) or {}).items():
                gd = ET.SubElement(av_lst, _a("gd"))
                gd.set("name", str(k))
                gd.set("fmla", f"val {int(round(float(v)))}")

        self._write_shape_fill(sp_pr, item.fill)

        ln_w = getattr(item.line, "width", 1.0) if item.line is not None else 1.0
        ln = ET.SubElement(sp_pr, _a("ln"))
        ln.set("w", _pt_to_emu(ln_w))
        if item.line is not None:
            cap = getattr(item.line, "cap", "flat")
            if cap in ("flat", "rnd", "sq") and cap != "flat":
                ln.set("cap", cap)
            cmpd = getattr(item.line, "cmpd", "sng")
            if cmpd and cmpd != "sng":
                ln.set("cmpd", cmpd)
        line_vis = bool(getattr(item.line, "visible", False)) if item.line is not None else False
        line_color = (
            _clean_hex(getattr(item.line, "color", None)) if item.line is not None else None
        )
        if line_vis and line_color and line_color != "auto":
            sf = ET.SubElement(ln, _a("solidFill"))
            clr = ET.SubElement(sf, _a("srgbClr"))
            clr.set("val", line_color)
            l_alpha = float(getattr(item.line, "alpha", 1.0))
            if l_alpha < 0.999:
                ET.SubElement(clr, _a("alpha")).set(
                    "val", str(int(round(max(0.0, l_alpha) * 100000)))
                )
        else:
            ET.SubElement(ln, _a("noFill"))
        if item.line is not None:
            self._write_line_ends(ln, item.line)
        self._write_shadow(sp_pr, item)

        if item.story is not None:
            txbx = ET.SubElement(wsp, _wps("txbx"))
            txbx_content = ET.SubElement(txbx, _w("txbxContent"))
            blocks = item.story.blocks if item.story.blocks else [Paragraph()]
            self._serialize_block_sequence(txbx_content, blocks)

        insets = item.insets if len(getattr(item, "insets", ())) == 4 else (7.2, 3.6, 7.2, 3.6)
        body_pr = ET.SubElement(wsp, _wps("bodyPr"))
        write_text_link(wsp, self._text_links.get(id(item)))
        body_pr.set("lIns", _pt_to_emu(insets[0]))
        body_pr.set("tIns", _pt_to_emu(insets[1]))
        body_pr.set("rIns", _pt_to_emu(insets[2]))
        body_pr.set("bIns", _pt_to_emu(insets[3]))
        body_pr.set("anchor", item.v_anchor or "t")
        if item.text_wrap == "none":
            body_pr.set("wrap", "none")
        warp = (item.raw_data or {}).get("dml_text_warp")
        if warp:
            warp_el = ET.SubElement(body_pr, _a("prstTxWarp"))
            warp_el.set("prst", warp["preset"])
            guides = ET.SubElement(warp_el, _a("avLst"))
            for name, value in warp["guides"].items():
                ET.SubElement(guides, _a("gd"), {"name": name, "fmla": f"val {round(value)}"})
        if item.autofit == "shape":
            ET.SubElement(body_pr, _a("spAutoFit"))
        elif item.autofit == "norm":
            ET.SubElement(body_pr, _a("normAutofit"))

        return drawing_el

    def _build_picture_drawing_elem(self, item: PictureItem) -> ET.Element | None:
        """Build ``<w:drawing>`` containing ``<pic:pic>`` and register media part/relationship."""
        if is_new_object(item):
            return build_object(self, item)
        raw_data = item.raw_data if isinstance(item.raw_data, dict) else {}
        img_bytes = raw_data.get("bytes")
        if isinstance(img_bytes, bytearray):
            img_bytes = bytes(img_bytes)
        if not isinstance(img_bytes, bytes) and self.source_pkg is not None and item.image_part:
            cand = item.image_part.lstrip("/")
            if not cand.startswith("word/") and not cand.startswith("docProps/"):
                cand = resolve_part_uri(self._main_path, cand)
            if self.source_pkg.has_part(cand):
                img_bytes = self.source_pkg.read_part(cand)
        if not isinstance(img_bytes, bytes) or not img_bytes:
            return None

        ext = (
            str(raw_data.get("ext") or Path(item.image_part or "").suffix or "png")
            .lstrip(".")
            .lower()
            or "png"
        )
        mime_type = _IMAGE_MIME_TYPES.get(ext, "image/png")

        idx = 1
        while True:
            rel_target = f"media/image{idx}.{ext}"
            part_path = resolve_part_uri(self._main_path, rel_target)
            in_src = self.source_pkg is not None and self.source_pkg.has_part(part_path)
            if not in_src and part_path not in self._added_media:
                break
            idx += 1

        self._added_media[part_path] = (bytes(img_bytes), mime_type)
        r_id = self._gen_r_id()
        self.rels.append(Relationship(id=r_id, type=REL_IMAGE, target=rel_target))

        doc_id = self._alloc_drawing_id(int(getattr(item, "id", 0) or 0))
        name = item.name or f"Picture {doc_id}"
        descr = getattr(item, "alt_text", "") or ""
        drawing_el, graphic_data = self._build_drawing_container(item, doc_id, name, descr)
        graphic_data.set("uri", NS_PIC)

        cx = _pt_to_emu(max(1.0, float(item.width)))
        cy = _pt_to_emu(max(1.0, float(item.height)))

        pic = ET.SubElement(graphic_data, _pic("pic"))
        nv_pic_pr = ET.SubElement(pic, _pic("nvPicPr"))
        c_nv_pr = ET.SubElement(nv_pic_pr, _pic("cNvPr"))
        c_nv_pr.set("id", str(doc_id))
        c_nv_pr.set("name", name)
        if descr:
            c_nv_pr.set("descr", descr)
        ET.SubElement(nv_pic_pr, _pic("cNvPicPr"))

        blip_fill = ET.SubElement(pic, _pic("blipFill"))
        blip = ET.SubElement(blip_fill, _a("blip"))
        blip.set(_r("embed"), r_id)
        self._write_blip_effects(blip, item)
        crop = getattr(item, "crop", None)
        if crop is not None and any(
            abs(float(getattr(crop, s, 0.0) or 0.0)) > 1e-6
            for s in ("left", "top", "right", "bottom")
        ):
            src_rect = ET.SubElement(blip_fill, _a("srcRect"))
            for attr, side in (("l", "left"), ("t", "top"), ("r", "right"), ("b", "bottom")):
                val = int(round(float(getattr(crop, side, 0.0) or 0.0) * 100000.0))
                if val:
                    src_rect.set(attr, str(val))
        stretch = ET.SubElement(blip_fill, _a("stretch"))
        ET.SubElement(stretch, _a("fillRect"))

        sp_pr = ET.SubElement(pic, _pic("spPr"))
        xfrm = ET.SubElement(sp_pr, _a("xfrm"))
        if item.rotation:
            xfrm.set("rot", str(int(round(float(item.rotation) * 60000))))
        if getattr(item, "flip_h", False):
            xfrm.set("flipH", "1")
        if getattr(item, "flip_v", False):
            xfrm.set("flipV", "1")
        off = ET.SubElement(xfrm, _a("off"))
        off.set("x", "0")
        off.set("y", "0")
        ext_el = ET.SubElement(xfrm, _a("ext"))
        ext_el.set("cx", cx)
        ext_el.set("cy", cy)
        prst_geom = ET.SubElement(sp_pr, _a("prstGeom"))
        prst_geom.set("prst", "rect")
        ET.SubElement(prst_geom, _a("avLst"))
        line = getattr(item, "line", None)
        if line is not None and getattr(line, "visible", False):
            ln = ET.SubElement(sp_pr, _a("ln"))
            ln.set("w", _pt_to_emu(float(getattr(line, "width", 0.75) or 0.75)))
            clr = ET.SubElement(ET.SubElement(ln, _a("solidFill")), _a("srgbClr"))
            clr.set("val", _clean_hex(getattr(line, "color", None)) or "000000")
            self._write_line_ends(ln, line)
        self._write_shadow(sp_pr, item)

        return drawing_el

    def _write_blip_effects(self, blip: Any, item: Any) -> None:
        """Brightness, contrast and colour mode as ``a:blip`` effects (#514)."""
        mode = color_mode(item)
        if mode == "gray":
            ET.SubElement(blip, _a("grayscl"))
        elif mode == "bw":
            ET.SubElement(blip, _a("biLevel")).set("thresh", "50000")
        lum = luminance_element(item)
        if lum is not None:
            blip.append(lum)

    def _write_cust_geom(self, sp_pr: Any, item: Any) -> None:
        cust = ET.SubElement(sp_pr, _a("custGeom"))
        ET.SubElement(cust, _a("avLst"))
        ET.SubElement(cust, _a("gdLst"))
        ET.SubElement(cust, _a("ahLst"))
        ET.SubElement(cust, _a("cxnLst"))
        rect = ET.SubElement(cust, _a("rect"))
        for k, v in (("l", "0"), ("t", "0"), ("r", "r"), ("b", "b")):
            rect.set(k, v)
        path_lst = ET.SubElement(cust, _a("pathLst"))
        for p_info in (item.custom_path or {}).get("paths", []):
            p_el = ET.SubElement(path_lst, _a("path"))
            pw = p_info.get("w")
            ph = p_info.get("h")
            if pw:
                p_el.set("w", str(int(round(float(pw)))))
            if ph:
                p_el.set("h", str(int(round(float(ph)))))
            if p_info.get("fill") and p_info.get("fill") != "norm":
                p_el.set("fill", str(p_info["fill"]))
            for cmd in p_info.get("cmds", []):
                op = cmd[0]
                if op == "M" and len(cmd) >= 3:
                    pt = ET.SubElement(ET.SubElement(p_el, _a("moveTo")), _a("pt"))
                    pt.set("x", str(int(round(float(cmd[1])))))
                    pt.set("y", str(int(round(float(cmd[2])))))
                elif op == "L" and len(cmd) >= 3:
                    pt = ET.SubElement(ET.SubElement(p_el, _a("lnTo")), _a("pt"))
                    pt.set("x", str(int(round(float(cmd[1])))))
                    pt.set("y", str(int(round(float(cmd[2])))))
                elif op == "C" and len(cmd) >= 7:
                    cb = ET.SubElement(p_el, _a("cubicBezTo"))
                    for i in (1, 3, 5):
                        pt = ET.SubElement(cb, _a("pt"))
                        pt.set("x", str(int(round(float(cmd[i])))))
                        pt.set("y", str(int(round(float(cmd[i + 1])))))
                elif op == "Q" and len(cmd) >= 5:
                    qb = ET.SubElement(p_el, _a("quadBezTo"))
                    for i in (1, 3):
                        pt = ET.SubElement(qb, _a("pt"))
                        pt.set("x", str(int(round(float(cmd[i])))))
                        pt.set("y", str(int(round(float(cmd[i + 1])))))
                elif op == "A" and len(cmd) >= 5:
                    arc = ET.SubElement(p_el, _a("arcTo"))
                    arc.set("wR", str(int(round(float(cmd[1])))))
                    arc.set("hR", str(int(round(float(cmd[2])))))
                    arc.set("stAng", str(int(round(float(cmd[3]) * 60000.0))))
                    arc.set("swAng", str(int(round(float(cmd[4]) * 60000.0))))
                elif op == "Z":
                    ET.SubElement(p_el, _a("close"))

    def _write_srgb(self, parent: Any, hex_str: str | None, alpha: float = 1.0) -> None:
        clr = ET.SubElement(parent, _a("srgbClr"))
        clr.set("val", _clean_hex(hex_str) or "000000")
        if alpha < 0.999:
            ET.SubElement(clr, _a("alpha")).set(
                "val", str(int(round(max(0.0, min(1.0, float(alpha))) * 100000)))
            )

    def _write_shape_fill(self, sp_pr: Any, fill: Any) -> None:
        fill_kind = getattr(fill, "kind", "none") if fill is not None else "none"
        if fill_kind == "solid":
            fill_color = _clean_hex(getattr(fill, "color", None))
            if fill_color and fill_color != "auto":
                sf = ET.SubElement(sp_pr, _a("solidFill"))
                self._write_srgb(sf, fill_color, float(getattr(fill, "alpha", 1.0)))
                return
        elif fill_kind == "gradient" and getattr(fill, "stops", None):
            gf = ET.SubElement(sp_pr, _a("gradFill"))
            gs_lst = ET.SubElement(gf, _a("gsLst"))
            for pos, col, alpha in sorted(fill.stops, key=lambda s: s[0]):
                gs = ET.SubElement(gs_lst, _a("gs"))
                gs.set("pos", str(int(round(max(0.0, min(1.0, float(pos))) * 100000))))
                self._write_srgb(gs, col, float(alpha))
            gtype = getattr(fill, "grad_type", "lin") or "lin"
            if gtype == "lin":
                lin = ET.SubElement(gf, _a("lin"))
                lin.set("ang", str(int(round((float(getattr(fill, "angle", 90.0)) % 360) * 60000))))
            else:
                pel = ET.SubElement(gf, _a("path"))
                pel.set("path", gtype)
                ftr = getattr(fill, "fill_to_rect", None)
                if ftr is not None:
                    f_el = ET.SubElement(pel, _a("fillToRect"))
                    for k, v in zip(("l", "t", "r", "b"), ftr):
                        f_el.set(k, str(int(round(float(v) * 100000))))
            return
        elif fill_kind == "pattern":
            pf = ET.SubElement(sp_pr, _a("pattFill"))
            pf.set("prst", str(getattr(fill, "pattern", "pct50") or "pct50"))
            self._write_srgb(
                ET.SubElement(pf, _a("fgClr")),
                getattr(fill, "color", "#000000"),
                float(getattr(fill, "alpha", 1.0)),
            )
            self._write_srgb(
                ET.SubElement(pf, _a("bgClr")),
                getattr(fill, "bg_color", "#FFFFFF"),
                float(getattr(fill, "bg_alpha", 1.0)),
            )
            return
        elif fill_kind == "blip" and getattr(fill, "image_bytes", None):
            img_bytes = bytes(fill.image_bytes)
            idx = 1
            while True:
                rel_target = f"media/shape_fill_{idx}.png"
                part_path = resolve_part_uri(self._main_path, rel_target)
                in_src = self.source_pkg is not None and self.source_pkg.has_part(part_path)
                if not in_src and part_path not in self._added_media:
                    break
                idx += 1
            self._added_media[part_path] = (img_bytes, "image/png")
            r_id = self._gen_r_id()
            self.rels.append(Relationship(id=r_id, type=REL_IMAGE, target=rel_target))
            bf = ET.SubElement(sp_pr, _a("blipFill"))
            ET.SubElement(bf, _a("blip")).set(_r("embed"), r_id)
            if getattr(fill, "blip_tile", False):
                ET.SubElement(bf, _a("tile"))
            else:
                place = ET.SubElement(ET.SubElement(bf, _a("stretch")), _a("fillRect"))
                for side, part in zip("ltrb", getattr(fill, "fill_rect", None) or (), strict=False):
                    if part:
                        place.set(side, str(round(part * 100000)))
            return
        ET.SubElement(sp_pr, _a("noFill"))

    def _write_line_ends(self, ln: Any, line: Any) -> None:
        """``a:prstDash`` / ``a:custDash``, join, and arrow heads in schema order."""
        custom_dash = getattr(line, "custom_dash", None)
        if custom_dash:
            cd = ET.SubElement(ln, _a("custDash"))
            for i in range(0, len(custom_dash), 2):
                d_v = custom_dash[i]
                sp_v = custom_dash[i + 1] if i + 1 < len(custom_dash) else d_v
                ds = ET.SubElement(cd, _a("ds"))
                ds.set("d", str(int(round(float(d_v) * 100000))))
                ds.set("sp", str(int(round(float(sp_v) * 100000))))
        else:
            dash = {
                "dot": "sysDot",
                "sysDot": "sysDot",
                "sysDash": "sysDash",
                "dash": "dash",
                "lgDash": "lgDash",
                "dashDot": "dashDot",
                "sysDashDot": "sysDashDot",
                "lgDashDot": "lgDashDot",
                "dashDotDot": "lgDashDotDot",
                "lgDashDotDot": "lgDashDotDot",
                "sysDashDotDot": "sysDashDotDot",
            }
            val = dash.get(str(getattr(line, "dash", "solid") or "solid"))
            if val:
                ET.SubElement(ln, _a("prstDash")).set("val", val)
        join = getattr(line, "join", "miter")
        if join in ("round", "bevel"):
            ET.SubElement(ln, _a(join))
        elif getattr(line, "miter_limit", None) is not None:
            ET.SubElement(ln, _a("miter")).set("lim", str(round(line.miter_limit * 100000)))
        for tag, end in (
            ("headEnd", getattr(line, "head", None)),
            ("tailEnd", getattr(line, "tail", None)),
        ):
            if isinstance(end, dict) and end.get("type", "none") != "none":
                el = ET.SubElement(ln, _a(tag))
                for key in ("type", "w", "len"):
                    if end.get(key):
                        el.set(key, str(end[key]))

    def _write_shadow(self, sp_pr: Any, item: Any) -> None:
        """Drop shadow (``a:outerShdw``) and glow (``a:glow``) in ``a:effectLst``."""
        from atboffice.modules.writer.models.picture_style import shadow_spec

        spec = shadow_spec(item)
        raw = getattr(item, "raw_data", None)
        glow = raw.get("glow") if isinstance(raw, dict) else None
        if spec is None and not isinstance(glow, dict):
            return
        eff_lst = ET.SubElement(sp_pr, _a("effectLst"))
        if isinstance(glow, dict):
            gl = ET.SubElement(eff_lst, _a("glow"))
            gl.set("rad", _pt_to_emu(float(glow.get("rad", 4.0))))
            self._write_srgb(gl, str(glow.get("color", "#FFC000")), float(glow.get("alpha", 0.6)))
        if spec is not None:
            shdw = ET.SubElement(eff_lst, _a("outerShdw"))
            shdw.set("blurRad", _pt_to_emu(float(spec["blur"])))
            shdw.set("dist", _pt_to_emu(float(spec["dist"])))
            shdw.set("dir", str(int(round(float(spec["angle"]) % 360 * 60000))))
            shdw.set("algn", "tl")
            shdw.set("rotWithShape", "0")
            self._write_srgb(shdw, str(spec["color"]), float(spec["alpha"]))

    def _build_comments_xml(self, part_path: str) -> bytes:
        """Serialize ``doc.comments`` into ``word/comments.xml``."""
        root = self._story_root("comments", part_path)
        for cid, cm in self.doc.comments.items():
            cm_el = ET.SubElement(root, _w("comment"))
            cm_el.set(_w("id"), str(cid))
            if isinstance(cm, dict):
                author = str(cm.get("author", "Author") or "Author")
                initials = str(cm.get("initials", "") or "")
                date = str(cm.get("date", "") or "")
                raw_blocks = cm.get("blocks")
                if raw_blocks is not None:
                    blocks = list(raw_blocks) or [Paragraph()]
                else:
                    txt = str(cm.get("text", "") or "")
                    blocks = [Paragraph(runs=[TextItem(text=txt)])] if txt else [Paragraph()]
            else:
                author = str(getattr(cm, "author", "Author") or "Author")
                initials = str(getattr(cm, "initials", "") or "")
                date = str(getattr(cm, "date", "") or "")
                blocks = list(getattr(cm, "blocks", None) or []) or [Paragraph()]

            cm_el.set(_w("author"), author)
            if initials:
                cm_el.set(_w("initials"), initials)
            if date:
                cm_el.set(_w("date"), date)
            self._serialize_block_sequence(cm_el, blocks)

        return self._story_xml(root, part_path)

    def _referenced_num_ids(self) -> set[str]:
        """Collect all numbering IDs referenced by paragraphs across the document."""
        ids: set[str] = set()

        def _walk(blocks: list[Any]) -> None:
            for blk in blocks:
                if isinstance(blk, Paragraph):
                    if blk.p_pr and blk.p_pr.num is not None and blk.p_pr.num.id:
                        xml_id = _xml_num_id(blk.p_pr.num.id)
                        if xml_id != "0":
                            ids.add(xml_id)
                elif isinstance(blk, Table):
                    for row in blk.rows:
                        for cell in row.cells:
                            _walk(cell.blocks)

        _walk(self.doc.main.blocks)
        for st in (self.doc.hf or {}).values():
            _walk(st.blocks)
        return ids

    def _needs_numbering_xml(self) -> bool:
        if self.source_pkg is not None:
            num_part = self.doc.keep.get("numbering_part") or resolve_part_uri(
                self._main_path, "numbering.xml"
            )
            if self.source_pkg.has_part(num_part):
                return False
        nums = (getattr(self.doc, "numbering", None) or {}).get("nums") or {}
        return bool(nums or self._referenced_num_ids())

    def _sync_notes_and_numbering_rels(self) -> None:
        if self.doc.fn and not any(r.type == REL_FOOTNOTES for r in self.rels):
            self.rels.append(
                Relationship(id=self._gen_r_id(), type=REL_FOOTNOTES, target="footnotes.xml")
            )
        if self.doc.en and not any(r.type == REL_ENDNOTES for r in self.rels):
            self.rels.append(
                Relationship(id=self._gen_r_id(), type=REL_ENDNOTES, target="endnotes.xml")
            )
        if self._needs_numbering_xml() and not any(r.type == REL_NUMBERING for r in self.rels):
            self.rels.append(
                Relationship(id=self._gen_r_id(), type=REL_NUMBERING, target="numbering.xml")
            )

    def _write_notes_and_numbering_parts(self, writer: PackageWriter, incremental: bool) -> None:
        def _path(rel_type: str, default_name: str) -> str:
            rel = next((r for r in self.rels if r.type == rel_type), None)
            return resolve_part_uri(self._main_path, rel.target if rel else default_name)

        def _emit(part_path: str, payload: bytes, ct: str) -> None:
            if incremental and self.source_pkg is not None and self.source_pkg.has_part(part_path):
                writer.replace_part(part_path, payload, ct)
            else:
                writer.add_part(part_path, payload, ct)

        if self.doc.fn:
            path = _path(REL_FOOTNOTES, "footnotes.xml")
            _emit(path, self._build_notes_xml("fn", path), CT_FOOTNOTES)
        if self.doc.en:
            path = _path(REL_ENDNOTES, "endnotes.xml")
            _emit(path, self._build_notes_xml("en", path), CT_ENDNOTES)
        if self._needs_numbering_xml():
            path = _path(REL_NUMBERING, "numbering.xml")
            _emit(path, self._build_numbering_xml(), CT_NUMBERING)

    def _build_notes_xml(self, kind: str, part_path: str) -> bytes:
        is_en = kind == "en"
        root_tag = "endnotes" if is_en else "footnotes"
        item_tag = "endnote" if is_en else "footnote"
        notes = self.doc.en if is_en else self.doc.fn
        custom = {  # notes with a mark of the person's own instead of a number
            str(item.note_id)
            for p in self.doc.main.paras
            for item in p.runs
            if isinstance(item, NoteRefItem) and item.kind == kind and item.custom_mark
        }

        root = self._story_root(root_tag, part_path)
        kept: dict[str, str] = self.doc.keep.get(f"{kind}_special") or {}
        if not kept.keys().isdisjoint(str(nid) for nid in notes):
            logger.warning("A note uses the number of a separator in %s.xml", root_tag)
            kept = {}
        for xml in kept.values():
            root.append(ET.fromstring(xml))
        for sep_id, sep_type in (
            () if kept else (("-1", "separator"), ("0", "continuationSeparator"))
        ):
            sep_el = ET.SubElement(root, _w(item_tag))
            sep_el.set(_w("type"), sep_type)
            sep_el.set(_w("id"), sep_id)
            p_el = ET.SubElement(sep_el, _w("p"))
            r_el = ET.SubElement(p_el, _w("r"))
            ET.SubElement(r_el, _w(sep_type))

        for nid, story in notes.items():
            el = ET.SubElement(root, _w(item_tag))
            el.set(_w("id"), str(nid))
            blocks = list(getattr(story, "blocks", None) or []) or [Paragraph()]
            self._serialize_block_sequence(el, blocks)
            mark = getattr(story, "number_mark", None)
            if mark is None and str(nid) not in custom:  # a note made here
                mark = RunProperties(vert="superscript")
            first = next(el.iter(_w("p")), None)
            if mark and first is not None:
                # Word shows no number beside the text of a note without this (#962).
                r_el = ET.Element(_w("r"))
                r_pr_el = ET.Element(_w("rPr"))
                self._populate_r_pr(r_pr_el, mark)
                self._finish_r_pr(r_el, r_pr_el)
                ET.SubElement(r_el, _w(f"{item_tag}Ref"))
                first.insert(int(len(first) > 0 and first[0].tag == _w("pPr")), r_el)

        # A note must not refer to another note: Word calls such a file corrupt (#788).
        for ref in [*root.iter(_w("footnoteReference")), *root.iter(_w("endnoteReference"))]:
            logger.warning("Left out a note reference inside %s.xml", root_tag)
            ref.getparent().remove(ref)

        return self._story_xml(root, part_path)

    def _build_numbering_xml(self) -> bytes:
        root = ET.Element(_w("numbering"))
        ref_ids = self._referenced_num_ids()
        numbering = getattr(self.doc, "numbering", None) or {}
        abs_map: dict[str, dict[str, Any]] = dict(numbering.get("abs") or {})
        nums_map: dict[str, dict[str, Any]] = dict(numbering.get("nums") or {})

        if "1" in ref_ids and "1" not in nums_map:
            abs_map.setdefault(
                "0",
                {
                    "multi": "hybridMultilevel",
                    "levels": [
                        {
                            "ilvl": lvl,
                            "start": 1,
                            "fmt": "bullet",
                            "text": "•" if lvl % 3 == 0 else ("◦" if lvl % 3 == 1 else "▪"),
                            "jc": "left",
                            "left": 36.0 * (lvl + 1),
                            "hanging": 18.0,
                        }
                        for lvl in range(9)
                    ],
                },
            )
            nums_map["1"] = {"id": "1", "abs": "0", "ov": {}}

        if "2" in ref_ids and "2" not in nums_map:
            abs_map.setdefault(
                "1",
                {
                    "multi": "hybridMultilevel",
                    "levels": [
                        {
                            "ilvl": lvl,
                            "start": 1,
                            "fmt": "decimal",
                            "text": f"%{lvl + 1}.",
                            "jc": "left",
                            "left": 36.0 * (lvl + 1),
                            "hanging": 18.0,
                        }
                        for lvl in range(9)
                    ],
                },
            )
            nums_map["2"] = {"id": "2", "abs": "1", "ov": {}}

        for nid in sorted(ref_ids):
            if nid not in nums_map:
                abs_id = str(len(abs_map))
                abs_map[abs_id] = {
                    "multi": "hybridMultilevel",
                    "levels": [
                        {
                            "ilvl": lvl,
                            "start": 1,
                            "fmt": "decimal",
                            "text": f"%{lvl + 1}.",
                            "jc": "left",
                            "left": 36.0 * (lvl + 1),
                            "hanging": 18.0,
                        }
                        for lvl in range(9)
                    ],
                }
                nums_map[nid] = {"id": nid, "abs": abs_id, "ov": {}}

        for abs_id, abs_def in abs_map.items():
            an_el = ET.SubElement(root, _w("abstractNum"))
            an_el.set(_w("abstractNumId"), str(abs_id))
            mt = ET.SubElement(an_el, _w("multiLevelType"))
            mt.set(_w("val"), str(abs_def.get("multi") or "hybridMultilevel"))
            levels = abs_def.get("levels") or []
            for idx, lvl in enumerate(levels):
                if not lvl:
                    continue
                lvl_el = ET.SubElement(an_el, _w("lvl"))
                lvl_el.set(_w("ilvl"), str(lvl.get("ilvl", idx)))
                st = ET.SubElement(lvl_el, _w("start"))
                st.set(_w("val"), str(lvl.get("start", 1)))
                _add_level_num_fmt(lvl_el, lvl)
                txt = ET.SubElement(lvl_el, _w("lvlText"))
                txt.set(_w("val"), str(lvl.get("text") or f"%{idx + 1}."))
                jc = ET.SubElement(lvl_el, _w("lvlJc"))
                jc.set(_w("val"), str(lvl.get("jc") or "left"))
                left_pt = float(lvl.get("left", 36.0 * (idx + 1)) or 0.0)
                hang_pt = float(lvl.get("hanging", 18.0) or 0.0)
                p_pr = ET.SubElement(lvl_el, _w("pPr"))
                ind = ET.SubElement(p_pr, _w("ind"))
                ind.set(_w("left"), str(pt_to_dxa(left_pt)))
                if hang_pt > 0:
                    ind.set(_w("hanging"), str(pt_to_dxa(hang_pt)))

        for num_id, num_def in nums_map.items():
            num_el = ET.SubElement(root, _w("num"))
            num_el.set(_w("numId"), str(num_id))
            ref_el = ET.SubElement(num_el, _w("abstractNumId"))
            ref_el.set(_w("val"), str(num_def.get("abs") or "0"))

        return serialize_xml(root, standalone=True)


def _add_level_num_fmt(lvl_el: ET.Element, lvl: dict[str, Any]) -> None:
    """Add the ``w:numFmt`` of a list level, a custom one as Word 2010 writes it (#1201)."""
    fmt, pattern = str(lvl.get("fmt") or "decimal"), lvl.get("format")
    if fmt == "custom" and pattern:
        alternate = ET.SubElement(lvl_el, f"{{{NS_MC}}}AlternateContent")
        choice = ET.SubElement(alternate, f"{{{NS_MC}}}Choice", nsmap={"w14": NS_W14})
        choice.set("Requires", "w14")
        custom = ET.SubElement(choice, _w("numFmt"))
        custom.set(_w("val"), fmt)
        custom.set(_w("format"), str(pattern))
        lvl_el, fmt = ET.SubElement(alternate, f"{{{NS_MC}}}Fallback"), "decimal"
    ET.SubElement(lvl_el, _w("numFmt")).set(_w("val"), fmt)


def _doc_grid_attrs(grid: DocGridProperties) -> dict[str, str] | None:
    """The w:docGrid attributes of a section, or None when it needs no element.

    A grid nobody edited is written as it was read; a new section with Quire's default
    grid is left without one, as before.
    """
    if grid.src is not None and parse_doc_grid(grid.src) == grid:
        return dict(grid.src)
    if grid.type == "none" or grid == DocGridProperties():
        return None
    attrs = {} if grid.type == "default" else {"type": grid.type}
    attrs["linePitch"] = str(pt_to_dxa(grid.line_pitch))
    if grid.char_space:
        attrs["charSpace"] = str(grid.char_space)
    return attrs


def _finish_bookmark(mark: ET.Element, item: BookmarkStartItem | BookmarkEndItem) -> None:
    """Add the attributes the model has no field for, and the note where the mark belongs."""
    for name, value in (item.attrs or {}).items():
        mark.set(_w(name), value)
    if item.lift:
        mark.set(LIFT, str(item.lift))


def _write_width(parent: ET.Element, tag: str, width: float, w_type: str) -> None:
    """Add a CT_TblWidth element: points, or fiftieths of a percent for "pct"."""
    elem = ET.SubElement(parent, _w(tag))
    elem.set(_w("w"), str(int(round(width)) if w_type == "pct" else pt_to_dxa(width)))
    elem.set(_w("type"), w_type)


def _write_cnf_style(parent: ET.Element, cnf: dict[str, str] | None) -> None:
    """Write ``w:cnfStyle`` back with the attributes it was read with (#792)."""
    if cnf:
        el = ET.SubElement(parent, _w("cnfStyle"))
        for name, value in cnf.items():
            el.set(_w(name), value)


def _has_shd(shd: Any) -> bool:
    """True for a table or cell shading that is to be written: one that shows, or a reset
    that the file had (#957)."""
    return bool(shd) and bool(
        shd.explicit or shd.fill != "auto" or shd.val != "clear" or shd.theme_attrs
    )


def _write_shd(parent: ET.Element, shd: Any) -> None:
    """Append ``w:shd`` for paragraph/run shading, keeping theme attributes."""
    el = ET.SubElement(parent, _w("shd"))
    el.set(_w("val"), shd.val or "clear")
    el.set(_w("color"), _clean_hex(shd.color) or "auto")
    el.set(_w("fill"), _clean_hex(shd.fill) or "auto")
    for key, value in (getattr(shd, "theme_attrs", None) or {}).items():
        el.set(_w(key), value)


def write_docx(doc: Document, target: str | Path | io.BytesIO | None = None) -> bytes:
    """Convenience function to serialize Document to DOCX/DOCM bytes or file."""
    writer = DocxWriter(doc)
    return writer.write(target)
