# Embedding the editors in another application

`atboffice.embed` puts Quire's, Ledger's and Lectern's document views into a window of another
PySide6 application, without the menus, dialogs and panes of ATBOffice itself.

```python
from atboffice import embed

embed.init_embedded_runtime()  # once, after the QApplication exists

if embed.probe(path).supported:
    widget = embed.create_embed_widget(path, parent=panel)
    widget.document_loaded.connect(lambda info: print(info["kind"], info["warnings"]))
    widget.load_failed.connect(show_message)
    widget.load_file(path, password_provider=ask_for_password)
```

`probe()` looks at the name and the first bytes of a file. Text, Markdown, CSV and HTML files are
left to the host unless it passes `office_only=False`. Binary Word and PowerPoint 97–2003 files and
OpenDocument files are not supported. `create_embed_widget()` refuses the same files as `probe()`;
pass `office_only=False` to both to open text files as well.

## Modes

`EmbedConfig(mode=...)` is `EmbedMode.READ_ONLY` by default: people select, copy, scroll, zoom,
search and follow links. With `EmbedMode.BASIC_EDIT` they also type, undo, and format text, and
`save()` writes the document:

- `save()` raises `PermissionError` in a read-only widget, and `ValueError` when the format cannot be
  written in place (`.xls`, a disguised `.doc`). `capabilities().suggested_save_ext` says what to
  save as instead.
- A protected file stays protected with its password. Saving it in a format without protection
  (`.csv`, `.rtf`) drops the password: a later `save()` as `.xlsx` or `.docx` is not protected. Parts of a package the editors do not know are
  kept. When a save fails, the file is as it was.
- `is_dirty()` and `dirty_changed` tell whether there is something to save.

`password_provider` gets the file's name and returns a password, or None to give up. It is asked again
after a wrong one. The widgets never open a password dialog.

Call `cleanup()` before dropping a widget. `load_file()` and `save()` work in the calling thread, which
has to be the GUI thread; show a busy cursor for large files.

`reset_zoom()` goes back to the size a document opens with. For Quire's and Ledger's widgets that is
1.0 (100%). Lectern's fits the slide into the view, so `zoom_changed` then reports whatever factor
fits, not 1.0.

Lectern's slide thumbnails are drawn one at a time in the GUI thread while the window is idle, each
from a deep copy of its slide (`_SlideRail._draw_next`). A very large deck full of pictures may need
much more memory for a moment.

## What the host will not notice

The application's style sheet, palette, font and icon stay as they are, and nothing is written to the
saved settings. The theme of `EmbedConfig` is applied to the widget alone. The widget's keys for the
clipboard, undo and bold, italic and underline work while it has the focus.

## Leaving things out of the build

Every package in `embed.NUITKA_EXCLUDES` can be left out:

```python
options = [f"--nofollow-import-to={name}" for name in embed.NUITKA_EXCLUDES]
```

Commands that need a missing dialog are greyed out or do nothing. These folders under
`atboffice/resources` may be missing too:

| Folder | Without it |
|---|---|
| `fonts/cjk` | Chinese, Japanese and Korean text uses the system's fonts |
| `dict` | no spelling dictionary; `init_embedded_runtime()` turns spell checking off anyway |
| `locale` | the few texts the widgets show are Chinese, unless `set_embed_translator(fn)` translates them |

`tests/embed/test_trimmed_imports.py` runs the widgets in such a build, and
`tests/architecture/` checks that the views import the excluded packages only behind a guard.
