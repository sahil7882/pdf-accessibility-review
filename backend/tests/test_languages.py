"""The language of parts: guessed from the text, read from existing tags, written to the export."""

from __future__ import annotations

import pikepdf
import pytest
from test_from_tags import _pdf
from test_semantic_tags import exported, needs_writer, p, table

from pdf_accessibility_review.from_tags import elements_from_tags
from pdf_accessibility_review.languages import (
    guess,
    main_language,
    name_of,
    propose_languages,
    same_language,
    settle_declared,
)
from pdf_accessibility_review.proposals import propose

SAID = {
    "en": "The committee met on Tuesday to discuss the new plan and it was agreed that work would start in June.",
    "fr": "Le comité s'est réuni mardi pour discuter du nouveau plan et les travaux commenceront au mois de juin.",
    "de": "Der Ausschuss hat sich am Dienstag getroffen, um über den neuen Plan zu sprechen, und die Arbeiten beginnen im Juni.",
    "es": "El comité se reunió el martes para hablar del nuevo plan y los trabajos van a empezar en el mes de junio.",
    "it": "Il comitato si è riunito martedì per parlare del nuovo piano e i lavori cominceranno nel mese di giugno.",
    "pt": "O comitê reuniu-se na terça-feira para discutir o novo plano e os trabalhos vão começar no mês de junho.",
    "ca": "El comitè es va reunir dimarts per parlar del nou pla i els treballs començaran amb el mes de juny.",
    "nl": "De commissie kwam dinsdag bijeen om over het nieuwe plan te praten en het werk begint in de maand juni.",
    "sv": "Kommittén träffades i tisdags för att tala om den nya planen och arbetet ska börja i juni.",
    "da": "Udvalget mødtes i tirsdags for at tale om den nye plan, og arbejdet bliver ikke begyndt før efter juni.",
    "nb": "Utvalget møttes på tirsdag for å snakke om den nye planen, og arbeidet blir ikke begynt før etter juni.",
    "fi": "Komitea kokoontui tiistaina ja keskusteli uudesta suunnitelmasta, mutta työ ei ole vielä alkanut niin kuin oli sovittu.",
    "pl": "Komitet spotkał się we wtorek, aby omówić nowy plan, i nie jest jeszcze pewne, że prace zaczną się w czerwcu.",
    "cs": "Výbor se sešel v úterý, aby projednal nový plán, a práce na něm začnou v červnu, jak bylo dohodnuto.",
    "ro": "Comitetul s-a întâlnit marți pentru a discuta despre noul plan și lucrările vor începe în luna iunie.",
    "hu": "A bizottság kedden ült össze, hogy megbeszélje az új tervet, és a munka még nem kezdődött el.",
    "tr": "Komite salı günü yeni plan için toplandı ve bu çalışma haziran ayında bir ekip ile başlayacak.",
    "ru": "Комитет собрался во вторник, чтобы обсудить новый план, и было решено начать работы в июне.",
    "uk": "Комітет зібрався у вівторок, щоб обговорити новий план роботи.",
    "bg": "Комитетът се събра във вторник, за да обсъди новия план, и работата ще започне през юни.",
    "el": "Η επιτροπή συναντήθηκε την Τρίτη για να συζητήσει το νέο σχέδιο.",
    "ar": "اجتمعت اللجنة يوم الثلاثاء لمناقشة الخطة الجديدة.",
    "he": "הוועדה נפגשה ביום שלישי כדי לדון בתוכנית החדשה.",
    "hi": "समिति की बैठक मंगलवार को नई योजना पर चर्चा के लिए हुई।",
    "ja": "委員会は火曜日に新しい計画について話し合った。",
    "zh": "委员会星期二开会讨论了新的计划。",
    "ko": "위원회는 화요일에 새로운 계획을 논의하기 위해 모였다.",
}  # fmt: skip


@pytest.mark.parametrize("code", SAID)
def test_a_sentence_is_recognised(code):
    assert guess(SAID[code]) == code


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Résumé exécutif",  # too short to say
        "Smith, J., de la Cruz, M. and van den Berg, P. (2019). Journal of Physics 12, 4.",
        "where headi = Attention(QWQ i , KW K i , V WV i )",
        "α β γ δ ε ζ η θ λ μ ν ξ",  # symbols, not words
        "Mon Tue Wed Thu Fri Sat Sun 09:00 10:00 11:00 12:00",
    ],
)
def test_text_that_says_too_little_gives_no_answer(text):
    assert guess(text) is None


