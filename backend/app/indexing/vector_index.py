"""Thread-safe vector index with pre-normalized cached NumPy matrices."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from typing import Literal

import numpy as np


@dataclass
class VectorHit:
    chunk_id: str
    score: float
    rank: int


class InMemoryVectorIndex:
    """Thread-safe exact vector similarity index with lazy cached matrices per model version."""

    def __init__(self, metric: Literal["cosine", "dot", "l2"] = "cosine") -> None:
        self.metric = metric
        self._lock = threading.RLock()
        self._vectors: dict[str, np.ndarray] = {}
        self._meta: dict[str, tuple[str, str, str]] = {}  # chunk_id -> (tenant_id, document_id, model_version)
        self._dirty = True
        self._cached_ids: list[str] = []
        self._cached_matrix: np.ndarray | None = None
        self._cached_meta: list[tuple[str, str, str]] = []

    def __len__(self) -> int:
        with self._lock:
            return len(self._vectors)

    def clear(self) -> None:
        with self._lock:
            self._vectors.clear()
            self._meta.clear()
            self._cached_ids = []
            self._cached_matrix = None
            self._cached_meta = []
            self._dirty = True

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
        if self.metric == "cosine":
            norm = float(np.linalg.norm(arr))
            if norm > 1e-12:
                arr = arr / norm
        with self._lock:
            self._vectors[chunk_id] = arr
            self._meta[chunk_id] = (tenant_id, document_id, model_version)
            self._dirty = True

    def remove_chunk(self, chunk_id: str) -> None:
        with self._lock:
            if self._vectors.pop(chunk_id, None) is not None:
                self._meta.pop(chunk_id, None)
                self._dirty = True

    def remove_document(self, tenant_id: str, document_id: str) -> int:
        with self._lock:
            to_remove = [cid for cid, m in self._meta.items() if m[0] == tenant_id and m[1] == document_id]
            for cid in to_remove:
                self._vectors.pop(cid, None)
                self._meta.pop(cid, None)
            if to_remove:
                self._dirty = True
            return len(to_remove)

    def _rebuild_snapshot_unlocked(self) -> None:
        if not self._dirty:
            return
        if not self._vectors:
            self._cached_ids = []
            self._cached_matrix = None
            self._cached_meta = []
            self._dirty = False
            return
        ids = list(self._vectors.keys())
        self._cached_ids = ids
        self._cached_meta = [self._meta[cid] for cid in ids]
        # Stack only if all share identical dimension; otherwise skip cache
        dims = {self._vectors[cid].shape[0] for cid in ids}
        if len(dims) == 1:
            self._cached_matrix = np.vstack([self._vectors[cid] for cid in ids])
        else:
            self._cached_matrix = None
        self._dirty = False

    def search(
        self,
        query_vector: list[float],
        *,
        tenant_id: str,
        authorized_doc_ids: set[str],
        model_version: str | None = None,
        top_k: int = 20,
        min_score: float = 0.01,
    ) -> list[VectorHit]:
        """Authorization-scoped similarity search over immutable snapshots."""
        if not authorized_doc_ids:
            return []
        q = np.asarray(query_vector, dtype=np.float32)
        q_dim = q.shape[0]
        q_norm = float(np.linalg.norm(q))
        if q_norm <= 1e-12 or not math.isfinite(q_norm):
            return []
        if self.metric == "cosine":
            q = q / q_norm

        with self._lock:
            self._rebuild_snapshot_unlocked()
            mat = self._cached_matrix
            ids = self._cached_ids
            metas = self._cached_meta

        if mat is None or mat.shape[1] != q_dim:
            return []

        mask = np.fromiter(
            (
                (t_id == tenant_id and d_id in authorized_doc_ids and (not model_version or m_ver == model_version))
                for t_id, d_id, m_ver in metas
            ),
            dtype=bool,
            count=len(metas),
        )
        if not np.any(mask):
            return []

        elig_indices = np.flatnonzero(mask)
        sub_mat = mat[elig_indices]
        if self.metric in ("cosine", "dot"):
            sims = sub_mat @ q
        else:
            dists = np.linalg.norm(sub_mat - q, axis=1)
            sims = 1.0 / (1.0 + dists)

        pairs: list[tuple[str, float]] = []
        for idx, raw in zip(elig_indices.tolist(), sims.tolist(), strict=True):
            if math.isfinite(raw) and raw >= min_score:
                pairs.append((ids[idx], float(raw)))

        pairs.sort(key=lambda item: (-item[1], item[0]))
        return [
            VectorHit(chunk_id=cid, score=round(score, 6), rank=i)
            for i, (cid, score) in enumerate(pairs[:top_k], start=1)
        ]

    def health(self) -> dict[str, int | str]:
        with self._lock:
            return {"metric": self.metric, "vectors": len(self._vectors)}
