"""Generate untagged sample PDFs that look like real-world documents.

ReportLab writes untagged PDFs by default, which is exactly what we need as
remediation input. Run from backend/:  uv run python ../spikes/make_samples.py
"""

from pathlib import Path

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    FrameBreak,
    NextPageTemplate,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

OUT = Path(__file__).parent / "samples"
LOREM = (
    "Students are expected to attend every session and complete the weekly readings "
    "before class. Late work is accepted up to three days after the deadline with a "
    "ten percent penalty per day. Accommodations are arranged through the Disability "
    "Resource Center; please contact the instructor during the first two weeks of term."
)


FONT = "Helvetica"  # switched to embedded Arial by use_embedded_fonts()


def use_embedded_fonts():
    """Register Arial (TrueType, embedded) and point every style at it."""
    global FONT
    from reportlab.lib.fonts import addMapping
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont("Arial", "C:/Windows/Fonts/arial.ttf"))
    pdfmetrics.registerFont(TTFont("Arial-Bold", "C:/Windows/Fonts/arialbd.ttf"))
    addMapping("Arial", 0, 0, "Arial")
    addMapping("Arial", 1, 0, "Arial-Bold")
    FONT = "Arial"


def header_footer(canvas, doc):
    canvas.saveState()
    canvas.setFont(FONT, 8)
    canvas.drawString(inch, letter[1] - 0.5 * inch, "HIST 210 - Spring 2027 Syllabus")
    canvas.drawRightString(letter[0] - inch, 0.4 * inch, f"Page {doc.page}")
    # A footer that carries information found nowhere else (the corpus has an ADA notice like
    # this): Docling marks it as furniture; the reviewer must be able to promote it.
    canvas.drawString(inch, 0.62 * inch, NOTICE[0])
    canvas.drawString(inch, 0.62 * inch - 10, NOTICE[1])
    canvas.restoreState()


def bar_chart():
    d = Drawing(300, 160)
    d.add(Rect(0, 0, 300, 160, strokeColor=colors.grey, fillColor=None))
    c = VerticalBarChart()
    c.x, c.y, c.width, c.height = 40, 30, 240, 110
    c.data = [[20, 25, 30, 25]]
    c.categoryAxis.categoryNames = ["Essays", "Midterm", "Final", "Participation"]
    c.valueAxis.valueMin, c.valueAxis.valueMax = 0, 40
    c.categoryAxis.labels.fontName = FONT
    c.valueAxis.labels.fontName = FONT
    d.add(c)
    d.add(
        String(
            150,
            148,
            "Grade weighting (%)",
            textAnchor="middle",
            fontSize=9,
            fontName=FONT,
        )
    )
    return d


def syllabus(path: Path):
    ss = getSampleStyleSheet()
    if FONT != "Helvetica":
        for st in ss.byName.values():
            if hasattr(st, "fontName"):
                st.fontName = "Arial-Bold" if "Bold" in st.fontName else "Arial"
    doc = BaseDocTemplate(str(path), pagesize=letter, title="", author="")
    full = Frame(inch, inch, letter[0] - 2 * inch, letter[1] - 2 * inch, id="full")
    colw = (letter[0] - 2 * inch - 0.3 * inch) / 2
    left = Frame(inch, inch, colw, letter[1] - 2 * inch, id="left")
    right = Frame(
        inch + colw + 0.3 * inch, inch, colw, letter[1] - 2 * inch, id="right"
    )
    doc.addPageTemplates(
        [
            PageTemplate(id="one", frames=[full], onPage=header_footer),
            PageTemplate(id="two", frames=[left, right], onPage=header_footer),
        ]
    )

    s = []
    s.append(Paragraph("History 210: The Modern World", ss["Title"]))
    s.append(Paragraph("Course Overview", ss["Heading1"]))
    s.append(Paragraph(LOREM, ss["BodyText"]))
    s.append(Paragraph("Learning Outcomes", ss["Heading2"]))
    for i, t in enumerate(
        [
            "Analyse primary sources in their historical context.",
            "Write a sustained argument supported by evidence.",
            "Compare interpretations by different historians.",
        ],
        1,
    ):
        s.append(Paragraph(f"{i}. {t}", ss["BodyText"]))
    s.append(Paragraph("Grading", ss["Heading1"]))
    tbl = Table(
        [
            ["Component", "Weight", "Due"],
            ["Essays", "20%", "Weeks 4, 8"],
            ["Midterm exam", "25%", "Week 7"],
            ["Final exam", "30%", "Week 15"],
            ["Participation", "25%", "Weekly"],
        ],
        colWidths=[2.2 * inch, 1 * inch, 1.6 * inch],
    )
    tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("FONTNAME", (0, 0), (-1, 0), FONT + "-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
            ]
        )
    )
    s.append(tbl)
    s.append(Spacer(1, 12))
    s.append(bar_chart())
    s.append(NextPageTemplate("two"))
    s.append(FrameBreak())
    s.append(Paragraph("Weekly Schedule", ss["Heading1"]))
    for wk in range(1, 9):
        s.append(Paragraph(f"Week {wk}", ss["Heading3"]))
        s.append(Paragraph(LOREM, ss["BodyText"]))
    s.append(Paragraph("Policies", ss["Heading1"]))
    s.append(Paragraph(LOREM + " " + LOREM, ss["BodyText"]))
    doc.build(s)


