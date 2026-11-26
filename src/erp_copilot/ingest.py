"""Document ingestion: PDF/Markdown -> page-aware chunks -> embeddings -> docs.chunks (pgvector + full-text).

Chunks never cross a page boundary, so every search hit can be cited as "Document, p. N".
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from psycopg import sql

from .config import Settings, get_settings
from .db import admin_connect
from .embeddings import get_embedder, to_pgvector

PAGE_MARKER = re.compile(r"^\s*<!--\s*pagebreak\s*-->\s*$", re.MULTILINE)


@dataclass
class Page:
    source_file: str
    title: str
    page: int
    text: str


@dataclass
class Chunk:
    source_file: str
    title: str
    page: int
    chunk_index: int
    content: str


def _normalize(text: str) -> str:
    # Windows line endings (e.g. files checked out with core.autocrlf) and PDF bullet glyphs that pypdf
    # extracts as control characters would otherwise leak into chunks and citations.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = text.replace(" ", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _edge_indexes(lines: list[str], n: int = 2) -> set[int]:
    """Indexes of the first and last n non-empty lines: where running headers and footers live."""
    filled = [i for i, line in enumerate(lines) if line.strip()]
    return set(filled[:n] + filled[-n:])


def _strip_repeated_lines(pages: list[Page]) -> list[Page]:
    """Drop running headers/footers: edge lines that repeat (ignoring digits) on most pages of a document."""
    if len(pages) < 2:
        return pages
    key = lambda line: re.sub(r"\d+", "#", line.strip().lower())  # noqa: E731
    split = [p.text.splitlines() for p in pages]
    counts = Counter(k for lines in split for k in {key(lines[i]) for i in _edge_indexes(lines)})
    threshold = max(2, int(len(pages) * 0.6 + 0.5))
    repeated = {k for k, n in counts.items() if n >= threshold}
    cleaned = []
    for p, lines in zip(pages, split, strict=True):
        edges = _edge_indexes(lines)
        kept = [line for i, line in enumerate(lines) if not (i in edges and key(line) in repeated)]
        cleaned.append(Page(p.source_file, p.title, p.page, _normalize("\n".join(kept))))
    return cleaned


def load_pdf(path: Path) -> list[Page]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    meta_title = (reader.metadata.title if reader.metadata else None) or ""
    title = meta_title.strip() or path.stem.replace("-", " ").replace("_", " ").title()
    pages = [Page(path.name, title, i, _normalize(p.extract_text() or "")) for i, p in enumerate(reader.pages, 1)]
    return _strip_repeated_lines(pages)


def load_markdown(path: Path) -> list[Page]:
    raw = path.read_text(encoding="utf-8")
    heading = re.search(r"^#\s+(.+)$", raw, re.MULTILINE)
    title = heading.group(1).strip() if heading else path.stem.replace("-", " ").title()
    parts = PAGE_MARKER.split(raw)
    return [Page(path.name, title, i, _normalize(part)) for i, part in enumerate(parts, 1) if part.strip()]


def load_documents(docs_dir: str | Path) -> list[Page]:
    pages: list[Page] = []
    for path in sorted(Path(docs_dir).iterdir()):
        if path.suffix.lower() == ".pdf":
            pages.extend(load_pdf(path))
        elif path.suffix.lower() in {".md", ".markdown", ".txt"}:
            pages.extend(load_markdown(path))
    return [p for p in pages if p.text]


def chunk_pages(pages: list[Page], max_chars: int = 900, overlap: int = 150) -> list[Chunk]:
    """Paragraph-aware chunking within each page, with a small character overlap between chunks."""
    chunks: list[Chunk] = []
    for page in pages:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n(?=\s*(?:[-*•]|\d+[.)])\s)", page.text) if p.strip()]
        buf, index = "", 0
        for para in paragraphs:
            candidate = f"{buf}\n{para}".strip() if buf else para
            if len(candidate) <= max_chars:
                buf = candidate
                continue
            if buf:
                chunks.append(Chunk(page.source_file, page.title, page.page, index, buf))
                index += 1
                tail = buf[-overlap:]
                buf = f"{tail[tail.find(' ') + 1 :]}\n{para}".strip() if overlap else para
            else:
                buf = para
            while len(buf) > max_chars:  # a single very long paragraph
                cut = buf.rfind(" ", 0, max_chars)
                cut = cut if cut > max_chars // 2 else max_chars
                chunks.append(Chunk(page.source_file, page.title, page.page, index, buf[:cut].strip()))
                index += 1
                buf = buf[max(0, cut - overlap) :].strip()
        if buf:
            chunks.append(Chunk(page.source_file, page.title, page.page, index, buf))
    return chunks


def _ensure_table(conn, dim: int, rebuild: bool) -> None:
    with conn.cursor() as cur:
        cur.execute("CREATE SCHEMA IF NOT EXISTS docs")
        if rebuild:
            cur.execute("DROP TABLE IF EXISTS docs.chunks")
        cur.execute(
            sql.SQL("""
            CREATE TABLE IF NOT EXISTS docs.chunks (
                id          bigserial PRIMARY KEY,
                source_file text   NOT NULL,
                doc_title   text   NOT NULL,
                page        int    NOT NULL,
                chunk_index int    NOT NULL,
                content     text   NOT NULL,
                tsv         tsvector GENERATED ALWAYS AS (to_tsvector('english', doc_title || ' ' || content)) STORED,
                embedding   vector({dim}) NOT NULL,
                ingested_at timestamptz NOT NULL DEFAULT now(),
                UNIQUE (source_file, page, chunk_index)
            )""").format(dim=sql.Literal(dim))
        )
        cur.execute("""
            SELECT format_type(atttypid, atttypmod) FROM pg_attribute
            WHERE attrelid = 'docs.chunks'::regclass AND attname = 'embedding'""")
        existing = cur.fetchone()
        if existing and existing["format_type"] != f"vector({dim})":
            raise RuntimeError(
                f"docs.chunks.embedding is {existing['format_type']} but EMBEDDING_DIM={dim}. "
                "Run `erp-copilot ingest --rebuild` after changing providers or dimensions."
            )
        cur.execute("CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON docs.chunks USING gin (tsv)")
        cur.execute(
            "CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON docs.chunks USING hnsw (embedding vector_cosine_ops)"
        )


def ingest(settings: Settings | None = None, docs_dir: str | None = None, rebuild: bool = False) -> dict:
    settings = settings or get_settings()
    docs_dir = docs_dir or settings.docs_dir
    pages = load_documents(docs_dir)
    if not pages:
        raise RuntimeError(f"No PDF/Markdown documents with text found in {docs_dir!r}.")
    chunks = chunk_pages(pages)
    embedder = get_embedder(settings)
    vectors = embedder.embed([f"{c.title}\n{c.content}" for c in chunks])

    with admin_connect(settings) as conn:
        _ensure_table(conn, embedder.dim, rebuild)
        with conn.cursor() as cur:
            files = sorted({c.source_file for c in chunks})
            cur.execute("DELETE FROM docs.chunks WHERE source_file = ANY(%s)", (files,))
            cur.executemany(
                "INSERT INTO docs.chunks (source_file, doc_title, page, chunk_index, content, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s::vector)",
                [
                    (c.source_file, c.title, c.page, c.chunk_index, c.content, to_pgvector(v))
                    for c, v in zip(chunks, vectors, strict=True)
                ],
            )
            role = sql.Identifier(settings.readonly_role)
            cur.execute(sql.SQL("GRANT USAGE ON SCHEMA docs TO {}").format(role))
            cur.execute(sql.SQL("GRANT SELECT ON docs.chunks TO {}").format(role))
            cur.execute("ANALYZE docs.chunks")
        conn.commit()
    return {
        "documents": len({p.source_file for p in pages}),
        "pages": len(pages),
        "chunks": len(chunks),
        "embedding_provider": settings.embedding_provider,
        "embedding_dim": embedder.dim,
    }
