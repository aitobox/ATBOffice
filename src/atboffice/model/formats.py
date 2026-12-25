# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Pluggable file-format adapters and the registry that routes a path to one.

Before this module every window decided what it could open with a hardcoded
``if ext in {...}`` chain, and :meth:`WindowManager.detect_app_type` repeated the
same extension and content sniffing a third time. An adapter now *declares* what
it opens, and the registry answers the one question the shell needs:

>>> get_format_registry().detect_kind(Path("book.xlsx"))
'spreadsheet'

Third-party adapters join through the ``atboffice.formats`` entry-point group
without touching the shell, which is what lets a LibreOfficeKit conversion
adapter or a future PDF document kind plug in later.

Nothing here may import ``PySide6.QtWidgets``, ``atboffice.ui`` or the Control
layer: an adapter reports problems as :attr:`ReadResult.warnings` and raises
typed errors instead of opening a dialog.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import IO, Any, Protocol, runtime_checkable

logger = logging.getLogger(__name__)

#: ``importlib.metadata`` group third-party format adapters register under.
FORMAT_ENTRY_POINT_GROUP = "atboffice.formats"

#: How many bytes of a file the registry reads to sniff its real format.
HEAD_BYTES = 512

#: Priority of an adapter that recognises a file by its content.
SNIFF_PRIORITY = 100
#: Priority of an adapter that recognises a file by its extension alone.
EXTENSION_PRIORITY = 10

#: Document kinds the suite models today. A new kind (``"pdf"``) only needs an
#: adapter, a model and a view; the registry itself does not enumerate kinds.
WRITER = "writer"
SPREADSHEET = "spreadsheet"
PRESENTATION = "presentation"


@dataclass(frozen=True)
class FormatCapabilities:
    """What an adapter can do with its formats.

    Attributes:
        can_read: The adapter parses the format into a model.
        can_write: The adapter serializes a model back to the format.
        lossless_preserve: A round trip keeps parts the suite does not model,
            as the OOXML readers do by patching package XML in place.
        supports_encrypted: The adapter accepts an already-decrypted payload
            from the shared pre-stage in :mod:`atboffice.model.crypto`.
    """

    can_read: bool = True
    can_write: bool = False
    lossless_preserve: bool = False
    supports_encrypted: bool = False


@dataclass
class ReadOptions:
    """Everything a reader may need that is not the bytes themselves.

    Attributes:
        path: Original path, when reading from already-decrypted bytes.
        password: Password for an encrypted package, supplied up front by a
            headless or MCP caller that cannot answer a dialog.
        read_only: The caller will not edit the model.
        extras: Adapter-specific options, so a new adapter does not have to
            widen this dataclass.
    """

    path: Path | None = None
    password: str | None = None
    read_only: bool = False
    extras: dict[str, Any] = field(default_factory=dict)


@dataclass
class ReadResult:
    """A parsed document, plus whatever the reader wants to report about it.

    Warnings are *returned*, not shown: the Model layer has no dialogs. A GUI
    window turns them into a message box, a headless caller logs them, and MCP
    passes them back to the agent.

    Attributes:
        model: The parsed document model.
        warnings: Human-readable, translatable source strings describing
            anything lossy or unexpected (an undecodable byte run in a text
            import, a dropped unsupported feature).
        metadata: Free-form facts about the source (detected encoding, whether
            the package was encrypted, the adapter that read it).
    """

    model: Any
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class WriteOptions:
    """Options for serializing a model back to a file.

    Attributes:
        password: Re-encrypt the package with this password.
        preserve_unknown: Keep parts the suite does not model (the default; the
            OOXML writers edit package XML in place).
        extras: Adapter-specific options.
    """

    password: str | None = None
    preserve_unknown: bool = True
    extras: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class FormatAdapter(Protocol):
    """One file format (or family of them) the suite can open or save.

    An adapter is data plus three methods; it holds no document state, so one
    instance serves every session.
    """

    #: Stable identifier, e.g. ``"atboffice.xlsx"``. Registering a second
    #: adapter under the same id replaces the first.
    id: str
    #: Document kind the format produces: ``"writer"``, ``"spreadsheet"``,
    #: ``"presentation"``, or a new kind a plugin introduces.
    kind: str
    #: Lower-case extensions, each with its leading dot.
    extensions: tuple[str, ...]
    #: Higher wins when several adapters accept the same file.
    priority: int
    #: What the adapter can do with those formats.
    capabilities: FormatCapabilities
    #: True when the adapter must look at the file's bytes to recognise it, so
    #: the registry knows to read a header before asking.
    sniffs_content: bool

    def can_read(self, path: Path | None, head: bytes) -> bool:
        """Whether this adapter opens ``path``, given its first bytes."""
        ...

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        """Parse ``source`` into a model."""
        ...

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        """Serialize ``model`` to ``target``."""
        ...


