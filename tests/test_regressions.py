"""Regression tests for verified bugs and performance fixes (issue #21)."""
from __future__ import annotations

import csv
import gc
import io
import os
import warnings

from PIL import Image


def _img_bytes(fmt: str = "JPEG", size=(240, 240), color=(180, 90, 60)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


# ---- 1. CSV adapter: no csv.excel mutation + RFC 4180 multiline cells --------


def test_csv_adapter_tsv_fallback_does_not_mutate_csv_excel(tmp_path):
    from terbium.documents.csv_adapter import CsvAdapter

    # Single-column TSV triggers csv.Sniffer().sniff() -> csv.Error fallback.
    tsv = tmp_path / "single_col.tsv"
    tsv.write_text("name\nalpha\nbeta\n", encoding="utf-8")

    orig_delim = csv.excel.delimiter
    assert orig_delim == ","

    pages = CsvAdapter().parse(str(tsv))
    assert csv.excel.delimiter == ","
    assert pages and pages[0].native_tables
    tbl = pages[0].native_tables[0]
    assert tbl.col_headers == ["name"]
    assert tbl.cells == [["alpha"], ["beta"]]

    # Downstream csv.writer must still emit commas, not tabs.
    buf = io.StringIO()
    csv.writer(buf).writerow(["a", "b"])
    assert buf.getvalue().strip() == "a,b"


def test_csv_adapter_preserves_rfc4180_multiline_quoted_cells(tmp_path):
    from terbium.documents.csv_adapter import CsvAdapter

    csv_file = tmp_path / "multiline.csv"
    csv_file.write_text(
        'sku,name,description\n'
        'SKU-1,"Oak Chair","Solid oak\nhand-finished\nin Denmark"\n'
        'SKU-2,"Wool Rug","Flatweave, 100% wool"\n',
        encoding="utf-8",
    )

    pages = CsvAdapter().parse(str(csv_file))
    tbl = pages[0].native_tables[0]
    assert tbl.col_headers == ["sku", "name", "description"]
    assert len(tbl.cells) == 2
    assert tbl.cells[0] == ["SKU-1", "Oak Chair", "Solid oak\nhand-finished\nin Denmark"]
    assert tbl.cells[1] == ["SKU-2", "Wool Rug", "Flatweave, 100% wool"]


# ---- 2. Vision providers: sniff actual image MIME type from magic bytes ------


def test_sniff_image_mime_magic_bytes():
    from terbium.harness.providers.base import sniff_image_mime

    assert sniff_image_mime(_img_bytes("PNG", (16, 16))) == "image/png"
    assert sniff_image_mime(_img_bytes("JPEG", (16, 16))) == "image/jpeg"
    assert sniff_image_mime(_img_bytes("GIF", (16, 16))) == "image/gif"
    assert sniff_image_mime(_img_bytes("WEBP", (16, 16))) == "image/webp"
    assert sniff_image_mime(b"not-an-image") == "image/png"


def test_anthropic_provider_uses_sniffed_mime_type():
    from terbium.harness.providers.anthropic_provider import AnthropicProvider

    sent = []

    class _Messages:
        def create(self, **kw):
            sent.append(kw)
            return type("Msg", (), {"content": [type("B", (), {"type": "text", "text": "ok"})()]})()

    p = AnthropicProvider("test-key")
    p._client = type("Client", (), {"messages": _Messages()})()

    p.complete("describe", "sys", "sonnet", image_png=_img_bytes("JPEG", (20, 20)))
    p.complete("describe", "sys", "sonnet", image_png=_img_bytes("WEBP", (20, 20)))
    p.complete("describe", "sys", "sonnet", image_png=_img_bytes("PNG", (20, 20)))

    assert sent[0]["messages"][0]["content"][0]["source"]["media_type"] == "image/jpeg"
    assert sent[1]["messages"][0]["content"][0]["source"]["media_type"] == "image/webp"
    assert sent[2]["messages"][0]["content"][0]["source"]["media_type"] == "image/png"


def test_openai_compat_provider_uses_sniffed_mime_type():
    from terbium.harness.providers.openai_provider import OpenAIProvider

    sent = []

    class _Resp:
        choices = [type("C", (), {"message": type("M", (), {"content": "ok"})()})()]

    class _Completions:
        def create(self, **kw):
            sent.append(kw)
            return _Resp()

    p = OpenAIProvider("test-key")
    p._client = type("Client", (), {"chat": type("Chat", (), {"completions": _Completions()})()})()

    p.complete("describe", "sys", "sonnet", image_png=_img_bytes("JPEG", (20, 20)))
    p.complete("describe", "sys", "sonnet", image_png=_img_bytes("GIF", (20, 20)))

    url0 = sent[0]["messages"][1]["content"][0]["image_url"]["url"]
    url1 = sent[1]["messages"][1]["content"][0]["image_url"]["url"]
    assert url0.startswith("data:image/jpeg;base64,")
    assert url1.startswith("data:image/gif;base64,")


def test_gemini_provider_uses_sniffed_mime_type():
    from terbium.harness.providers.gemini_provider import GeminiProvider

    sent = []

    class _Model:
        def __init__(self, model_name, system_instruction=None):
            pass

        def generate_content(self, parts):
            sent.append(parts)
            return type("Resp", (), {"text": "ok"})()

    p = GeminiProvider("test-key")
    p._genai = type("GenAI", (), {"GenerativeModel": _Model})()

    p.complete("describe", "sys", "sonnet", image_png=_img_bytes("JPEG", (20, 20)))
    assert sent[0][0]["mime_type"] == "image/jpeg"


def test_catalog_ai_preserves_jpeg_and_transcodes_bmp_to_png(tmp_path, monkeypatch):
    from terbium.harness import catalog_ai
    from terbium.harness.ai import AI
    from terbium.harness.providers.base import sniff_image_mime

    received = []

    class _FakeProvider:
        def complete(self, prompt, system, tier, image_png=None):
            received.append(image_png)
            return '{"name": "Chair", "sku": "CH-1", "materials": "oak"}'

    monkeypatch.setattr(catalog_ai, "vision_provider", lambda ai: _FakeProvider())

    (tmp_path / "a.jpg").write_bytes(_img_bytes("JPEG", (32, 32)))
    (tmp_path / "b.bmp").write_bytes(_img_bytes("BMP", (32, 32)))

    rows = [
        {"name": None, "sku": None, "materials": None, "image": "a.jpg", "_context": ""},
        {"name": None, "sku": None, "materials": None, "image": "b.bmp", "_context": ""},
    ]
    catalog_ai.enrich_catalog(rows, "dummy.pdf", str(tmp_path), AI(anthropic_key="k"))

    assert len(received) == 2
    assert sniff_image_mime(received[0]) == "image/jpeg"
    assert sniff_image_mime(received[1]) == "image/png"


# ---- 3. CLI: --csv - and --html - do not append terminal table to stdout -----


def _make_invoice_pdf(path: str):
    from terbium._mupdf import pymupdf

    doc = pymupdf.open()
    pg = doc.new_page(width=612, height=792)
    pg.insert_text((50, 50), "INVOICE", fontsize=18)
    pg.insert_text((50, 90), "Invoice No: INV-3001", fontsize=11)
    pg.insert_text((50, 110), "Date: 2026-08-01", fontsize=11)
    pg.insert_text((50, 130), "Bill To: Beta LLC", fontsize=11)
    pg.insert_text((50, 180), "Description", fontsize=10)
    pg.insert_text((220, 180), "Qty", fontsize=10)
    pg.insert_text((300, 180), "Amount", fontsize=10)
    pg.insert_text((50, 200), "Valve", fontsize=10)
    pg.insert_text((220, 200), "2", fontsize=10)
    pg.insert_text((300, 200), "50.00", fontsize=10)
    pg.insert_text((50, 240), "Total: 50.00", fontsize=11)
    doc.save(path)
    doc.close()


def _make_catalog_pdf(path: str, count: int = 1):
    from terbium._mupdf import pymupdf

    doc = pymupdf.open()
    pg = doc.new_page(width=700, height=900)
    for i in range(count):
        col, row = i % 3, i // 3
        x0 = 40 + col * 210
        y0 = 40 + row * 280
        pg.insert_image(
            pymupdf.Rect(x0, y0, x0 + 180, y0 + 140),
            stream=_img_bytes("JPEG", (220, 220), (80 + i * 20, 100, 120)),
        )
        pg.insert_text((x0, y0 + 155), f"Lamp {i + 1}", fontsize=10)
        pg.insert_text((x0, y0 + 172), f"SKU: LP-{100 + i}", fontsize=9)
        pg.insert_text((x0, y0 + 188), "Material: Brass", fontsize=9)
    doc.save(path)
    doc.close()


def test_cli_records_csv_stdout_has_no_terminal_table(tmp_path, capsys):
    from terbium.cli import main

    pdf = str(tmp_path / "inv.pdf")
    _make_invoice_pdf(pdf)
    rc = main([pdf, "--csv", "-"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "terbium " not in out
    assert "+-" not in out
    parsed = list(csv.reader(io.StringIO(out)))
    assert len(parsed) >= 2
    assert "record_type" in parsed[0]


def test_cli_records_html_stdout_has_no_terminal_table(tmp_path, capsys):
    from terbium.cli import main

    pdf = str(tmp_path / "inv.pdf")
    _make_invoice_pdf(pdf)
    rc = main([pdf, "--html", "-"])
    assert rc == 0
    out = capsys.readouterr().out
    assert out.lstrip().startswith("<!DOCTYPE html>")
    assert out.rstrip().endswith("</html>")
    assert "+-" not in out


def test_cli_catalog_html_and_csv_stdout_have_no_terminal_table(tmp_path, capsys):
    from terbium.cli import main

    pdf = str(tmp_path / "cat.pdf")
    _make_catalog_pdf(pdf, count=1)

    rc = main([pdf, "--html", "-", "--images", str(tmp_path / "imgs")])
    assert rc == 0
    html_out = capsys.readouterr().out
    assert html_out.lstrip().startswith("<!DOCTYPE html>")
    assert html_out.rstrip().endswith("</html>")
    assert "products" not in html_out
    assert "+-" not in html_out

    rc = main([pdf, "--csv", "-", "--images", str(tmp_path / "imgs2")])
    assert rc == 0
    csv_out = capsys.readouterr().out
    assert "terbium " not in csv_out
    assert "+-" not in csv_out
    parsed = list(csv.reader(io.StringIO(csv_out)))
    assert parsed[0][0] == "SKU"


# ---- 4. Catalog: ai=True resolution, _pptx_rows **kw, regex & cluster cache --


def test_build_catalog_resolves_ai_true_from_env(tmp_path, monkeypatch):
    import terbium
    from terbium.harness import catalog_ai

    pdf = str(tmp_path / "cat.pdf")
    # Image with no SKU/materials so AI enrichment triggers.
    from terbium._mupdf import pymupdf

    doc = pymupdf.open()
    pg = doc.new_page(width=600, height=800)
    pg.insert_image(pymupdf.Rect(50, 50, 300, 300), stream=_img_bytes("JPEG", (220, 220)))
    doc.save(pdf)
    doc.close()

    called = []

    def _fake_enrich(rows, path, images_dir, ai):
        called.append(ai)
        for r in rows:
            r["sku"] = "AI-999"
            r["materials"] = "solid walnut"
        return rows

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-env-key")
    monkeypatch.setattr(catalog_ai, "enrich_catalog", _fake_enrich)

    rows = terbium.build_catalog(pdf, images_dir=str(tmp_path / "imgs"), ai=True, announce=False)
    assert len(called) == 1
    assert called[0].anthropic_key == "test-env-key"
    assert rows[0]["sku"] == "AI-999"
    assert rows[0]["materials"] == "solid walnut"


def test_pptx_rows_forwards_kwargs_to_export_pptx_images(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches
    import terbium

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[5])
    slide.shapes.title.text = "Mini Swatch"
    # 100x100 picture is skipped by default (min_side=180) unless only_photos=False or min_side<=100.
    img_path = tmp_path / "small.png"
    img_path.write_bytes(_img_bytes("PNG", (100, 100)))
    slide.shapes.add_picture(str(img_path), Inches(1), Inches(2), width=Inches(1.5))

    pptx_path = str(tmp_path / "deck.pptx")
    prs.save(pptx_path)

    rows_default = terbium.build_catalog(pptx_path, images_dir=str(tmp_path / "out1"), announce=False)
    rows_relaxed = terbium.build_catalog(
        pptx_path, images_dir=str(tmp_path / "out2"), only_photos=False, announce=False
    )
    assert len(rows_default) == 0
    assert len(rows_relaxed) == 1
    assert rows_relaxed[0]["name"] == "Mini Swatch"
    assert rows_relaxed[0]["image"] == "Mini_Swatch.png"


def test_find_materials_uses_precompiled_regex_and_longest_match():
    from terbium.catalog import _MATERIAL_RE, _find_materials

    assert hasattr(_MATERIAL_RE, "finditer")
    assert _find_materials(["Frame in stainless steel and full-grain leather"], None) == (
        "stainless steel, full-grain leather"
    )
    assert _find_materials(["Made with teak, brass, wool, and marble"], None) == "teak, brass, wool"
    assert _find_materials(["Ingredients: Aqua, Glycerin"], None) == "Aqua, Glycerin"


def test_deterministic_rows_caches_cluster_lines_per_page(tmp_path, monkeypatch):
    from terbium import catalog

    pdf = str(tmp_path / "multi.pdf")
    _make_catalog_pdf(pdf, count=6)

    calls = []
    real_cluster = catalog.cluster_lines

    def _spy(words):
        calls.append(len(words))
        return real_cluster(words)

    monkeypatch.setattr(catalog, "cluster_lines", _spy)
    rows = catalog._deterministic_rows(pdf, str(tmp_path / "imgs"))
    assert len(rows) == 6
    # One PDF page -> cluster_lines called once in catalog.py, not 1 + 2*6 times.
    assert len(calls) == 1


# ---- 5. HTML renderer: None values render empty, never literal "None" --------


def test_html_renderer_omits_literal_none_for_none_values():
    from terbium.render.html import _minimal_html, _rich_html, render_html

    rows = [
        {"sku": None, "name": "Table", "materials": None, "count": 0, "active": False},
    ]
    for rendered in (render_html(rows), _rich_html(rows), _minimal_html(rows)):
        assert ">None<" not in rendered
        assert "<td></td>" in rendered
        assert "<td>Table</td>" in rendered
        assert "<td>0</td>" in rendered
        assert "<td>False</td>" in rendered


# ---- 6. Resource management: image OCR handle + openpyxl workbook close ------


def test_api_image_ocr_closes_file_handle(tmp_path, monkeypatch):
    import terbium
    from terbium.layout import ocr as _ocr

    img = tmp_path / "sample.png"
    img.write_bytes(_img_bytes("PNG", (64, 64)))

    monkeypatch.setattr(_ocr, "available", lambda: True)
    monkeypatch.setattr(_ocr, "ocr_image_words", lambda data: [])

    with warnings.catch_warnings():
        warnings.simplefilter("error", ResourceWarning)
        terbium.parse(str(img), ocr=True, announce=False)
        gc.collect()


def test_xlsx_adapter_closes_workbook(tmp_path, monkeypatch):
    from openpyxl import Workbook
    from terbium.documents import xlsx_adapter

    xlsx = tmp_path / "items.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["SKU", "Name"])
    ws.append(["A-1", "Chair"])
    wb.save(str(xlsx))
    wb.close()

    closed = []
    real_load = xlsx_adapter.load_workbook

    def _tracked_load(*args, **kwargs):
        loaded = real_load(*args, **kwargs)
        real_close = loaded.close

        def _close():
            closed.append(True)
            return real_close()

        loaded.close = _close
        return loaded

    monkeypatch.setattr(xlsx_adapter, "load_workbook", _tracked_load)
    pages = xlsx_adapter.XlsxAdapter().parse(str(xlsx))
    assert pages and pages[0].native_tables
    assert closed == [True]


# ---- 7. Image extraction: no filename collision overwrites -------------------


def test_unique_filename_avoids_stem_and_case_collisions():
    from terbium.extract import _unique_filename

    used = set()
    names = [
        _unique_filename("Chair", "png", used),
        _unique_filename("Chair", "png", used),
        _unique_filename("Chair_2", "png", used),
        _unique_filename("chair", "png", used),
    ]
    assert len(set(n.lower() for n in names)) == 4
    assert names == ["Chair.png", "Chair_2.png", "Chair_2_2.png", "chair_3.png"]

    # Reverse order: Chair_2 before duplicate Chair
    used2 = set()
    names2 = [
        _unique_filename("Chair_2", "png", used2),
        _unique_filename("Chair", "png", used2),
        _unique_filename("Chair", "png", used2),
    ]
    assert len(set(n.lower() for n in names2)) == 3
    assert names2 == ["Chair_2.png", "Chair.png", "Chair_3.png"]


def test_export_pptx_images_no_overwrite_on_colliding_slide_titles(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches
    from terbium.extract import export_pptx_images

    prs = Presentation()
    colors = [(200, 10, 10), (10, 200, 10), (10, 10, 200)]
    titles = ["Chair", "Chair", "Chair 2"]
    for i, (title, color) in enumerate(zip(titles, colors)):
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = title
        img_file = tmp_path / f"src_{i}.png"
        img_file.write_bytes(_img_bytes("PNG", (220, 220), color))
        slide.shapes.add_picture(str(img_file), Inches(1), Inches(2), width=Inches(2))

    pptx_path = str(tmp_path / "collide.pptx")
    prs.save(pptx_path)

    out_dir = tmp_path / "extracted"
    manifest = export_pptx_images(pptx_path, str(out_dir))
    files = [m["file"] for m in manifest]
    assert len(files) == 3
    assert len(set(f.lower() for f in files)) == 3
    # Verify all 3 distinct images survive on disk without overwriting one another.
    contents = [(out_dir / f).read_bytes() for f in files]
    assert len(set(contents)) == 3
