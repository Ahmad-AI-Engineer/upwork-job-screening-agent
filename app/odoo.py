"""Sends each decision back to Odoo, which files the lead on what it says.

Odoo dispatches a new job to this service and later receives the verdict on its
own callback endpoint, so the two sides talk in one direction each.

"Odoo" means two different things in this file. ODOO_* settings and the callback
are the CRM this service reports to. ODOO_WORK_* and `is_odoo_work` are about the
subject of a job post: Axiom takes every kind of Odoo work, so such a job is never
rejected here.
"""
from __future__ import annotations

import logging
import re
import time
from typing import Literal

import httpx

from app.config import (
    ACCEPT_MIN_CONFIDENCE,
    ODOO_API_KEY,
    ODOO_DATABASE,
    ODOO_JOB_ID_FIELD,
    ODOO_MAX_RETRIES,
    ODOO_RETRY_DELAY,
    ODOO_SHADOW_FIELD,
    ODOO_SHADOW_MODE,
    ODOO_SHADOW_NEUTRAL,
    ODOO_TIMEOUT,
    ODOO_UPDATE_ENDPOINT,
    ODOO_WORK_ACCEPT_MIN_CONFIDENCE,
    ODOO_WORK_KEYWORDS,
    ODOO_WORK_NEVER_REJECT,
    REJECT_MIN_CONFIDENCE,
)
from app.models import Decision, Job

logger = logging.getLogger("odoo")

# What Odoo does with each: accept moves the lead to "To Apply", rejected moves it
# to "Rejected" with the reason, and maybe leaves it in "New" for a person to judge.
OdooDecision = Literal["accept", "maybe", "rejected"]


class OdooCallbackError(RuntimeError):
    """The decision could not be delivered to Odoo."""


# Matched on a word boundary so "Odoo" is found in a sentence but not inside a
# longer word, and only as its own term.
_ODOO_WORK = re.compile(
    r"\b(?:%s)\b" % "|".join(re.escape(word) for word in ODOO_WORK_KEYWORDS or ("odoo",)),
    re.IGNORECASE,
)


def is_odoo_work(job: Job) -> bool:
    """Whether the job post is about Odoo, the ERP Axiom does every kind of work on."""
    return bool(_ODOO_WORK.search(f"{job.title}\n{job.description}"))


def to_odoo_decision(decision: Decision, job: Job | None = None) -> OdooDecision:
    """Pick the state Odoo should file this lead under.

    An accepted lead still passes a person, who writes the proposal, but a rejected
    one is never looked at again. That asymmetry is why a reject needs more
    confidence than an accept, and why anything short of either goes to a human.

    A job about Odoo is the exception: Axiom takes all of that work, so the agent
    never rejects one. It applies only when sure, and otherwise hands the job to a
    person. The budget and location rules upstream have already run on it.
    """
    if job is not None and ODOO_WORK_NEVER_REJECT and is_odoo_work(job):
        if (decision.decision == "accepted"
                and decision.confidence >= ODOO_WORK_ACCEPT_MIN_CONFIDENCE):
            return "accept"
        logger.info("Job %s: Odoo work, so %s (confidence %d) is held as maybe",
                    job.job_id, decision.decision, decision.confidence)
        return "maybe"

    if decision.decision == "rejected" and decision.confidence >= REJECT_MIN_CONFIDENCE:
        return "rejected"
    if decision.decision == "accepted" and decision.confidence >= ACCEPT_MIN_CONFIDENCE:
        return "accept"
    return "maybe"


def evaluation_payload(
    job_id: str,
    decision: Decision,
    ai_decision: OdooDecision | None = None,
) -> dict:
    """The body Odoo receives. `ai_decision` is the verdict the caller already
    settled on; without one the ordinary thresholds are applied here.

    In shadow mode the verdict still goes, but not in the field Odoo acts on: the
    lead stays in New for a person, and the agent's opinion rides along in
    ODOO_SHADOW_FIELD to be compared with what the team does with it.
    """
    verdict = ai_decision or to_odoo_decision(decision)
    payload = {
        ODOO_JOB_ID_FIELD: job_id,
        "ai_decision": verdict,
        "ai_confidence": decision.confidence,
        "ai_reason": decision.reason,
    }
    if ODOO_SHADOW_MODE:
        payload["ai_decision"] = ODOO_SHADOW_NEUTRAL
        payload[ODOO_SHADOW_FIELD] = verdict
    return payload


def send_evaluation(
    job_id: str,
    decision: Decision,
    client: httpx.Client | None = None,
    ai_decision: OdooDecision | None = None,
) -> dict:
    """Post one verdict to Odoo, retrying so a brief outage does not lose it.

    `ai_decision` carries the verdict the graph's gate already decided, so the
    Odoo-work rule is not silently dropped by recomputing it here.
    """
    if not ODOO_UPDATE_ENDPOINT:
        raise OdooCallbackError("ODOO_UPDATE_ENDPOINT is not configured")

    payload = evaluation_payload(job_id, decision, ai_decision)
    headers = {"X-API-Key": ODOO_API_KEY} if ODOO_API_KEY else {}
    if ODOO_DATABASE:
        headers["X-Odoo-Database"] = ODOO_DATABASE
    owned = client is None
    client = client or httpx.Client(timeout=ODOO_TIMEOUT)

    try:
        last_error: Exception | None = None
        for attempt in range(1, ODOO_MAX_RETRIES + 1):
            try:
                response = client.post(ODOO_UPDATE_ENDPOINT, json=payload, headers=headers)
                response.raise_for_status()
                # In shadow mode ai_decision is always the neutral value, so the log
                # says what the agent actually thought as well as what was filed.
                logger.info(
                    "Job %s: sent %s to Odoo%s", job_id, payload["ai_decision"],
                    f" (agent said {payload[ODOO_SHADOW_FIELD]}, lead left in New)"
                    if ODOO_SHADOW_MODE else "",
                )
                return payload
            except Exception as exc:
                last_error = exc
                logger.warning("Job %s: Odoo callback attempt %d/%d failed: %s",
                               job_id, attempt, ODOO_MAX_RETRIES, exc)
                if attempt < ODOO_MAX_RETRIES:
                    time.sleep(ODOO_RETRY_DELAY * attempt)
    finally:
        if owned:
            client.close()

    raise OdooCallbackError(
        f"Could not deliver the decision for job {job_id} after {ODOO_MAX_RETRIES} attempts"
    ) from last_error