class UnsupportedFormatError(ValueError):
    """No registered adapter handles the requested file, or cannot do the IO asked of it."""


class BaseFormatAdapter:
    """Convenience base for adapters: declares the data, leaves IO abstract.

    Subclasses that only exist to *route* a file to an editor (as the built-in
    ones do, because the per-editor readers still live in ``modules/*/io/``)
    inherit ``read``/``write`` that refuse with :class:`UnsupportedFormatError`,
    which is what their :class:`FormatCapabilities` already advertise.
    """

    id: str = ""
    kind: str = ""
    extensions: tuple[str, ...] = ()
    priority: int = EXTENSION_PRIORITY
    capabilities: FormatCapabilities = FormatCapabilities()
    sniffs_content: bool = False

    def can_read(self, path: Path | None, head: bytes) -> bool:
        """Accept the file when its extension is one of ours."""
        if path is None:
            return False
        return path.suffix.lower() in self.extensions

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        """Refuse: a routing-only adapter declares ``can_read=False``."""
        raise UnsupportedFormatError(f"Adapter {self.id!r} cannot read; it only detects the format")

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        """Refuse: a routing-only adapter declares ``can_write=False``."""
        raise UnsupportedFormatError(
            f"Adapter {self.id!r} cannot write; it only detects the format"
        )

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.id!r} kind={self.kind!r} priority={self.priority}>"


# -- content sniffing --------------------------------------------------------

#: Byte-order marks and the UTF-16 encodings of ``<`` that start XML markup.
_MARKUP_STARTS = (b"<", b"\xff\xfe<\x00", b"\xfe\xff\x00<")

#: Extensions whose real format cannot be told from the name alone: Office
#: writes XML spreadsheets as ``.xls``, Word saves HTML as ``.doc``, and a bare
#: ``.xml`` may be either.
AMBIGUOUS_MARKUP_EXTENSIONS: tuple[str, ...] = (".xml", ".xls", ".xlt", ".doc", ".dot")

#: Markers that identify an XML/HTML file as a spreadsheet.
SPREADSHEET_MARKUP_MARKERS: tuple[str, ...] = (
    "urn:schemas-microsoft-com:office:spreadsheet",
    "excel.sheet",
    "<workbook",
    "<ss:workbook",
)

#: Markers that identify an XML/HTML file as a word-processing document.
WRITER_MARKUP_MARKERS: tuple[str, ...] = (
    "word.document",
    "<w:worddocument",
    "<html",
    "<!doctype html",
)


def strip_bom(head: bytes) -> bytes:
    """Drop a leading UTF-8 byte-order mark from sniffed bytes."""
    if head.startswith(b"\xef\xbb\xbf"):
        return head[3:]
    return head


def looks_like_markup(head: bytes) -> bool:
    """Whether ``head`` starts an XML or HTML document, UTF-16 included."""
    return strip_bom(head).lstrip().startswith(_MARKUP_STARTS)


def markup_text(head: bytes) -> str:
    """Lower-cased text of ``head`` for marker matching, undecodable bytes dropped."""
    return strip_bom(head).decode("utf-8", errors="ignore").lower()


class MarkupSniffAdapter(BaseFormatAdapter):
    """Routes an XML/HTML file by the markers inside it rather than its name."""

    priority = SNIFF_PRIORITY
    sniffs_content = True
    extensions = AMBIGUOUS_MARKUP_EXTENSIONS
    markers: tuple[str, ...] = ()

    def can_read(self, path: Path | None, head: bytes) -> bool:
        """Accept an ambiguous extension whose content carries one of our markers."""
        if not super().can_read(path, head):
            return False
        if not looks_like_markup(head):
            return False
        text = markup_text(head)
        return any(marker in text for marker in self.markers)


class XmlSpreadsheetSniffAdapter(MarkupSniffAdapter):
    """SpreadsheetML 2003 (and Excel-saved HTML) hiding behind ``.xml``/``.xls``/``.doc``."""

    id = "atboffice.markup.spreadsheet"
    kind = SPREADSHEET
    markers = SPREADSHEET_MARKUP_MARKERS