def budget_report(path: Path):
    """Council-style report: bullet list with wrapped items, and a BORDERLESS table
    with a spanned header cell and row headers - the cases where a table/list
    detector is most likely to miss or mis-shape the structure."""
    ss = getSampleStyleSheet()
    for st in ss.byName.values():
        if hasattr(st, "fontName"):
            st.fontName = FONT + "-Bold" if "Bold" in st.fontName else FONT
    bullet = ss["BodyText"].clone(
        "Bullet", leftIndent=18, bulletIndent=6, bulletFontName=FONT
    )
    doc = BaseDocTemplate(str(path), pagesize=letter)
    frame = Frame(inch, inch, letter[0] - 2 * inch, letter[1] - 2 * inch, id="f")
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame])])

    s = [
        Paragraph("Parks Department Budget Summary", ss["Title"]),
        Paragraph("Priorities for the coming year", ss["Heading1"]),
    ]
    for t in [
        (
            "Repair the playground equipment at Riverside Park, which failed its spring "
            "safety inspection and has been closed since April."
        ),
        "Extend weekend opening hours at the three community pools.",
        (
            "Plant 400 street trees in neighbourhoods with the lowest canopy cover, "
            "prioritising streets near schools and senior housing."
        ),
    ]:
        s.append(Paragraph(t, bullet, bulletText="•"))
    s.append(Paragraph("Spending by program", ss["Heading1"]))
    data = [
        ["Program", "Budget", ""],
        ["", "2026", "2027"],
        ["Maintenance", "1,200,000", "1,350,000"],
        ["Recreation", "850,000", "910,000"],
        ["Urban forestry", "300,000", "480,000"],
    ]
    tbl = Table(data, colWidths=[2.2 * inch, 1.3 * inch, 1.3 * inch])
    tbl.setStyle(
        TableStyle(
            [
                ("SPAN", (1, 0), (2, 0)),  # "Budget" spans the two year columns
                ("SPAN", (0, 0), (0, 1)),  # "Program" spans the two header rows
                ("FONTNAME", (0, 0), (-1, 1), FONT + "-Bold"),
                ("FONTNAME", (0, 2), (0, -1), FONT + "-Bold"),  # row headers
                ("FONTNAME", (1, 2), (-1, -1), FONT),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("ALIGN", (1, 0), (2, 0), "CENTER"),
                # no GRID / BOX: a borderless table
            ]
        )
    )
    s.append(tbl)
    s.append(Spacer(1, 12))
    s.append(Paragraph("All figures are in US dollars. " + LOREM, ss["BodyText"]))
    doc.build(s)


