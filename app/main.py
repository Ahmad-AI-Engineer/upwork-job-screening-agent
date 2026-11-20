"""HTTP API that Odoo calls for every new job in the "New" stage.

    .venv\\Scripts\\uvicorn app.main:app --port 8000
"""
from __future__ import annotations

import hmac
import logging
import os
from functools import lru_cache
from typing import Annotated

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request

from app.agent import AgentError, JobAgent
from app.config import AGENT_REQUIRE_API_KEY
from app.intake import capture, read_jobs
from app.memory import HivemindMemory, Memory
from app.models import Decision, Job
from app.odoo import OdooCallbackError, OdooDecision, send_evaluation, to_odoo_decision

logger = logging.getLogger("api")

# Our own loggers, so what a webhook does after the response is visible beside
# uvicorn's access log. Most of the work happens there, with no caller to tell.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Upwork Job Agent")

if not AGENT_REQUIRE_API_KEY:
    # Said loudly on every start, so an open endpoint is never a thing someone
    # forgot rather than a thing someone chose.
    logger.warning("AGENT_REQUIRE_API_KEY is off: these endpoints accept any caller")


class EvaluateResponse(Decision):
    job_id: str
    similar_jobs_used: int
    # The state Odoo would file this lead under, so the gate can be checked
    # without waiting for the callback.
    ai_decision: OdooDecision


@lru_cache
def get_agent() -> JobAgent:
    return JobAgent()


@lru_cache
def get_memory() -> Memory:
    return HivemindMemory()


def require_api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
    if not AGENT_REQUIRE_API_KEY:
        return
    expected = os.getenv("AGENT_API_KEY", "")
    if not expected:
        # Refuse rather than run an open endpoint that spends LLM credit for anyone.
        raise HTTPException(status_code=503, detail="AGENT_API_KEY is not configured on the server")
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key header")


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


def decide(job: Job, agent: JobAgent, memory: Memory) -> tuple[Decision, int]:
    try:
        similar = memory.find_similar(job)
    except Exception:
        # A memory outage should not stop decisions; the agent decides without examples.
        logger.warning("Job %s: Hive Mind lookup failed; deciding without past jobs", job.job_id,
                       exc_info=True)
        similar = []
    return agent.evaluate(job, similar), len(similar)


def decide_and_report(job: Job, agent: JobAgent, memory: Memory) -> None:
    """Judge one job and hand the verdict to Odoo, after the response has gone out.

    Nothing is raised here: the caller is already gone, so a failure is logged and
    the lead simply stays in "New" for a person, which is the safe resting place.
    """
    try:
        decision, _ = decide(job, agent, memory)
    except AgentError as exc:
        logger.error("Job %s: %s", job.job_id, exc)
        return
    try:
        send_evaluation(job.job_id, decision)
    except OdooCallbackError as exc:
        logger.error("Job %s: %s", job.job_id, exc)


# A plain (non-async) handler: FastAPI runs it in a worker thread, so the slow
# LLM call does not block other requests.
@app.post("/evaluate", response_model=EvaluateResponse, dependencies=[Depends(require_api_key)])
def evaluate(
    job: Job,
    agent: Annotated[JobAgent, Depends(get_agent)],
    memory: Annotated[Memory, Depends(get_memory)],
) -> EvaluateResponse:
    if not job.title.strip():
        raise HTTPException(status_code=422, detail="title must not be empty")

    try:
        decision, used = decide(job, agent, memory)
    except AgentError as exc:
        logger.error("Job %s: %s", job.job_id, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return EvaluateResponse(
        job_id=job.job_id,
        similar_jobs_used=used,
        ai_decision=to_odoo_decision(decision),
        **decision.model_dump(),
    )


def decide_batch(jobs: list[Job], agent: JobAgent, memory: Memory) -> None:
    for job in jobs:
        decide_and_report(job, agent, memory)


# Odoo dispatches a batch of new jobs here and does not wait: ten jobs take minutes
# to judge, far longer than a webhook should be held open, so each verdict goes back
# on Odoo's own callback endpoint as it is ready.
@app.post("/webhook/job", status_code=202, dependencies=[Depends(require_api_key)])
async def webhook_job(
    request: Request,
    background: BackgroundTasks,
    agent: Annotated[JobAgent, Depends(get_agent)],
    memory: Annotated[Memory, Depends(get_memory)],
) -> dict:
    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=422, detail="Body must be JSON") from exc

    # Written down before anything else, so a shape we cannot read is still in hand.
    path = capture(body)
    jobs, unreadable = read_jobs(body)
    logger.info("Webhook: %d job(s) read, %d unreadable, saved %s", len(jobs), unreadable, path.name)

    if not jobs:
        raise HTTPException(
            status_code=422,
            detail=f"No jobs could be read from the request (saved as {path.name})",
        )

    background.add_task(decide_batch, jobs, agent, memory)
    return {"status": "accepted", "jobs_accepted": len(jobs), "jobs_unreadable": unreadable}
