import math
import re
from pathlib import Path

from erp_copilot.embeddings import HashEmbedder, to_pgvector, tokenize
from erp_copilot.ingest import Page, _strip_repeated_lines, chunk_pages, load_markdown, load_pdf
from erp_copilot.search import build_tsquery, query_terms

ROOT = Path(__file__).parents[1]


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_hash_embeddings_are_deterministic_and_normalized():
    e = HashEmbedder(384)
    v1, v2 = e.embed(["restocking fee for returns"])[0], e.embed(["restocking fee for returns"])[0]
    assert v1 == v2
    assert len(v1) == 384
    assert math.isclose(math.sqrt(sum(x * x for x in v1)), 1.0, rel_tol=1e-9)


def test_hash_embeddings_rank_related_text_higher():
    e = HashEmbedder(384)
    q, near, far = e.embed(
        [
            "What is the restocking fee on returns?",
            "A 15% restocking fee applies to returns.",
            "Shipments over 1,000 kg go by full truckload.",
        ]
    )
    assert cosine(q, near) > cosine(q, far)


def test_tokenize_drops_stopwords_and_stems():
    assert tokenize("What is the release process for released holds?") == ["releas", "process", "releas", "hold"]


def test_pgvector_literal():
    assert to_pgvector([0.5, -0.25]) == "[0.500000,-0.250000]"


def test_tsquery_is_safe_for_hostile_input():
    tsq = build_tsquery("fee'); DROP TABLE x; -- | & ! <-> :*")
    assert re.fullmatch(r"[a-z0-9:*| ]*", tsq)
    assert query_terms("the a of") == []


def test_markdown_page_markers_become_pages():
    pages = load_markdown(ROOT / "docs" / "sources" / "returns-rma-policy.md")
    assert [p.page for p in pages] == [1, 2, 3]
    assert pages[0].title == "Returns & RMA Policy"
    assert "15% restocking fee" in pages[1].text


def test_pdf_loading_keeps_page_numbers_and_strips_footers():
    pages = load_pdf(ROOT / "docs" / "sample" / "returns-rma-policy.pdf")
    assert [p.page for p in pages] == [1, 2, 3]
    assert pages[0].title == "Returns & RMA Policy"
    assert all("Page " not in p.text.splitlines()[0] for p in pages)  # running footer removed
    assert "restocking fee" in pages[1].text.lower()


def test_repeated_header_lines_are_removed():
    bodies = ["Returns need an RMA.", "Credit holds block picking.", "Parcel under thirty kilos."]
    pages = [Page("f.pdf", "T", i, f"ACME Corp - Confidential\n{b}\nPage {i} of 3") for i, b in enumerate(bodies, 1)]
    cleaned = _strip_repeated_lines(pages)
    assert [p.text for p in cleaned] == bodies


def test_chunks_never_cross_pages_and_respect_size():
    long = "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(12))
    pages = [Page("f.pdf", "T", 1, long), Page("f.pdf", "T", 2, "Short page two.")]
    chunks = chunk_pages(pages, max_chars=500, overlap=80)
    assert {c.page for c in chunks} == {1, 2}
    assert all(len(c.content) <= 500 for c in chunks)
    assert [c.chunk_index for c in chunks if c.page == 1] == list(range(sum(c.page == 1 for c in chunks)))
    assert chunks[-1].content == "Short page two."


def test_normalize_strips_crlf_and_control_chars():
    from erp_copilot.ingest import _normalize

    assert _normalize("2. Return windows\r\n\x7f\r\nUnused items\rok") == "2. Return windows\n\nUnused items\nok"
