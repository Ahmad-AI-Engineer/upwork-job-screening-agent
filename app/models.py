from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Job(BaseModel):
    """A new job from the Odoo "New" stage that the agent has to decide on."""

    job_id: str
    title: str
    description: str = ""


class PastJob(BaseModel):
    """An earlier job and the decision taken on it, found in the agent's memory."""

    job_id: str
    title: str
    description: str = ""
    decision: Literal["accepted", "rejected"] = "rejected"
    reason: str = ""


class Decision(BaseModel):
    """The agent's answer for one job. This is the JSON returned to Odoo."""

    decision: Literal["accepted", "rejected"] = Field(
        description="accepted = worth applying to, rejected = not worth applying to"
    )
    confidence: Literal[1, 2, 3, 4, 5] = Field(
        description="How sure the agent is of this decision: 1 = a guess, 5 = certain"
    )
    reason: str = Field(
        description="One or two plain sentences saying why the job was accepted or rejected"
    )
