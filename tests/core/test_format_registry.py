# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Model-layer format registry, adapter priority, sniffing and decryption pre-stage."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import IO, Any

import pytest

from atboffice.model.crypto import (
    EXCEL_DEFAULT_PASSWORD_EXTENSIONS,
    DecryptedSource,
    EncryptedPackageError,
    PasswordCancelled,
    PasswordRequiredError,
    open_source,
)
from atboffice.model.formats import (
    FORMAT_ENTRY_POINT_GROUP,
    PRESENTATION,
    SPREADSHEET,
    WRITER,
    BaseFormatAdapter,
    FormatAdapter,
    FormatCapabilities,
    FormatRegistry,
    ReadOptions,
    ReadResult,
    UnsupportedFormatError,
    WriteOptions,
    builtin_adapters,
    get_format_registry,
    looks_like_markup,
    markup_text,
    reset_format_registry,
    strip_bom,
)

# -- fixtures ----------------------------------------------------------------


@pytest.fixture
def registry() -> FormatRegistry:
    """A registry with only the built-in adapters and no plugin discovery."""
    reg = FormatRegistry(builtin_adapters())
    # Plugins installed in the test environment must not change these assertions.
    reg._plugins_loaded = True
    return reg


class DummyAdapter(BaseFormatAdapter):
    """A third-party adapter: reads and writes its own tiny text format."""

    id = "tests.dummy"
    kind = "dummy"
    extensions = (".dummy",)
    priority = 50
    capabilities = FormatCapabilities(can_read=True, can_write=True)

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        raw = source.read_bytes() if isinstance(source, Path) else source
        text = raw.decode("utf-8", errors="replace")
        warnings = ["内容包含无法解码的字符"] if "\ufffd" in text else []
        return ReadResult(model=text, warnings=warnings, metadata={"length": len(text)})

    def write(self, model: Any, target: Path | IO[bytes], options: WriteOptions) -> None:
        payload = str(model).encode("utf-8")
        if isinstance(target, Path):
            target.write_bytes(payload)
        else:
            target.write(payload)


# -- adapter contract --------------------------------------------------------


def test_builtin_adapters_satisfy_the_protocol() -> None:
    """Every shipped adapter is a structural FormatAdapter."""
    for adapter in builtin_adapters():
        assert isinstance(adapter, FormatAdapter), adapter


def test_builtin_adapter_ids_are_unique() -> None:
    """Two adapters must not fight over one id."""
    ids = [adapter.id for adapter in builtin_adapters()]
    assert len(ids) == len(set(ids))


def test_routing_only_adapters_refuse_to_read_or_write() -> None:
    """A routing adapter says so rather than pretending to parse."""
    adapter = next(a for a in builtin_adapters() if a.id == "atboffice.spreadsheet")
    with pytest.raises(UnsupportedFormatError, match="cannot read"):
        adapter.read(Path("book.xlsx"), ReadOptions())
    with pytest.raises(UnsupportedFormatError, match="cannot write"):
        adapter.write(object(), Path("book.xlsx"), WriteOptions())


def test_ooxml_adapters_declare_lossless_and_encrypted_support() -> None:
    """The OOXML families round-trip losslessly and accept decrypted payloads."""
    for adapter_id in ("atboffice.writer", "atboffice.spreadsheet", "atboffice.presentation"):
        adapter = next(a for a in builtin_adapters() if a.id == adapter_id)
        assert adapter.capabilities.lossless_preserve is True
        assert adapter.capabilities.supports_encrypted is True


