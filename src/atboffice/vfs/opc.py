# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lossless Open Packaging Conventions (OPC) Container Engine.

Provides immutable source package inspection and byte-for-byte carry
for unmodified package parts according to ECMA-376 Open Packaging Conventions.
"""

from __future__ import annotations

import io
import logging
import os
import tempfile
import urllib.parse
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atboffice.vfs import etree as ET

logger = logging.getLogger(__name__)

# Standard OPC Namespaces
NS_CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
NS_RELATIONSHIPS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_OFFICE_RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_STRICT_RELATIONSHIPS = "http://purl.oclc.org/ooxml/officeDocument/relationships"


def normalize_part_name(part_name: str) -> str:
    """Normalize OPC part name by stripping leading slashes, converting Windows separators,
    and resolving redundant dot segments.
    """
    if not part_name:
        return ""
    clean = part_name.replace("\\", "/").strip()
    clean = urllib.parse.unquote(clean)
    clean = clean.lstrip("/")

    segments: list[str] = []
    for seg in clean.split("/"):
        if not seg or seg == ".":
            continue
        elif seg == "..":
            if segments:
                segments.pop()
        else:
            segments.append(seg)
    return "/".join(segments)


# Backwards compatibility alias
_normalize_part_name = normalize_part_name


def resolve_part_uri(
    owner_part: str, uri: str, return_fragment: bool = False
) -> str | tuple[str, str]:
    """Resolve an internal part URI relative to its owner part within the package.

    Raises ValueError if target URI attempts to escape package bounds (e.g. '../..').
    """
    if not uri:
        return ("", "") if return_fragment else ""

    # Extract anchor / fragment if present
    fragment = ""
    target = uri
    if "#" in target:
        target, fragment = target.split("#", 1)

    target = urllib.parse.unquote(target).replace("\\", "/").strip()

    if target.startswith("/"):
        base_segments: list[str] = []
        target = target.lstrip("/")
    else:
        owner_norm = normalize_part_name(owner_part)
        if "/" in owner_norm:
            base_segments = owner_norm.rsplit("/", 1)[0].split("/")
        else:
            base_segments = []

    res_segments = list(base_segments)
    for seg in target.split("/"):
        if not seg or seg == ".":
            continue
        elif seg == "..":
            if not res_segments:
                raise ValueError(
                    f"Part URI escapes package bounds: owner='{owner_part}', uri='{uri}'"
                )
            res_segments.pop()
        else:
            res_segments.append(seg)

    resolved = "/".join(res_segments)
    if return_fragment:
        return resolved, fragment
    return resolved


def relative_part_uri(owner_part: str, target_part: str) -> str:
    """Compute relative URI path from owner part directory to target part."""
    owner_norm = normalize_part_name(owner_part)
    target_norm = normalize_part_name(target_part)

    if not owner_norm:
        return target_norm

    from_dirs = owner_norm.split("/")[:-1] if "/" in owner_norm else []
    to_parts = target_norm.split("/")

    # Strip common leading directory components
    while from_dirs and to_parts and from_dirs[0] == to_parts[0]:
        from_dirs.pop(0)
        to_parts.pop(0)

    prefix = "../" * len(from_dirs)
    return prefix + "/".join(to_parts)


def get_rels_path(owner_part: str) -> str:
    """Compute the path of the .rels part for a given owner part name.

    Package-level root ('') -> '_rels/.rels'
    'xl/workbook.xml' -> 'xl/_rels/workbook.xml.rels'
    'workbook.xml' -> '_rels/workbook.xml.rels'
    """
    owner = normalize_part_name(owner_part)
    if not owner:
        return "_rels/.rels"
    if "/" in owner:
        dir_name, file_name = owner.rsplit("/", 1)
        return f"{dir_name}/_rels/{file_name}.rels"
    return f"_rels/{owner}.rels"


# Backwards compatibility alias
_get_rels_path = get_rels_path


def get_owner_from_rels_path(rels_path: str) -> str:
    """Compute owner part name from a .rels part path.

    '_rels/.rels' -> ''
    'xl/_rels/workbook.xml.rels' -> 'xl/workbook.xml'
    '_rels/foo.xml.rels' -> 'foo.xml'
    """
    path = normalize_part_name(rels_path)
    if path == "_rels/.rels":
        return ""
    if "/_rels/" in path:
        dir_name, rels_name = path.rsplit("/_rels/", 1)
        if rels_name.endswith(".rels"):
            part_name = rels_name[:-5]
            return f"{dir_name}/{part_name}" if dir_name else part_name
    elif path.startswith("_rels/") and path.endswith(".rels"):
        return path[6:-5]
    return ""


# Backwards compatibility alias
_get_owner_from_rels_path = get_owner_from_rels_path


@dataclass(frozen=True)
class Relationship:
    """Represents an OPC part relationship item."""

    id: str
    type: str
    target: str
    target_mode: str = "Internal"
    fragment: str = ""

    @property
    def is_external(self) -> bool:
        """Check if relationship points outside the package container."""
        return self.target_mode.strip().lower() == "external"

    def resolve_target(self, owner_part: str) -> str:
        """Resolve internal target part name relative to owner_part."""
        if self.is_external:
            return self.target
        return resolve_part_uri(owner_part, self.target)


def preserve_unmodified_parts(
    source: SourcePackage | zipfile.ZipFile | bytes | Path | str,
    target_zip: zipfile.ZipFile,
    modified_parts: set[str] | dict[str, Any],
    deleted_parts: set[str] | None = None,
) -> list[str]:
    """Copy unmodified parts directly from source container into target_zip byte-for-byte.

    Returns the list of preserved part names.
    """
    mod_set = {normalize_part_name(p) for p in modified_parts}
    del_set = {normalize_part_name(p) for p in (deleted_parts or set())}

    preserved: list[str] = []

    if isinstance(source, SourcePackage):
        for name, data in source._parts_data.items():
            norm = normalize_part_name(name)
            if norm not in mod_set and norm not in del_set:
                target_zip.writestr(name, data)
                preserved.append(norm)
    elif isinstance(source, zipfile.ZipFile):
        for info in source.infolist():
            if not info.is_dir():
                norm = normalize_part_name(info.filename)
                if norm not in mod_set and norm not in del_set:
                    target_zip.writestr(info.filename, source.read(info.filename))
                    preserved.append(norm)
    else:
        pkg = (
            SourcePackage.from_bytes(source)
            if isinstance(source, bytes)
            else SourcePackage.open(source)
        )
        for name, data in pkg._parts_data.items():
            norm = normalize_part_name(name)
            if norm not in mod_set and norm not in del_set:
                target_zip.writestr(name, data)
                preserved.append(norm)

    return preserved


class OleCompoundFileError(ValueError):
    """Raised when an OLE compound document is supplied where an OPC/ZIP package is expected."""

    def __init__(
        self,
        message: str = (
            "This file is a binary Office 97–2003 file or encrypted package, "
            "not an Office Open XML package."
        ),
        *,
        is_encrypted: bool = False,
        ole_format: str = "none",
        raw_bytes: bytes = b"",
    ) -> None:
        super().__init__(message)
        self.is_encrypted = is_encrypted
        self.ole_format = ole_format
        self.raw_bytes = raw_bytes


# Limits that keep a crafted archive from exhausting memory ("zip bomb").
MAX_PACKAGE_UNCOMPRESSED = 2 * 1024**3  # 2 GiB in total
MAX_PART_UNCOMPRESSED = 1024**3  # 1 GiB for any single part
MAX_COMPRESSION_RATIO = 1000  # only checked for parts larger than RATIO_CHECK_MIN
RATIO_CHECK_MIN = 32 * 1024**2


def _check_archive_limits(zf: zipfile.ZipFile) -> None:
    """Reject archives whose declared sizes or compression ratios are implausible."""
    total = 0
    for info in zf.infolist():
        size = info.file_size
        total += size
        if size > MAX_PART_UNCOMPRESSED or total > MAX_PACKAGE_UNCOMPRESSED:
            raise ValueError(f"Package is too large to open safely ('{info.filename}').")
        if size > RATIO_CHECK_MIN and size > MAX_COMPRESSION_RATIO * max(info.compress_size, 1):
            raise ValueError(
                f"Part '{info.filename}' has an implausible compression ratio; "
                "the file may be a decompression bomb."
            )


def _read_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    """Read one archive member, refusing to inflate past its declared size."""
    limit = info.file_size
    with zf.open(info) as fh:
        data = fh.read(limit + 1)
    if len(data) > limit:
        raise zipfile.BadZipFile(f"'{info.filename}' is larger than its header declares")
    return data


def is_package_file(path: str | Path) -> bool:
    """Whether the file ``path`` is a ZIP package.

    ``zipfile.is_zipfile`` looks at the end of a file, so it also accepts a binary Office
    file that holds a package, such as an ``.xls`` workbook with an embedded document.
    """
    from atboffice.vfs.crypto import is_ole_compound_file

    try:
        with open(path, "rb") as file:
            head = file.read(8)
    except OSError:
        return False
    return not is_ole_compound_file(head) and zipfile.is_zipfile(path)


class SourcePackage:
    """Immutable inspection wrapper over an OOXML / OPC ZIP container."""

    def __init__(
        self,
        parts_data: dict[str, bytes],
        content_types: dict[str, str],
        default_content_types: dict[str, str],
        relationships: dict[str, list[Relationship]],
        corrupt_parts: set[str] | None = None,
    ) -> None:
        self._parts_data = parts_data
        self._content_types = content_types
        self._default_content_types = default_content_types
        self._relationships = relationships
        self._corrupt_parts: set[str] = set(corrupt_parts or ())
        # Normalized part name -> the entry name as stored in the ZIP. Part names are
        # percent-encoded in the archive ("my%20image.png"); lookups use the decoded
        # form, but carried parts are written back under their original entry name.
        self._zip_names: dict[str, str] = {}
        #: The package as loaded, when this one is a Transitional view of a Strict file.
        self.strict_original: SourcePackage | None = None
        self._content_types_ci = {k.lower(): v for k, v in content_types.items()}
        # Part names are case-insensitive (ECMA-376 Part 2, 6.2.2.3): a part or a
        # relationship owner that is not found as written is looked up in lower case.
        self._parts_ci = {name.lower(): name for name in reversed(list(parts_data))}
        self._owners_ci = {
            owner.lower(): owner for owner in relationships if owner not in parts_data
        }

    def actual_name(self, part_name: str) -> str:
        """The name the package has the part under, which may differ in case only.

        A name of no part is returned normalized.
        """
        norm = normalize_part_name(part_name)
        if norm in self._parts_data:
            return norm
        return self._parts_ci.get(norm.lower(), norm)

    def zip_name(self, part_name: str) -> str:
        """Return the ZIP entry name to use when writing ``part_name`` back."""
        norm = normalize_part_name(part_name)
        return self._zip_names.get(norm, norm)

    @classmethod
    def open(cls, file_path: Path | str) -> SourcePackage:
        """Open an OPC package from file path."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        try:
            raw_bytes = path.read_bytes()
        except OSError as exc:
            raise ValueError(f"Failed to read file: {exc}") from exc
        return cls.from_bytes(raw_bytes)

    @classmethod
    def from_bytes(cls, data: bytes) -> SourcePackage:
        """Open an OPC package from raw bytes."""
        try:
            buf = io.BytesIO(data)
            if not zipfile.is_zipfile(buf):
                from atboffice.vfs.crypto import detect_ole_format, is_ole_compound_file

                if is_ole_compound_file(data):
                    ole_fmt = detect_ole_format(data)
                    is_enc = ole_fmt == "encrypted_ooxml"
                    msg = (
                        "This file is password-protected."
                        if is_enc
                        else "This is a binary Office 97–2003 file, not an Office Open XML package."
                    )
                    raise OleCompoundFileError(
                        msg,
                        is_encrypted=is_enc,
                        ole_format=ole_fmt,
                        raw_bytes=data,
                    )
                raise ValueError("Not a valid ZIP/OPC package (header mismatch)")
            buf.seek(0)
            corrupt_parts: set[str] = set()
            zip_names: dict[str, str] = {}
            with zipfile.ZipFile(buf, "r") as zf:
                _check_archive_limits(zf)
                parts_data: dict[str, bytes] = {}
                for info in zf.infolist():
                    if not info.is_dir():
                        norm_name = normalize_part_name(info.filename)
                        if norm_name.lower() == "[content_types].xml":
                            norm_name = "[Content_Types].xml"  # some writers use lower case
                        zip_names[norm_name] = info.filename.lstrip("/")
                        try:
                            parts_data[norm_name] = _read_member(zf, info)
                        except (zipfile.BadZipFile, zlib.error, EOFError) as exc:
                            if norm_name in ("[Content_Types].xml", "_rels/.rels"):
                                raise ValueError(
                                    f"Corrupt root OPC part '{norm_name}': {exc}"
                                ) from exc
                            corrupt_parts.add(norm_name)
                if not parts_data and corrupt_parts:
                    raise ValueError("Not a valid ZIP/OPC package: all parts corrupt")
        except UnicodeDecodeError as exc:
            # A UTF-8 flagged entry name that is not UTF-8 (a fuzzed package, #756):
            # zipfile raises while reading the central directory.
            raise ValueError("Not a valid ZIP/OPC package: a part name is not valid UTF-8") from exc
        except zipfile.BadZipFile as exc:
            raise ValueError(f"Not a valid ZIP/OPC package: {exc}") from exc
        except Exception as exc:
            if isinstance(exc, ValueError):
                raise
            raise ValueError(f"Not a valid ZIP/OPC package: {exc}") from exc

        content_types: dict[str, str] = {}
        default_content_types: dict[str, str] = {}
        relationships: dict[str, list[Relationship]] = {}

        # Parse [Content_Types].xml
        ct_bytes = parts_data.get("[Content_Types].xml")
        if ct_bytes:
            try:
                root = ET.fromstring(ct_bytes)
                for elem in root:
                    tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                    if tag == "Default":
                        ext = (elem.get("Extension") or "").lower()
                        ct = elem.get("ContentType") or ""
                        if ext and ct:
                            default_content_types[ext] = ct
                    elif tag == "Override":
                        part_name = normalize_part_name(elem.get("PartName") or "")
                        ct = elem.get("ContentType") or ""
                        if part_name and ct:
                            content_types[part_name] = ct
            except Exception:
                logger.warning("Could not read [Content_Types].xml", exc_info=True)

        # Parse .rels files
        for name, r_bytes in parts_data.items():
            if name.endswith(".rels"):
                owner = get_owner_from_rels_path(name)
                rels_list: list[Relationship] = []
                try:
                    root = ET.fromstring(r_bytes)
                    for elem in root:
                        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                        if tag == "Relationship":
                            r_id = elem.get("Id") or ""
                            r_type = elem.get("Type") or ""
                            r_target = elem.get("Target") or ""
                            r_mode = elem.get("TargetMode") or "Internal"
                            frag = ""
                            if "#" in r_target:
                                _, frag = r_target.split("#", 1)
                            if r_id and r_type and r_target:
                                rels_list.append(
                                    Relationship(
                                        id=r_id,
                                        type=r_type,
                                        target=r_target,
                                        target_mode=r_mode,
                                        fragment=frag,
                                    )
                                )
                except Exception:
                    logger.warning("Could not read relationships part %s", name, exc_info=True)
                relationships[owner] = rels_list

        pkg = cls(
            parts_data=parts_data,
            content_types=content_types,
            default_content_types=default_content_types,
            relationships=relationships,
            corrupt_parts=corrupt_parts,
        )
        pkg._zip_names = zip_names
        return pkg

    def has_part(self, part_name: str) -> bool:
        """Check if part exists in package."""
        return self.actual_name(part_name) in self._parts_data

    def read_part(self, part_name: str) -> bytes:
        """Read raw bytes of a package part."""
        norm_name = self.actual_name(part_name)
        if norm_name not in self._parts_data:
            raise KeyError(f"Part not found in package: {part_name}")
        return self._parts_data[norm_name]

    def get_content_type(self, part_name: str) -> str | None:
        """Resolve content type for a given part name."""
        norm_name = normalize_part_name(part_name)
        if norm_name in self._content_types:
            return self._content_types[norm_name]
        # Part names are case-insensitive (ECMA-376 Part 2, 6.2.2.3).
        ci = self._content_types_ci.get(norm_name.lower())
        if ci is not None:
            return ci
        ext = norm_name.rsplit(".", 1)[-1].lower() if "." in norm_name else ""
        return self._default_content_types.get(ext)

    def get_relationships(self, owner_part: str = "") -> list[Relationship]:
        """Get relationships defined for an owner part ('' for root relationships)."""
        norm_owner = normalize_part_name(owner_part)
        if norm_owner not in self._relationships:
            norm_owner = self._owners_ci.get(norm_owner.lower(), norm_owner)
        return list(self._relationships.get(norm_owner, []))

    def parts(self) -> list[str]:
        """List all normalized part names."""
        return list(self._parts_data.keys())

    def subtree(self, start_part: str = "") -> list[str]:
        """Traverse relationship DAG from start_part ('' for package root).

        Returns all reachable internal parts with cycle protection.
        """
        visited: set[str] = set()
        queue: list[str] = []
        ordered_parts: list[str] = []

        norm_start = normalize_part_name(start_part)
        if norm_start:
            visited.add(norm_start)
            ordered_parts.append(norm_start)
            queue.append(norm_start)
        else:
            queue.append("")

        while queue:
            curr = queue.pop(0)
            rels = self.get_relationships(curr)
            for r in rels:
                if r.is_external:
                    continue
                try:
                    target = resolve_part_uri(curr, r.target)
                    if target and target not in visited:
                        visited.add(target)
                        ordered_parts.append(target)
                        queue.append(target)
                except ValueError:
                    continue

        return ordered_parts

    def find_referrers(self, part_name: str) -> list[tuple[str, Relationship]]:
        """Find all (owner_part, relationship) pairs that point to part_name."""
        norm_target = normalize_part_name(part_name)
        referrers: list[tuple[str, Relationship]] = []

        for owner, rels in self._relationships.items():
            for r in rels:
                if not r.is_external:
                    try:
                        resolved = resolve_part_uri(owner, r.target)
                        if resolved == norm_target:
                            referrers.append((owner, r))
                    except ValueError:
                        pass  # A target that does not resolve cannot refer to this part.
        return referrers


