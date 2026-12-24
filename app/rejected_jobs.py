"""Fetch rejected jobs from Odoo and turn them into PastJob records for Hive Mind.

Odoo endpoint (GET, paged with limit/offset) returns rows like:
    upwork_job_id, title, description, skills, rejection_reason, rejection_notes
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

from app.models import PastJob
from app.reasons import describe_rejection

# Reasons Odoo shows when nobody recorded why a job was rejected.
GENERIC_REASONS = ("disqualified by qualification rules", "manually rejected")

# Outcomes after we applied; they say nothing about whether the job was a bad fit.
NOT_ABOUT_FIT = {
    "found another vendor",
    "customer not responding",
    "too expensive",
    "we didn't respond on time",
}

PAGE_SIZE = 500
FETCH_ATTEMPTS = 4


def is_rule_rejected(row: dict[str, Any]) -> bool:
    """A job the automatic rules failed ("unfiltered") with no reason category recorded.

    Odoo labels these either "Disqualified by qualification rules" or "Manually
    rejected". Notes on them are mostly about the client or location ("Only U.S.
    freelancers", "job no longer available"), not the work, so they stay out too.
    Jobs that passed the rules ("filtered") and were then rejected by the BD team
    are kept, since that rejection was a human call about the job.
    """
    reason = str(row.get("rejection_reason") or "").strip().lower()
    return (
        str(row.get("upwork_flagged") or "").lower() == "unfiltered"
        and reason.startswith(GENERIC_REASONS)
    )


def is_useful_example(row: dict[str, Any]) -> bool:
    return str(row.get("rejection_reason") or "").strip().lower() not in NOT_ABOUT_FIT


def rejection_text(row: dict[str, Any]) -> str:
    if is_rule_rejected(row):
        # Rule codes are only present if Odoo sends flag_reasons.
        return describe_rejection(row.get("flag_reasons"))
    reason = str(row.get("rejection_reason") or "").strip() or "Rejected by the BD team"
    notes = str(row.get("rejection_notes") or "").strip()
    return f"Rejected by the BD team: {reason}" + (f". Notes: {notes}" if notes else "")


def to_past_job(row: dict[str, Any]) -> PastJob | None:
    """None for rows without an id or title, which are useless as examples."""
    job_id = str(row.get("upwork_job_id") or "").strip()
    title = str(row.get("title") or "").strip()
    if not job_id or not title:
        return None

    description = str(row.get("description") or "").strip()
    skills = row.get("skills") or []
    if skills:
        description += "\nSkills: " + ", ".join(map(str, skills))

    return PastJob(
        job_id=job_id,
        title=title,
        description=description,
        decision="rejected",
        reason=rejection_text(row),
    )


def _get_page(url: str, attempts: int = FETCH_ATTEMPTS) -> dict[str, Any]:
    request = urllib.request.Request(
        url, headers={"ngrok-skip-browser-warning": "1", "Accept": "application/json"}
    )
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)
        except urllib.error.URLError:
            # The ngrok tunnel and DNS drop out now and then; a short wait usually fixes it.
            if attempt == attempts:
                raise
            time.sleep(5 * attempt)
    raise AssertionError("unreachable")


def fetch_rejected_rows(url: str, page_size: int = PAGE_SIZE) -> Iterator[dict[str, Any]]:
    """Yield every row from the paged Odoo endpoint."""
    offset = 0
    while True:
        page = _get_page(f"{url}?limit={page_size}&offset={offset}")
        if page.get("status") != "success":
            raise RuntimeError(f"Odoo returned an error at offset {offset}: {page}")

        rows = page.get("jobs") or []
        yield from rows
        offset += len(rows)
        if not rows or offset >= int(page.get("total_count") or 0):
            return
