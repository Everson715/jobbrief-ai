"""Top-N semantic embedding pre-ranking stage for SearchRuns (Issue #15)."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RunJob
from app.schemas.profile import StructuredCandidateProfile

_TOKEN_RE = re.compile(r"[a-z0-9+#.]{2,}")


class EmbeddingBackend(Protocol):
    """Provider-agnostic text embedding backend."""

    async def embed_texts(self, texts: list[str]) -> list[list[float]]: ...


class LocalHashEmbeddingBackend:
    """Deterministic, zero-dependency TF hash embedding backend for offline/local runs."""

    def __init__(self, *, dim: int = 256) -> None:
        self.dim = max(32, dim)

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = _TOKEN_RE.findall((text or "").lower())
        for tok in tokens:
            digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign

        # Add character trigrams for subword/morphology robustness (PT/EN)
        compact = " ".join(tokens)
        if len(compact) >= 3:
            for i in range(len(compact) - 2):
                tri = compact[i : i + 3]
                digest = hashlib.blake2b(tri.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += 0.35 * sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            vec = [v / norm for v in vec]
        return vec

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


class GeminiEmbeddingBackend:
    """Google Gemini text embedding backend using google-genai SDK."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-embedding-001",
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._client: object | None = None

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self._client is None:
            from google import genai

            self._client = genai.Client(api_key=self._api_key)
        resp = await self._client.aio.models.embed_content(  # type: ignore[attr-defined]
            model=self._model,
            contents=texts,
        )
        embeddings = getattr(resp, "embeddings", None) or []
        return [list(getattr(item, "values", []) or []) for item in embeddings]


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Compute cosine similarity in [-1.0, 1.0] between two vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return round(dot / (norm_a * norm_b), 6)


def build_profile_embedding_text(profile: StructuredCandidateProfile) -> str:
    """Serialize PII-free StructuredCandidateProfile into embedding text."""
    parts = [
        " ".join(profile.preferences.target_roles),
        profile.preferences.seniority,
        " ".join(profile.skills.core_skills),
        " ".join(profile.skills.secondary_skills),
        " ".join(profile.preferences.work_modes),
        " ".join(profile.preferences.domains_of_interest),
    ]
    return "\n".join(p for p in parts if p and p.strip())


def build_job_embedding_text(
    title: str,
    description_md: str,
    *,
    location_raw: str | None = None,
    remote_type: str = "unknown",
) -> str:
    """Serialize normalized job fields into embedding text."""
    parts = [
        title,
        location_raw or "",
        remote_type if remote_type != "unknown" else "",
        description_md[:4000],
    ]
    return "\n".join(p for p in parts if p and p.strip())


class EmbeddingJobCandidate(BaseModel):
    """Input job payload for semantic pre-ranking."""

    job_id: str
    title: str
    description_md: str
    location_raw: str | None = None
    remote_type: str = "unknown"


class RankedJobCandidate(BaseModel):
    """Ranked output with cosine score and Top-N LLM selection decision."""

    job_id: str
    embedding_score: float
    rank: int
    selected_for_llm: bool


class EmbeddingRanker:
    """Ranks collected jobs semantically against StructuredCandidateProfile (Top-N)."""

    def __init__(self, backend: EmbeddingBackend | None = None) -> None:
        self._backend: EmbeddingBackend = backend or LocalHashEmbeddingBackend()

    async def rank_jobs(
        self,
        profile: StructuredCandidateProfile,
        candidates: Sequence[EmbeddingJobCandidate],
        *,
        top_n: int = 40,
        min_score: float = 0.0,
    ) -> list[RankedJobCandidate]:
        if not candidates:
            return []

        profile_text = build_profile_embedding_text(profile)
        job_texts = [
            build_job_embedding_text(
                c.title,
                c.description_md,
                location_raw=c.location_raw,
                remote_type=c.remote_type,
            )
            for c in candidates
        ]
        vectors = await self._backend.embed_texts([profile_text, *job_texts])
        profile_vec = vectors[0]
        job_vecs = vectors[1:]

        scored: list[tuple[float, str]] = []
        for cand, vec in zip(candidates, job_vecs, strict=True):
            score = cosine_similarity(profile_vec, vec)
            scored.append((score, cand.job_id))

        scored.sort(key=lambda item: (-item[0], item[1]))

        ranked: list[RankedJobCandidate] = []
        for idx, (score, job_id) in enumerate(scored, start=1):
            selected = idx <= top_n and score >= min_score
            ranked.append(
                RankedJobCandidate(
                    job_id=job_id,
                    embedding_score=score,
                    rank=idx,
                    selected_for_llm=selected,
                )
            )
        return ranked

    async def persist_run_embedding_scores(
        self,
        session: AsyncSession,
        *,
        run_id: str,
        ranked: Sequence[RankedJobCandidate],
    ) -> int:
        """Persist embedding_score (and filtered_out_embedding outcome) into run_jobs."""
        by_job_id = {r.job_id: r for r in ranked}
        if not by_job_id:
            return 0

        rows = (
            await session.scalars(
                select(RunJob).where(
                    RunJob.run_id == run_id,
                    RunJob.job_id.in_(list(by_job_id.keys())),
                )
            )
        ).all()

        updated = 0
        for row in rows:
            item = by_job_id.get(row.job_id)
            if item is None:
                continue
            row.embedding_score = item.embedding_score
            if not item.selected_for_llm and row.outcome == "new":
                row.outcome = "filtered_out_embedding"
            updated += 1

        await session.flush()
        return updated
