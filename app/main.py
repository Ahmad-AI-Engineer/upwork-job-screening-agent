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
from app.config import AGENT_REQUIRE_API_KEY, MEMORY_FALLBACK_TIMEOUT, database_url
from app.graph import run as run_graph
from app.intake import capture, read_jobs
from app.memory import FallbackMemory, HivemindMemory, Memory, PostgresMemory
from app.models import Decision, Job
from app.odoo import OdooDecision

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
    """Hive Mind, with Postgres standing by if it cannot be reached.

    Without a database configured this is Hive Mind alone, exactly as before.
    """
    dsn = database_url()
    if not dsn:
        logger.warning(
            "No database configured: if Hive Mind goes down, jobs will be judged "
            "with no past examples at all"
        )
        return HivemindMemory()
    return FallbackMemory(
        HivemindMemory(), PostgresMemory(dsn, timeout=MEMORY_FALLBACK_TIMEOUT)
    )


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


def decide_and_report(job: Job, agent: JobAgent, memory: Memory) -> None:
    """Judge one job and hand the verdict to Odoo, after the response has gone out.

    Nothing is raised here: the caller is already gone, so a failure is logged and
    the lead simply stays in "New" for a person, which is the safe resting place.
    """
    try:
        run_graph(job, agent, memory, report=True)
    except AgentError:
        # Already logged by the graph's evaluate node.
        pass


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
        state = run_graph(job, agent, memory)
    except AgentError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return EvaluateResponse(
        job_id=job.job_id,
        similar_jobs_used=len(state["similar"]),
        ai_decision=state["ai_decision"],
        **state["decision"].model_dump(),
    )


def decide_batch(jobs: list[Job], agent: JobAgent, memory: Memory) -> None:
    for job in jobs:
        decide_and_report(job, agent, memory)


# Odoo dispatches a batch of new jobs here and does not wait: ten jobs take minutes
# to judge, far longer than a webhook should be held open, so each verdict goes back
# on Odoo's own callback endpoint as it is ready.
#
# /webhook answers the same, because Odoo's cron was found posting there and a 404
# loses the delivery. This file already accepts whatever shape the other side sends
# (see app/intake.py); accepting its path costs nothing and is one fewer thing for
# two teams to keep in step.
@app.post("/webhook", status_code=202, dependencies=[Depends(require_api_key)],
          include_in_schema=False)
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
    # It is only a debugging aid, so None here means the write failed, not that the
    # request is unusable.
    path = capture(body)
    saved = path.name if path else "nothing (capture failed)"
    jobs, unreadable, skipped = read_jobs(body)
    logger.info("Webhook: %d job(s) read, %d unreadable, %d from the other Odoo, saved %s",
                len(jobs), unreadable, skipped, saved)

    # A request that was only the other instance's jobs was understood, not refused:
    # answering 422 would have its cron retry work we mean to ignore.
    if not jobs and not skipped:
        raise HTTPException(
            status_code=422,
            detail=f"No jobs could be read from the request (saved as {saved})",
        )

    background.add_task(decide_batch, jobs, agent, memory)
    return {"status": "accepted", "jobs_accepted": len(jobs),
            "jobs_unreadable": unreadable, "jobs_skipped": skipped}