# -- extension routing -------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("report.docx", WRITER),
        ("report.docm", WRITER),
        ("template.dotx", WRITER),
        ("notes.odt", WRITER),
        ("notes.rtf", WRITER),
        ("notes.txt", WRITER),
        ("notes.md", WRITER),
        ("notes.markdown", WRITER),
        ("page.html", WRITER),
        ("page.htm", WRITER),
        ("book.xlsx", SPREADSHEET),
        ("book.xlsm", SPREADSHEET),
        ("book.xltx", SPREADSHEET),
        ("data.csv", SPREADSHEET),
        ("data.tsv", SPREADSHEET),
        ("data.xmlss", SPREADSHEET),
        ("data.ods", SPREADSHEET),
        ("deck.pptx", PRESENTATION),
        ("deck.pptm", PRESENTATION),
        ("deck.ppsx", PRESENTATION),
        ("deck.potx", PRESENTATION),
        ("deck.ppt", PRESENTATION),
        ("deck.pps", PRESENTATION),
        ("deck.pot", PRESENTATION),
        ("deck.odp", PRESENTATION),
    ],
)
def test_detect_kind_routes_by_extension(registry: FormatRegistry, name: str, kind: str) -> None:
    """A name alone is enough for every unambiguous extension."""
    assert registry.detect_kind(Path(name)) == kind


def test_detect_kind_is_case_insensitive(registry: FormatRegistry) -> None:
    """``REPORT.DOCX`` routes like ``report.docx``."""
    assert registry.detect_kind(Path("REPORT.DOCX")) == WRITER
    assert registry.detect_kind(Path("BOOK.XLSX")) == SPREADSHEET


def test_detect_kind_returns_none_for_unknown_and_empty(registry: FormatRegistry) -> None:
    """Nothing claims an unknown extension, and an empty path is not a file."""
    assert registry.detect_kind(Path("archive.zip")) is None
    assert registry.detect_kind("") is None
    assert registry.detect_kind(None) is None


def test_extensions_are_reported_per_kind(registry: FormatRegistry) -> None:
    """``extensions(kind)`` answers what one editor opens."""
    assert ".docx" in registry.extensions(WRITER)
    assert ".docx" not in registry.extensions(SPREADSHEET)
    assert ".pptx" in registry.extensions(PRESENTATION)
    assert ".xlsx" in registry.extensions()


# -- content sniffing --------------------------------------------------------

_XMLSS = (
    b'<?xml version="1.0"?>\n'
    b'<?mso-application progid="Excel.Sheet"?>\n'
    b'<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet">'
)
_WORDML = b'<?xml version="1.0"?>\n<?mso-application progid="Word.Document"?>\n<w:wordDocument>'
_HTML = b"<!DOCTYPE html>\n<html><body>hi</body></html>"


@pytest.mark.parametrize("suffix", [".xml", ".xls", ".xlt", ".doc", ".dot"])
def test_spreadsheet_markup_sniffs_to_spreadsheet(
    registry: FormatRegistry, tmp_path: Path, suffix: str
) -> None:
    """SpreadsheetML wins over the extension for every ambiguous name."""
    path = tmp_path / f"disguised{suffix}"
    path.write_bytes(_XMLSS)
    assert registry.detect_kind(path) == SPREADSHEET


@pytest.mark.parametrize("suffix", [".xml", ".xls", ".xlt", ".doc", ".dot"])
def test_word_markup_sniffs_to_writer(
    registry: FormatRegistry, tmp_path: Path, suffix: str
) -> None:
    """WordprocessingML wins over the extension for every ambiguous name."""
    path = tmp_path / f"disguised{suffix}"
    path.write_bytes(_WORDML)
    assert registry.detect_kind(path) == WRITER


@pytest.mark.parametrize("suffix", [".xml", ".xls", ".doc"])
def test_html_markup_sniffs_to_writer(
    registry: FormatRegistry, tmp_path: Path, suffix: str
) -> None:
    """Word-saved HTML opens in the word processor whatever it is called."""
    path = tmp_path / f"page{suffix}"
    path.write_bytes(_HTML)
    assert registry.detect_kind(path) == WRITER


def test_spreadsheet_marker_wins_over_html_marker(registry: FormatRegistry, tmp_path: Path) -> None:
    """Excel-saved HTML is a spreadsheet, as it was before the registry existed."""
    path = tmp_path / "sheet.xls"
    path.write_bytes(b'<html xmlns:x="urn:schemas-microsoft-com:office:spreadsheet"><table>')
    assert registry.detect_kind(path) == SPREADSHEET


def test_utf8_bom_before_markup_is_ignored(registry: FormatRegistry, tmp_path: Path) -> None:
    """A BOM must not hide the markup behind it."""
    path = tmp_path / "bom.doc"
    path.write_bytes(b"\xef\xbb\xbf" + _XMLSS)
    assert registry.detect_kind(path) == SPREADSHEET