def test_tags_that_mean_the_same_language():
    assert same_language("en", "en-US") and same_language("en-US", "EN-us")
    assert same_language("no", "nb")
    assert not same_language("en-GB", "en-US") and not same_language("fr", "en")
    assert name_of("fr") == "French" and name_of("fr-CA") == "French (fr-CA)"
    assert name_of("cy") == "cy"


def english(n=3):
    return [p(740 - 20 * i, SAID["en"]) for i in range(n)]


def items(*texts, **more):
    return {
        "type": "L",
        "page": 1,
        "bbox": [70, 100, 500, 140],
        "items": [{"bbox": [70, 100, 500, 112], "text": t} for t in texts],
        **more,
    }


def test_a_passage_in_another_language_is_proposed_with_a_flag():
    elements = [*english(), p(400, SAID["fr"]), p(380, SAID["de"], "Code")]
    propose_languages(elements, "en-US")
    assert [e.get("lang") for e in elements] == [None, None, None, "fr", None]
    (flag,) = elements[3]["review"]
    assert flag["code"] == "lang-guessed" and flag["level"] == "confirm"
    assert flag["message"].startswith("Reads as French. ")


def test_the_page_parts_of_a_list_get_one_language():
    a, b = SAID["fr"].split(" pour ")
    elements = [*english(), items(a), items(b, page=2, continues=True)]
    propose_languages(elements, "en")
    assert [e.get("lang") for e in elements[3:]] == ["fr", "fr"]
    assert "review" in elements[3] and "review" not in elements[4]


def test_a_document_in_another_language_than_stated_is_not_flagged_passage_by_passage():
    elements = [p(700 - 20 * i, SAID["de"]) for i in range(3)]
    propose_languages(elements, "en-US")
    assert not any("lang" in e for e in elements)
    assert main_language(elements) == "de"
    assert main_language(elements[:1]) is None  # one sentence is not enough


def _blocks(*texts):
    return [
        {
            "type": "text", "page": 1, "bbox": [70, 700 - 20 * i, 500, 712 - 20 * i],
            "text": t, "artifact": False, "level": None,
        }
        for i, t in enumerate(texts)
    ]  # fmt: skip


def test_the_documents_language_is_read_from_its_text_unless_a_person_set_it():
    blocks = _blocks(*[SAID["de"]] * 3, SAID["en"])
    for source in ("default", "pdf"):
        doc = propose(blocks, "x.pdf", lang="en-US", lang_from=source)
        assert (doc["lang"], doc["lang_from"]) == ("de", "text")
        assert [e.get("lang") for e in doc["elements"]] == [None, None, None, "en"]
    doc = propose(blocks, "x.pdf", lang="en-US", lang_from="set")
    assert (doc["lang"], doc["lang_from"]) == ("en-US", "set")
    doc = propose(blocks, "x.pdf", lang="de-AT", lang_from="pdf")
    assert (doc["lang"], doc["lang_from"]) == ("de-AT", "pdf")


# --- the export -------------------------------------------------------------------------------


def languages(result):
    """(tag, language) of every element that states one, in reading order."""
    out = []

    def walk(node):
        kids = node.get("/K", [])
        for k in kids if isinstance(kids, pikepdf.Array) else [kids]:
            if isinstance(k, pikepdf.Dictionary) and "/S" in k:
                if "/Lang" in k:
                    out.append((str(k.S), str(k.Lang)))
                walk(k)

    with pikepdf.open(result.output) as pdf:
        assert str(pdf.Root.Lang) == "en-US"
        walk(pdf.Root.StructTreeRoot)
    return out


@needs_writer
def test_each_kind_of_element_gets_its_language(tmp_path):
    elements = [
        {**p(740, "Report"), "type": "H", "level": 1},
        {**p(720, "Rapport", lang="fr"), "type": "H", "level": 2},
        p(700, "Plain text."),
        p(680, "Bonjour tout le monde", lang="fr"),
        p(660, "Same as the document.", lang="en"),
        p(640, "Sein oder nicht sein", "BlockQuote", lang="de-DE"),
        {
            "type": "Figure", "page": 1, "bbox": [70, 595, 200, 612],
            "alt": "Une courbe", "lang": "fr",
        },
        p(570, "1 Une note", "Note", lang="fr"),
    ]  # fmt: skip
    result = exported(tmp_path, elements)
    assert languages(result) == [
        ("/H2", "fr"),
        ("/P", "fr"),
        ("/P", "de-DE"),
        ("/Figure", "fr"),
        ("/Note", "fr"),
    ]
    assert result.finalize.languages == [
        "1 element marked as German (de-DE)",
        "4 elements marked as French",
    ]
    assert not result.finalize.languages_skipped