class MarkupWriterSniffAdapter(MarkupSniffAdapter):
    """WordprocessingML 2003 or HTML hiding behind ``.doc``/``.dot``/``.xml``."""

    # One below the spreadsheet sniffer: a file carrying both an Excel and an
    # HTML marker is a spreadsheet, as it was before the registry existed.
    id = "atboffice.markup.writer"
    kind = WRITER
    priority = SNIFF_PRIORITY - 10
    markers = WRITER_MARKUP_MARKERS


# -- built-in extension routing ----------------------------------------------

#: Microsoft Office file extensions of each editor, templates, macro files and
#: slide shows included. The corpus audit sorts files by these.
OFFICE_EXTENSIONS: dict[str, tuple[str, ...]] = {
    WRITER: (".docx", ".docm", ".dotx", ".dotm", ".doc", ".dot"),
    SPREADSHEET: (".xlsx", ".xlsm", ".xltx", ".xltm", ".xls", ".xlt"),
    PRESENTATION: (
        ".pptx",
        ".pptm",
        ".ppsx",
        ".ppsm",
        ".potx",
        ".potm",
        ".ppt",
        ".pps",
        ".pot",
    ),
}

#: Extensions Quire opens.
WRITER_EXTENSIONS: tuple[str, ...] = (
    *OFFICE_EXTENSIONS[WRITER],
    ".odt",
    ".rtf",
    ".txt",
    ".md",
    ".markdown",
    ".html",
    ".htm",
)

#: Extensions Ledger opens.
SPREADSHEET_EXTENSIONS: tuple[str, ...] = (
    *OFFICE_EXTENSIONS[SPREADSHEET],
    ".csv",
    ".tsv",
    ".xml",
    ".xmlss",
    ".ods",
)

#: Extensions Lectern opens.
PRESENTATION_EXTENSIONS: tuple[str, ...] = (*OFFICE_EXTENSIONS[PRESENTATION], ".odp")

#: OOXML packages the suite round-trips losslessly by patching package XML.
_OOXML = FormatCapabilities(
    can_read=True, can_write=True, lossless_preserve=True, supports_encrypted=True
)


class WriterFormatAdapter(BaseFormatAdapter):
    """Every format Quire opens."""

    id = "atboffice.writer"
    kind = WRITER
    extensions = WRITER_EXTENSIONS
    capabilities = _OOXML


class SpreadsheetFormatAdapter(BaseFormatAdapter):
    """Every format Ledger opens."""

    id = "atboffice.spreadsheet"
    kind = SPREADSHEET
    extensions = SPREADSHEET_EXTENSIONS
    capabilities = _OOXML


class PresentationFormatAdapter(BaseFormatAdapter):
    """Every format Lectern opens."""

    id = "atboffice.presentation"
    kind = PRESENTATION
    extensions = PRESENTATION_EXTENSIONS
    capabilities = _OOXML


def _reads(adapter: FormatAdapter) -> bool:
    """Whether ``adapter`` really reads files, not just routes them.

    The routing adapters declare what their editor can do, but their own
    :meth:`BaseFormatAdapter.read` only refuses.
    """
    if not adapter.capabilities.can_read:
        return False
    if isinstance(adapter, BaseFormatAdapter):
        return type(adapter).read is not BaseFormatAdapter.read
    return True


#: Editor packages that ship real readers and writers as adapters, as
#: ``"module:function"`` returning a list of adapters. Imported lazily: an
#: editor's adapter module imports its readers only when a file is read.
EDITOR_ADAPTER_PROVIDERS: tuple[str, ...] = (
    "atboffice.modules.spreadsheet.io.adapters:spreadsheet_adapters",
    "atboffice.modules.writer.io.adapters:writer_adapters",
    "atboffice.modules.presentation.io.adapters:presentation_adapters",
)


def editor_adapters() -> list[FormatAdapter]:
    """The adapters the editors provide; a provider that fails is logged and skipped."""
    from importlib import import_module

    found: list[FormatAdapter] = []
    for provider in EDITOR_ADAPTER_PROVIDERS:
        module_name, _, attr = provider.partition(":")
        try:
            found.extend(getattr(import_module(module_name), attr)())
        except Exception:
            logger.exception("Could not load the format adapters from %s", provider)
    return found


def builtin_adapters() -> list[FormatAdapter]:
    """The adapters the suite ships, highest priority first.

    The routing adapters decide which editor a file opens in; the editors' own
    adapters (:data:`EDITOR_ADAPTER_PROVIDERS`) actually read and write it.
    """
    return [
        XmlSpreadsheetSniffAdapter(),
        MarkupWriterSniffAdapter(),
        WriterFormatAdapter(),
        SpreadsheetFormatAdapter(),
        PresentationFormatAdapter(),
        *editor_adapters(),
    ]


