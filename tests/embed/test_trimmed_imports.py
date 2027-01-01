# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Embedded editors run in a build without the packages and resources a host trims (#1351).

The package is copied without them and used by a fresh interpreter, as in a host's build.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from atboffice.embed import NUITKA_EXCLUDES
from tests.architecture.layer_rules import SRC_ROOT
from tests.embed.conftest import source_environment

_RESOURCES = ("resources/fonts/cjk", "resources/dict", "resources/locale")

_SCRIPT = r'''
import json, logging, sys
from pathlib import Path

EXCLUDED = tuple(json.loads(sys.argv[2]))

class Blocker:
    """Refuses the excluded packages, installed in this environment or not."""
    def find_spec(self, name, path=None, target=None):
        if any(name == p or name.startswith(p + ".") for p in EXCLUDED):
            raise ModuleNotFoundError(f"No module named {name!r} (trimmed)", name=name)

sys.meta_path.insert(0, Blocker())
records = []
class Keep(logging.Handler):
    def emit(self, record):
        records.append((record.levelno, record.name, record.getMessage()))
logging.getLogger().addHandler(Keep())
logging.getLogger().setLevel(logging.DEBUG)

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QFontDatabase, QKeyEvent
from PySide6.QtWidgets import QApplication

app = QApplication([])
import atboffice
from atboffice import embed
from atboffice.core.i18n import safe_tr

samples = Path(sys.argv[1])
assert Path(atboffice.__file__).is_relative_to(samples.parent), atboffice.__file__
embed.init_embedded_runtime()
assert {"Carlito", "Caladea", "Tinos"} <= set(QFontDatabase.families())
assert safe_tr("保存") == "保存"
embed.set_embed_translator({"保存": "Save"}.get)
assert safe_tr("保存") == "Save"
embed.set_embed_translator(lambda text: f"<{text}>")

def press(widget, key, text="", mods=Qt.KeyboardModifier.NoModifier):
    event = QKeyEvent(QEvent.Type.KeyPress, key, mods, text)
    QApplication.sendEvent(widget.focusProxy(), event)

done = []
for mode in embed.EmbedMode:
    for path in sorted(samples.iterdir()):
        widget = embed.create_embed_widget(path, config=embed.EmbedConfig(mode=mode))
        failures, loaded = [], []
        widget.load_failed.connect(failures.append)
        widget.document_loaded.connect(loaded.append)
        widget.resize(900, 600)
        widget.show()
        widget.load_file(path)
        assert loaded and not failures, failures
        for _ in range(20):
            app.processEvents()
        assert not widget.grab().isNull()
        assert widget.find("needle")[0] == 0
        widget.copy_selection()
        if mode is embed.EmbedMode.BASIC_EDIT:
            press(widget, Qt.Key.Key_X, "x")
            app.processEvents()
            widget.undo()
            widget.redo()
            widget.find("needle")
            widget.set_bold(True)
            widget.set_alignment("center")
            widget.paste()
            # Commands whose dialogs are not there.
            view = widget._view
            if path.suffix == ".docx":
                view.open_word_count_dialog()
                view._on_page_setup_requested()
                view._on_tabs_dialog_requested()
                view.canvas_view.paste_special()
                press(widget, Qt.Key.Key_F7)
                page, point = view.canvas_view.viewport_to_doc_coords(view.rect().center())
                view.canvas_view.build_context_menu(page, point)
            elif path.suffix == ".xlsx":
                grid = view.grid
                for command in (
                    grid.insert_cells_dialog, grid.delete_cells_dialog, grid.open_sort_dialog,
                    grid.open_format_cells_dialog, grid.paste_special,
                    lambda: grid.insert_comment(0, 0), view.editor_controller._on_fx_clicked,
                    lambda: view.sheet_tab_bar.open_move_copy_dialog(0),
                    lambda: grid._build_cell_menu(0, 0),
                ):
                    command()
            else:
                view._open_background_dialog()
                assert view.paste_formats() == []
                view.build_context_menu(QPointF(5, 5))
            assert widget.save() == path
            again = embed.create_embed_widget(path)
            again.load_file(path)
            assert again.find("needle")[1] >= 1
            again.cleanup()
        widget.cleanup()
        done.append([mode.value, path.suffix])

leaked = [n for n in sys.modules if any(n == p or n.startswith(p + ".") for p in EXCLUDED)]
loud = [r for r in records if r[0] >= logging.WARNING and "Command unavailable" not in r[2]]
told = sum("Command unavailable" in r[2] for r in records)
print("RESULT" + json.dumps({"done": done, "leaked": leaked, "loud": loud, "told": told}))
'''


@pytest.fixture(scope="module")
def trimmed_build(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A copy of the package as a host ships it."""
    root = tmp_path_factory.mktemp("trimmed")
    dropped = {SRC_ROOT / folder for folder in _RESOURCES}
    for name in NUITKA_EXCLUDES:
        if name.startswith("atboffice."):
            base = SRC_ROOT.joinpath(*name.split(".")[1:])
            dropped |= {base, base.with_suffix(".py")}

    def ignore(folder: str, names: list[str]) -> list[str]:
        return [n for n in names if n == "__pycache__" or Path(folder, n) in dropped]

    shutil.copytree(SRC_ROOT, root / "atboffice", ignore=ignore)
    assert not (root / "atboffice/ui/shell").exists()
    assert not (root / "atboffice/core/updater.py").exists()
    assert not (root / "atboffice/resources/locale").exists()
    return root


def test_trimmed_build_opens_edits_and_saves_everything(trimmed_build, samples) -> None:
    folder = trimmed_build / "samples"
    folder.mkdir()
    for path in samples.values():
        shutil.copy(path, folder)
    environment = {**os.environ, "PYTHONPATH": str(trimmed_build), "QT_QPA_PLATFORM": "offscreen"}
    environment["XDG_CONFIG_HOME"] = str(trimmed_build / "config")
    done = subprocess.run(
        [sys.executable, "-c", _SCRIPT, str(folder), json.dumps(NUITKA_EXCLUDES)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        cwd=trimmed_build,
        env=environment,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-4000:]
    assert "Traceback" not in done.stderr, done.stderr[-4000:]
    result = json.loads(done.stdout.split("RESULT", 1)[1])
    assert len(result["done"]) == 6
    assert result["leaked"] == []
    assert result["loud"] == []
    assert result["told"] >= 10  # the dialog commands said why they did nothing


def test_importing_the_facade_loads_no_editor() -> None:
    """A host may import it early, to probe files, without paying for the editors."""
    code = (
        "import sys; import atboffice.embed; "
        "print([n for n in sys.modules if n.startswith('atboffice.modules.')"
        " and n.endswith('.view')])"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        env=source_environment(),
        check=True,
    )
    assert done.stdout.strip() == "[]"
