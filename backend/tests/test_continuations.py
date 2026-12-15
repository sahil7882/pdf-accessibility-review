"""Merging tables and lists broken across pages, on small hand-built structure trees."""

import pikepdf

from pdfua_remediator.continuations import merge_continuations


def elem(pdf, s, pg, kids=(), parent=None):
    e = pdf.make_indirect(
        pikepdf.Dictionary(Type=pikepdf.Name.StructElem, S=pikepdf.Name("/" + s))
    )
    if pg is not None:
        e.Pg = pg
    e.K = pikepdf.Array(list(kids))
    for k in kids:
        if isinstance(k, pikepdf.Dictionary):
            k.P = e
    if parent is not None:
        e.P = parent
    return e


def build(rows_per_table=(2, 1), items_per_list=(2, 2)):
    """Document: L(p1) L(p2) Table(p1) Table(p2), each part with its rows/items and an MCID leaf."""
    pdf = pikepdf.new()
    for _ in range(2):
        pdf.add_blank_page()
    p1, p2 = pdf.pages[0].obj, pdf.pages[1].obj
    pages = [p1, p2]
    doc = elem(pdf, "Document", None)
    kids = []
    for n, pg in zip(items_per_list, pages, strict=True):
        kids.append(elem(pdf, "L", pg, [elem(pdf, "LI", pg, [0]) for _ in range(n)]))
    leaf_p2 = None
    for n, pg in zip(rows_per_table, pages, strict=True):
        rows = []
        for _ in range(n):
            td = elem(pdf, "TD", pg, [1])
            rows.append(elem(pdf, "TR", pg, [td]))
            if pg is p2:
                leaf_p2 = td
        kids.append(elem(pdf, "Table", pg, rows))
    doc.K = pikepdf.Array(kids)
    for k in kids:
        k.P = doc
    root = pdf.make_indirect(
        pikepdf.Dictionary(Type=pikepdf.Name.StructTreeRoot, K=doc)
    )
    doc.P = root
    # ParentTree: page 2's MCID 1 belongs to the TD leaf; one entry points at the Table itself.
    root.ParentTree = pikepdf.Dictionary(
        Nums=pikepdf.Array([1, pikepdf.Array([leaf_p2, kids[3]])])
    )
    pdf.Root.StructTreeRoot = root
    return pdf, kids


PARTS = [
    {"index": 0, "type": "L", "page": 1, "size": 2, "cols": 0, "continues": False},
    {"index": 1, "type": "L", "page": 2, "size": 2, "cols": 0, "continues": True},
    {"index": 2, "type": "Table", "page": 1, "size": 2, "cols": 1, "continues": False},
    {"index": 3, "type": "Table", "page": 2, "size": 1, "cols": 1, "continues": True},
]


def test_merges_rows_and_items_into_the_first_part():
    pdf, (l1, _l2, t1, _t2) = build()
    result = merge_continuations(pdf, PARTS)
    assert result.problems == []
    doc = pdf.Root.StructTreeRoot.K
    assert [str(k.S) for k in doc.K] == ["/L", "/Table"]
    assert len(l1.K) == 4 and all(k.P.objgen == l1.objgen for k in l1.K)
    assert len(t1.K) == 3 and all(k.P.objgen == t1.objgen for k in t1.K)
    # Moved rows keep their own page.
    assert t1.K[2].Pg.objgen == pdf.pages[1].obj.objgen
    # A ParentTree entry that pointed at the removed part now points at the merged table.
    entries = pdf.Root.StructTreeRoot.ParentTree.Nums[1]
    assert entries[1].objgen == t1.objgen
    assert len(result.merged) == 2


def test_nothing_changes_when_sizes_disagree():
    pdf, _ = build(rows_per_table=(2, 3))  # writer said 1 row on page 2
    result = merge_continuations(pdf, PARTS)
    assert result.problems and "rows/items" in result.problems[0]
    assert len(pdf.Root.StructTreeRoot.K.K) == 4  # untouched


def test_nothing_changes_when_a_part_is_missing():
    pdf, _ = build()
    parts = [
        *PARTS,
        {
            "index": 4,
            "type": "Table",
            "page": 2,
            "size": 1,
            "cols": 1,
            "continues": True,
        },
    ]
    result = merge_continuations(pdf, parts)
    assert result.problems and "structure tree has 1" in result.problems[0]
    assert len(pdf.Root.StructTreeRoot.K.K) == 4


def test_no_continuations_is_a_no_op():
    pdf, _ = build()
    result = merge_continuations(pdf, [dict(p, continues=False) for p in PARTS])
    assert result.merged == [] and result.problems == []
    assert len(pdf.Root.StructTreeRoot.K.K) == 4


def test_chains_join_the_first_part():
    pdf = pikepdf.new()
    for _ in range(3):
        pdf.add_blank_page()
    pages = [p.obj for p in pdf.pages]
    doc = elem(pdf, "Document", None)
    parts_struct = [elem(pdf, "L", pg, [elem(pdf, "LI", pg, [0])]) for pg in pages]
    doc.K = pikepdf.Array(parts_struct)
    for k in parts_struct:
        k.P = doc
    root = pdf.make_indirect(
        pikepdf.Dictionary(Type=pikepdf.Name.StructTreeRoot, K=doc)
    )
    pdf.Root.StructTreeRoot = root
    parts = [
        {
            "index": i,
            "type": "L",
            "page": i + 1,
            "size": 1,
            "cols": 0,
            "continues": i > 0,
        }
        for i in range(3)
    ]
    result = merge_continuations(pdf, parts)
    assert result.problems == []
    assert len(doc.K) == 1 and len(parts_struct[0].K) == 3
    assert "into #0" in result.merged[1]
