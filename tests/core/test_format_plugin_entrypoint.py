# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Issue #686: a third-party format plugs in through an entry point alone.

A real distribution is built on disk, with a real ``atboffice.formats`` entry
point, and discovered by ``importlib.metadata`` — not a monkeypatched registry.
Nothing under ``core/`` or ``ui/shell/`` is touched: that is the point of the
adapter contract, and what a LibreOfficeKit converter or a future PDF model
would rely on.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from atboffice.model.formats import (
    FORMAT_ENTRY_POINT_GROUP,
    FormatAdapter,
    FormatRegistry,
    ReadOptions,
    WriteOptions,
    builtin_adapters,
    get_format_registry,
    reset_format_registry,
)

PLUGIN_SOURCE = '''
"""A third-party ATBOffice format, living entirely outside the suite."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from atboffice.model.formats import (
    BaseFormatAdapter,
    FormatCapabilities,
    ReadOptions,
    ReadResult,
    WriteOptions,
)

MAGIC = b"NOTE1"


class NoteAdapter(BaseFormatAdapter):
    """Reads and writes the fictional .note format."""

    id = "thirdparty.note"
    kind = "writer"
    extensions = (".note",)
    priority = 50
    sniffs_content = True
    capabilities = FormatCapabilities(
        can_read=True, can_write=True, lossless_preserve=False, supports_encrypted=False
    )

    def can_read(self, path: Path | None, head: bytes) -> bool:
        if head.startswith(MAGIC):
            return True
        return path is not None and path.suffix.lower() in self.extensions

    def read(self, source: Path | bytes, options: ReadOptions) -> ReadResult:
        data = source.read_bytes() if isinstance(source, Path) else source
        body = data[len(MAGIC) :] if data.startswith(MAGIC) else data
        model = json.loads(body.decode("utf-8") or "{}")
        return ReadResult(model=model, warnings=["第三方格式，样式可能有损失"])

    def write(self, model: Any, target: Any, options: WriteOptions) -> None:
        payload = MAGIC + json.dumps(model, ensure_ascii=False).encode("utf-8")
        if isinstance(target, Path):
            target.write_bytes(payload)
        else:
            target.write(payload)
'''


def _install_plugin(root: Path, *, entry_value: str = "atb_note_plugin:NoteAdapter") -> Path:
    """Write a real importable distribution with a format entry point."""
    site = root / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    (site / "atb_note_plugin.py").write_text(PLUGIN_SOURCE, encoding="utf-8")

    dist = site / "atb_note_plugin-1.0.0.dist-info"
    dist.mkdir(exist_ok=True)
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: atb-note-plugin\nVersion: 1.0.0\n",
        encoding="utf-8",
    )
    (dist / "entry_points.txt").write_text(
        f"[{FORMAT_ENTRY_POINT_GROUP}]\nnote = {entry_value}\n",
        encoding="utf-8",
    )
    (dist / "RECORD").write_text("", encoding="utf-8")
    return site


@pytest.fixture
def plugin_site(tmp_path: Path) -> Iterator[Path]:
    """The plugin on ``sys.path``, removed again afterwards."""
    site = _install_plugin(tmp_path)
    sys.path.insert(0, str(site))
    importlib.invalidate_caches()
    try:
        yield site
    finally:
        sys.path.remove(str(site))
        sys.modules.pop("atb_note_plugin", None)
        importlib.invalidate_caches()
        reset_format_registry()


@pytest.fixture
def plugin_registry(plugin_site: Path) -> Iterator[FormatRegistry]:
    """A registry that has loaded the discovered plugin."""
    registry = reset_format_registry()
    registry.load_plugins()
    yield registry
    reset_format_registry()


def _note_file(tmp_path: Path, name: str = "diary.note") -> Path:
    target = tmp_path / name
    target.write_bytes(b"NOTE1" + json.dumps({"title": "日记"}).encode("utf-8"))
    return target


# -- discovery ------------------------------------------------------------------


def test_the_entry_point_is_discoverable(plugin_site: Path) -> None:
    """importlib.metadata sees the distribution we just wrote."""
    from importlib.metadata import entry_points

    names = {entry.name for entry in entry_points(group=FORMAT_ENTRY_POINT_GROUP)}
    assert "note" in names


def test_a_plugin_adapter_registers_itself(plugin_registry: FormatRegistry) -> None:
    adapter = plugin_registry.get("thirdparty.note")
    assert adapter is not None
    assert adapter.kind == "writer"
    assert isinstance(adapter, FormatAdapter)


def test_the_plugin_extension_joins_the_known_ones(plugin_registry: FormatRegistry) -> None:
    assert ".note" in plugin_registry.extensions()
    assert ".docx" in plugin_registry.extensions()


def test_plugins_load_only_once(plugin_registry: FormatRegistry) -> None:
    """A second call must not register the adapter twice."""
    before = len(plugin_registry.adapters)
    plugin_registry.load_plugins()
    assert len(plugin_registry.adapters) == before


def test_the_builtin_adapters_are_untouched(plugin_registry: FormatRegistry) -> None:
    """A plugin adds to the suite; it does not displace what shipped with it."""
    builtin_ids = {adapter.id for adapter in builtin_adapters()}
    registered = {adapter.id for adapter in plugin_registry.adapters}
    assert builtin_ids <= registered


# -- routing --------------------------------------------------------------------


