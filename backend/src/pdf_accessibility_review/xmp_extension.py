"""PDF/A extension schema descriptions for the XMP properties finalize writes.

PDF/A allows only the XMP schemas its own standard names, plus schemas the file describes itself
in `pdfaExtension:schemas`: for each schema its namespace URI, prefix and every property with
its value type. The PDF/UA identification (`pdfuaid:part`, ISO 14289-1 came after PDF/A) and the
review record (`pdfreview:`) are neither, so a file that claims PDF/A gets their descriptions next
to the properties. Descriptions the file already has are kept, and a namespace that is already
described is not described again.
"""

from __future__ import annotations

from dataclasses import dataclass

import pikepdf
from lxml import etree

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
X = "adobe:ns:meta/"
EXT = "http://www.aiim.org/pdfa/ns/extension/"
SCHEMA = "http://www.aiim.org/pdfa/ns/schema#"
PROP = "http://www.aiim.org/pdfa/ns/property#"


@dataclass(frozen=True)
class Schema:
    name: str
    uri: str
    prefix: str
    properties: tuple[
        tuple[str, str, str, str], ...
    ]  # name, valueType, category, description


PDFUAID = Schema(
    "PDF/UA identification schema",
    "http://www.aiim.org/pdfua/ns/id/",
    "pdfuaid",
    (
        (
            "part",
            "Integer",
            "internal",
            "Indicates which part of ISO 14289 the file follows",
        ),
    ),
)


def review_schema(uri: str, properties: list[str]) -> Schema:
    descriptions = {
        "Tool": ("Text", "The tool the review was made in, with its version"),
        "Elements": ("Integer", "Structure elements in the reviewed document"),
        "CheckedElements": ("Integer", "Elements a person marked as checked"),
        "FiguresWithoutAlt": (
            "Integer",
            "Figures that went out without alternate text",
        ),
        "TablesWithoutHeaders": (
            "Integer",
            "Tables that went out without header cells",
        ),
        "FormulasReadByModelUnchecked": (
            "Integer",
            "Formulas whose alternate text a model wrote and no person checked",
        ),
        "FormulasLeftOut": ("Integer", "Unreadable formulas left out as decoration"),
        "FiguresDecorative": ("Integer", "Images the reviewer marked as decorative"),
        "RecognisedLines": (
            "Integer",
            "Lines of text a model read on scanned pages",
        ),
        "RecognisedLinesUnchecked": (
            "Integer",
            "Lines read on scanned pages that no person compared with the page",
        ),
        "CharactersGivenText": (
            "Integer",
            "Characters with no Unicode meaning given a text by the reviewer",
        ),
        "EmptyHeaderCells": ("Integer", "Header cells with no text and no header text"),
        "Edits": ("Integer", "Edits the reviewer made"),
        "Statement": (
            "Text",
            "What the record is: human review, not a conformance claim",
        ),
    }
    return Schema(
        "PDF Accessibility Review review record",
        uri,
        "pdfreview",
        tuple(
            (p, *descriptions[p][:1], "external", descriptions[p][1])
            for p in properties
        ),
    )


def _q(ns: str, name: str) -> str:
    return f"{{{ns}}}{name}"


def _described(root: etree._Element) -> set[str]:
    return {(el.text or "").strip() for el in root.iter(_q(SCHEMA, "namespaceURI"))}


def _schema_li(schema: Schema) -> etree._Element:
    li = etree.Element(_q(RDF, "li"), {_q(RDF, "parseType"): "Resource"})
    for tag, text in (
        ("schema", schema.name),
        ("namespaceURI", schema.uri),
        ("prefix", schema.prefix),
    ):
        etree.SubElement(li, _q(SCHEMA, tag)).text = text
    seq = etree.SubElement(etree.SubElement(li, _q(SCHEMA, "property")), _q(RDF, "Seq"))
    for name, value_type, category, description in schema.properties:
        p = etree.SubElement(seq, _q(RDF, "li"), {_q(RDF, "parseType"): "Resource"})
        for tag, text in (
            ("name", name),
            ("valueType", value_type),
            ("category", category),
            ("description", description),
        ):
            etree.SubElement(p, _q(PROP, tag)).text = text
    return li


def describe(pdf: pikepdf.Pdf, schemas: list[Schema]) -> list[str]:
    """Add extension schema descriptions for `schemas` to the file's XMP, unless already there.
    Returns the prefixes described now. Mutates pdf."""
    stream = pdf.Root.get("/Metadata")
    if stream is None:
        return []
    parser = etree.XMLParser(
        remove_blank_text=False, resolve_entities=False, no_network=True
    )
    root = etree.fromstring(stream.read_bytes(), parser)
    doc = (
        root.getroottree()
    )  # keeps the xpacket processing instructions around the root
    rdf = root if root.tag == _q(RDF, "RDF") else root.find(_q(RDF, "RDF"))
    if rdf is None:
        return []
    have = _described(root)
    missing = [s for s in schemas if s.uri not in have]
    if not missing:
        return []
    bag = root.find(f".//{_q(EXT, 'schemas')}/{_q(RDF, 'Bag')}")
    if bag is None:
        desc = etree.SubElement(rdf, _q(RDF, "Description"), {_q(RDF, "about"): ""})
        bag = etree.SubElement(
            etree.SubElement(desc, _q(EXT, "schemas")), _q(RDF, "Bag")
        )
    for s in missing:
        bag.append(_schema_li(s))
    etree.cleanup_namespaces(
        root,
        top_nsmap={"pdfaExtension": EXT, "pdfaSchema": SCHEMA, "pdfaProperty": PROP},
        keep_ns_prefixes=["pdfaExtension", "pdfaSchema", "pdfaProperty"],
    )
    body = etree.tostring(doc, encoding="utf-8", xml_declaration=False)
    stream.write(_packet(body))
    return [s.prefix for s in missing]


def _packet(body: bytes) -> bytes:
    """The XMP with an xpacket wrapper (PDF/A wants one) and room to edit in place."""
    text = body.strip()
    if not text.startswith(b"<?xpacket"):
        text = (
            b'<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>\n'
            + text
            + b'\n<?xpacket end="w"?>'
        )
    return text
