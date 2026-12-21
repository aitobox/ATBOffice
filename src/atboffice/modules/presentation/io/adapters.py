# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Lectern's file formats as :class:`~atboffice.model.formats.FormatAdapter` plugins (#706).

``LecternWindow`` and its design-template reader used to call ``read_pptx`` /
``write_pptx`` behind ``if ext in {...}`` checks. The PresentationML family is
now one adapter, so a window, the template reader's worker thread, a headless
script and an MCP agent open and save a deck through the same code:

>>> result = read_presentation(Path("deck.pptx"))
>>> len(result.model.slides)
3

Nothing here opens a dialog. ``WriteOptions.extras["format"]`` picks the package
flavour (``pptx`` / ``pptm`` / ``ppsx`` / ``ppsm`` / ``potx`` / ``potm``) when the
target is a stream rather than a file whose extension says it. An encrypted package
is decrypted by the shared ``open_source`` pre-stage first and handed over as bytes
(``source=``).
PowerPoint 97–2003 ``.ppt`` / ``.pps`` / ``.pot`` stay routed to Lectern by the
routing adapter but have no reader or writer: :func:`writer_for` answers None
for them, and the window tells the person which formats it saves instead.

The reader and writer are imported inside each method, so registering this
adapter at startup costs nothing until a deck is opened.
"""

from __future__ import annotations

from pathlib import Path
from typing import IO, Any

from atboffice.model.formats import (
    EXTENSION_PRIORITY,
    PRESENTATION,
    BaseFormatAdapter,
    FormatAdapter,
    FormatCapabilities,
    PresentationFormatAdapter,
    ReadOptions,
    ReadResult,
    UnsupportedFormatError,
    WriteOptions,
)

#: Above the routing-only ``atboffice.presentation`` adapter, so a Lectern
#: format is read by the adapter that can actually read it.
LECTERN_IO_PRIORITY = EXTENSION_PRIORITY + 10

#: The PresentationML family: decks, macro decks, shows and templates.
PPTX_EXTENSIONS: tuple[str, ...] = (".pptx", ".pptm", ".ppsx", ".ppsm", ".potx", ".potm")

#: The adapter id the window, the template reader and the runtime ask for.
PPTX_ADAPTER_ID = "atboffice.presentation.pptx"


def _suffix(path: Path | None) -> str:
    return path.suffix.lower() if path is not None else ""


def package_format(path: Path | None, options: WriteOptions | None = None) -> str:
    """The package flavour to write: ``pptx``, ``pptm``, ``ppsx``, ``ppsm``, ``potx`` or ``potm``.

    ``WriteOptions.extras["format"]`` wins; otherwise the target's extension
    decides, and anything else is written as a plain ``pptx``.
    """
    asked = options.extras.get("format") if options is not None else None
    wanted = str(asked or _suffix(path)).lower().lstrip(".")
    return wanted if f".{wanted}" in PPTX_EXTENSIONS else "pptx"


class PptxFormatAdapter(BaseFormatAdapter):
    """PowerPoint Open XML decks, read and written by patching the package in place."""

    id = PPTX_ADAPTER_ID
    kind = PRESENTATION
    priority = LECTERN_IO_PRIORITY
    extensions = PPTX_EXTENSIONS
    capabilities = FormatCapabilities(
        can_read=True, can_write=True, lossless_preserve=True, supports_encrypted=True
    )

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        from atboffice.modules.presentation.io.pptx_reader import read_pptx

        presentation = read_pptx(source)
        return ReadResult(
            model=presentation, metadata={"losses": getattr(presentation, "losses", None)}
        )

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        from atboffice.modules.presentation.io.pptx_writer import write_pptx
        from atboffice.modules.presentation.models.presentation import Presentation

        if not isinstance(model, Presentation):
            raise UnsupportedFormatError(
                f"{self.id} writes a Presentation, not {type(model).__name__}"
            )
        if isinstance(target, (str, Path)):
            destination = Path(target)
            destination.parent.mkdir(parents=True, exist_ok=True)
            write_pptx(model, destination, format=package_format(destination, options))
        else:
            target.write(write_pptx(model, None, format=package_format(None, options)))


def presentation_adapters() -> list[FormatAdapter]:
    """Lectern's readers and writers, for :func:`~atboffice.model.formats.builtin_adapters`."""
    return [PptxFormatAdapter()]


def reader_for(path: Path, head: bytes = b"") -> FormatAdapter | None:
    """The Lectern adapter that reads ``path``, if any."""
    from atboffice.model.formats import get_format_registry

    return get_format_registry().find_adapter(path, head, kind=PRESENTATION, readable=True)


def read_presentation(
    path: str | Path,
    options: ReadOptions | None = None,
    *,
    source: Path | bytes | None = None,
) -> ReadResult:
    """Read a deck with the Lectern adapter that handles it.

    ``source`` replaces the file's bytes (the decrypted payload of a protected
    package) while ``path`` still names the file; a decrypted package is a
    PresentationML ZIP whatever the file was called.

    Raises:
        UnsupportedFormatError: No Lectern adapter reads ``path`` (a binary
            PowerPoint 97–2003 ``.ppt``, for one).
    """
    from atboffice.model.formats import get_format_registry

    target = Path(path)
    registry = get_format_registry()
    adapter: FormatAdapter | None
    if isinstance(source, bytes) and source[:2] == b"PK":
        adapter = registry.get(PPTX_ADAPTER_ID)
    else:
        head = source[:512] if isinstance(source, bytes) else b""
        if not head and target.is_file():
            head = registry.read_head(target)
        adapter = reader_for(target, head)
    if adapter is None or not adapter.capabilities.can_read:
        raise UnsupportedFormatError(f"Lectern cannot open {target.name}")
    opts = options if options is not None else ReadOptions()
    if opts.path is None:
        opts.path = target
    result = adapter.read(source if source is not None else target, opts)
    result.metadata.setdefault("adapter", adapter.id)
    result.metadata.setdefault("kind", adapter.kind)
    return result


def writer_for(path: Path) -> FormatAdapter | None:
    """The Lectern adapter that saves files with ``path``'s extension, if any."""
    from atboffice.model.formats import get_format_registry

    ext = _suffix(path)
    for adapter in get_format_registry().adapters:
        # The routing-only adapter declares can_write for the whole family,
        # .ppt included, but refuses to write, so it is never the answer.
        if adapter.kind != PRESENTATION or isinstance(adapter, PresentationFormatAdapter):
            continue
        if adapter.capabilities.can_write and ext in adapter.extensions:
            return adapter
    return None


def write_presentation(
    model: Any,
    target: str | Path,
    options: WriteOptions | None = None,
) -> FormatAdapter:
    """Write ``model`` to ``target`` with the Lectern adapter for its extension.

    Returns the adapter that wrote it.

    Raises:
        UnsupportedFormatError: No Lectern adapter writes that extension.
    """
    destination = Path(target)
    adapter = writer_for(destination)
    if adapter is None:
        raise UnsupportedFormatError(
            f"Lectern cannot save {destination.suffix or destination.name}"
        )
    adapter.write(model, destination, options or WriteOptions())
    return adapter
