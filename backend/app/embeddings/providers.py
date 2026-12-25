"""Model-agnostic embedding provider interfaces with strict, honest provider selection."""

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
from app.core.resilience import get_circuit_breaker

_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_\-./]*")


class EmbeddingProvider(Protocol):
    provider_name: str
    model_name: str
    dimension: int

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, query: str) -> list[float]: ...


class ContextualEmbeddingProvider(Protocol):
    """Separate interface for native document-level contextualized embeddings (e.g., Voyage Context)."""

    provider_name: str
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

    Combines exact identifier/word tokens, word bigrams, and character 4-grams
    with sublinear TF weighting and L2 normalization. Suitable for reproducible
    local dev and CI — NOT a semantic substitute for neural embeddings.
    """

    provider_name = "local_hashed"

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

        counts: dict[str, float] = {}
        lower_tokens: list[str] = []
        for tok in raw_tokens:
            low = tok.lower()
            lower_tokens.append(low)
            counts[f"w:{low}"] = counts.get(f"w:{low}", 0.0) + 1.0
            if any(ch.isdigit() for ch in tok) or ("-" in tok) or ("_" in tok):
                counts[f"id:{low}"] = counts.get(f"id:{low}", 0.0) + 1.8

        for i in range(len(lower_tokens) - 1):
            bg = f"b:{lower_tokens[i]}_{lower_tokens[i + 1]}"
            counts[bg] = counts.get(bg, 0.0) + 0.7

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
    """OpenAI-compatible `/embeddings` provider."""

    provider_name = "openai_compatible"

    def __init__(self, settings: Settings) -> None:
        if not settings.openai_api_key:
            raise ExternalProviderError("OPENAI_API_KEY is required for openai_compatible embeddings.")
        self.model_name = settings.embedding_model_name
        self.dimension = settings.embedding_dimension
        self.api_key = settings.openai_api_key
        self.base_url = settings.openai_base_url.rstrip("/")

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]:
        if not documents:
            return []
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {"model": self.model_name, "input": list(documents)}
        breaker = get_circuit_breaker(f"emb:{self.provider_name}:{self.model_name}")
        token = breaker.before_call()
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(f"{self.base_url}/embeddings", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            vectors = [item["embedding"] for item in sorted(data["data"], key=lambda x: x["index"])]
            validated = validate_vectors(vectors, self.dimension)
        except Exception as exc:
            breaker.record_failure(token)
            raise ExternalProviderError(f"OpenAI-compatible embedding call failed: {type(exc).__name__}") from exc
        breaker.record_success(token)
        return validated

    def embed_query(self, query: str) -> list[float]:
        return self.embed_documents([query])[0]


class JinaEmbeddingProvider:
    """Jina Embeddings API adapter (`https://api.jina.ai/v1/embeddings`)."""

    provider_name = "jina"

    def __init__(self, settings: Settings) -> None:
        if not settings.jina_api_key:
            raise ExternalProviderError("JINA_API_KEY is required for jina embeddings.")
        self.model_name = settings.embedding_model_name or "jina-embeddings-v3"
        self.dimension = settings.embedding_dimension
        self.api_key = settings.jina_api_key

    def _call(self, texts: Sequence[str], task: str) -> list[list[float]]:
        if not texts:
            return []
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.model_name,
            "task": task,
            "dimensions": self.dimension,
            "input": list(texts),
        }
        breaker = get_circuit_breaker(f"emb:{self.provider_name}:{self.model_name}")
        token = breaker.before_call()
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post("https://api.jina.ai/v1/embeddings", headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
            vectors = [item["embedding"] for item in sorted(data["data"], key=lambda x: x["index"])]
            validated = validate_vectors(vectors, self.dimension)
        except Exception as exc:
            breaker.record_failure(token)
            raise ExternalProviderError(f"Jina embedding call failed: {type(exc).__name__}") from exc
        breaker.record_success(token)
        return validated

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]:
        return self._call(documents, task="retrieval.passage")

    def embed_query(self, query: str) -> list[float]:
        return self._call([query], task="retrieval.query")[0]


class SentenceTransformersProvider:
    """Self-hosted BGE-M3 / SentenceTransformers provider (requires `neural` extra)."""

    provider_name = "sentence_transformers"

    def __init__(self, settings: Settings) -> None:
        try:
            from sentence_transformers import SentenceTransformer  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ExternalProviderError(
                "sentence-transformers package is not installed. Install with `pip install '.[neural]'`."
            ) from exc

        self.model_name = settings.embedding_model_name
        self._model = SentenceTransformer(self.model_name)
        detected = int(self._model.get_sentence_embedding_dimension())
        if settings.embedding_dimension and detected != settings.embedding_dimension:
            raise ValidationAppError(
                f"Configured EMBEDDING_DIMENSION ({settings.embedding_dimension}) does not match "
                f"model '{self.model_name}' dimension ({detected})."
            )
        self.dimension = detected

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]:
        if not documents:
            return []
        arr = self._model.encode(list(documents), normalize_embeddings=True, show_progress_bar=False)
        vectors = [row.tolist() for row in np.asarray(arr, dtype=np.float32)]
        return validate_vectors(vectors, self.dimension)

    def embed_query(self, query: str) -> list[float]:
        return self.embed_documents([query])[0]


class VoyageContextualEmbeddingAdapter:
    """Voyage native document-level contextualized chunk embeddings adapter."""

    provider_name = "voyage"

    def __init__(self, settings: Settings) -> None:
        if not settings.voyage_api_key:
            raise ExternalProviderError("VOYAGE_API_KEY is required for voyage contextual embeddings.")
        self.model_name = settings.embedding_model_name
        self.dimension = settings.embedding_dimension
        self.api_key = settings.voyage_api_key

    def embed_document_chunks(self, ordered_chunks: Sequence[str]) -> list[list[float]]:
        if not ordered_chunks:
            return []
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {"inputs": [list(ordered_chunks)], "model": self.model_name, "input_type": "document"}
        breaker = get_circuit_breaker(f"emb:{self.provider_name}:{self.model_name}")
        token = breaker.before_call()
        try:
            with httpx.Client(timeout=45.0) as client:
                resp = client.post(
                    "https://api.voyageai.com/v1/contextualizedembeddings", headers=headers, json=payload
                )
                resp.raise_for_status()
                data = resp.json()
            doc_embeddings = data["data"][0]["data"]
            vectors = [item["embedding"] for item in sorted(doc_embeddings, key=lambda x: x["index"])]
            validated = validate_vectors(vectors, self.dimension)
        except Exception as exc:
            breaker.record_failure(token)
            raise ExternalProviderError(f"Voyage contextual embedding call failed: {type(exc).__name__}") from exc
        breaker.record_success(token)
        return validated

    def embed_documents(self, documents: Sequence[str]) -> list[list[float]]:
        return self.embed_document_chunks(documents)

    def embed_query(self, query: str) -> list[float]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {"inputs": [[query]], "model": self.model_name, "input_type": "query"}
        breaker = get_circuit_breaker(f"emb:{self.provider_name}:{self.model_name}")
        token = breaker.before_call()
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    "https://api.voyageai.com/v1/contextualizedembeddings", headers=headers, json=payload
                )
                resp.raise_for_status()
                data = resp.json()
            vec = data["data"][0]["data"][0]["embedding"]
            validated = validate_vectors([vec], self.dimension)[0]
        except Exception as exc:
            breaker.record_failure(token)
            raise ExternalProviderError(f"Voyage query embedding call failed: {type(exc).__name__}") from exc
        breaker.record_success(token)
        return validated


SUPPORTED_EMBEDDING_PROVIDERS = {
    "local_hashed": {"neural": False, "native_contextual": False},
    "sentence_transformers": {"neural": True, "native_contextual": False},
    "voyage": {"neural": True, "native_contextual": True},
    "jina": {"neural": True, "native_contextual": False},
    "openai_compatible": {"neural": True, "native_contextual": False},
}

_provider_cache: EmbeddingProvider | None = None


def get_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    """Strictly instantiate the configured embedding provider — never silently fall through."""
    global _provider_cache
    if _provider_cache is not None:
        return _provider_cache
    cfg = settings or get_settings()
    choice = cfg.embedding_provider
    if choice == "voyage":
        _provider_cache = VoyageContextualEmbeddingAdapter(cfg)
    elif choice == "jina":
        _provider_cache = JinaEmbeddingProvider(cfg)
    elif choice == "openai_compatible":
        _provider_cache = OpenAICompatibleEmbeddingProvider(cfg)
    elif choice == "sentence_transformers":
        _provider_cache = SentenceTransformersProvider(cfg)
    elif choice == "local_hashed":
        _provider_cache = LocalHashedEmbeddingProvider(
            model_name=cfg.embedding_model_name,
            dimension=cfg.embedding_dimension,
        )
    else:
        raise ExternalProviderError(f"Unsupported embedding_provider: {choice!r}")
    return _provider_cache


def reset_embedding_provider() -> None:
    global _provider_cache
    _provider_cache = None
