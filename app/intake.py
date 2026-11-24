"""Reads whatever Odoo posts into Job objects.

Odoo sends a batch of new jobs in one request. The exact field names on its side
are still settling, so this accepts the shapes the batch may arrive in, and every
request is written to disk first — a payload we cannot read is then a parser fix,
not a lost delivery.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from app.config import BASE_DIR
from app.models import Job

logger = logging.getLogger("intake")

CAPTURE_DIR = BASE_DIR / "data" / "incoming"

# The wrapper the list of jobs may sit under, and the per-job field names.
BATCH_KEYS = ("jobs", "data", "results", "records", "leads", "items")
ID_KEYS = ("upwork_job_id", "job_id", "lead_id", "id")
TITLE_KEYS = ("title", "name", "job_title")
DESCRIPTION_KEYS = ("description", "job_description", "snippet", "desc")


def capture(body: object, directory: Path = CAPTURE_DIR) -> Path | None:
    """Keep the raw request, so the real shape can be read off disk.

    This is a debugging aid, not part of the decision, so a disk that cannot be
    written to must not cost us the delivery: the failure is logged and the request
    goes on being judged. Returns None when nothing was written.
    """
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{datetime.now():%Y%m%d-%H%M%S-%f}.json"
        path.write_text(json.dumps(body, indent=2, ensure_ascii=False), encoding="utf-8")
        return path
    except OSError:
        logger.warning("Could not write the raw request to %s; judging it anyway",
                       directory, exc_info=True)
        return None


def _first(row: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        value = row.get(key)
        if value not in (None, "", []):
            return str(value).strip()
    return ""


def batch_rows(body: object) -> list[dict]:
    """Find the jobs in whatever wrapper they arrived in."""
    if isinstance(body, list):
        return [row for row in body if isinstance(row, dict)]
    if isinstance(body, dict):
        for key in BATCH_KEYS:
            value = body.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
        if any(key in body for key in ID_KEYS):
            return [body]  # one job on its own, not a batch
    return []


def to_job(row: dict) -> Job | None:
    job_id = _first(row, ID_KEYS)
    title = _first(row, TITLE_KEYS)
    if not job_id or not title:
        return None
    description = _first(row, DESCRIPTION_KEYS)
    skills = row.get("skills")
    if isinstance(skills, list) and skills:
        description += "\nSkills: " + ", ".join(str(s) for s in skills)
    return Job(job_id=job_id, title=title, description=description)


def read_jobs(body: object) -> tuple[list[Job], int]:
    """Return the jobs we could read, and how many rows we could not."""
    rows = batch_rows(body)
    jobs = [job for job in (to_job(row) for row in rows) if job]
    return jobs, len(rows) - len(jobs)
