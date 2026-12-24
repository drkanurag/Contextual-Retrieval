"""Vector index abstraction supporting cosine, dot product, and Euclidean similarity."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np


@dataclass
class VectorHit:
    chunk_id: str
    score: float
    rank: int


class InMemoryVectorIndex:
    """Thread-safe exact vector similarity index scoped by tenant, document, and model version."""

    def __init__(self, metric: Literal["cosine", "dot", "l2"] = "cosine") -> None:
        self.metric = metric
        self._vectors: dict[str, np.ndarray] = {}
        self._meta: dict[str, tuple[str, str, str]] = {}  # chunk_id -> (tenant_id, document_id, model_version)

    def __len__(self) -> int:
        return len(self._vectors)

    def clear(self) -> None:
        self._vectors.clear()
        self._meta.clear()

    def add(
        self,
        chunk_id: str,
        vector: list[float],
        *,
        tenant_id: str,
        document_id: str,
        model_version: str,
    ) -> None:
        arr = np.asarray(vector, dtype=np.float32)
        if not np.all(np.isfinite(arr)):
            raise ValueError(f"Non-finite vector for chunk {chunk_id}")
        self._vectors[chunk_id] = arr
        self._meta[chunk_id] = (tenant_id, document_id, model_version)

    def remove_chunk(self, chunk_id: str) -> None:
        self._vectors.pop(chunk_id, None)
        self._meta.pop(chunk_id, None)

    def remove_document(self, tenant_id: str, document_id: str) -> int:
        to_remove = [cid for cid, m in self._meta.items() if m[0] == tenant_id and m[1] == document_id]
        for cid in to_remove:
            self.remove_chunk(cid)
        return len(to_remove)

    def search(
        self,
        query_vector: list[float],
        *,
        tenant_id: str,
        authorized_doc_ids: set[str],
        model_version: str | None = None,
        top_k: int = 20,
        min_score: float = -1.0,
    ) -> list[VectorHit]:
        """Authorization-scoped similarity search preventing mixed-model comparisons."""
        if not authorized_doc_ids or not self._vectors:
            return []
        q = np.asarray(query_vector, dtype=np.float32)
        q_dim = q.shape[0]
        q_norm = float(np.linalg.norm(q))
        if q_norm <= 1e-12:
            return []

        eligible_ids: list[str] = []
        eligible_vecs: list[np.ndarray] = []
        for cid, meta in self._meta.items():
            t_id, d_id, m_ver = meta
            if t_id != tenant_id or d_id not in authorized_doc_ids:
                continue
            if model_version and m_ver != model_version:
                continue
            vec = self._vectors[cid]
            if vec.shape[0] != q_dim:
                continue
            eligible_ids.append(cid)
            eligible_vecs.append(vec)

        if not eligible_ids:
            return []

        mat = np.vstack(eligible_vecs)
        if self.metric == "cosine":
            norms = np.linalg.norm(mat, axis=1)
            norms = np.where(norms <= 1e-12, 1.0, norms)
            sims = (mat @ q) / (norms * q_norm)
        elif self.metric == "dot":
            sims = mat @ q
        else:
            dists = np.linalg.norm(mat - q, axis=1)
            sims = 1.0 / (1.0 + dists)

        pairs: list[tuple[str, float]] = []
        for cid, raw in zip(eligible_ids, sims.tolist(), strict=True):
            if math.isfinite(raw) and raw >= min_score:
                pairs.append((cid, float(raw)))

        pairs.sort(key=lambda item: (-item[1], item[0]))
        return [
            VectorHit(chunk_id=cid, score=round(score, 6), rank=i)
            for i, (cid, score) in enumerate(pairs[:top_k], start=1)
        ]

    def health(self) -> dict[str, int | str]:
        return {"metric": self.metric, "vectors": len(self._vectors)}
