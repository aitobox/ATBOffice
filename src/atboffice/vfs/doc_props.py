# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""OOXML document properties: ``docProps/core.xml``, ``app.xml`` and ``custom.xml``.

The same parts are used by .docx, .xlsx and .pptx packages, so File > Properties is
read from and written to the saved package here, after the editor's own writer ran.
Writing patches the existing XML in place: properties the dialog does not show (and
any vendor extensions) are kept.
"""

from __future__ import annotations

import datetime
import io
import posixpath
import zipfile
from dataclasses import dataclass, field
from typing import Any

from lxml import etree

NS_CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
NS_DC = "http://purl.org/dc/elements/1.1/"
NS_DCTERMS = "http://purl.org/dc/terms/"
NS_DCMITYPE = "http://purl.org/dc/dcmitype/"
NS_XSI = "http://www.w3.org/2001/XMLSchema-instance"
NS_EP = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"
NS_CUSTOM = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
NS_VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
NS_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"

REL_CORE = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
REL_APP = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties"
REL_CUSTOM = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"
CT_CORE = "application/vnd.openxmlformats-package.core-properties+xml"
CT_APP = "application/vnd.openxmlformats-officedocument.extended-properties+xml"
CT_CUSTOM = "application/vnd.openxmlformats-officedocument.custom-properties+xml"
CUSTOM_FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"

OOXML_SUFFIXES = {
    ".docx", ".docm", ".dotx", ".dotm",
    ".xlsx", ".xlsm", ".xltx", ".xltm",
    ".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm",
}  # fmt: skip

# (model field, namespace, local name) of the core properties the dialog edits.
_CORE_FIELDS = (
    ("title", NS_DC, "title"),
    ("subject", NS_DC, "subject"),
    ("author", NS_DC, "creator"),
    ("keywords", NS_CP, "keywords"),
    ("comments", NS_DC, "description"),
    ("category", NS_CP, "category"),
    ("last_saved_by", NS_CP, "lastModifiedBy"),
)
_APP_FIELDS = (
    ("manager", "Manager"),
    ("company", "Company"),
    ("hyperlink_base", "HyperlinkBase"),
)
# Dialog type -> vt element
_VT_FOR_TYPE = {"text": "lpwstr", "number": "r8", "date": "filetime", "bool": "bool"}
_TYPE_FOR_VT = {
    "lpwstr": "text",
    "lpstr": "text",
    "bstr": "text",
    "i1": "number",
    "i2": "number",
    "i4": "number",
    "i8": "number",
    "int": "number",
    "ui1": "number",
    "ui2": "number",
    "ui4": "number",
    "ui8": "number",
    "uint": "number",
    "r4": "number",
    "r8": "number",
    "decimal": "number",
    "filetime": "date",
    "date": "date",
    "bool": "bool",
}


@dataclass
class DocProps:
    """The editable document properties shared by all three formats."""

    title: str = ""
    subject: str = ""
    author: str = ""
    keywords: str = ""
    comments: str = ""
    category: str = ""
    last_saved_by: str = ""
    manager: str = ""
    company: str = ""
    hyperlink_base: str = ""
    template: str = ""
    revision: int = 0
    total_editing_time: int = 0
    created: datetime.datetime | None = None
    modified: datetime.datetime | None = None
    custom: dict[str, dict[str, Any]] = field(default_factory=dict)


def _parse_dt(text: str | None) -> datetime.datetime | None:
    if not text:
        return None
    try:
        return datetime.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _fmt_dt(dt: datetime.datetime) -> str:
    if dt.tzinfo is not None:
        dt = dt.astimezone(datetime.UTC).replace(tzinfo=None)
    return dt.replace(microsecond=0).isoformat() + "Z"


def _main_part(zf: zipfile.ZipFile, rel_type: str, default: str) -> str:
    """Target of a package-level relationship (``_rels/.rels``) or ``default``."""
    try:
        root = etree.fromstring(zf.read("_rels/.rels"))
    except (KeyError, etree.XMLSyntaxError):
        return default
    for rel in root.findall(f"{{{NS_RELS}}}Relationship"):
        if rel.get("Type") == rel_type and rel.get("TargetMode") != "External":
            return posixpath.normpath(rel.get("Target", default).lstrip("/"))
    return default


def read_doc_props(data: bytes) -> DocProps:
    """Read the document properties of an OOXML package (missing parts give defaults)."""
    props = DocProps()
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return props
    with zf:
        names = set(zf.namelist())
        core_name = _main_part(zf, REL_CORE, "docProps/core.xml")
        if core_name in names:
            root = etree.fromstring(zf.read(core_name))
            for attr, ns, local in _CORE_FIELDS:
                el = root.find(f"{{{ns}}}{local}")
                if el is not None and el.text:
                    setattr(props, attr, el.text)
            rev = root.find(f"{{{NS_CP}}}revision")
            if rev is not None and (rev.text or "").strip().isdigit():
                props.revision = int(rev.text.strip())
            props.created = _parse_dt(root.findtext(f"{{{NS_DCTERMS}}}created"))
            props.modified = _parse_dt(root.findtext(f"{{{NS_DCTERMS}}}modified"))
        app_name = _main_part(zf, REL_APP, "docProps/app.xml")
        if app_name in names:
            root = etree.fromstring(zf.read(app_name))
            for attr, local in _APP_FIELDS:
                text = root.findtext(f"{{{NS_EP}}}{local}")
                if text:
                    setattr(props, attr, text)
            props.template = root.findtext(f"{{{NS_EP}}}Template") or ""
            total = (root.findtext(f"{{{NS_EP}}}TotalTime") or "").strip()
            props.total_editing_time = int(total) if total.isdigit() else 0
        custom_name = _main_part(zf, REL_CUSTOM, "docProps/custom.xml")
        if custom_name in names:
            root = etree.fromstring(zf.read(custom_name))
            for prop in root.findall(f"{{{NS_CUSTOM}}}property"):
                name = prop.get("name")
                value_el = next(iter(prop), None)
                if not name or value_el is None:
                    continue
                vt = etree.QName(value_el).localname
                props.custom[name] = {
                    "type": _TYPE_FOR_VT.get(vt, "text"),
                    "value": value_el.text or "",
                }
    return props


def _set_child(root: Any, ns: str, local: str, value: str, prefix: str) -> None:
    el = root.find(f"{{{ns}}}{local}")
    if not value:
        if el is not None:
            root.remove(el)
        return
    if el is None:
        el = etree.SubElement(root, f"{{{ns}}}{local}", nsmap={prefix: ns})
    if el.text != value:
        el.text = value


def _core_xml(src: bytes | None, props: DocProps, now: datetime.datetime) -> bytes:
    if src:
        root = etree.fromstring(src)
    else:
        root = etree.Element(
            f"{{{NS_CP}}}coreProperties",
            nsmap={
                "cp": NS_CP,
                "dc": NS_DC,
                "dcterms": NS_DCTERMS,
                "dcmitype": NS_DCMITYPE,
                "xsi": NS_XSI,
            },
        )
    prefixes = {NS_DC: "dc", NS_CP: "cp"}
    for attr, ns, local in _CORE_FIELDS:
        _set_child(root, ns, local, str(getattr(props, attr) or ""), prefixes[ns])
    if props.revision:
        _set_child(root, NS_CP, "revision", str(props.revision), "cp")
    for local, dt in (("created", props.created or now), ("modified", now)):
        el = root.find(f"{{{NS_DCTERMS}}}{local}")
        if el is None:
            el = etree.SubElement(root, f"{{{NS_DCTERMS}}}{local}", nsmap={"dcterms": NS_DCTERMS})
            el.set(f"{{{NS_XSI}}}type", "dcterms:W3CDTF")
        if local == "modified" or not el.text:
            el.text = _fmt_dt(dt)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _app_xml(src: bytes | None, props: DocProps) -> bytes:
    if src:
        root = etree.fromstring(src)
    else:
        root = etree.Element(f"{{{NS_EP}}}Properties", nsmap={None: NS_EP, "vt": NS_VT})
    for attr, local in _APP_FIELDS:
        el = root.find(f"{{{NS_EP}}}{local}")
        value = str(getattr(props, attr) or "")
        if not value:
            if el is not None:
                root.remove(el)
            continue
        if el is None:
            el = etree.SubElement(root, f"{{{NS_EP}}}{local}")
        el.text = value
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _custom_xml(src: bytes | None, props: DocProps) -> bytes | None:
    if src:
        root = etree.fromstring(src)
    elif not props.custom:
        return None
    else:
        root = etree.Element(f"{{{NS_CUSTOM}}}Properties", nsmap={None: NS_CUSTOM, "vt": NS_VT})
    existing = {p.get("name"): p for p in root.findall(f"{{{NS_CUSTOM}}}property")}
    for name, prop in list(existing.items()):
        if name not in props.custom:
            root.remove(prop)
    pids = [int(p.get("pid", "1")) for p in root.findall(f"{{{NS_CUSTOM}}}property")]
    next_pid = max(pids, default=1) + 1
    for name, spec in props.custom.items():
        vt = _VT_FOR_TYPE.get(str(spec.get("type", "text")), "lpwstr")
        value = str(spec.get("value", ""))
        if vt == "bool":
            value = "true" if value.strip().lower() in ("1", "true", "yes", "是") else "false"
        elif vt == "filetime":
            dt = _parse_dt(value)
            value = _fmt_dt(dt) if dt is not None else value
        prop = existing.get(name)
        if prop is not None:
            old = next(iter(prop), None)
            if old is not None and etree.QName(old).localname == vt and old.text == value:
                continue
            for child in list(prop):
                prop.remove(child)
        else:
            prop = etree.SubElement(root, f"{{{NS_CUSTOM}}}property")
            prop.set("fmtid", CUSTOM_FMTID)
            prop.set("pid", str(next_pid))
            prop.set("name", name)
            next_pid += 1
        etree.SubElement(prop, f"{{{NS_VT}}}{vt}", nsmap={"vt": NS_VT}).text = value
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _ensure_registered(
    files: dict[str, bytes], part: str, rel_type: str, content_type: str
) -> None:
    rels = etree.fromstring(files["_rels/.rels"]) if "_rels/.rels" in files else None
    if rels is None:
        rels = etree.Element(f"{{{NS_RELS}}}Relationships", nsmap={None: NS_RELS})
    if not any(r.get("Type") == rel_type for r in rels):
        ids = {r.get("Id") for r in rels}
        n = 1
        while f"rId{n}" in ids:
            n += 1
        etree.SubElement(
            rels, f"{{{NS_RELS}}}Relationship", Id=f"rId{n}", Type=rel_type, Target=part
        )
        files["_rels/.rels"] = etree.tostring(
            rels, xml_declaration=True, encoding="UTF-8", standalone=True
        )
    types = etree.fromstring(files["[Content_Types].xml"])
    part_name = "/" + part
    if not any(o.get("PartName") == part_name for o in types.findall(f"{{{NS_CT}}}Override")):
        etree.SubElement(
            types, f"{{{NS_CT}}}Override", PartName=part_name, ContentType=content_type
        )
        files["[Content_Types].xml"] = etree.tostring(
            types, xml_declaration=True, encoding="UTF-8", standalone=True
        )


def apply_doc_props(data: bytes, props: DocProps, now: datetime.datetime | None = None) -> bytes:
    """Return ``data`` (an OOXML package) with ``props`` written into its docProps parts."""
    now = now or datetime.datetime.now(datetime.UTC)
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        files = {i.filename: zf.read(i.filename) for i in infos}
        core_name = _main_part(zf, REL_CORE, "docProps/core.xml")
        app_name = _main_part(zf, REL_APP, "docProps/app.xml")
        custom_name = _main_part(zf, REL_CUSTOM, "docProps/custom.xml")

    files[core_name] = _core_xml(files.get(core_name), props, now)
    _ensure_registered(files, core_name, REL_CORE, CT_CORE)
    files[app_name] = _app_xml(files.get(app_name), props)
    _ensure_registered(files, app_name, REL_APP, CT_APP)
    custom = _custom_xml(files.get(custom_name), props)
    if custom is not None:
        files[custom_name] = custom
        _ensure_registered(files, custom_name, REL_CUSTOM, CT_CUSTOM)

    out = io.BytesIO()
    order = [i.filename for i in infos] + [n for n in files if n not in {i.filename for i in infos}]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zw:
        for name in order:
            zw.writestr(name, files[name])
    return out.getvalue()
