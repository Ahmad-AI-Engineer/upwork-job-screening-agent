"""Sends each decision back to Odoo, which files the lead on what it says.

Odoo dispatches a new job to this service and later receives the verdict on its
own callback endpoint, so the two sides talk in one direction each.
"""
from __future__ import annotations

import logging
import time
from typing import Literal

import httpx

from app.config import (
    ACCEPT_MIN_CONFIDENCE,
    ODOO_API_KEY,
    ODOO_JOB_ID_FIELD,
    ODOO_MAX_RETRIES,
    ODOO_RETRY_DELAY,
    ODOO_TIMEOUT,
    ODOO_UPDATE_ENDPOINT,
    REJECT_MIN_CONFIDENCE,
)
from app.models import Decision

logger = logging.getLogger("odoo")

# What Odoo does with each: accept moves the lead to "To Apply", rejected moves it
# to "Rejected" with the reason, and maybe leaves it in "New" for a person to judge.
OdooDecision = Literal["accept", "maybe", "rejected"]


class OdooCallbackError(RuntimeError):
    """The decision could not be delivered to Odoo."""


def to_odoo_decision(decision: Decision) -> OdooDecision:
    """Pick the state Odoo should file this lead under.

    An accepted lead still passes a person, who writes the proposal, but a rejected
    one is never looked at again. That asymmetry is why a reject needs more
    confidence than an accept, and why anything short of either goes to a human.
    """
    if decision.decision == "rejected" and decision.confidence >= REJECT_MIN_CONFIDENCE:
        return "rejected"
    if decision.decision == "accepted" and decision.confidence >= ACCEPT_MIN_CONFIDENCE:
        return "accept"
    return "maybe"


def evaluation_payload(job_id: str, decision: Decision) -> dict:
    return {
        ODOO_JOB_ID_FIELD: job_id,
        "ai_decision": to_odoo_decision(decision),
        "ai_confidence": decision.confidence,
        "ai_reason": decision.reason,
    }


def send_evaluation(
    job_id: str,
    decision: Decision,
    client: httpx.Client | None = None,
) -> dict:
    """Post one verdict to Odoo, retrying so a brief outage does not lose it."""
    if not ODOO_UPDATE_ENDPOINT:
        raise OdooCallbackError("ODOO_UPDATE_ENDPOINT is not configured")

    payload = evaluation_payload(job_id, decision)
    headers = {"X-API-Key": ODOO_API_KEY} if ODOO_API_KEY else {}
    owned = client is None
    client = client or httpx.Client(timeout=ODOO_TIMEOUT)

    try:
        last_error: Exception | None = None
        for attempt in range(1, ODOO_MAX_RETRIES + 1):
            try:
                response = client.post(ODOO_UPDATE_ENDPOINT, json=payload, headers=headers)
                response.raise_for_status()
                logger.info("Job %s: sent %s to Odoo", job_id, payload["ai_decision"])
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