@pytest.mark.parametrize("prefix", [b"\xff\xfe<\x00", b"\xfe\xff\x00<"])
def test_utf16_markup_start_is_recognised(prefix: bytes) -> None:
    """Both UTF-16 byte orders of ``<`` count as the start of markup."""
    assert looks_like_markup(prefix + b"W\x00o\x00r\x00k\x00")


def test_leading_whitespace_before_markup_is_ignored(
    registry: FormatRegistry, tmp_path: Path
) -> None:
    """Blank lines ahead of the root element do not defeat sniffing."""
    path = tmp_path / "spaced.xls"
    path.write_bytes(b"\n\n   " + _XMLSS)
    assert registry.detect_kind(path) == SPREADSHEET


def test_binary_ambiguous_file_falls_back_to_its_extension(
    registry: FormatRegistry, tmp_path: Path
) -> None:
    """A real binary ``.xls``/``.doc`` is routed by name, not by markers."""
    ole = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100
    xls = tmp_path / "legacy.xls"
    xls.write_bytes(ole)
    doc = tmp_path / "legacy.doc"
    doc.write_bytes(ole)
    assert registry.detect_kind(xls) == SPREADSHEET
    assert registry.detect_kind(doc) == WRITER


def test_markup_without_known_markers_falls_back_to_its_extension(
    registry: FormatRegistry, tmp_path: Path
) -> None:
    """Unrelated XML in a ``.xml`` file still opens in the spreadsheet editor."""
    path = tmp_path / "config.xml"
    path.write_bytes(b"<?xml version='1.0'?><config><item/></config>")
    assert registry.detect_kind(path) == SPREADSHEET


def test_missing_ambiguous_file_routes_by_extension(registry: FormatRegistry) -> None:
    """Nothing to sniff: a name that does not exist routes by its extension."""
    assert registry.detect_kind(Path("/nonexistent/ghost.doc")) == WRITER
    assert registry.detect_kind(Path("/nonexistent/ghost.xls")) == SPREADSHEET


def test_a_directory_named_like_a_document_is_not_sniffed(
    registry: FormatRegistry, tmp_path: Path
) -> None:
    """A directory called ``thing.doc`` must not raise when sniffed."""
    folder = tmp_path / "thing.doc"
    folder.mkdir()
    assert registry.detect_kind(folder) == WRITER


