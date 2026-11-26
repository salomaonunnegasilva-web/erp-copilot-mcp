"""Embedding providers.

- hash (default): deterministic feature-hashing embeddings. No model download, no API key, identical
  results on every machine, so CI and evals are reproducible. Weak semantics; hybrid search leans on
  Postgres full-text for exact terms. Use it to develop, then switch providers and compare eval scores.
- openai: OpenAI embeddings API (pip install '.[openai]', OPENAI_API_KEY). Uses `dimensions=EMBEDDING_DIM`.
- local: sentence-transformers model on your machine (pip install '.[local]').
"""

from __future__ import annotations

import hashlib
import math
import re
from functools import lru_cache
from typing import Protocol

from .config import Settings, get_settings

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "do",
    "does",
    "for",
    "from",
    "how",
    "i",
    "if",
    "in",
    "is",
    "it",
    "its",
    "of",
    "on",
    "or",
    "our",
    "the",
    "their",
    "this",
    "to",
    "we",
    "what",
    "when",
    "which",
    "who",
    "why",
    "will",
    "with",
    "you",
    "your",
}


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def tokenize(text: str) -> list[str]:
    tokens = []
    for tok in _TOKEN.findall(text.lower()):
        if tok in _STOP:
            continue
        for suffix in ("ing", "ed", "es", "s"):  # crude stemming is enough for feature hashing
            if suffix == "s" and tok.endswith(("ss", "us", "is")):
                continue  # process, status, analysis
            if len(tok) > len(suffix) + 3 and tok.endswith(suffix):
                tok = tok[: -len(suffix)]
                break
        if len(tok) > 4 and tok.endswith("e"):  # release/released/releasing -> releas
            tok = tok[:-1]
        tokens.append(tok)
    return tokens


class HashEmbedder:
    def __init__(self, dim: int = 384):
        self.dim = dim

    def _bucket(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        value = int.from_bytes(digest, "little")
        return value % self.dim, (1.0 if (value >> 63) & 1 else -1.0)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vec = [0.0] * self.dim
            tokens = tokenize(text)
            features = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:], strict=False)]
            counts: dict[str, int] = {}
            for f in features:
                counts[f] = counts.get(f, 0) + 1
            for f, c in counts.items():
                idx, sign = self._bucket(f)
                vec[idx] += sign * (1.0 + math.log(c))
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            vectors.append([v / norm for v in vec])
        return vectors


class OpenAIEmbedder:
    def __init__(self, model: str, dim: int):
        from openai import OpenAI  # optional dependency

        self.dim = dim
        self.model = model
        self._client = OpenAI()

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 256):
            resp = self._client.embeddings.create(model=self.model, input=texts[i : i + 256], dimensions=self.dim)
            out.extend(d.embedding for d in resp.data)
        return out


class LocalEmbedder:
    def __init__(self, model: str, dim: int):
        from sentence_transformers import SentenceTransformer  # optional dependency

        self._model = SentenceTransformer(model)
        actual = self._model.get_sentence_embedding_dimension()
        if actual != dim:
            raise ValueError(f"{model} produces {actual}-dim vectors; set EMBEDDING_DIM={actual} and re-ingest.")
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._model.encode(texts, normalize_embeddings=True).tolist()


@lru_cache(maxsize=4)
def _cached(provider: str, dim: int, openai_model: str, local_model: str) -> Embedder:
    if provider == "hash":
        return HashEmbedder(dim)
    if provider == "openai":
        return OpenAIEmbedder(openai_model, dim)
    if provider == "local":
        return LocalEmbedder(local_model, dim)
    raise ValueError(f"Unknown EMBEDDING_PROVIDER {provider!r} (use hash, openai or local).")


def get_embedder(settings: Settings | None = None) -> Embedder:
    s = settings or get_settings()
    return _cached(s.embedding_provider, s.embedding_dim, s.openai_embedding_model, s.local_embedding_model)


def to_pgvector(vec: list[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in vec) + "]"