class PackageWriter:
    """Incrementally writes OPC packages carrying unmodified parts byte-for-byte.

    With ``ignore_case`` a part of the source package is also replaced or deleted under a
    name that differs in case only, as relationships may spell it. The caller must then
    not add a new part under such a name.
    """

    def __init__(
        self, source_package: SourcePackage | None = None, *, ignore_case: bool = False
    ) -> None:
        self._source = source_package
        self._ignore_case = ignore_case
        self._modified_parts: dict[str, bytes] = {}
        self._added_parts: dict[str, bytes] = {}
        self._deleted_parts: set[str] = set()
        self._part_content_types: dict[str, str] = {}

    def _name(self, part_name: str) -> str:
        if self._ignore_case and self._source is not None:
            return self._source.actual_name(part_name)
        return normalize_part_name(part_name)

    def replace_part(self, part_name: str, content: bytes, content_type: str | None = None) -> None:
        """Replace an existing part with new content."""
        norm = self._name(part_name)
        self._modified_parts[norm] = content
        self._deleted_parts.discard(norm)
        if content_type:
            self._part_content_types[norm] = content_type

    def read_part(self, part_name: str) -> bytes:
        """The part as it would be saved now: its new content, else the source package's."""
        norm = self._name(part_name)
        for parts in (self._added_parts, self._modified_parts):
            if norm in parts:
                return parts[norm]
        if self._source is None or norm in self._deleted_parts:
            raise KeyError(part_name)
        return self._source.read_part(norm)

    def add_part(
        self, part_name: str, content: bytes, content_type: str = "application/xml"
    ) -> None:
        """Add a new part to package."""
        norm = self._name(part_name)
        self._added_parts[norm] = content
        self._deleted_parts.discard(norm)
        self._part_content_types[norm] = content_type

    def part_names(self) -> list[str]:
        """Every part the package would have if it were saved now."""
        names = set(self._source.parts()) if self._source is not None else set()
        return sorted(
            (names | set(self._modified_parts) | set(self._added_parts)) - self._deleted_parts
        )

    def set_content(self, part_name: str, content: bytes) -> None:
        """New content for a part that is there already, keeping its content type."""
        norm = self._name(part_name)
        target = self._added_parts if norm in self._added_parts else self._modified_parts
        target[norm] = content

    def delete_part(self, part_name: str) -> None:
        """Mark a part for deletion from package."""
        norm = self._name(part_name)
        self._deleted_parts.add(norm)
        self._modified_parts.pop(norm, None)
        self._added_parts.pop(norm, None)
        self._part_content_types.pop(norm, None)

    def _build_content_types_xml(self, active_parts: dict[str, bytes]) -> bytes:
        """Reconstruct [Content_Types].xml reflecting all additions, overrides, and deletions."""
        defaults: dict[str, str] = {}
        overrides: dict[str, str] = {}

        if self._source:
            defaults.update(self._source._default_content_types)
            for part, ct in self._source._content_types.items():
                if (
                    part in active_parts
                    and part != "[Content_Types].xml"
                    and not part.endswith(".rels")
                ):
                    overrides[part] = ct

        # Standard baseline defaults if missing
        if "rels" not in defaults:
            defaults["rels"] = "application/vnd.openxmlformats-package.relationships+xml"
        if "xml" not in defaults:
            defaults["xml"] = "application/xml"

        # Apply specific content types from writer
        for part, ct in self._part_content_types.items():
            if (
                part in active_parts
                and part != "[Content_Types].xml"
                and not part.endswith(".rels")
            ):
                overrides[part] = ct

        q = f"{{{NS_CONTENT_TYPES}}}"
        root = ET.Element(f"{q}Types", nsmap={None: NS_CONTENT_TYPES})
        for ext in sorted(defaults.keys()):
            ET.SubElement(root, f"{q}Default", Extension=ext, ContentType=defaults[ext])

        for part in sorted(overrides.keys()):
            # An entry may be stored with backslashes; a part name has none.
            entry = (self._source.zip_name(part) if self._source else part).replace("\\", "/")
            ET.SubElement(root, f"{q}Override", PartName=f"/{entry}", ContentType=overrides[part])

        return ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)

    def to_bytes(self) -> bytes:
        """Serialize package into a complete ZIP byte buffer with byte-for-byte carry."""
        active_parts: dict[str, bytes] = {}

        # 1. Carry unmodified parts from source package byte-for-byte
        if self._source:
            for part_name, raw_bytes in self._source._parts_data.items():
                if (
                    part_name not in self._deleted_parts
                    and part_name not in self._modified_parts
                    and part_name != "[Content_Types].xml"
                ):
                    active_parts[part_name] = raw_bytes

        # 2. Add modified parts
        for part_name, raw_bytes in self._modified_parts.items():
            if part_name != "[Content_Types].xml":
                active_parts[part_name] = raw_bytes

        # 3. Add newly added parts
        for part_name, raw_bytes in self._added_parts.items():
            if part_name != "[Content_Types].xml":
                active_parts[part_name] = raw_bytes

        # 4. Handle [Content_Types].xml
        has_mutations = bool(
            self._added_parts or self._deleted_parts or self._part_content_types or not self._source
        )
        if "[Content_Types].xml" in self._modified_parts:
            active_parts["[Content_Types].xml"] = self._modified_parts["[Content_Types].xml"]
        elif has_mutations:
            active_parts["[Content_Types].xml"] = self._build_content_types_xml(active_parts)
        elif self._source and "[Content_Types].xml" in self._source._parts_data:
            active_parts["[Content_Types].xml"] = self._source._parts_data["[Content_Types].xml"]
        else:
            active_parts["[Content_Types].xml"] = self._build_content_types_xml(active_parts)

        # 5. Pack into ZIP archive with deterministic ordering
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            # Always write [Content_Types].xml first per OPC convention
            if "[Content_Types].xml" in active_parts:
                zf.writestr("[Content_Types].xml", active_parts["[Content_Types].xml"])

            # Write _rels/.rels next if present
            if "_rels/.rels" in active_parts:
                zf.writestr("_rels/.rels", active_parts["_rels/.rels"])

            # Write remaining parts in deterministic sorted order, under their original
            # (percent-encoded) entry names when they came from the source package.
            for part_name in sorted(active_parts.keys()):
                if part_name not in ("[Content_Types].xml", "_rels/.rels"):
                    entry = self._source.zip_name(part_name) if self._source else part_name
                    zf.writestr(entry, active_parts[part_name])

        return buf.getvalue()

    def save(self, target_path: Path | str) -> None:
        """Atomically save the package to disk avoiding corruption."""
        path = Path(target_path)
        path.parent.mkdir(parents=True, exist_ok=True)

        payload = self.to_bytes()

        # Atomic write: write to NamedTemporaryFile in same directory, fsync, then atomic replace
        temp_file = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".tmp_opc_", delete=False)
        temp_path = Path(temp_file.name)
        try:
            temp_file.write(payload)
            temp_file.flush()
            os.fsync(temp_file.fileno())
            temp_file.close()
            os.replace(temp_path, path)
        except Exception:
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass  # The temporary file is already gone.
            raise