def test_unreadable_file_degrades_to_extension_routing(
    registry: FormatRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An OSError while sniffing is logged, not raised."""
    path = tmp_path / "locked.doc"
    path.write_bytes(_XMLSS)

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise PermissionError("locked")

    monkeypatch.setattr("builtins.open", boom)
    assert registry.detect_kind(path) == WRITER


def test_explicit_head_bytes_skip_the_file_read(
    registry: FormatRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller that already has the header is not made to read the file again."""
    path = tmp_path / "given.doc"
    path.write_bytes(b"ignored")
    monkeypatch.setattr(
        FormatRegistry, "read_head", lambda self, p: pytest.fail("should not read the file")
    )
    assert registry.detect_kind(path, _XMLSS) == SPREADSHEET


def test_unambiguous_extension_never_reads_the_file(
    registry: FormatRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Routing a ``.docx`` by name touches no bytes."""
    path = tmp_path / "report.docx"
    path.write_bytes(b"PK\x03\x04")
    monkeypatch.setattr(
        FormatRegistry, "read_head", lambda self, p: pytest.fail("should not read the file")
    )
    assert registry.detect_kind(path) == WRITER


def test_sniff_extensions_lists_only_what_needs_bytes(registry: FormatRegistry) -> None:
    """Only the ambiguous markup extensions ask for a header."""
    assert registry.sniff_extensions == frozenset({".xml", ".xls", ".xlt", ".doc", ".dot"})


def test_strip_bom_and_markup_text_helpers() -> None:
    """The sniffing helpers lower-case the header and drop undecodable bytes."""
    assert strip_bom(b"\xef\xbb\xbf<x") == b"<x"
    assert strip_bom(b"<x") == b"<x"
    assert markup_text(b"\xef\xbb\xbf<HTML>\xff") == "<html>"


# -- priority and registration ------------------------------------------------


def test_higher_priority_adapter_answers_first() -> None:
    """A plugin registered above a built-in takes the file."""

    class HighPriorityWriter(BaseFormatAdapter):
        id = "tests.high"
        kind = "custom"
        extensions = (".xlsx",)
        priority = 500

    reg = FormatRegistry(builtin_adapters())
    reg._plugins_loaded = True
    assert reg.detect_kind(Path("book.xlsx")) == SPREADSHEET
    reg.register(HighPriorityWriter())
    assert reg.detect_kind(Path("book.xlsx")) == "custom"


def test_lower_priority_adapter_does_not_displace_a_builtin() -> None:
    """A conversion adapter registered below the built-ins stays a fallback."""

    class LowPriorityOdt(BaseFormatAdapter):
        id = "tests.low"
        kind = "custom"
        extensions = (".odt", ".sxw")
        priority = 1

    reg = FormatRegistry(builtin_adapters())
    reg._plugins_loaded = True
    reg.register(LowPriorityOdt())
    assert reg.detect_kind(Path("doc.odt")) == WRITER
    assert reg.detect_kind(Path("doc.sxw")) == "custom"


def test_equal_priority_keeps_registration_order() -> None:
    """At the same priority the adapter registered first still answers."""

    class First(BaseFormatAdapter):
        id = "tests.first"
        kind = "first"
        extensions = (".same",)
        priority = 42

    class Second(BaseFormatAdapter):
        id = "tests.second"
        kind = "second"
        extensions = (".same",)
        priority = 42

    reg = FormatRegistry([First(), Second()])
    reg._plugins_loaded = True
    assert reg.detect_kind(Path("x.same")) == "first"


def test_registering_the_same_id_twice_replaces_it() -> None:
    """An adapter id identifies one adapter, so the second wins."""

    class V1(BaseFormatAdapter):
        id = "tests.replace"
        kind = "v1"
        extensions = (".rep",)

    class V2(BaseFormatAdapter):
        id = "tests.replace"
        kind = "v2"
        extensions = (".rep",)

    reg = FormatRegistry([V1()])
    reg._plugins_loaded = True
    reg.register(V2())
    assert len([a for a in reg.adapters if a.id == "tests.replace"]) == 1
    assert reg.detect_kind(Path("x.rep")) == "v2"


def test_adapter_without_an_id_is_refused() -> None:
    """A nameless adapter cannot be addressed later, so it is rejected."""
    reg = FormatRegistry()
    with pytest.raises(ValueError, match="non-empty id"):
        reg.register(BaseFormatAdapter())


def test_unregister_removes_an_adapter(registry: FormatRegistry) -> None:
    """Removing an adapter takes its extensions with it."""
    assert registry.unregister("atboffice.presentation") is True
    # Lectern's own PPTX adapter (#706) still claims the extension until it goes too.
    assert registry.unregister("atboffice.presentation.pptx") is True
    assert registry.detect_kind(Path("deck.pptx")) is None
    assert registry.unregister("atboffice.presentation") is False


def test_get_returns_the_registered_adapter(registry: FormatRegistry) -> None:
    """Adapters are addressable by id, for ``write``."""
    assert registry.get("atboffice.writer") is not None
    assert registry.get("nope") is None


def test_an_adapter_that_raises_while_sniffing_is_skipped(
    registry: FormatRegistry, caplog: pytest.LogCaptureFixture
) -> None:
    """One broken adapter must not stop the suite from opening its own formats."""

    class Broken(BaseFormatAdapter):
        id = "tests.broken"
        kind = "broken"
        extensions = (".docx",)
        priority = 999

        def can_read(self, path: Path | None, head: bytes) -> bool:
            raise RuntimeError("adapter is broken")

    registry.register(Broken())
    assert registry.detect_kind(Path("report.docx")) == WRITER
    assert "tests.broken" in caplog.text


# -- reading and writing through the registry ---------------------------------


def test_read_dispatches_to_the_adapter_and_records_metadata(tmp_path: Path) -> None:
    """``ReadResult.metadata`` names the adapter and kind that answered."""
    reg = FormatRegistry([DummyAdapter()])
    reg._plugins_loaded = True
    path = tmp_path / "note.dummy"
    path.write_text("hello", encoding="utf-8")

    result = reg.read(path)
    assert result.model == "hello"
    assert result.warnings == []
    assert result.metadata["adapter"] == "tests.dummy"
    assert result.metadata["kind"] == "dummy"
    assert result.metadata["length"] == 5


def test_read_passes_the_path_through_read_options(tmp_path: Path) -> None:
    """An adapter reading bytes still learns where they came from."""
    seen: list[ReadOptions] = []

    class Recording(DummyAdapter):
        id = "tests.recording"

        def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
            seen.append(options)
            return ReadResult(model="")

    reg = FormatRegistry([Recording()])
    reg._plugins_loaded = True
    path = tmp_path / "note.dummy"
    path.write_text("x", encoding="utf-8")

    reg.read(path, ReadOptions(password="pw", read_only=True))
    assert seen[0].path == path
    assert seen[0].password == "pw"
    assert seen[0].read_only is True


def test_read_result_carries_lossy_decoding_warnings_instead_of_a_dialog(
    tmp_path: Path,
) -> None:
    """A lossy text import reports warnings to its caller, not to a message box."""
    reg = FormatRegistry([DummyAdapter()])
    reg._plugins_loaded = True
    path = tmp_path / "broken.dummy"
    path.write_bytes(b"caf\xe9")

    result = reg.read(path)
    assert result.warnings == ["内容包含无法解码的字符"]


def test_read_refuses_a_format_no_adapter_claims(tmp_path: Path) -> None:
    """An unsupported file is a typed error, not a silent None."""
    reg = FormatRegistry([DummyAdapter()])
    reg._plugins_loaded = True
    path = tmp_path / "thing.unknown"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(UnsupportedFormatError):
        reg.read(path)


def test_write_dispatches_to_the_named_adapter(tmp_path: Path) -> None:
    """Saving names the adapter, so a file keeps the format it was read with."""
    reg = FormatRegistry([DummyAdapter()])
    reg._plugins_loaded = True
    target = tmp_path / "out.dummy"
    reg.write("written", target, adapter_id="tests.dummy")
    assert target.read_text(encoding="utf-8") == "written"

    buffer = io.BytesIO()
    reg.write("streamed", buffer, adapter_id="tests.dummy")
    assert buffer.getvalue() == b"streamed"


def test_write_refuses_an_unknown_adapter_id(tmp_path: Path) -> None:
    """A typo in an adapter id fails loudly."""
    reg = FormatRegistry([DummyAdapter()])
    reg._plugins_loaded = True
    with pytest.raises(UnsupportedFormatError):
        reg.write("x", tmp_path / "out.dummy", adapter_id="tests.missing")


# -- entry-point discovery -----------------------------------------------------


class _Entry:
    """Stands in for an ``importlib.metadata`` entry point."""

    def __init__(self, name: str, value: Any) -> None:
        self.name = name
        self._value = value

    def load(self) -> Any:
        if isinstance(self._value, Exception):
            raise self._value
        return self._value


def _registry_with_entries(
    monkeypatch: pytest.MonkeyPatch, entries: list[_Entry]
) -> FormatRegistry:
    monkeypatch.setattr(FormatRegistry, "_entry_points", staticmethod(lambda: entries))
    return FormatRegistry(builtin_adapters())


def test_entry_point_group_name_is_stable() -> None:
    """Third-party packages advertise under this exact group."""
    assert FORMAT_ENTRY_POINT_GROUP == "atboffice.formats"


def test_plugin_entry_point_is_discovered(monkeypatch: pytest.MonkeyPatch) -> None:
    """An adapter class behind an entry point joins the registry."""
    reg = _registry_with_entries(monkeypatch, [_Entry("dummy", DummyAdapter)])
    assert reg.detect_kind(Path("note.dummy")) == "dummy"


def test_plugin_entry_point_may_yield_an_instance_or_a_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An instance, or a factory returning several adapters, both work."""
    reg = _registry_with_entries(monkeypatch, [_Entry("dummy", DummyAdapter())])
    assert reg.detect_kind(Path("note.dummy")) == "dummy"

    reg2 = _registry_with_entries(monkeypatch, [_Entry("many", lambda: [DummyAdapter()])])
    assert reg2.detect_kind(Path("note.dummy")) == "dummy"


def test_plugins_are_discovered_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated lookups do not re-scan entry points."""
    calls: list[int] = []

    def entries() -> list[_Entry]:
        calls.append(1)
        return [_Entry("dummy", DummyAdapter)]

    monkeypatch.setattr(FormatRegistry, "_entry_points", staticmethod(entries))
    reg = FormatRegistry(builtin_adapters())
    reg.detect_kind(Path("a.dummy"))
    reg.detect_kind(Path("b.dummy"))
    assert len(calls) == 1


def test_a_plugin_that_fails_to_load_is_logged_and_skipped(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A broken plugin must not stop the suite from opening its own formats."""
    entries = [_Entry("broken", ImportError("no such module")), _Entry("dummy", DummyAdapter)]
    reg = _registry_with_entries(monkeypatch, entries)
    assert reg.detect_kind(Path("note.dummy")) == "dummy"
    assert reg.detect_kind(Path("report.docx")) == WRITER
    assert "broken" in caplog.text


def test_a_plugin_providing_no_adapter_is_skipped(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Something that is not an adapter is reported, not registered."""
    reg = _registry_with_entries(monkeypatch, [_Entry("empty", lambda: object())])
    assert reg.detect_kind(Path("report.docx")) == WRITER
    assert "empty" in caplog.text


def test_unreadable_entry_points_do_not_break_the_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A broken installation database leaves the built-ins working."""

    def boom(group: str) -> Any:
        raise RuntimeError("metadata is unreadable")

    monkeypatch.setattr("importlib.metadata.entry_points", boom)
    reg = FormatRegistry(builtin_adapters())
    assert reg.detect_kind(Path("report.docx")) == WRITER


# -- the process-wide registry --------------------------------------------------


def test_get_format_registry_is_a_singleton() -> None:
    """One registry per process, so a plugin registers once."""
    assert get_format_registry() is get_format_registry()


def test_reset_format_registry_replaces_it() -> None:
    """Tests can swap the registry and put the built-in one back."""
    original = get_format_registry()
    try:
        replaced = reset_format_registry(lambda: FormatRegistry([DummyAdapter()]))
        assert get_format_registry() is replaced
        assert replaced is not original
    finally:
        reset_format_registry()
    assert get_format_registry().detect_kind(Path("report.docx")) == WRITER


# -- decryption pre-stage ---------------------------------------------------


def _encrypted(password: str) -> bytes:
    """An OOXML package encrypted with ``password``."""
    from atboffice.vfs.crypto import encrypt_package

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
    return encrypt_package(buffer.getvalue(), passcode=password)


def test_unencrypted_file_is_read_from_its_path(tmp_path: Path) -> None:
    """Nothing to decrypt: the reader gets the path, as it always did."""
    path = tmp_path / "plain.docx"
    path.write_bytes(b"PK\x03\x04plain")
    source = open_source(path)
    assert source == DecryptedSource(path=path, data=None, is_encrypted=False, password=None)
    assert source.source == path


def test_correct_password_from_the_provider_decrypts(tmp_path: Path) -> None:
    """The provider is asked once, with the file's name."""
    path = tmp_path / "secret.docx"
    path.write_bytes(_encrypted("hunter2"))
    asked: list[str] = []

    def provider(name: str) -> str:
        asked.append(name)
        return "hunter2"

    source = open_source(path, provider)
    assert asked == ["secret.docx"]
    assert source.is_encrypted is True
    assert source.password == "hunter2"
    assert source.data is not None
    assert source.data.startswith(b"PK")
    assert source.source == source.data


def test_password_supplied_up_front_skips_the_provider(tmp_path: Path) -> None:
    """A headless or MCP caller passes the password instead of answering a dialog."""
    path = tmp_path / "secret.docx"
    path.write_bytes(_encrypted("hunter2"))

    def provider(name: str) -> str:
        pytest.fail("the provider must not be asked")

    source = open_source(path, provider, password="hunter2")
    assert source.password == "hunter2"
    assert source.data is not None


def test_wrong_password_raises_invalid_password(tmp_path: Path) -> None:
    """A wrong password is distinguishable from a damaged container."""
    from atboffice.vfs.crypto import InvalidPasswordError

    path = tmp_path / "secret.docx"
    path.write_bytes(_encrypted("hunter2"))
    with pytest.raises(InvalidPasswordError):
        open_source(path, lambda name: "wrong")


def test_cancelled_prompt_raises_password_cancelled(tmp_path: Path) -> None:
    """Returning None from the provider is a cancel, not a failure."""
    path = tmp_path / "secret.docx"
    path.write_bytes(_encrypted("hunter2"))
    with pytest.raises(PasswordCancelled):
        open_source(path, lambda name: None)


def test_no_provider_raises_password_required(tmp_path: Path) -> None:
    """A caller that cannot be asked gets a typed error instead of a dialog."""
    path = tmp_path / "secret.docx"
    path.write_bytes(_encrypted("hunter2"))
    with pytest.raises(PasswordRequiredError):
        open_source(path)


def test_excel_default_password_opens_a_workbook_without_prompting(tmp_path: Path) -> None:
    """A VelvetSweatshop workbook opens as Excel opens it: silently."""
    from atboffice.vfs.crypto import EXCEL_DEFAULT_PASSWORD

    path = tmp_path / "protected.xlsx"
    path.write_bytes(_encrypted(EXCEL_DEFAULT_PASSWORD))

    def provider(name: str) -> str:
        pytest.fail("the provider must not be asked")

    source = open_source(path, provider)
    assert source.password == EXCEL_DEFAULT_PASSWORD
    assert source.data is not None


def test_excel_default_password_is_not_tried_for_word_or_powerpoint(tmp_path: Path) -> None:
    """Word and PowerPoint packages are never auto-unlocked with Excel's password."""
    from atboffice.vfs.crypto import EXCEL_DEFAULT_PASSWORD

    assert ".docx" not in EXCEL_DEFAULT_PASSWORD_EXTENSIONS
    assert ".pptx" not in EXCEL_DEFAULT_PASSWORD_EXTENSIONS
    path = tmp_path / "protected.docx"
    path.write_bytes(_encrypted(EXCEL_DEFAULT_PASSWORD))
    with pytest.raises(PasswordRequiredError):
        open_source(path)


def test_damaged_container_reports_the_stage_it_failed_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``stage`` tells the window whether the person had typed a password."""
    path = tmp_path / "protected.xlsx"
    path.write_bytes(_encrypted("hunter2"))

    def broken(*args: Any, **kwargs: Any) -> bytes:
        raise ValueError("Corrupted encrypted package")

    monkeypatch.setattr("atboffice.vfs.crypto.decrypt_package", broken)

    with pytest.raises(EncryptedPackageError) as excinfo:
        open_source(path, lambda name: "hunter2")
    assert excinfo.value.stage == "default_password"

    doc = tmp_path / "protected.docx"
    doc.write_bytes(_encrypted("hunter2"))
    with pytest.raises(EncryptedPackageError) as doc_info:
        open_source(doc, lambda name: "hunter2")
    assert doc_info.value.stage == "supplied"


def test_model_layer_imports_no_qt_at_all() -> None:
    """The Model layer must work without a GUI toolkit, dialogs included.

    ``atboffice.model`` is stricter than the architecture gate's rule for it:
    the gate forbids ``QtWidgets``, while these two modules need no ``PySide6``
    whatsoever, so a headless or MCP caller can import them on a machine with
    no Qt platform plugin.
    """
    from tests.architecture.layer_rules import LayerRule, check_rule

    rule = LayerRule(layer="Model (no Qt)", package="atboffice.model", forbidden=("PySide6",))
    violations = check_rule(rule)
    assert violations == [], "\n".join(str(v) for v in violations)
