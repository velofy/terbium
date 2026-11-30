"""Smoke + golden tests that need no external files.

They cover the parts that are easy to get subtly wrong: signal regexes, 1-D
column clustering, grid reconstruction from synthetic geometry, confidence
scoring, and the CSV/XLSX round trip.
"""
from terbium.layout import signals
from terbium.layout.grid import _split_positions, extract_tables
from terbium.layout.confidence import score_table
from terbium.model.elements import Page, Word
from terbium.model.table import ExtractedTable


def test_signals_sku_and_dims():
    assert signals.find_skus("35155 and 200 x 100") == ["35155"]
    assert signals.find_skus("123456") == []  # 6 digits is not a 5-digit SKU
    dims = signals.find_dimensions("240 × 110 x 76 cm | 94.5\" x 43.5\"")
    assert dims and dims[0]["values"] == [240.0, 110.0, 76.0]
    assert signals.is_composition("78% polyacrylic, 20% polyester")
    assert signals.looks_like_axis_label("length x width x height")


def test_split_positions_finds_columns():
    # four tight clusters spread across a line
    centers = [100, 101, 200, 201, 300, 299, 400, 402]
    ranges = _split_positions(centers, 4)
    assert len(ranges) == 4


def _word(text, x, y, size=10.0, bold=False):
    return Word(text=text, x0=x, y0=y, x1=x + 8 * len(text), y1=y + 10, size=size, bold=bold)


def test_grid_reconstructs_a_matrix():
    # a synthetic 1-product page: title, axis+finish header, two size rows
    words = []
    words.append(_word("Barrow pouf", 50, 10, size=16, bold=True))
    # header line: axis label on the left, two finishes on the right
    words += [_word("length", 50, 40), _word("x", 90, 40), _word("width", 100, 40)]
    words += [_word("off white", 300, 40), _word("ginger", 450, 40)]
    # data row 1
    words += [_word("40 × 40 cm", 50, 70), _word("20156", 300, 70), _word("20154", 450, 70)]
    # data row 2
    words += [_word("60 × 60 cm", 50, 100), _word("20157", 300, 100), _word("20155", 450, 100)]
    page = Page(index=0, width=600, height=800, words=words, source_kind="pdf")

    from terbium.layout.lines import cluster_lines

    tables = extract_tables(cluster_lines(words), page)
    assert len(tables) == 1
    t = tables[0]
    assert t.title == "Barrow pouf"
    assert t.n_rows == 2 and t.n_cols == 2
    # every cell filled, mapped to the right column
    assert t.cells[0] == ["20156", "20154"]
    assert t.cells[1] == ["20157", "20155"]
    conf, reasons = score_table(t)
    assert conf > 0.9


def test_sparse_matrix_scores_lower():
    t = ExtractedTable(
        title=None,
        row_headers=["a", "b"],
        col_headers=["c1", "c2", "c3"],
        cells=[["1", None, None], ["2", None, None]],
        source_page=0,
        kind="matrix",
    )
    conf, reasons = score_table(t)
    assert conf < 0.72
    assert any("sparse" in r for r in reasons)


def test_generic_table_detector_is_content_agnostic():
    # a plain financial table: no dimensions, no SKUs. The default detector must
    # still reconstruct it purely from column geometry.
    from terbium.layout.tables import detect_tables
    from terbium.layout.lines import cluster_lines

    def w(t, x, y):
        return Word(text=t, x0=x, y0=y, x1=x + 8 * len(t), y1=y + 10, size=11)

    words = [
        w("Region", 60, 50), w("Q1", 240, 50), w("Growth", 380, 50),
        w("North", 60, 90), w("1204", 240, 90), w("28%", 380, 90),
        w("South", 60, 122), w("980", 240, 122), w("14%", 380, 122),
    ]
    page = Page(index=0, width=520, height=700, words=words, source_kind="pdf")
    tables = detect_tables(cluster_lines(words), page)
    assert len(tables) == 1
    t = tables[0]
    assert t.col_headers == ["Region", "Q1", "Growth"]
    assert t.cells[0] == ["North", "1204", "28%"]
    assert t.cells[1] == ["South", "980", "14%"]


