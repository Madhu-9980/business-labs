from __future__ import annotations

import hashlib
import math
import re
import numpy as np

from app.config import settings

EMBEDDING_DIM = 384


def _local_hashed_embedding(text: str, dim: int = EMBEDDING_DIM) -> np.ndarray:
    """Deterministic local hybrid word + char-trigram embedding (zero external dependencies)."""
    vec = np.zeros(dim, dtype=np.float32)
    clean = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    words = clean.split()
    for w in words:
        h = int(hashlib.blake2b(w.encode("utf-8"), digest_size=8).hexdigest(), 16)
        idx = h % dim
        sign = 1.0 if ((h >> 17) & 1) == 0 else -1.0
        vec[idx] += sign * 1.5
        if len(w) >= 3:
            for i in range(len(w) - 2):
                tri = w[i : i + 3]
                th = int(hashlib.blake2b(tri.encode("utf-8"), digest_size=8).hexdigest(), 16)
                t_idx = th % dim
                t_sign = 1.0 if ((th >> 13) & 1) == 0 else -1.0
                vec[t_idx] += t_sign * 0.45

    norm = float(np.linalg.norm(vec))
    if norm > 1e-9:
        vec /= norm
    return vec


async def embed_text(text: str) -> bytes:
    """Return float32 embedding bytes (OpenAI if configured, else deterministic local vector)."""
    if settings.openai_api_key:
        try:
            import httpx

            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/embeddings",
                    headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                    json={"model": "text-embedding-3-small", "input": text[:8000]},
                )
                if resp.status_code == 200:
                    arr = np.array(resp.json()["data"][0]["embedding"], dtype=np.float32)
                    norm = float(np.linalg.norm(arr))
                    if norm > 1e-9:
                        arr /= norm
                    return arr.tobytes()
        except Exception:
            pass

    return _local_hashed_embedding(text).tobytes()


def cosine_similarity(blob_a: bytes | None, blob_b: bytes | None) -> float:
    if not blob_a or not blob_b or len(blob_a) != len(blob_b):
        return 0.0
    a = np.frombuffer(blob_a, dtype=np.float32)
    b = np.frombuffer(blob_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom <= 1e-9 or math.isnan(denom):
        return 0.0
    return max(0.0, float(np.dot(a, b) / denom))
