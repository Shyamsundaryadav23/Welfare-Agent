"""Local embedding backends.

* hashing (default): deterministic signed feature hashing of word unigrams. Works fully offline with no model download,
  but it is LEXICAL (shared words), not semantic. With only 384 buckets, hash collisions create noise (out-of-domain queries
  score ~0.2), so retrieval additionally applies an exact-term overlap gate for lexical embedders (see store.retrieve).
  Unigrams only: adding bigrams measurably hurt recall (recall@5 0.43 vs 0.73 on the real catalogue text).
* sentence-transformers: neural embeddings (needs the optional dependency and a one-time model download).
* ollama: embeddings from a local Ollama embedding model (must produce `embedding_dim` dimensions).
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from typing import Protocol

from app.core.config import Settings

_STOP = frozenset(("a an and are as at be by for from has have in is it its of on or that the this to was were will with i my me we our you your "
                   "what which who whom how when where why does do did can could should would any there much many about").split())
_TOKEN = re.compile(r"[\w₹%]+", re.UNICODE)


class EmbeddingUnavailable(Exception):
    pass


class Embedder(Protocol):
    name: str
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.casefold()) if t not in _STOP and len(t) > 0]


class HashingEmbedder:
    lexical = True  # similarity comes from shared words only; retrieval adds an exact-term gate

    def __init__(self, dim: int = 384):
        self.dim = dim
        self.name = f"hashing-v2-{dim}"

    def _vec(self, text: str) -> list[float]:
        feats = Counter(tokenize(text))
        v = [0.0] * self.dim
        for feat, tf in feats.items():
            h = hashlib.md5(feat.encode("utf-8")).digest()
            idx = int.from_bytes(h[:4], "big") % self.dim
            sign = 1.0 if h[4] & 1 else -1.0
            v[idx] += sign * (1.0 + math.log(tf))
        norm = math.sqrt(sum(x * x for x in v))
        return [x / norm for x in v] if norm else v

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]


class SentenceTransformerEmbedder:
    def __init__(self, model: str, dim: int):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as e:
            raise EmbeddingUnavailable("sentence-transformers is not installed (pip install '.[embeddings]')") from e
        try:
            self._m = SentenceTransformer(model)
        except Exception as e:  # download/offline failures
            raise EmbeddingUnavailable(f"could not load embedding model '{model}': {type(e).__name__}") from e
        self.name, self.dim = f"st:{model}", dim
        if self._m.get_sentence_embedding_dimension() != dim:
            raise EmbeddingUnavailable(f"model produces {self._m.get_sentence_embedding_dimension()} dims, expected {dim}")

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [list(map(float, v)) for v in self._m.encode(texts, normalize_embeddings=True)]


class OllamaEmbedder:
    def __init__(self, client, model: str, dim: int):
        self._c, self.name, self.dim, self._model = client, f"ollama:{model}", dim, model

    def embed(self, texts: list[str]) -> list[list[float]]:
        from app.agents.llm import LLMInvalidOutput, LLMUnavailable
        try:
            vecs = self._c.embed(self._model, texts)
        except (LLMUnavailable, LLMInvalidOutput) as e:
            raise EmbeddingUnavailable(str(e)) from e
        if any(len(v) != self.dim for v in vecs):
            raise EmbeddingUnavailable(f"Ollama model '{self._model}' does not produce {self.dim}-dimensional vectors")
        return vecs


def get_embedder(settings: Settings) -> Embedder:
    b = settings.embedding_backend
    if b == "hashing":
        return HashingEmbedder(settings.embedding_dim)
    if b == "sentence-transformers":
        return SentenceTransformerEmbedder(settings.embedding_model, settings.embedding_dim)
    if b == "ollama":
        from app.agents.llm import OllamaClient
        return OllamaEmbedder(OllamaClient(settings.ollama_base_url, settings.ollama_embedding_model,
                                           settings.ollama_timeout_seconds), settings.ollama_embedding_model, settings.embedding_dim)
    raise EmbeddingUnavailable(f"unknown EMBEDDING_BACKEND '{b}'")


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0