def test_prose_columns_are_not_a_table():
    # two-column prose must not be mistaken for a data table
    from terbium.layout.tables import detect_tables
    from terbium.layout.lines import cluster_lines

    def w(t, x, y):
        return Word(text=t, x0=x, y0=y, x1=x + 7 * len(t), y1=y + 10, size=11)

    left = "For thirty years we have made furniture shaped by material and purpose".split()
    right = "Each piece is developed to be lived with and to age gracefully over time".split()
    words = []
    for i, tok in enumerate(left):
        words.append(w(tok, 40 + (i % 6) * 30, 60 + (i // 6) * 20))
    for i, tok in enumerate(right):
        words.append(w(tok, 300 + (i % 6) * 30, 60 + (i // 6) * 20))
    page = Page(index=0, width=520, height=700, words=words, source_kind="pdf")
    assert detect_tables(cluster_lines(words), page) == []


def test_label_grid_extraction():
    # a synthetic lookbook page: a collection title + a 2-column grid of names,
    # one of which wraps onto a second line.
    from terbium.layout.labels import extract_labels
    from terbium.layout.lines import cluster_lines
    from terbium.model.elements import ImageRef

    def w(text, x0, y, size=12.0):
        return Word(text=text, x0=x0, y0=y, x1=x0 + 8 * len(text), y1=y + 10, size=size)

    words = [
        w("Bedside", 60, 10, size=16), w("Collection", 112, 10, size=16),   # title
        w("Kyoto", 140, 200), w("Bedside", 182, 200),                       # col A row 1
        w("Meadow", 380, 200), w("Bedside", 432, 200),                      # col B row 1
        w("Table", 400, 228),                                               # col B row 1 wrap
        w("Raas", 140, 400), w("Bedside", 177, 400), w("Table", 227, 400),  # col A row 2
        w("Coco", 380, 400), w("Bedside", 417, 400),                        # col B row 2
    ]
    page = Page(index=0, width=600, height=800, words=words, source_kind="pdf",
                images=[ImageRef(page=0, width=200, height=200) for _ in range(4)])
    t = extract_labels(cluster_lines(words), page)
    assert t is not None and t.title == "Bedside Collection"
    names = {c[0] for c in t.cells}
    assert "Meadow Bedside Table" in names   # wrapped label stitched back together
    assert "Kyoto Bedside" in names
    assert "Raas Bedside Table" in names


def test_labels_need_a_grid_not_prose():
    # a single image + one line is prose, not a label grid -> no extraction
    from terbium.layout.labels import extract_labels
    from terbium.layout.lines import cluster_lines
    from terbium.model.elements import ImageRef

    words = [Word(text="Virasat", x0=100, y0=100, x1=160, y1=112, size=14)]
    page = Page(index=0, width=600, height=800, words=words, source_kind="pdf",
                images=[ImageRef(page=0, width=400, height=400)])
    assert extract_labels(cluster_lines(words), page) is None


def test_image_label_association():
    # a photo should bind to the label sitting just below it, not a distant one
    from terbium.extract import _associate

    items = [
        {"name": "Kyoto Bedside Table", "cx": 200, "y": 280, "size": 12},
        {"name": "Far Away", "cx": 900, "y": 280, "size": 12},
        {"name": "Above It", "cx": 200, "y": 20, "size": 12},
    ]
    assert _associate((100, 50, 300, 250), items) == "Kyoto Bedside Table"
    assert _associate((100, 50, 300, 250), []) is None


def test_product_schema_is_category_agnostic():
    # a bag pricelist with headers unlike any furniture catalogue
    from terbium.schema.product import ProductSchema

    t = ExtractedTable(
        title=None,
        row_headers=["", ""],
        col_headers=["Style Code", "Name", "Material", "Capacity", "Colour", "MRP"],
        cells=[
            ["BG-22", "Weekender", "Leather", "35L", "Tan", "₹12999"],
            ["BG-23", "City Tote", "Canvas", "14L", "Olive", "₹4499"],
        ],
        source_page=0,
        kind="grid",
    )
    r = ProductSchema().build_records([t])[0]
    assert r.sku == "BG-22"
    assert r.fields["name"] == "Weekender"
    assert r.fields["material"] == "Leather"
    assert r.fields["color"] == "Tan"
    assert r.fields["price_amount"] == 12999.0 and r.fields["currency"] == "INR"
    assert r.fields["Capacity"] == "35L"     # category-specific attribute preserved


def test_product_header_longest_match():
    # "Pack Size" must map to quantity, not dimensions (which also contains "size")
    from terbium.schema.product import _map_header

    assert _map_header("Pack Size") == "quantity"
    assert _map_header("Size") == "dimensions"
    assert _map_header("Article Number") == "sku"


def test_normalization_families_and_dimensions():
    from terbium.normalize import color_family, material_family, dimensions_mm

    assert color_family("Off White") == "white"     # longest term wins over "white"
    assert color_family("Terracotta") == "red"
    assert material_family("Full-grain Leather") == "leather"
    assert material_family("Polypropylene") == "textile"
    assert dimensions_mm("160 x 230 cm")["values_mm"] == [1600.0, 2300.0]
    assert dimensions_mm("no dimensions here") is None


def test_catalog_end_to_end_all_four_fields(tmp_path):
    # generate a tiny lookbook PDF (real embedded photos + captions) and confirm
    # build_catalog recovers name, SKU, materials, and the image file for a product
    import io

    from terbium._mupdf import pymupdf
    from PIL import Image

    import terbium

    def photo(c):
        buf = io.BytesIO()
        Image.new("RGB", (400, 300), c).save(buf, format="PNG")
        return buf.getvalue()

    doc = pymupdf.open()
    pg = doc.new_page(width=820, height=1040)
    products = [("Anatolia Kilim", "RUG-101", "Material: Wool", (170, 90, 70)),
                ("Citrus Hand Wash", "HW-602", "Ingredients: Aqua, Grapefruit", (90, 130, 110))]
    for i, (name, sku, mat, col) in enumerate(products):
        y0 = 40 + i * 480
        pg.insert_image(pymupdf.Rect(40, y0, 340, y0 + 220), stream=photo(col))
        pg.insert_text((40, y0 + 244), name, fontsize=15)
        pg.insert_text((40, y0 + 312), f"SKU: {sku}", fontsize=10)
        pg.insert_text((40, y0 + 330), mat, fontsize=10)
    path = str(tmp_path / "lookbook.pdf")
    doc.save(path)
    doc.close()

    rows = terbium.build_catalog(path, images_dir=str(tmp_path / "img"), only_photos=False)
    by_name = {r["name"].strip().lower(): r for r in rows if r.get("name")}
    rug = by_name["anatolia kilim"]
    assert rug["sku"] == "RUG-101"
    assert "wool" in (rug["materials"] or "").lower()
    assert rug["image"] and (tmp_path / "img" / rug["image"]).exists()
    wash = by_name["citrus hand wash"]
    assert wash["sku"] == "HW-602"
    assert "aqua" in (wash["materials"] or "").lower()      # ingredients, not materials


def test_catalog_helpers_and_sku_strictness():
    from terbium.catalog import _find_sku, _find_materials, to_catalog_csv

    # strict SKU: real codes yes, page numbers / prices no
    assert _find_sku(["RG-1001 Anatolia Kilim"]) == "RG-1001"
    assert _find_sku(["20156"]) == "20156"           # 5-digit article
    assert _find_sku(["Page 12", "1899", "2026"]) is None
    # rate-style prices are not SKUs (real durry catalogue printed "2.25/SQFT")
    assert _find_sku(["Price - 2.25/SQFT"]) is None
    assert _find_sku(["40/PC", "12.50/SQM"]) is None
    # materials from a labelled line and from prose material terms
    assert _find_materials(["Material: Solid Oak"], None) == "Solid Oak"
    assert _find_materials(["Crafted from solid mango wood"], None).startswith("solid mango wood") \
        or _find_materials(["Crafted from solid mango wood"], None) == "mango, wood"
    csv_text = to_catalog_csv([{"sku": "RG-1", "name": "Kilim", "materials": "wool",
                                "dimensions": "160x230 cm", "image": "kilim.jpg", "page": 2}])
    assert csv_text.splitlines()[0] == "SKU,Name,Materials/Ingredients,Dimensions,Image,Page"
    assert "RG-1,Kilim,wool,160x230 cm,kilim.jpg,2" in csv_text


def test_catalog_ai_fills_blanks(monkeypatch):
    # the AI pass fills name/sku/materials the deterministic pass left blank
    from terbium.harness import catalog_ai

    class Stub:
        def complete(self, prompt, system, tier, image_png=None):
            return '{"name":"Virasat Sideboard","sku":null,"materials":"solid mango wood"}'

    monkeypatch.setattr(catalog_ai, "vision_provider", lambda ai: Stub())

    class FakeAI:
        available = True
        force_tier = None

    rows = [{"name": None, "sku": None, "materials": None, "image": None,
             "page": 4, "_context": "Virasat, solid mango wood"}]
    out = catalog_ai.enrich_catalog(rows, "x.pdf", None, FakeAI())
    assert out[0]["name"] == "Virasat Sideboard"
    assert out[0]["materials"] == "solid mango wood"
    assert out[0]["sku"] is None                      # model told not to invent one


def test_ai_enrich_plumbing(monkeypatch):
    # verify the AI enrichment layer end-to-end with a stubbed provider (no key)
    from terbium.harness import product_ai
    from terbium.harness.ai import AI
    from terbium.model.record import Record

    class Stub:
        def complete(self, prompt, system, tier, image_png=None):
            return (
                '{"name":"Anatolia Kilim","sku":"RG-1001","category":"rug",'
                '"price":{"amount":249,"currency":"GBP"},"color":"terracotta",'
                '"material":"wool","attributes":{"weave":"flatweave","pattern":"geometric"},'
                '"confidence":0.95}'
            )

    monkeypatch.setattr(product_ai, "text_provider", lambda ai: Stub())
    ai = AI(anthropic_key="test-key")
    recs = [Record(sku="RG-1001", fields={"name": "Anatolia Kilim"}, source_page=0, confidence=0.5)]
    r = product_ai.enrich_records(recs, ai)[0]
    assert r.origin == "ai"
    assert r.fields["category"] == "rug"
    assert r.fields["material"] == "wool"
    assert r.fields["weave"] == "flatweave"          # implicit attribute folded in
    assert r.fields["price_amount"] == 249 and r.fields["currency"] == "GBP"
    assert r.confidence == 0.95


def test_feed_exporters():
    import json
    from terbium.export_feed import to_shopify_csv, to_pim_json
    from terbium.model.record import Record

    recs = [Record(
        sku="RG-1001",
        fields={"name": "Anatolia Kilim", "color": "Terracotta", "color_family": "red",
                "material": "Wool", "material_family": "textile", "price_amount": 249.0,
                "category": "rug"},
        source_page=0, confidence=0.9,
    )]
    csv_text = to_shopify_csv(recs)
    assert csv_text.startswith("Handle,Title")
    assert "anatolia-kilim" in csv_text and "RG-1001" in csv_text and "249.0" in csv_text
    assert "red, textile" in csv_text            # families become tags
    pim = json.loads(to_pim_json(recs))
    assert pim[0]["sku"] == "RG-1001" and pim[0]["color_family"] == "red"


def test_csv_roundtrip(tmp_path):
    import terbium

    p = tmp_path / "p.csv"
    p.write_text("sku,product,price\n35155,Sequence table,1899\n50027,X table,1499\n")
    doc = terbium.parse(str(p), announce=False)
    assert doc.stats.total == 2
    assert {r.sku for r in doc.records} == {"35155", "50027"}


def test_catalog_escalation_fires_on_blank_table():
    from terbium.catalog import catalog_escalation

    rows = [{"sku": None, "name": None, "materials": None, "image": f"p{i}.jpeg",
             "page": i, "_context": ""} for i in range(1, 11)]
    rows[0].update(name="Virasat", _context="Virasat solid mango wood")
    # Before any OCR pass: the message counts what was read and offers OCR first.
    msg = catalog_escalation(rows)
    assert msg is not None
    assert "10 products - 1 named" in msg
    assert "no readable text" in msg
    assert "ocr=True" in msg and "ai=terbium.AI(...)" in msg
    # After a local OCR pass already ran, the next lever is the vision lane, not OCR.
    msg_ocr = catalog_escalation(rows, ocr_ran=True)
    assert "a local OCR pass already ran" in msg_ocr
    assert "ocr=True" not in msg_ocr
    assert "ai=terbium.AI(...)" in msg_ocr


def test_catalog_escalation_quiet_when_healthy():
    from terbium.catalog import catalog_escalation

    rows = [{"sku": f"RG-{i}", "name": f"Rug {i}", "materials": "wool",
             "image": None, "page": 1, "_context": "text"} for i in range(10)]
    assert catalog_escalation(rows) is None
    assert catalog_escalation([]) is None


# ---- Phase 3-5: classification, transactions, resumes, render ----------------


def _photo_bytes(color):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (200, 150), color).save(buf, format="PNG")
    return buf.getvalue()


def _make_invoice_pdf(path):
    from terbium._mupdf import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page(width=612, height=792)
    pg.insert_text((50, 50), "INVOICE", fontsize=18)
    pg.insert_text((50, 90), "Invoice Number: INV-2024-001", fontsize=11)
    pg.insert_text((50, 110), "Date: 01/15/2024", fontsize=11)
    pg.insert_text((50, 130), "Bill To: Acme Corp", fontsize=11)
    pg.insert_text((50, 150), "Vendor: Widget Supply Co", fontsize=11)
    pg.insert_text((50, 200), "Widget Assembly .............. $125.00", fontsize=11)
    pg.insert_text((50, 220), "Shipping ...................... $15.00", fontsize=11)
    pg.insert_text((50, 280), "Subtotal: $140.00", fontsize=11)
    pg.insert_text((50, 300), "Tax: $11.20", fontsize=11)
    pg.insert_text((50, 320), "Total Due: $151.20", fontsize=11)
    doc.save(path)
    doc.close()


def _make_receipt_pdf(path):
    from terbium._mupdf import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page(width=400, height=600)
    pg.insert_text((30, 40), "RECEIPT", fontsize=14)
    pg.insert_text((30, 70), "Receipt No: R-8891", fontsize=10)
    pg.insert_text((30, 90), "Date: 03/22/2024", fontsize=10)
    pg.insert_text((30, 130), "Coffee ................ $4.50", fontsize=10)
    pg.insert_text((30, 150), "Muffin ................ $3.25", fontsize=10)
    pg.insert_text((30, 190), "Total: $7.75", fontsize=10)
    doc.save(path)
    doc.close()


def _make_resume_pdf(path):
    from terbium._mupdf import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page(width=612, height=792)
    pg.insert_text((50, 50), "Jane Developer", fontsize=16)
    pg.insert_text((50, 75), "jane@example.com | (555) 123-4567", fontsize=10)
    pg.insert_text((50, 120), "EXPERIENCE", fontsize=12)
    pg.insert_text((50, 145), "Senior Engineer at TechCo (2020-2024)", fontsize=10)
    pg.insert_text((50, 180), "EDUCATION", fontsize=12)
    pg.insert_text((50, 205), "B.S. Computer Science, State University", fontsize=10)
    pg.insert_text((50, 240), "SKILLS", fontsize=12)
    pg.insert_text((50, 265), "Python, SQL, distributed systems", fontsize=10)
    doc.save(path)
    doc.close()


def _make_dense_catalog_pdf(path, n=12):
    from terbium._mupdf import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page(width=820, height=1040)
    cols, rows = 4, 3
    for i in range(n):
        col, row = i % cols, i // cols
        x0 = 30 + col * 195
        y0 = 40 + row * 320
        pg.insert_image(pymupdf.Rect(x0, y0, x0 + 160, y0 + 120), stream=_photo_bytes((80 + i * 10, 100, 120)))
        pg.insert_text((x0, y0 + 130), f"Product {i + 1}", fontsize=9)
        pg.insert_text((x0, y0 + 148), f"SKU: P-{100 + i}", fontsize=8)
    doc.save(path)
    doc.close()


def _make_sparse_catalog_pdf(path):
    from terbium._mupdf import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page(width=600, height=800)
    pg.insert_image(pymupdf.Rect(50, 50, 350, 300), stream=_photo_bytes((140, 90, 70)))
    pg.insert_text((50, 320), "Lone Product", fontsize=14)
    pg.insert_text((50, 350), "SKU: LP-001", fontsize=10)
    pg.insert_text((50, 370), "Material: Oak", fontsize=10)
    doc.save(path)
    doc.close()


def test_classifier_routes_invoice(tmp_path):
    from terbium.classify import classify
    from terbium.documents.pdf import PdfAdapter

    path = str(tmp_path / "invoice.pdf")
    _make_invoice_pdf(path)
    pages = PdfAdapter().parse(path)
    doc_type, scores = classify(pages)
    assert doc_type == "transaction"
    assert scores["transaction"] > scores.get("catalog", 0)


def test_classifier_routes_resume(tmp_path):
    from terbium.classify import classify
    from terbium.documents.pdf import PdfAdapter

    path = str(tmp_path / "resume.pdf")
    _make_resume_pdf(path)
    pages = PdfAdapter().parse(path)
    doc_type, _ = classify(pages)
    assert doc_type == "resume"


def test_transaction_schema_fields(tmp_path):
    import terbium

    path = str(tmp_path / "invoice.pdf")
    _make_invoice_pdf(path)
    doc = terbium.parse(path, doc_type="transaction", announce=False)
    fields = {k: v for r in doc.records for k, v in r.fields.items()}
    assert doc.doc_type == "transaction"
    assert any("invoice" in str(v).lower() or "inv" in str(v).lower()
               for v in fields.values()) or fields.get("number")


def test_resume_schema_fields(tmp_path):
    import terbium

    path = str(tmp_path / "resume.pdf")
    _make_resume_pdf(path)
    doc = terbium.parse(path, doc_type="resume", announce=False)
    sections = {r.fields.get("section") for r in doc.records}
    assert "header" in sections or any(r.fields.get("email") for r in doc.records)


def test_csv_union_output(tmp_path):
    from terbium.model.record import Record
    from terbium.render.csv_out import to_csv

    recs = [
        Record(sku="A", fields={"name": "one", "color": "red"}, source_page=0, confidence=0.9),
        Record(sku="B", fields={"name": "two", "size": "L"}, source_page=0, confidence=0.8),
    ]
    text = to_csv(recs)
    header = text.splitlines()[0]
    assert "color" in header and "size" in header
    assert "red" in text and "L" in text


def test_html_render_never_crashes():
    from terbium.render.html import render_html
    from terbium.model.record import Record

    recs = [Record(sku="X", fields={"name": "Test & <item>"}, source_page=0, confidence=0.9)]
    html = render_html(recs)
    assert "<html" in html.lower()
    assert "Test &amp;" in html


def test_terminal_render_narrow_width():
    from terbium.render.terminal import render_terminal_table

    headers = ["SKU", "Name", "Materials"]
    rows = [["RG-1001", "Anatolia Kilim with a very long name", "wool"]]
    out = render_terminal_table(headers, rows, term_width=40)
    assert out
    assert "RG-1001" in out or "RG-100" in out


def test_receipt_parsing(tmp_path):
    import terbium

    path = str(tmp_path / "receipt.pdf")
    _make_receipt_pdf(path)
    doc = terbium.parse(path, doc_type="transaction", announce=False)
    assert doc.stats.total >= 1


def test_dense_catalog_extraction(tmp_path):
    import terbium

    path = str(tmp_path / "dense.pdf")
    _make_dense_catalog_pdf(path, n=12)
    rows = terbium.build_catalog(path, images_dir=str(tmp_path / "img"), only_photos=False)
    assert len(rows) >= 8


def test_sparse_catalog_extraction(tmp_path):
    import terbium

    path = str(tmp_path / "sparse.pdf")
    _make_sparse_catalog_pdf(path)
    rows = terbium.build_catalog(path, images_dir=str(tmp_path / "img"), only_photos=False)
    assert len(rows) >= 1
    assert any(r.get("sku") == "LP-001" or r.get("name") for r in rows)


def test_forms_kv_extraction():
    from terbium.layout.forms import extract_kv_pairs
    from terbium.layout.lines import cluster_lines
    from terbium.model.elements import Page, Word

    def w(t, x, y):
        return Word(text=t, x0=x, y0=y, x1=x + 8 * len(t), y1=y + 10, size=11)

    words = [w("Invoice Number: INV-99", 50, 50), w("Date: 01/01/2024", 50, 70)]
    page = Page(index=0, width=600, height=800, words=words, source_kind="pdf")
    pairs = extract_kv_pairs(page)
    labels = {p["label"].lower() for p in pairs}
    assert any("invoice" in l for l in labels)


def test_signal_amounts_and_dates():
    from terbium.layout import signals

    assert signals.find_amounts("Total: $151.20")
    assert signals.find_dates("Date: 01/15/2024")
    assert signals.find_emails("jane@example.com")
    assert signals.find_invoice_numbers("Invoice Number: INV-2024-001")


def test_provider_prefers_anthropic_when_multiple_keys():
    from terbium.harness.ai import AI
    from terbium.harness.providers import provider_name, text_provider

    ai = AI(anthropic_key="a", openai_key="o", kimi_key="k", grok_key="g")
    assert provider_name(ai) == "anthropic"
    assert type(text_provider(ai)).__name__ == "AnthropicProvider"


def test_provider_pins_openai_kimi_grok():
    from terbium.harness.ai import AI
    from terbium.harness.providers import provider_name, text_provider

    assert provider_name(AI(openai_key="o", provider="openai")) == "openai"
    assert type(text_provider(AI(openai_key="o", provider="openai"))).__name__ == "OpenAIProvider"
    assert provider_name(AI(kimi_key="k", provider="kimi")) == "kimi"
    assert type(text_provider(AI(kimi_key="k", provider="kimi"))).__name__ == "KimiProvider"
    assert provider_name(AI(grok_key="g", provider="grok")) == "grok"
    assert type(text_provider(AI(grok_key="g", provider="grok"))).__name__ == "GrokProvider"


def _make_task_invoice_pdf(path):
    """Invoice with Description/Qty/Unit/Amount table (regression fixture)."""
    from terbium._mupdf import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page(width=612, height=792)
    pg.insert_text((50, 50), "INVOICE", fontsize=18)
    pg.insert_text((50, 90), "Invoice No: INV-2041", fontsize=11)
    pg.insert_text((50, 110), "Date: 2026-07-20", fontsize=11)
    pg.insert_text((50, 130), "Bill To: Acme Corp", fontsize=11)
    pg.insert_text((50, 180), "Description", fontsize=10)
    pg.insert_text((200, 180), "Qty", fontsize=10)
    pg.insert_text((280, 180), "Unit", fontsize=10)
    pg.insert_text((360, 180), "Amount", fontsize=10)
    pg.insert_text((50, 200), "Widget A", fontsize=10)
    pg.insert_text((200, 200), "10", fontsize=10)
    pg.insert_text((280, 200), "80.00", fontsize=10)
    pg.insert_text((360, 200), "800.00", fontsize=10)
    pg.insert_text((50, 250), "Total: 850.00", fontsize=11)
    doc.save(path)
    doc.close()


def test_cli_auto_routes_invoice_to_transaction(tmp_path, capsys):
    from terbium.cli import main

    path = str(tmp_path / "invoice.pdf")
    _make_task_invoice_pdf(path)
    rc = main([path, "--limit", "0"])
    assert rc == 0
    term_out = capsys.readouterr().out
    assert "transaction" in term_out
    assert "products" not in term_out.lower()

    rc = main([path, "--csv", "-"])
    assert rc == 0
    csv_out = capsys.readouterr().out
    assert "line_item" in csv_out or "summary" in csv_out
    assert "products" not in csv_out.lower()


def test_transaction_summary_record(tmp_path):
    import terbium

    path = str(tmp_path / "invoice.pdf")
    _make_task_invoice_pdf(path)
    doc = terbium.parse(path, doc_type="transaction", announce=False)
    summaries = [r for r in doc.records if r.fields.get("record_type") == "summary"]
    assert summaries, "expected a summary record"
    s = summaries[0].fields
    assert s.get("number") == "INV-2041"
    assert s.get("total") == "850.00"
    line_items = [r for r in doc.records if r.fields.get("record_type") == "line_item"]
    assert line_items
    item = line_items[0].fields
    assert item.get("description") == "Widget A"
    assert item.get("quantity") == "10"
    assert item.get("unit_price") == "80.00"
    assert item.get("amount") == "800.00"


def test_resume_candidate_has_email(tmp_path):
    import terbium
    from terbium.cli import main

    path = str(tmp_path / "resume.pdf")
    _make_resume_pdf(path)
    doc = terbium.parse(path, doc_type="resume", announce=False)
    headers = [r for r in doc.records if r.fields.get("section") == "header"]
    assert headers
    assert headers[0].fields.get("email") == "jane@example.com"
    sections = {r.fields.get("section") for r in doc.records}
    assert "experience" in sections
    assert "education" in sections
    assert "skills" in sections
    rc = main([path, "--limit", "0"])
    assert rc == 0


def test_provider_falls_back_openai_then_kimi_then_grok():
    from terbium.harness.ai import AI
    from terbium.harness.providers import provider_name

    assert provider_name(AI(openai_key="o", kimi_key="k")) == "openai"
    assert provider_name(AI(kimi_key="k", grok_key="g")) == "kimi"
    assert provider_name(AI(grok_key="g")) == "grok"


# ---- 0.10.0 release fixes ----------------------------------------------------


class _StubProvider:
    """Stands in for a model provider; records calls, never touches a network."""

    def __init__(self, reply):
        self.reply = reply
        self.calls = 0

    def complete(self, prompt, system, tier, image_png=None):
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def _stub_ai(monkeypatch, reply):
    from terbium.harness import transaction_ai
    from terbium.harness.ai import AI

    stub = _StubProvider(reply)
    monkeypatch.setattr(transaction_ai, "text_provider", lambda ai: stub)
    return stub, AI(anthropic_key="test-key-not-used")


def test_transaction_ai_fills_summary_records(monkeypatch):
    from terbium.harness.transaction_ai import enrich_transactions
    from terbium.model.record import Record

    stub, ai = _stub_ai(monkeypatch, '{"number": "INV-9", "vendor": "Acme", "total": "12.00", '
                                     '"line_items": [{"description": "Bolt", "amount": "12.00"}]}')
    summary = Record(sku=None, fields={"record_type": "summary", "number": "INV-9"},
                     source_page=0, confidence=0.8)
    records, called = enrich_transactions([summary], "INVOICE INV-9 Acme Bolt 12.00", ai)
    assert called and stub.calls == 1
    assert records[0].fields["total"] == "12.00"
    assert records[0].fields["vendor"] == "Acme"
    assert records[0].fields["record_type"] == "summary"
    items = [r for r in records if r.fields.get("record_type") == "line_item"]
    assert [r.fields["description"] for r in items] == ["Bolt"]


def test_transaction_ai_skips_when_summary_complete(monkeypatch):
    from terbium.harness.transaction_ai import enrich_transactions
    from terbium.model.record import Record

    stub, ai = _stub_ai(monkeypatch, "{}")
    summary = Record(sku=None, fields={"record_type": "summary", "total": "5.00"},
                     source_page=0, confidence=0.8)
    records, called = enrich_transactions([summary], "text", ai)
    assert not called and stub.calls == 0
    assert records == [summary]


def test_transaction_ai_failed_call_is_not_reported(monkeypatch):
    from terbium.harness.transaction_ai import enrich_transactions
    from terbium.model.record import Record

    stub, ai = _stub_ai(monkeypatch, RuntimeError("network down"))
    item = Record(sku=None, fields={"record_type": "line_item", "amount": "1"},
                  source_page=0, confidence=0.8)
    records, called = enrich_transactions([item], "text", ai)
    assert stub.calls == 1 and not called
    assert records == [item]


def test_parse_used_ai_only_when_model_called(tmp_path, monkeypatch):
    import terbium

    path = str(tmp_path / "invoice.pdf")
    _make_task_invoice_pdf(path)
    # Summary already has a total: the AI step must not call the model or claim it did.
    stub, ai = _stub_ai(monkeypatch, "{}")
    doc = terbium.parse(path, doc_type="transaction", ai=ai, announce=False)
    assert stub.calls == 0
    assert doc.used_ai is False


def test_parse_transaction_ai_runs_on_summary(tmp_path, monkeypatch):
    import terbium
    from terbium.schema import transaction as tx

    path = str(tmp_path / "invoice.pdf")
    _make_task_invoice_pdf(path)
    # Hide the total from the parser so the summary is incomplete and AI must fill it.
    real = tx._header_from_pages
    monkeypatch.setattr(tx, "_header_from_pages",
                        lambda pages: {k: v for k, v in real(pages).items() if k != "total"})
    import terbium.layout.forms as forms
    real_fields = forms.extract_fields
    monkeypatch.setattr(forms, "extract_fields",
                        lambda page, m: {k: v for k, v in real_fields(page, m).items() if k != "total"})
    stub, ai = _stub_ai(monkeypatch, '{"total": "850.00", "vendor": "Stub Vendor"}')
    doc = terbium.parse(path, doc_type="transaction", ai=ai, announce=False)
    assert stub.calls == 1
    assert doc.used_ai is True
    summaries = [r for r in doc.records if r.fields.get("record_type") == "summary"]
    assert summaries and summaries[0].fields.get("total") == "850.00"
    assert summaries[0].fields.get("vendor") == "Stub Vendor"


def test_terminal_table_truncates_headers_to_column_width():
    from terbium.render.terminal import render_terminal_table

    headers = ["sku", "confidence", "description_of_the_item", "amount"]
    rows = [["A1", "0.95", "x" * 60, "10.00"], ["B2", "0.80", "short", "5.00"]]
    out = render_terminal_table(headers, rows, term_width=40)
    lines = out.splitlines()
    assert len({len(ln) for ln in lines}) == 1, out   # every line the same width
    assert all(len(ln) <= 40 for ln in lines), out


def test_catalog_escalation_without_tesseract_says_install():
    from terbium.catalog import catalog_escalation

    rows = [{"sku": None, "name": None, "materials": None, "image": f"p{i}.jpeg",
             "page": i, "_context": ""} for i in range(1, 6)]
    msg = catalog_escalation(rows, ocr_available=False)
    assert "Tesseract is not installed" in msg
    assert "-> run with ocr=True" not in msg
    assert "ai=terbium.AI(...)" in msg
    msg_ok = catalog_escalation(rows, ocr_available=True)
    assert "-> run with ocr=True" in msg_ok


def test_openai_o_series_uses_max_completion_tokens():
    from terbium.harness.providers.openai_provider import OpenAIProvider

    sent = []

    class _Resp:
        choices = [type("C", (), {"message": type("M", (), {"content": "ok"})()})()]

    class _Completions:
        def create(self, **kw):
            sent.append(kw)
            return _Resp()

    p = OpenAIProvider("test-key-not-used")
    p._client = type("Client", (), {"chat": type("Chat", (), {"completions": _Completions()})()})()
    p.complete("hi", "sys", "opus")
    p.complete("hi", "sys", "sonnet")
    assert sent[0]["model"] == "o3-mini"
    assert "max_completion_tokens" in sent[0] and "max_tokens" not in sent[0]
    assert "max_tokens" in sent[1] and "max_completion_tokens" not in sent[1]


def test_import_does_not_warn_about_fitz():
    # PyMuPDF 2.0 warns on `import fitz`; terbium must import it as `pymupdf`.
    # A fresh interpreter, because this process has already imported terbium.
    import subprocess
    import sys

    code = ("import terbium, terbium.extract, terbium.layout.ocr, "
            "terbium.documents.pdf, terbium.cli")
    proc = subprocess.run([sys.executable, "-W", "always", "-c", code],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "fitz" not in proc.stderr, proc.stderr


def test_mupdf_falls_back_to_fitz_without_pymupdf_name(monkeypatch):
    # PyMuPDF 1.24.0 to 1.24.2 only have the `fitz` module name.
    import importlib
    import sys
    import types

    import terbium._mupdf as shim

    old_fitz = types.ModuleType("fitz")
    monkeypatch.setitem(sys.modules, "pymupdf", None)   # makes `import pymupdf` fail
    monkeypatch.setitem(sys.modules, "fitz", old_fitz)
    try:
        importlib.reload(shim)
        assert shim.pymupdf is old_fitz
    finally:
        monkeypatch.undo()
        importlib.reload(shim)
    assert shim.pymupdf is not old_fitz
    assert callable(shim.pymupdf.open)


def test_resume_heading_needs_a_short_line():
    from terbium.schema.resume import _map_section

    assert _map_section("EXPERIENCE") == "experience"
    assert _map_section("Work Experience") == "experience"
    assert _map_section("Technical Skills:") == "skills"
    assert _map_section("Licenses & Certifications") == "certifications"
    assert _map_section("Summary") == "summary"
    # headings 0.10.0 recognised through a longer word stay headings
    assert _map_section("Educational Background") == "education"
    assert _map_section("Academics") == "education"
    assert _map_section("Work Experiences") == "experience"
    assert _map_section("Technical Skillset") == "skills"
    # a sentence that mentions a section word is content, not a heading
    assert _map_section("Led a team with deep Python experience") is None
    assert _map_section("• Python experience") is None
    assert _map_section("Inexperienced hires mentored") is None


def test_resume_keeps_lines_that_mention_a_section_word(tmp_path):
    import terbium
    from terbium._mupdf import pymupdf

    doc = pymupdf.open()
    pg = doc.new_page(width=612, height=792)
    pg.insert_text((50, 50), "Jane Developer", fontsize=16)
    pg.insert_text((50, 75), "jane@example.com", fontsize=10)
    pg.insert_text((50, 120), "Work Experience", fontsize=12)
    pg.insert_text((50, 145), "Senior Engineer at TechCo (2020-2024)", fontsize=10)
    pg.insert_text((50, 165), "Led a team with deep Python experience", fontsize=10)
    pg.insert_text((50, 200), "EDUCATION", fontsize=12)
    pg.insert_text((50, 225), "B.S. Computer Science, State University", fontsize=10)
    path = str(tmp_path / "resume.pdf")
    doc.save(path)
    doc.close()

    parsed = terbium.parse(path, doc_type="resume", announce=False)
    content = {(r.fields.get("section"), r.fields.get("content")) for r in parsed.records}
    assert ("experience", "Led a team with deep Python experience") in content
    assert ("experience", "Senior Engineer at TechCo (2020-2024)") in content
    assert ("education", "B.S. Computer Science, State University") in content


def test_dominant_color_without_deprecated_pillow_api():
    # Image.getdata() warns from Pillow 12.1 and is removed in Pillow 14; the helper
    # swallows errors, so a removed API would quietly return None.
    import io
    import warnings

    from PIL import Image

    from terbium.extract import _dominant_color

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 100, 50)).save(buf, format="PNG")
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        assert _dominant_color(buf.getvalue()) == "#c86432"