def test_the_plugin_decides_the_editor_for_its_files(
    plugin_registry: FormatRegistry, tmp_path: Path
) -> None:
    """detect_kind answers from the registry, so the shell needs no change."""
    assert plugin_registry.detect_kind(_note_file(tmp_path)) == "writer"


def test_the_plugin_sniffs_its_own_header(plugin_registry: FormatRegistry, tmp_path: Path) -> None:
    """A .note file saved under the wrong extension is still recognised."""
    disguised = tmp_path / "diary.xml"
    disguised.write_bytes(b"NOTE1" + json.dumps({"title": "x"}).encode("utf-8"))
    adapter = plugin_registry.find_adapter(disguised)
    assert adapter is not None
    assert adapter.id == "thirdparty.note"


def test_the_window_manager_routes_a_plugin_file(
    plugin_registry: FormatRegistry, tmp_path: Path
) -> None:
    """The one line of shell code that cares is a lookup of the registry's kind."""
    from atboffice.core.window_manager import WindowManager

    manager = WindowManager()
    assert manager.detect_app_type(_note_file(tmp_path)) == "quire"


def test_a_plugin_cannot_shadow_a_builtin_format(
    plugin_registry: FormatRegistry, tmp_path: Path
) -> None:
    """Its priority sits below the suite's own sniffers, so .docx still routes home."""
    from atboffice.modules.writer.io.docx_writer import write_docx
    from atboffice.modules.writer.models.document import Document

    target = tmp_path / "letter.docx"
    write_docx(Document(), target)
    adapter = plugin_registry.find_adapter(target)
    assert adapter is not None
    # Quire's own .docx adapter (#696), which sits above the routing one.
    assert adapter.id == "atboffice.writer.docx"


# -- reading and writing ---------------------------------------------------------


def test_the_registry_reads_through_the_plugin(
    plugin_registry: FormatRegistry, tmp_path: Path
) -> None:
    result = plugin_registry.read(_note_file(tmp_path), ReadOptions())
    assert result.model == {"title": "日记"}
    assert result.warnings == ["第三方格式，样式可能有损失"]


def test_the_registry_writes_through_the_plugin(
    plugin_registry: FormatRegistry, tmp_path: Path
) -> None:
    target = tmp_path / "written.note"
    plugin_registry.write(
        {"title": "写回"}, target, adapter_id="thirdparty.note", options=WriteOptions()
    )

    assert target.read_bytes().startswith(b"NOTE1")
    assert plugin_registry.read(target, ReadOptions()).model == {"title": "写回"}


def test_a_plugin_round_trip_keeps_the_content(
    plugin_registry: FormatRegistry, tmp_path: Path
) -> None:
    source = _note_file(tmp_path)
    model = plugin_registry.read(source, ReadOptions()).model
    target = tmp_path / "round.note"
    plugin_registry.write(model, target, adapter_id="thirdparty.note", options=WriteOptions())
    assert plugin_registry.read(target, ReadOptions()).model == model


# -- failure modes ----------------------------------------------------------------


def test_a_broken_entry_point_is_logged_and_skipped(tmp_path: Path, caplog: Any) -> None:
    """A third-party mistake must not stop the suite opening its own formats."""
    site = _install_plugin(tmp_path, entry_value="atb_note_plugin:Missing")
    sys.path.insert(0, str(site))
    importlib.invalidate_caches()
    try:
        registry = reset_format_registry()
        with caplog.at_level("ERROR"):
            registry.load_plugins()
        assert registry.get("thirdparty.note") is None
        assert ".docx" in registry.extensions()
        assert any("plugin" in record.message for record in caplog.records)
    finally:
        sys.path.remove(str(site))
        sys.modules.pop("atb_note_plugin", None)
        importlib.invalidate_caches()
        reset_format_registry()


def test_the_process_registry_discovers_plugins_too(plugin_site: Path) -> None:
    """get_format_registry() is what the shell uses; it loads plugins as well."""
    registry = reset_format_registry()
    registry.load_plugins()
    assert get_format_registry().get("thirdparty.note") is not None


def test_a_plugin_works_in_a_standalone_process(tmp_path: Path) -> None:
    """No pytest, no fixtures: an installed plugin is simply there."""
    site = _install_plugin(tmp_path)
    note = _note_file(tmp_path)
    script = textwrap.dedent(
        """
        import sys
        from pathlib import Path

        sys.path.insert(0, sys.argv[1])

        from atboffice.model.formats import ReadOptions, get_format_registry

        note = Path(sys.argv[2])
        registry = get_format_registry()
        registry.load_plugins()
        result = registry.read(note, ReadOptions())
        print(registry.detect_kind(note), result.model["title"])
        """
    )
    script_path = tmp_path / "run_plugin.py"
    script_path.write_text(script, encoding="utf-8")

    env = dict(**__import__("os").environ)
    env["QT_QPA_PLATFORM"] = "offscreen"
    # The title is Chinese; Windows pipes default to the ANSI code page otherwise.
    env["PYTHONIOENCODING"] = "utf-8"
    completed = subprocess.run(
        [sys.executable, str(script_path), str(site), str(note)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=120,
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "writer 日记"


def test_no_core_or_shell_file_names_the_plugin() -> None:
    """The acceptance criterion, as an assertion: nothing was special-cased."""
    root = Path(__file__).resolve().parents[2] / "src" / "atboffice"
    for folder in ("core", "ui"):
        for source in (root / folder).rglob("*.py"):
            text = source.read_text(encoding="utf-8")
            assert "thirdparty.note" not in text, source
            assert "atb_note_plugin" not in text, source
            assert '".note"' not in text, source
