"""Temporary: platform diagnostics for the font-metric test failures."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atboffice.core.app import create_application  # noqa: E402

app = create_application([])
from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontInfo, QFontMetricsF, QGuiApplication, QImage  # noqa: E402
from PySide6.QtGui import QPainter  # noqa: E402

print("platform", sys.platform, QGuiApplication.platformName())


def section(name):
    print("\n=====", name)


def run(fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        import traceback

        traceback.print_exc()
        print("FAILED", fn.__name__, exc)


def bidi_justify():
    section("bidi justify (tdf87533)")
    from tests.modules.writer.views import test_bidi_list_layout_r15 as t
    from atboffice.modules.writer.io.docx_reader import read_docx
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    v = WriterCanvasView(read_docx(t.FIXTURE))
    for f in t._fragments(v):
        for i, line in enumerate(f.lines):
            if not line.is_rtl:
                continue
            g = v._line_geometry(line)
            print(
                i,
                len(f.lines),
                line.jc,
                [round(e, 1) for e in t._edges(v, line)],
                "w",
                round(line.width, 1),
                "xblank",
                round(getattr(line, "extra_space_per_blank", 0), 2),
                "mode",
                g.mode,
                "nat",
                round(g.rtl_line.natural_width(), 1) if g.rtl_line else None,
            )
            for po in line.portions[:6]:
                font, fm, _c = v._get_portion_font_and_metrics(po)
                print(
                    "    ",
                    po.type.name,
                    repr(po.text[:12]),
                    round(po.width, 2),
                    font.family(),
                    font.families()[:3],
                    QFontInfo(font).family(),
                    "adv",
                    round(fm.horizontalAdvance(po.text), 2),
                    "k*w",
                    round(v.pt_to_px(po.width), 2),
                )


def distribute():
    section("distribute rtl")
    from tests.modules.writer.layout import test_para_distribute_jc_r13 as t
    from atboffice.modules.writer.models.document import Document
    from atboffice.modules.writer.views.canvas_view import WriterCanvasView

    doc = Document()
    doc.main.blocks = [t._paragraph("שלום", bidi=True)]
    canvas = WriterCanvasView(doc)
    page = canvas.pagination.pages[0]
    line = page.regions[0].columns[0].fragments[0].p_layout.lines[0]
    print(
        "places", [round(p, 2) for p in t._places(canvas, line)], "body", page.body_width, line.jc
    )
    for po in line.portions:
        font, fm, _c = canvas._get_portion_font_and_metrics(po)
        print(
            "  ",
            po.type.name,
            repr(po.text),
            round(po.width, 2),
            "ls",
            round(po.letter_spacing, 2),
            "tail",
            getattr(po, "tail_spacing", 0),
            QFontInfo(font).family(),
            font.families()[:3],
            "adv",
            round(fm.horizontalAdvance(po.text), 2),
            "k",
            canvas.pt_to_px(1.0),
            font.letterSpacing(),
            font.letterSpacingType(),
        )


def watermark():
    section("vml watermark")
    from tests.modules.writer.views import test_vml_watermark_render_r9 as t

    shape = t._shape()
    print(
        "text",
        repr(getattr(shape, "text", None))[:80],
        {k: getattr(shape, k, None) for k in ("font", "font_family", "textpath")},
    )
    image = t._painted(shape)
    image.save("diag_watermark.png")
    for cols in (range(50, 194), range(194, 338)):
        ink = t._ink(image, cols)
        xs, ys = [x for x, _ in ink], [y for _, y in ink]
        print("cols", cols, "x", min(xs), max(xs), "y", min(ys), max(ys))


def underline():
    section("spreadsheet header underline")
    from tests.modules.spreadsheet import test_rich_header_footer_and_page_layout_flags_r13 as t

    for s in ("TEXT", "&UTEXT", "&ETEXT", "Text", "&20Text"):
        img = t._drawn(s)
        print(s, t._ink(img))
        for x in (236, 250):
            print("   x", x, [(y, img.pixelColor(x, y).lightness()) for y in range(60, 80)])
    from atboffice.modules.spreadsheet.printing.header_footer import expand_runs
    from atboffice.modules.spreadsheet.printing.header_footer_paint import TextRun, _font
    from PySide6.QtGui import QImage as _QImage

    dev = _QImage(500, 160, _QImage.Format.Format_RGB32)
    base = QFont("Arial")
    base.setPointSizeF(10.0)
    for s in ("&UTEXT", "&ETEXT"):
        for run in expand_runs(s, 1, 1):
            r = TextRun(*run)
            fnt = _font(base, r.font)
            fm = QFontMetricsF(fnt, dev)
            print(
                s,
                r,
                "asc",
                fm.ascent(),
                "ls",
                fm.lineSpacing(),
                "ul",
                fm.underlinePos(),
                "lw",
                fm.lineWidth(),
                fnt.underline(),
            )
    a = QFont("Arial")
    a.setPointSizeF(10.0)
    fm = QFontMetricsF(a)
    print(
        "arial10",
        QFontInfo(a).family(),
        "ulpos",
        fm.underlinePos(),
        "lw",
        fm.lineWidth(),
        "asc",
        fm.ascent(),
        "desc",
        fm.descent(),
    )
    f = QFont()
    print(
        "default font",
        QFontInfo(f).family(),
        QFontMetricsF(f).underlinePos(),
        QFontMetricsF(f).descent(),
    )


def vertical():
    section("vertical text")
    from tests.modules.presentation import test_vertical_text_r3 as t
    from atboffice.modules.presentation.io.pptx_reader import read_pptx

    shape = read_pptx(t.OFFICE).slides[0].shapes[-1]
    _l, top, _r, bottom = shape.text.insets
    cols = t._columns(shape.text, shape.h - top - bottom)
    for c in cols:
        print(
            "col",
            repr("".join(x.text for x in c.cells)),
            "len",
            round(c.length, 2),
            "width",
            round(c.width, 3),
            "pitch",
            round(c.pitch, 3),
            "min",
            c.min_width,
        )
        print("   cells", [(x.text, round(x.width, 3), round(x.step, 3)) for x in c.cells])
        for cell in c.cells[:2]:
            fnt = getattr(cell, "font", None)
            if fnt is not None:
                print(
                    "   ",
                    QFontInfo(fnt).family(),
                    fnt.families()[:4],
                    fnt.pointSizeF(),
                    QFontMetricsF(fnt).height(),
                    QFontMetricsF(fnt).ascent(),
                    QFontMetricsF(fnt).descent(),
                )
    for p in shape.text.paragraphs:
        for r in p.runs:
            print(
                "  run",
                repr(r.text),
                {k: getattr(r, k, None) for k in ("font", "ea_font", "latin_font", "size")},
            )


def dots():
    section("tab leader")
    f = QFont("Arial", 10)
    print("arial", QFontInfo(f).family(), QFontMetricsF(f).horizontalAdvance("."))


for fn in (underline, vertical):
    run(fn)