def course_schedule(path: Path):
    """Three pages: a bulleted list broken across pages 1-2 and a bordered table broken across
    pages 2-3 that repeats its header row (as Word and ReportLab do). Tests multi-page
    elements: one L and one Table in the structure tree, the repeated header as an Artifact."""
    ss = getSampleStyleSheet()
    for st in ss.byName.values():
        if hasattr(st, "fontName"):
            st.fontName = FONT + "-Bold" if "Bold" in st.fontName else FONT
    bullet = ss["BodyText"].clone(
        "Bullet", leftIndent=18, bulletIndent=6, bulletFontName=FONT
    )
    doc = BaseDocTemplate(str(path), pagesize=letter)
    frame = Frame(inch, inch, letter[0] - 2 * inch, letter[1] - 2 * inch, id="f")
    doc.addPageTemplates([PageTemplate(id="p", frames=[frame], onPage=schedule_footer)])
    s = [
        Paragraph("ENGL 1301 Composition I: Course Schedule", ss["Title"]),
        Paragraph("About this course", ss["Heading1"]),
    ]
    s += [Paragraph(LOREM, ss["BodyText"]) for _ in range(8)]
    s.append(Paragraph("What you will practise", ss["Heading1"]))
    skills = [
        "Reading a text closely and summarising its argument in your own words.",
        "Planning an essay with a clear thesis and a logical structure.",
        "Finding, evaluating and citing sources in MLA style.",
        "Giving and using peer feedback on drafts.",
        "Revising for clarity, concision and audience.",
        "Editing grammar, punctuation and mechanics.",
        "Writing a reflective cover letter for your portfolio.",
        "Presenting an argument orally in a short talk.",
        "Managing a multi-week writing project with deadlines.",
        "Using the library's databases and interlibrary loan.",
    ]
    s += [Paragraph(t, bullet, bulletText="\u2022") for t in skills]
    s.append(Paragraph("Weekly schedule", ss["Heading1"]))
    data = [["Week", "Topic", "Due"]]
    topics = [
        "Introductions; the writing process",
        "Close reading",
        "Summary and response",
        "Thesis statements",
        "Paragraph structure",
        "Using evidence",
        "Research questions",
        "Finding sources",
        "Evaluating sources",
        "MLA citation",
        "Drafting the argument",
        "Peer review workshop",
        "Revision strategies",
        "Editing and style",
        "Portfolio preparation",
        "Final presentations",
    ]
    for w, t in enumerate(topics, start=1):
        data.append(
            [f"Week {w}", t, "Essay draft" if w % 4 == 0 else "Reading response"]
        )
    tbl = Table(
        data,
        colWidths=[1.0 * inch, 3.6 * inch, 1.6 * inch],
        repeatRows=1,
        rowHeights=44,
    )
    tbl.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), FONT + "-Bold"),
                ("FONTNAME", (0, 1), (-1, -1), FONT),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    s.append(tbl)
    s.append(
        Paragraph(
            "The schedule may change; check the course site weekly.", ss["BodyText"]
        )
    )
    doc.build(s)


NOTICE = (
    "Students who need disability accommodations should contact Accessibility Services",
    "(room 114, 555-0100) before the first week of class.",
)


def schedule_footer(canvas, doc):
    canvas.saveState()
    canvas.setFont(FONT, 8)
    canvas.drawRightString(letter[0] - inch, 0.4 * inch, f"Page {doc.page}")
    # A footer that carries information found nowhere else (the corpus has an ADA notice like
    # this): Docling marks it as furniture; the reviewer must be able to promote it.
    canvas.drawString(inch, 0.62 * inch, NOTICE[0])
    canvas.drawString(inch, 0.62 * inch - 10, NOTICE[1])
    canvas.restoreState()


