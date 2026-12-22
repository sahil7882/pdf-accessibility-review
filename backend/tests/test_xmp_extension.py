"""PDF/A extension schema descriptions added to an XMP packet."""

from __future__ import annotations

import re

import pikepdf
from lxml import etree

from pdf_accessibility_review.xmp_extension import (
    PDFUAID,
    SCHEMA,
    describe,
    review_schema,
)

REVIEW = review_schema("https://example.org/review/", ["Tool", "Edits"])

OTHER = b"""<?xpacket begin="\xef\xbb\xbf" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:pdfaExtension="http://www.aiim.org/pdfa/ns/extension/"
  xmlns:pdfaSchema="http://www.aiim.org/pdfa/ns/schema#">
<pdfaExtension:schemas><rdf:Bag><rdf:li rdf:parseType="Resource">
<pdfaSchema:schema>Someone else's</pdfaSchema:schema>
<pdfaSchema:namespaceURI>https://example.org/other/</pdfaSchema:namespaceURI>
<pdfaSchema:prefix>other</pdfaSchema:prefix>
</rdf:li></rdf:Bag></pdfaExtension:schemas></rdf:Description>
</rdf:RDF></x:xmpmeta>
<?xpacket end="w"?>"""


def _pdf(xmp: bytes) -> pikepdf.Pdf:
    pdf = pikepdf.new()
    pdf.Root.Metadata = pdf.make_stream(
        xmp, Type=pikepdf.Name.Metadata, Subtype=pikepdf.Name.XML
    )
    return pdf


def _prefixes(pdf: pikepdf.Pdf) -> list[bytes]:
    return re.findall(rb"<pdfaSchema:prefix>(\w+)<", pdf.Root.Metadata.read_bytes())


def test_adds_to_the_schemas_already_described_and_keeps_the_packet():
    pdf = _pdf(OTHER)
    assert describe(pdf, [PDFUAID, REVIEW]) == ["pdfuaid", "pdfreview"]
    xmp = pdf.Root.Metadata.read_bytes()
    assert _prefixes(pdf) == [b"other", b"pdfuaid", b"pdfreview"]
    assert xmp.count(b"<rdf:Bag>") == 1  # one bag of schemas, not a second one
    assert xmp.startswith(b"<?xpacket begin=") and xmp.endswith(b'<?xpacket end="w"?>')
    root = etree.fromstring(xmp)
    uris = [e.text for e in root.iter(f"{{{SCHEMA}}}namespaceURI")]
    assert uris == ["https://example.org/other/", PDFUAID.uri, REVIEW.uri]
    # Each property has a name, a value type, a category and a description.
    assert xmp.count(b"<pdfaProperty:valueType>") == 3


def test_describes_a_namespace_once():
    pdf = _pdf(OTHER)
    describe(pdf, [PDFUAID])
    assert describe(pdf, [PDFUAID, REVIEW]) == ["pdfreview"]
    assert _prefixes(pdf) == [b"other", b"pdfuaid", b"pdfreview"]


def test_wraps_a_packet_that_had_no_xpacket():
    bare = OTHER.split(b"?>", 1)[1].rsplit(b"<?xpacket", 1)[0].strip()
    pdf = _pdf(bare)
    assert describe(pdf, [PDFUAID]) == ["pdfuaid"]
    xmp = pdf.Root.Metadata.read_bytes()
    assert xmp.startswith(b"<?xpacket begin=") and xmp.endswith(b'<?xpacket end="w"?>')


def test_a_file_without_metadata_is_left_alone():
    assert describe(pikepdf.new(), [PDFUAID]) == []