@needs_writer
def test_what_is_put_inside_a_foreign_table_keeps_the_documents_language(tmp_path):
    elements = [
        p(720, "Table 1: Prices.", "Caption"),
        table(700, [["Article", "Prix"], ["Stylos", "12"]], lang="fr"),
    ]
    result = exported(tmp_path, elements)
    assert languages(result) == [("/Table", "fr"), ("/Caption", "en-US")]


@needs_writer
@pytest.mark.parametrize("second", ["fr", None])
def test_a_table_over_two_pages(tmp_path, second):
    more = {"lang": second} if second else {}
    elements = [
        table(120, [["Article", "Prix"], ["Stylos", "12"]], lang="fr"),
        table(720, [["Paper", "8"], ["Ink", "9"]], page=2, continues=True, **more),
    ]
    result = exported(tmp_path, elements)
    # One language: on the table. Two: on the rows of the part that differs.
    expected = [("/Table", "fr")] if second else [("/TR", "fr")] * 2
    assert languages(result) == expected


# --- existing tags ----------------------------------------------------------------------------


def _tagged(path, lines, build):
    """Lines of (MCID, text, language of the marked content)."""
    content = b"".join(
        f"/P <</MCID {m}{f' /Lang ({lang})' if lang else ''}>> BDC "
        f"BT /F1 11 Tf 72 {740 - 20 * m} Td ({text}) Tj ET EMC\n".encode()
        for m, text, lang in lines
    )
    _pdf(path, content, build)
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        pdf.Root.Lang = pikepdf.String("en-US")
        pdf.save(path)
    return path


def test_languages_are_read_from_existing_tags(tmp_path):
    fr = pikepdf.String("fr-FR")

    def build(pdf, doc, elem):
        section = elem("Sect", doc, Lang=fr)
        section.K = pikepdf.Array(
            [
                elem("P", section, 1),
                elem("P", section, 2, Lang=pikepdf.String("en-US")),
            ]
        )
        mixed = elem("P", doc)
        mixed.K = pikepdf.Array([4, elem("Span", mixed, 5, Lang=fr)])
        whole = elem("P", doc)
        whole.K = elem("Span", whole, 6, Lang=fr)
        return [
            elem("H1", doc, 0),
            section,
            elem("P", doc, 3),
            mixed,
            whole,
            elem("P", doc, 7),
        ]

    lines = [
        (0, "Report", None),
        (1, "Bonjour", None),
        (2, "Hello", None),
        (3, "Guten Tag", "de-DE"),  # as Word writes it
        (4, "He said", None),
        (5, "au revoir", None),
        (6, "Merci", None),
        (7, "Colour", "en-GB"),  # Word's proofing language: no passage of its own
    ]
    r = elements_from_tags(_tagged(tmp_path / "t.pdf", lines, build))
    assert [(e["text"], e.get("lang")) for e in r.elements] == [
        ("Report", None),
        ("Bonjour", "fr-FR"),
        ("Hello", None),
        ("Guten Tag", "de-DE"),
        ("He said au revoir", None),
        ("Merci", "fr-FR"),
        ("Colour", None),
    ]
    (note,) = r.notes
    assert note.startswith("1 passage inside a paragraph, list or table is marked as")
    assert note.endswith("so this mark is left out.")


def test_a_stated_language_is_checked_against_the_text():
    elements = [
        p(700, SAID["fr"], lang="fr-FR"),
        p(680, SAID["en"], lang="fr-FR"),
        p(660, SAID["en"], lang="en"),
    ]
    settle_declared(elements, "en-US")
    assert [e.get("lang") for e in elements] == ["fr-FR", "fr-FR", None]
    assert [[f["code"] for f in e.get("review", [])] for e in elements] == [
        [],
        ["lang-differs"],
        [],
    ]
