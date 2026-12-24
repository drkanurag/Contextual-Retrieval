"""Model-agnostic embedding provider interfaces and implementations."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Protocol

import httpx
import numpy as np

from app.config.settings import Settings, get_settings
from app.core.exceptions import ExternalProviderError, ValidationAppError

_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-./]*")


class EmbeddingProvider(Protocol):
    model_name: str
    dimension: int

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, query: str) -> list[float]: ...


class ContextualEmbeddingProvider(Protocol):
    """Separate interface for native document-level contextualized embeddings (e.g., Voyage Context)."""

    model_name: str
    dimension: int

    def embed_document_chunks(self, ordered_chunks: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, query: str) -> list[float]: ...


def l2_normalize(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12 or not math.isfinite(norm):
        return vec
    return vec / norm


def validate_vectors(vectors: list[list[float]], expected_dim: int) -> list[list[float]]:
    for idx, vec in enumerate(vectors):
        if len(vec) != expected_dim:
            raise ValidationAppError(
                f"Embedding dimension mismatch at index {idx}: expected {expected_dim}, got {len(vec)}.",
                code="embedding_dim_mismatch",
            )
        if any(not math.isfinite(x) for x in vec):
            raise ValidationAppError(
                f"Non-finite embedding value at index {idx}.",
                code="embedding_invalid_value",
            )
    return vectors


class LocalHashedEmbeddingProvider:
    """Deterministic zero-API local embedding provider using signed feature hashing.

    Combines exact identifier/word tokens, word bigrams, and character 3-5 n-grams
    with sublinear TF weighting and L2 normalization. Ideal for reproducible local
    dev, CI, and structural ablation testing. NOT a substitute for neural dense
    embeddings (e.g., BGE-M3 or Voyage Context) on deep paraphrase benchmarks.
    """

    def __init__(self, model_name: str = "local-hashed-ngram-v1", dimension: int = 384) -> None:
        self.model_name = model_name
        self.dimension = dimension

    def _hash_feature(self, feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(digest, "little", signed=False)
        idx = val % self.dimension
        sign = 1.0 if (val & (1 << 63)) == 0 else -1.0
        return idx, sign

    def _embed_single(self, text: str) -> list[float]:
        vec = np.zeros(self.dimension, dtype=np.float32)
        raw_tokens = _TOKEN_RE.findall(text)
        if not raw_tokens:
            return vec.tolist()

        # Exact tokens (preserving case/IDs slightly higher) + lowercased unigrams
        counts: dict[str, float] = {}
        lower_tokens: list[str] = []
        for tok in raw_tokens:
            low = tok.lower()
            lower_tokens.append(low)
            counts[f"w:{low}"] = counts.get(f"w:{low}", 0.0) + 1.0
            if any(ch.isdigit() for ch in tok) or ("-" in tok) or ("_" in tok):
                # Boost technical codes, equipment IDs, ticket numbers
                counts[f"id:{low}"] = counts.get(f"id:{low}", 0.0) + 1.8

        # Bigrams capture local phrase meaning
        for i in range(len(lower_tokens) - 1):
            bg = f"b:{lower_tokens[i]}_{lower_tokens[i + 1]}"
            counts[bg] = counts.get(bg, 0.0) + 0.7

        # Character 4-grams provide morphological / typo robustness
        for low in lower_tokens[:256]:
            if len(low) >= 4:
                padded = f"<{low}>"
                for i in range(len(padded) - 3):
                    cg = f"c:{padded[i : i + 4]}"
                    counts[cg] = counts.get(cg, 0.0) + 0.25

        for feat, tf in counts.items():
            idx, sign = self._hash_feature(feat)
            vec[idx] += sign * (1.0 + math.log(max(tf, 1e-6)))

        vec = l2_normalize(vec)
        return [round(float(x), 6) for x in vec]

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]:
        vectors = [self._embed_single(doc) for doc in documents]
        return validate_vectors(vectors, self.dimension)

    def embed_query(self, query: str) -> list[float]:
        return self.embed_documents([query])[0]


class OpenAICompatibleEmbeddingProvider:
    """Optional cloud/self-hosted OpenAI-compatible `/embeddings` provider."""

    def __init__(self, settings: Settings) -> None:
        self.model_name = settings.embedding_model_name
        self.dimension = settings.embedding_dimension
        self.api_key = settings.openai_api_key
        self.base_url = settings.openai_base_url.rstrip("/")

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]:
        if not documents:
            return []
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {"model": self.model_name, "input": list(documents)}
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(f"{self.base_url}/embeddings", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            raise ExternalProviderError(f"Embedding provider request failed: {exc}") from exc
        vectors = [item["embedding"] for item in sorted(data["data"], key=lambda x: x["index"])]
        if vectors:
            self.dimension = len(vectors[0])
        return validate_vectors(vectors, self.dimension)

    def embed_query(self, query: str) -> list[float]:
        return self.embed_documents([query])[0]


class SentenceTransformersProvider:
    """Optional self-hosted BGE-M3 / SentenceTransformers provider (requires `neural` extra)."""

    def __init__(self, settings: Settings) -> None:
        from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]

        self.model_name = settings.embedding_model_name
        self._model = SentenceTransformer(self.model_name)
        self.dimension = int(self._model.get_sentence_embedding_dimension())

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]:
        if not documents:
            return []
        arr = self._model.encode(list(documents), normalize_embeddings=True, show_progress_bar=False)
        vectors = [row.tolist() for row in np.asarray(arr, dtype=np.float32)]
        return validate_vectors(vectors, self.dimension)

    def embed_query(self, query: str) -> list[float]:
        return self.embed_documents([query])[0]


class VoyageContextualEmbeddingAdapter:
    """Adapter for Voyage native contextualized chunk embeddings (`voyage-context-3/4` API)."""

    def __init__(self, settings: Settings) -> None:
        self.model_name = settings.embedding_model_name
        self.dimension = settings.embedding_dimension
        self.api_key = settings.voyage_api_key

    def embed_document_chunks(self, ordered_chunks: Sequence[str]) -> list[list[float]]:
        if not ordered_chunks:
            return []
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {"inputs": [list(ordered_chunks)], "model": self.model_name, "input_type": "document"}
        try:
            with httpx.Client(timeout=45.0) as client:
                resp = client.post("https://api.voyageai.com/v1/contextualizedembeddings", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            raise ExternalProviderError(f"Voyage contextual embedding call failed: {exc}") from exc
        doc_embeddings = data["data"][0]["data"]
        vectors = [item["embedding"] for item in sorted(doc_embeddings, key=lambda x: x["index"])]
        if vectors:
            self.dimension = len(vectors[0])
        return validate_vectors(vectors, self.dimension)

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]:
        return self.embed_document_chunks(documents)

    def embed_query(self, query: str) -> list[float]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {"inputs": [[query]], "model": self.model_name, "input_type": "query"}
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post("https://api.voyageai.com/v1/contextualizedembeddings", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            raise ExternalProviderError(f"Voyage query embedding call failed: {exc}") from exc
        vec = data["data"][0]["data"][0]["embedding"]
        self.dimension = len(vec)
        return validate_vectors([vec], self.dimension)[0]


_provider_cache: EmbeddingProvider | None = None


def get_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    global _provider_cache
    if _provider_cache is not None:
        return _provider_cache
    cfg = settings or get_settings()
    if cfg.embedding_provider == "voyage" and cfg.voyage_api_key:
        _provider_cache = VoyageContextualEmbeddingAdapter(cfg)
    elif cfg.embedding_provider == "openai_compatible" and cfg.openai_api_key:
        _provider_cache = OpenAICompatibleEmbeddingProvider(cfg)
    elif cfg.embedding_provider == "sentence_transformers":
        _provider_cache = SentenceTransformersProvider(cfg)
    else:
        _provider_cache = LocalHashedEmbeddingProvider(
            model_name=cfg.embedding_model_name,
            dimension=cfg.embedding_dimension,
        )
    return _provider_cache


def reset_embedding_provider() -> None:
    global _provider_cache
    _provider_cache = None
