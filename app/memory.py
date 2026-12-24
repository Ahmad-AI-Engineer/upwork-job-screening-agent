"""Lookup of similar past jobs in Hive Mind, and the format jobs are saved in.

Hive Mind is a personal memory bank. Every job is saved with the "upwork-job"
tag, and searches are restricted to that tag, so the agent never sees the
account owner's other memories and their assistants are not mixed with jobs.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Protocol

from app.hivemind import hivemind_session
from app.models import Job, PastJob

logger = logging.getLogger("memory")

JOB_TAG = "upwork-job"
DOCUMENT_PREFIX = "upwork-job-"
RECALL_MAX_TOKENS = 2000


class Memory(Protocol):
    def find_similar(self, job: Job, limit: int = 3) -> list[PastJob]: ...


def retain_arguments(job: PastJob) -> dict[str, Any]:
    """Arguments for Hive Mind's retain tool. The document_id makes re-saving a job an update."""
    content = (
        f"Upwork job {job.job_id} was {job.decision} by Axiom World.\n"
        f"Title: {job.title}\n"
        f"Reason: {job.reason}\n"
        f"Description: {job.description}"
    )
    return {
        "content": content,
        "context": "Upwork job screening decision",
        "document_id": f"{DOCUMENT_PREFIX}{job.job_id}",
        "tags": [JOB_TAG, f"decision:{job.decision}"],
        "metadata": {
            "job_id": job.job_id,
            "decision": job.decision,
            "title": job.title,
            "reason": job.reason,
        },
    }


def recall_arguments(job: Job) -> dict[str, Any]:
    return {
        "query": f"{job.title}\n{job.description}",
        "tags": [JOB_TAG],
        "tags_match": "all_strict",  # only tagged job memories, nothing else in the bank
        "max_tokens": RECALL_MAX_TOKENS,
    }


def parse_recall(payload: dict[str, Any], limit: int) -> list[PastJob]:
    """Group recalled facts by job, keeping Hive Mind's ranking order."""
    jobs: dict[str, dict[str, Any]] = {}
    for result in payload.get("results") or []:
        metadata = result.get("metadata") or {}
        document_id = result.get("document_id") or ""
        job_id = metadata.get("job_id") or document_id.removeprefix(DOCUMENT_PREFIX)
        if not job_id:
            continue
        entry = jobs.setdefault(job_id, {"metadata": metadata, "facts": []})
        if result.get("text"):
            entry["facts"].append(result["text"])

    similar = []
    for job_id, entry in list(jobs.items())[:limit]:
        metadata, facts = entry["metadata"], entry["facts"]
        decision = metadata.get("decision")
        similar.append(
            PastJob(
                job_id=job_id,
                title=metadata.get("title") or (facts[0] if facts else ""),
                description=" ".join(facts),
                decision=decision if decision in ("accepted", "rejected") else "rejected",
                reason=metadata.get("reason", ""),
            )
        )
    return similar


def tool_payload(result: Any) -> dict[str, Any]:
    if getattr(result, "is_error", False):
        text = result.content[0].text if result.content else "unknown error"
        raise RuntimeError(f"Hive Mind error: {text}")
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


class HivemindMemory:
    def find_similar(self, job: Job, limit: int = 3) -> list[PastJob]:
        # Called from FastAPI's worker thread, which has no running event loop.
        return asyncio.run(self._find_similar(job, limit))

    async def _find_similar(self, job: Job, limit: int) -> list[PastJob]:
        async with hivemind_session() as session:
            result = await session.call_tool("recall", recall_arguments(job))
        return parse_recall(tool_payload(result), limit)


class PostgresMemory:
    """The standby memory: the same past rejections, read from Postgres.

    Hive Mind is the agent's memory; this is a copy of what was loaded into it, kept
    in the database the review table already uses. It answers only when Hive Mind
    cannot, and it searches the same set of jobs -- `loaded_to_hivemind` -- so a
    fallback lookup sees what a normal one would have.

    The ranking is Postgres' own full-text search over the title and description,
    which is cruder than Hive Mind's. That is the point: a rough answer from the
    right 11,198 jobs beats deciding with nothing.
    """

    def __init__(self, dsn: str, timeout: float = 10.0):
        self._dsn = dsn
        self._timeout = timeout

    SEARCH = """
        WITH q AS (
            SELECT replace(plainto_tsquery('english', %(query)s)::text, '&', '|')::tsquery AS tsq
        )
        SELECT j.job_id, j.title, j.description, c.reason
        FROM rejected_jobs j
        JOIN classifications c USING (job_id), q
        WHERE j.loaded_to_hivemind
          AND to_tsvector('english', j.title || ' ' || j.description) @@ q.tsq
        ORDER BY ts_rank(
            to_tsvector('english', j.title || ' ' || j.description), q.tsq
        ) DESC
        LIMIT %(limit)s
    """

    def find_similar(self, job: Job, limit: int = 3) -> list[PastJob]:
        import psycopg  # imported here so the agent runs without psycopg installed

        query = f"{job.title} {job.description}".strip()
        if not query:
            return []

        with psycopg.connect(self._dsn, connect_timeout=self._timeout) as conn:
            with conn.cursor() as cur:
                cur.execute(self.SEARCH, {"query": query, "limit": limit})
                rows = cur.fetchall()

        return [
            PastJob(job_id=job_id, title=title, description=description or "",
                    decision="rejected", reason=reason or "")
            for job_id, title, description, reason in rows
        ]


class FallbackMemory:
    """Hive Mind, with the standby behind it.

    Every lookup tries Hive Mind first, so recovery needs no switching logic: the
    moment it answers again, it is being used again.

    A fallback lookup is logged at ERROR, not INFO. Running on the standby is not a
    normal state -- the agent is reasoning from a rougher search and nobody would
    otherwise notice, because the jobs keep being judged either way.
    """

    def __init__(self, primary: Memory, standby: Memory | None):
        self._primary = primary
        self._standby = standby

    def find_similar(self, job: Job, limit: int = 3) -> list[PastJob]:
        try:
            return list(self._primary.find_similar(job, limit))
        except Exception as exc:
            if self._standby is None:
                raise

            logger.error(
                "Hive Mind unreachable (%s); job %s is being judged from the Postgres "
                "standby, which ranks more crudely", exc, job.job_id,
            )

        try:
            return list(self._standby.find_similar(job, limit))
        except Exception as exc:
            logger.error("Standby memory failed as well for job %s: %s", job.job_id, exc)
            raise
