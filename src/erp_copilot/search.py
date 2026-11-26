"""Hybrid document search: pgvector cosine similarity + Postgres full-text, fused with Reciprocal Rank Fusion.

Lexical side: chunks are ranked by the IDF-weighted share of question terms they contain (BM25-style idf),
with ts_rank_cd as a tie-breaker. Plain ts_rank_cd over an OR query over-rewards repeating one common term.
The idf weights are computed per query over docs.chunks, which is fine up to tens of thousands of chunks;
precompute document frequencies (ts_stat) beyond that.
"""

from __future__ import annotations

from typing import Any

from .config import Settings, get_settings
from .db import fetch_all
from .embeddings import get_embedder, to_pgvector, tokenize

RRF_K = 60
CANDIDATES = 40

_SEMANTIC_ONLY_SQL = """
SELECT doc_title, source_file, page, chunk_index, content,
       1.0 / (%(k)s + row_number() OVER w) AS score,
       row_number() OVER w AS semantic_rank, NULL::bigint AS lexical_rank
FROM docs.chunks
WINDOW w AS (ORDER BY embedding <=> %(qvec)s::vector, source_file, page, chunk_index)
ORDER BY embedding <=> %(qvec)s::vector, source_file, page, chunk_index
LIMIT %(top_k)s
"""


def query_terms(query: str, max_terms: int = 24) -> list[str]:
    """Distinct tsquery terms from a question. Tokens are [a-z0-9] only, so they are injection-safe."""
    seen: list[str] = []
    for tok in tokenize(query):
        term = f"{tok}:*" if len(tok) >= 4 else tok
        if len(tok) > 1 and term not in seen:
            seen.append(term)
    return seen[:max_terms]


def build_tsquery(query: str) -> str:
    """OR-of-terms tsquery, so a chunk does not need every word of the question to match."""
    return " | ".join(query_terms(query))


def _hybrid_sql(n_terms: int) -> str:
    def has(i: int, alias: str = "") -> str:
        return f"{alias}tsv @@ to_tsquery('english', %(t{i})s)"

    idf = ",\n        ".join(
        f"ln(1 + (count(*) - count(*) FILTER (WHERE {has(i)}) + 0.5) / "
        f"(count(*) FILTER (WHERE {has(i)}) + 0.5)) AS w{i}"
        for i in range(n_terms)
    )
    coverage = " + ".join(f"({has(i, 'c.')})::int * weights.w{i}" for i in range(n_terms))
    return f"""
WITH weights AS (
    SELECT {idf}
    FROM docs.chunks
), semantic AS (
    SELECT id, row_number() OVER (ORDER BY embedding <=> %(qvec)s::vector, source_file, page, chunk_index) AS rnk
    FROM docs.chunks
    ORDER BY embedding <=> %(qvec)s::vector, source_file, page, chunk_index
    LIMIT %(candidates)s
), lexical AS (
    -- ties are broken by a stable content key so results do not depend on physical row order
    SELECT id, row_number() OVER (ORDER BY coverage DESC, rank_cd DESC, source_file, page, chunk_index) AS rnk
    FROM (
        SELECT c.id, c.source_file, c.page, c.chunk_index,
               ({coverage}) AS coverage, ts_rank_cd(c.tsv, query) AS rank_cd
        FROM docs.chunks c CROSS JOIN weights CROSS JOIN to_tsquery('english', %(tsq)s) AS query
        WHERE c.tsv @@ query
    ) matched
    ORDER BY coverage DESC, rank_cd DESC, source_file, page, chunk_index
    LIMIT %(candidates)s
)
SELECT c.doc_title, c.source_file, c.page, c.chunk_index, c.content,
       COALESCE(1.0 / (%(k)s + s.rnk), 0) + COALESCE(1.0 / (%(k)s + l.rnk), 0) AS score,
       s.rnk AS semantic_rank, l.rnk AS lexical_rank
FROM docs.chunks c
LEFT JOIN semantic s ON s.id = c.id
LEFT JOIN lexical l ON l.id = c.id
WHERE s.id IS NOT NULL OR l.id IS NOT NULL
ORDER BY score DESC, c.source_file, c.page, c.chunk_index
LIMIT %(top_k)s
"""


def search_documents(query: str, top_k: int = 5, settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    qvec = to_pgvector(get_embedder(settings).embed([query])[0])
    terms = query_terms(query)
    params: dict[str, Any] = {
        "qvec": qvec,
        "k": RRF_K,
        "candidates": CANDIDATES,
        "top_k": top_k,
        "tsq": " | ".join(terms),
        **{f"t{i}": t for i, t in enumerate(terms)},
    }
    _, rows = fetch_all(_hybrid_sql(len(terms)) if terms else _SEMANTIC_ONLY_SQL, params)
    results = []
    for rank, r in enumerate(rows, start=1):
        results.append(
            {
                "rank": rank,
                "citation": f"[{r['doc_title']}, p. {r['page']}]",
                "document": r["doc_title"],
                "source_file": r["source_file"],
                "page": r["page"],
                "score": round(float(r["score"]), 5),
                "matched_by": [m for m, v in (("semantic", r["semantic_rank"]), ("keyword", r["lexical_rank"])) if v],
                "text": r["content"],
            }
        )
    return results