# -- registry ----------------------------------------------------------------


class FormatRegistry:
    """The adapters this process knows, ordered so the best one answers first.

    Candidates are ordered by ``priority`` (descending) and, within one
    priority, by registration order, so a plugin registering at the same
    priority as a built-in never silently displaces it.
    """

    def __init__(self, adapters: Iterable[FormatAdapter] | None = None) -> None:
        self._adapters: list[FormatAdapter] = []
        self._order: dict[str, int] = {}
        self._plugins_loaded = False
        for adapter in adapters or ():
            self.register(adapter)

    # -- registration ---------------------------------------------------------

    def register(self, adapter: FormatAdapter) -> None:
        """Add ``adapter``, replacing any adapter already registered under its id."""
        if not getattr(adapter, "id", ""):
            raise ValueError("A FormatAdapter needs a non-empty id")
        existing = self._order.get(adapter.id)
        if existing is not None:
            self._adapters = [a for a in self._adapters if a.id != adapter.id]
        else:
            self._order[adapter.id] = len(self._order)
        self._adapters.append(adapter)
        self._adapters.sort(key=lambda a: (-int(a.priority), self._order[a.id]))

    def unregister(self, adapter_id: str) -> bool:
        """Remove the adapter with ``adapter_id``; returns whether one was there."""
        before = len(self._adapters)
        self._adapters = [a for a in self._adapters if a.id != adapter_id]
        self._order.pop(adapter_id, None)
        return len(self._adapters) != before

    @property
    def adapters(self) -> list[FormatAdapter]:
        """Registered adapters, highest priority first."""
        self.load_plugins()
        return list(self._adapters)

    def get(self, adapter_id: str) -> FormatAdapter | None:
        """The adapter registered under ``adapter_id``, if any."""
        self.load_plugins()
        for adapter in self._adapters:
            if adapter.id == adapter_id:
                return adapter
        return None

    def load_plugins(self) -> None:
        """Discover third-party adapters in the ``atboffice.formats`` group, once.

        A plugin that fails to load is logged and skipped: a broken third-party
        adapter must not stop the suite from opening its own formats.
        """
        if self._plugins_loaded:
            return
        self._plugins_loaded = True
        for entry in self._entry_points():
            try:
                loaded = entry.load()
            except Exception:
                logger.exception("Could not load format adapter plugin %r", entry.name)
                continue
            for adapter in self._coerce_plugin(loaded, entry.name):
                try:
                    self.register(adapter)
                except Exception:
                    logger.exception("Could not register format adapter from %r", entry.name)

    @staticmethod
    def _entry_points() -> Sequence[Any]:
        """Entry points in the format group, or none when they cannot be read."""
        from importlib.metadata import entry_points

        try:
            return list(entry_points(group=FORMAT_ENTRY_POINT_GROUP))
        except Exception:
            logger.exception("Could not read %r entry points", FORMAT_ENTRY_POINT_GROUP)
            return []

    @staticmethod
    def _coerce_plugin(loaded: Any, name: str) -> list[FormatAdapter]:
        """Accept an adapter, an adapter class, or a callable returning either."""
        if isinstance(loaded, type):
            loaded = loaded()
        elif callable(loaded) and not hasattr(loaded, "id"):
            loaded = loaded()
        candidates = list(loaded) if isinstance(loaded, list | tuple) else [loaded]
        adapters: list[FormatAdapter] = []
        for candidate in candidates:
            if isinstance(candidate, type):
                candidate = candidate()
            if not getattr(candidate, "id", ""):
                logger.warning("Format adapter plugin %r provided no adapter id; skipped", name)
                continue
            adapters.append(candidate)
        return adapters

    # -- lookup ---------------------------------------------------------------

    @property
    def sniff_extensions(self) -> frozenset[str]:
        """Extensions for which a registered adapter needs to read the file."""
        found: set[str] = set()
        for adapter in self.adapters:
            if getattr(adapter, "sniffs_content", False):
                # An adapter may also claim an unambiguous extension by name;
                # ``sniffed_extensions`` names the ones that need the bytes.
                sniffed = getattr(adapter, "sniffed_extensions", adapter.extensions)
                found.update(ext.lower() for ext in sniffed)
        return frozenset(found)

    def extensions(self, kind: str | None = None) -> frozenset[str]:
        """Every extension the registry routes, optionally for one kind only."""
        found: set[str] = set()
        for adapter in self.adapters:
            if kind is not None and adapter.kind != kind:
                continue
            found.update(ext.lower() for ext in adapter.extensions)
        return frozenset(found)

    def read_head(self, path: Path) -> bytes:
        """Read the first :data:`HEAD_BYTES` of ``path``; empty when unreadable."""
        try:
            with open(path, "rb") as handle:
                return handle.read(HEAD_BYTES)
        except OSError:
            logger.debug("Could not read %s to detect its format", path, exc_info=True)
            return b""

    def find_adapter(
        self,
        path: Path | None,
        head: bytes | None = None,
        *,
        kind: str | None = None,
        readable: bool = False,
    ) -> FormatAdapter | None:
        """The highest-priority adapter that opens ``path``.

        ``head`` is read from the file only when a registered adapter needs it
        and the caller did not supply it, so routing a ``.docx`` by name still
        reads only the directory of the package.

        Args:
            path: File to route.
            head: Its first bytes, when the caller already has them.
            kind: Only consider adapters for this document kind. An editor
                asks this way, so Ledger finds its own ``.html`` table reader
                even though a web page opens in Quire by default.
            readable: Only consider adapters that can actually read, skipping
                the routing-only ones.

        A file whose content is another Office or OpenDocument format than its name says
        goes to the adapter for its content (#1005).
        """
        from atboffice.model.content_type import mismatched_extension

        if path is not None and (real := mismatched_extension(path)) is not None:
            path = path.with_suffix(real)
            if head is None:
                head = b""  # known by its content already
        adapters = [
            adapter
            for adapter in self.adapters
            if (kind is None or adapter.kind == kind) and (not readable or _reads(adapter))
        ]
        if head is None:
            head = b""
            ext = path.suffix.lower() if path is not None else ""
            if path is not None and ext in self.sniff_extensions:
                try:
                    is_file = path.is_file()
                except OSError:
                    is_file = False
                if is_file:
                    head = self.read_head(path)
        for adapter in adapters:
            try:
                if adapter.can_read(path, head):
                    return adapter
            except Exception:
                logger.exception("Format adapter %r failed while sniffing %s", adapter.id, path)
        return None

    def detect_kind(self, path: str | Path | None, head: bytes | None = None) -> str | None:
        """The document kind ``path`` holds, or None when nothing opens it."""
        if not path:
            return None
        adapter = self.find_adapter(Path(path), head)
        return adapter.kind if adapter is not None else None

    # -- reading and writing --------------------------------------------------

    def read(
        self,
        path: str | Path,
        options: ReadOptions | None = None,
        *,
        head: bytes | None = None,
        kind: str | None = None,
    ) -> ReadResult:
        """Read ``path`` with the adapter that claims it.

        ``kind`` restricts the choice to one editor's adapters that can read,
        so an editor opening a file it was handed reads it itself.

        Raises:
            UnsupportedFormatError: No registered adapter opens ``path``.
        """
        target = Path(path)
        adapter = self.find_adapter(target, head, kind=kind, readable=kind is not None)
        if adapter is None:
            raise UnsupportedFormatError(f"No format adapter opens {target.name}")
        opts = replace(options or ReadOptions(), path=target)
        result = adapter.read(target, opts)
        result.metadata.setdefault("adapter", adapter.id)
        result.metadata.setdefault("kind", adapter.kind)
        return result

    def write(
        self,
        model: Any,
        target: Path | IO[bytes],
        *,
        adapter_id: str,
        options: WriteOptions | None = None,
    ) -> None:
        """Write ``model`` through the adapter registered as ``adapter_id``.

        Raises:
            UnsupportedFormatError: No adapter is registered under that id.
        """
        adapter = self.get(adapter_id)
        if adapter is None:
            raise UnsupportedFormatError(f"No format adapter registered as {adapter_id!r}")
        adapter.write(model, target, options or WriteOptions())


_registry: FormatRegistry | None = None


def get_format_registry() -> FormatRegistry:
    """The process-wide registry, populated with the built-in adapters."""
    global _registry
    if _registry is None:
        _registry = FormatRegistry(builtin_adapters())
    return _registry


def reset_format_registry(factory: Callable[[], FormatRegistry] | None = None) -> FormatRegistry:
    """Replace the process-wide registry; tests use this to isolate plugins."""
    global _registry
    _registry = factory() if factory is not None else FormatRegistry(builtin_adapters())
    return _registry