def scanned(path: Path, of: str):
    """A picture of every page of another sample, as a scanner makes it: 200 dpi, a little noise,
    and no text."""
    import io
    import random

    import pypdfium2 as pdfium
    from PIL import Image, ImageChops, ImageFilter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    rng = random.Random(1)
    out = canvas.Canvas(str(path), pagesize=letter, invariant=True)
    for page in pdfium.PdfDocument(str(OUT / of)):
        image = page.render(scale=200 / 72).to_pil().convert("L")
        image = image.filter(ImageFilter.GaussianBlur(0.6))
        noise = Image.frombytes(
            "L", image.size, rng.randbytes(image.width * image.height)
        )
        image = ImageChops.subtract(image, noise.point(lambda v: v // 24))
        jpeg = io.BytesIO()
        image.save(jpeg, "JPEG", quality=40)
        out.drawImage(ImageReader(jpeg), 0, 0, *letter)
        out.showPage()
    out.save()


def turned(path: Path, of: str):
    """Another sample that looks the same, but whose pages are stored sideways and turned upright by
    /Rotate (odd pages), or have a crop box that doesn't start at 0, 0 (even pages)."""
    import pikepdf

    with pikepdf.open(OUT / of) as pdf:
        for i, page in enumerate(pdf.pages):
            w, h = (float(v) for v in page.mediabox[2:])
            if i % 2 == 0:
                page.obj.MediaBox = pikepdf.Array([0, 0, h, w])
                page.obj.Rotate = 90
                matrix = f"0 1 -1 0 {h} 0"
            else:
                page.obj.MediaBox = pikepdf.Array([0, 0, w + 90, h + 120])
                page.obj.CropBox = pikepdf.Array([50, 70, w + 50, h + 70])
                matrix = "1 0 0 1 50 70"
            page.contents_add(f"q {matrix} cm".encode(), prepend=True)
            page.contents_add(b"Q")
        pdf.save(path, deterministic_id=True)


def registration_form(path):
    """A fillable form as programs leave it: fields with internal names and no names for screen
    readers. Text fields, radio buttons, a tick box, a dropdown, tick boxes in a table, a
    signature, a button and a hidden field."""
    import io

    import pikepdf
    from pikepdf import Array, Dictionary, Name, String
    from reportlab.pdfgen import canvas

    raw = io.BytesIO()
    c = canvas.Canvas(raw, pagesize=letter, invariant=True)
    form = c.acroForm

    def words(x, y, text, size=11, bold=False):
        c.setFont("Arial-Bold" if bold else "Arial", size)
        c.drawString(x, y, text)

    def text(name, x, y, width, height=20, flags=""):
        form.textfield(
            name=name, x=x, y=y, width=width, height=height, borderWidth=1, fontSize=10,
            fieldFlags=flags,
        )  # fmt: skip

    words(72, 730, "Event registration", 20, True)
    words(72, 705, "Fill in this form to register. Fields marked with * are required.")
    words(72, 670, "Your details", 14, True)
    words(72, 645, "First name *")
    text("Text1", 170, 640, 150, flags="required")
    words(340, 645, "Last name *")
    text("Text2", 410, 640, 130, flags="required")
    words(72, 615, "Email")
    text("Text3", 170, 610, 370)
    words(72, 585, "Comments")
    text("Text4", 170, 540, 370, 65, "multiline")
    words(72, 510, "Meal", 14, True)
    for i, meal in enumerate(("Vegetarian", "Vegan", "No preference")):
        form.radio(
            name="Group1", value=f"v{i}", x=72 + 140 * i, y=485, size=14, selected=False
        )
        words(92 + 140 * i, 488, meal)
    form.checkbox(name="Check1", x=72, y=455, size=14)
    words(92, 458, "I agree that my photo may be taken")
    words(72, 425, "Country")
    form.choice(
        name="Combo1", x=170, y=420, width=150, height=20, value="de",
        options=[("Germany", "de"), ("India", "in")],
    )  # fmt: skip
    words(72, 395, "Days", 14, True)
    c.grid([72, 220, 330, 440], [290, 315, 340, 365])
    words(230, 348, "Morning", bold=True)
    words(340, 348, "Afternoon", bold=True)
    for row, (y, day) in enumerate(((323, "Monday"), (298, "Tuesday"))):
        words(80, y, day)
        for col, x in enumerate((260, 370)):
            form.checkbox(name=f"Day{row}{col}", x=x, y=y - 3, size=14)
    words(72, 240, "Signature")
    c.line(170, 236, 400, 236)
    words(72, 120, "Send this form to the office by Friday.")
    c.showPage()
    c.save()

    raw.seek(0)
    with pikepdf.open(raw) as pdf:
        page, fields = pdf.pages[0].obj, pdf.Root.AcroForm.Fields

        def add(box, **entries):
            look = pdf.make_stream(b"", Type=Name.XObject, Subtype=Name.Form)
            look.BBox = Array([0, 0, box[2] - box[0], box[3] - box[1]])
            widget = pdf.make_indirect(
                Dictionary(
                    Type=Name.Annot, Subtype=Name.Widget, P=page, Rect=Array(box),
                    AP=Dictionary(N=look), **entries,
                )
            )  # fmt: skip
            page.Annots.append(widget)
            fields.append(widget)

        add([170, 238, 400, 262], FT=Name.Sig, T=String("Sig1"), F=4)
        add(
            [420, 238, 500, 262], FT=Name.Btn, Ff=1 << 16, T=String("Button1"), F=4,
            MK=Dictionary(CA=String("Clear form")), A=Dictionary(S=Name.ResetForm),
        )  # fmt: skip
        add([500, 20, 540, 30], FT=Name.Tx, T=String("Hidden1"), F=2)
        pdf.save(path, deterministic_id=True)


SAMPLES = {
    "syllabus_untagged.pdf": (False, lambda p: syllabus(p)),
    "syllabus_embedded_untagged.pdf": (True, lambda p: syllabus(p)),
    "budget_embedded_untagged.pdf": (True, lambda p: budget_report(p)),
    "schedule_embedded_untagged.pdf": (True, lambda p: course_schedule(p)),
    "syllabus_scanned.pdf": (
        True,
        lambda p: scanned(p, "syllabus_embedded_untagged.pdf"),
    ),
    "syllabus_turned_untagged.pdf": (
        True,
        lambda p: turned(p, "syllabus_embedded_untagged.pdf"),
    ),
    "registration_form.pdf": (True, lambda p: registration_form(p)),
}


if __name__ == "__main__":
    import sys

    # --only NAME[,NAME]: regenerate just these (the committed samples stay byte-identical).
    only = (
        sys.argv[sys.argv.index("--only") + 1].split(",")
        if "--only" in sys.argv
        else None
    )
    OUT.mkdir(parents=True, exist_ok=True)
    for name, (
        embedded,
        build,
    ) in SAMPLES.items():  # unembedded first: fonts switch once
        if only and name not in only:
            continue
        if embedded and FONT != "Arial":
            use_embedded_fonts()
        build(OUT / name)
        print("wrote", OUT / name)
