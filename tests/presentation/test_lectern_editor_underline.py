"""Heavy, double and compound underlines while a text box is edited in place."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QGuiApplication, QImage, QInputMethodEvent, QPainter, QTextCursor

from atboffice.modules.presentation.io.writer_text import run_props_to_xml
from atboffice.modules.presentation.models.presentation import Presentation
from atboffice.modules.presentation.models.shape import Shape
from atboffice.modules.presentation.models.text import Paragraph, TextBody, TextRun
from atboffice.modules.presentation.views.slide_canvas import SlideScene
from atboffice.modules.presentation.views.text_editor import ShapeTextEditorItem

W, H = 500, 160
STYLES = [
    ("heavy", ""),
    ("dbl", ""),
    ("heavy", "thickThin"),
    ("sng", "thinThick"),
    ("sng", "tri"),
]


def _body(*runs: TextRun) -> TextBody:
    # With exact line spacing the slide and the editor put the baseline at the same height.
    para = Paragraph(runs=list(runs), props={"lnSpc": {"pts": 72.0}})
    return TextBody(paragraphs=[para], insets=(0, 0, 0, 0))


def _styled(text: str = "mmmm", style: str = "heavy", cmpd: str = "thickThin") -> TextRun:
    return TextRun(text=text, size=60.0, underline=True, u_style=style, u_cmpd=cmpd)


@pytest.fixture
def edit(qtbot) -> Iterator:
    scenes: list[SlideScene] = []

    def _open(*runs: TextRun) -> ShapeTextEditorItem:
        pres = Presentation.create_new()
        slide = pres.slides[0]
        slide.shapes = [Shape(id="u", type="text", x=0, y=0, w=W, h=H, text=_body(*runs))]
        scene = SlideScene(presentation=pres, slide=slide)
        scenes.append(scene)
        item = next(i for i in scene.items() if getattr(getattr(i, "model", None), "id", "") == "u")
        return item.start_text_editing()

    yield _open
    for scene in scenes:
        scene.clear()
    # The offscreen platform crashes at exit if the clipboard still holds a Python object.
    QGuiApplication.clipboard().clear()


def _image() -> QImage:
    img = QImage(W, H, QImage.Format.Format_ARGB32)
    img.fill(QColor("#FFFFFF"))
    return img


def _editor_image(editor: ShapeTextEditorItem) -> QImage:
    selection = editor.textCursor()
    editor.setTextCursor(QTextCursor(editor.document()))  # no selection highlight
    img = _image()
    p = QPainter(img)
    editor.paint(p, None)
    p.end()
    editor.setTextCursor(selection)
    return img


def _static_image(body: TextBody) -> QImage:
    img = _image()
    p = QPainter(img)
    ShapeTextEditorItem.render_static_text(p, body, QRectF(0, 0, W, H))
    p.end()
    return img


def _strokes(img: QImage, x0: int = 20, x1: int = 100) -> list[int]:
    """Rows drawn dark all the way across a stretch of text: underline strokes only."""
    return [
        y for y in range(H) if all(img.pixelColor(x, y).lightness() < 128 for x in range(x0, x1))
    ]


def _bands(rows: list[int]) -> int:
    return sum(1 for i, y in enumerate(rows) if i == 0 or rows[i - 1] != y - 1)


@pytest.mark.parametrize(("style", "cmpd"), STYLES)
def test_editor_draws_the_same_strokes_as_the_slide(edit, style: str, cmpd: str) -> None:
    run = _styled(style=style, cmpd=cmpd)
    expected = _strokes(_static_image(_body(run)))
    assert expected
    assert _strokes(_editor_image(edit(run))) == expected


@pytest.mark.parametrize(("style", "cmpd"), [*STYLES, ("wavy", ""), ("dotted", "")])
def test_typing_keeps_the_underline_style(edit, style: str, cmpd: str) -> None:
    editor = edit(_styled(style=style, cmpd=cmpd))
    editor.textCursor().insertText("nn")
    (run,) = editor.to_text_body().paragraphs[0].runs
    assert (run.text, run.underline, run.u_style, run.u_cmpd) == ("mmmmnn", True, style, cmpd)
    xml = run_props_to_xml(run)
    assert f'u="{style}"' in xml
    assert (f'<a:uLn cmpd="{cmpd}"/>' in xml) == bool(cmpd)


def test_toggling_the_underline_off_and_on_gives_a_plain_line(edit) -> None:
    editor = edit(_styled())
    editor.selectAll()
    editor.set_underline()
    (run,) = editor.to_text_body().paragraphs[0].runs
    assert (run.underline, run.u_style, run.u_cmpd) == (False, "", "")
    assert not _strokes(_editor_image(editor))

    editor.set_underline()
    (run,) = editor.to_text_body().paragraphs[0].runs
    assert (run.underline, run.u_style, run.u_cmpd) == (True, "", "")
    assert _bands(_strokes(_editor_image(editor))) == 1

    editor.document().undo()
    editor.document().undo()
    (run,) = editor.to_text_body().paragraphs[0].runs
    assert (run.underline, run.u_style, run.u_cmpd) == (True, "heavy", "thickThin")
    assert _bands(_strokes(_editor_image(editor))) == 2


def test_setting_an_underline_that_is_on_keeps_its_style(edit) -> None:
    editor = edit(_styled())
    editor.selectAll()
    editor.set_underline(True)  # what the Font dialog does when only the font changed
    (run,) = editor.to_text_body().paragraphs[0].runs
    assert (run.u_style, run.u_cmpd) == ("heavy", "thickThin")


def test_copied_text_has_a_visible_underline(edit) -> None:
    editor = edit(_styled())
    editor.selectAll()
    editor.copy()
    html = QGuiApplication.clipboard().mimeData().html()
    assert "underline" in html and "transparent" not in html

    target = edit(TextRun(text="", size=60.0))
    target.paste()
    assert target.to_text_body().paragraphs[0].runs[0].underline
    assert _bands(_strokes(_editor_image(target))) == 1


def test_html_with_a_hidden_underline_is_shown_after_paste(edit) -> None:
    source = edit(_styled())
    html = source.document().toHtml()  # what dragging text carries
    assert "transparent" in html
    target = edit(TextRun(text="", size=60.0))
    target._paste_html(target.textCursor(), html)
    assert _bands(_strokes(_editor_image(target))) == 1


def test_strokes_stay_under_their_text_while_an_input_method_composes(edit) -> None:
    editor = edit(TextRun(text="m", size=60.0), _styled())
    before = _editor_image(editor)
    cursor = editor.textCursor()
    cursor.setPosition(0)
    editor.setTextCursor(cursor)
    editor.inputMethodEvent(QInputMethodEvent("mm", []))
    assert editor.document().firstBlock().layout().preeditAreaText() == "mm"
    after = _editor_image(editor)

    def first_dark(img: QImage, y: int) -> int:
        return next(x for x in range(W) if img.pixelColor(x, y).lightness() < 128)

    y = _strokes(before, 80, 150)[0]
    advance = first_dark(before, y)  # one plain "m" precedes the underlined run
    assert first_dark(after, y) == pytest.approx(advance * 3, abs=3)
