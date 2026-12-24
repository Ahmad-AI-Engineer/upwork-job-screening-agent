"""The screening pipeline as a LangGraph state machine.

One job travels through four steps, each a node that reads the shared state and
writes its own part of it:

    recall  -> evaluate -> gate -> report

    recall    look up similar past jobs in Hive Mind
    evaluate  ask the model for a decision on this job
    gate      turn confidence into the state Odoo should file the lead under
    report    post the verdict to Odoo's callback

Two edges are conditional. A job the model could not judge leaves after
`evaluate`, and `report` only runs when the caller asked for the verdict to be
delivered, which the synchronous /evaluate endpoint does not.

Holding the flow in a graph rather than a chain of function calls means each step
is separately testable, the state carries everything downstream needs, and a new
step (de-duplication, a second opinion, a human queue) is a node and an edge
rather than an edit to the middle of a function.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.agent import AgentError, JobAgent
from app.memory import Memory
from app.models import Decision, Job, PastJob
from app.odoo import OdooCallbackError, OdooDecision, send_evaluation, to_odoo_decision

logger = logging.getLogger("graph")


class JobState(TypedDict, total=False):
    """Everything one job accumulates on its way through the graph."""

    job: Job
    # Set by the caller: whether the verdict should be posted to Odoo.
    report: bool

    similar: list[PastJob]
    decision: Decision | None
    ai_decision: OdooDecision | None
    delivered: bool
    # Why the job has no decision. Set only when the model call failed.
    error: str | None


# --- nodes ----------------------------------------------------------------

def recall_node(state: JobState, memory: Memory) -> dict:
    """Find similar past jobs. A memory outage is not fatal: the model decides alone."""
    job = state["job"]
    try:
        similar = list(memory.find_similar(job))
    except Exception:
        logger.warning("Job %s: Hive Mind lookup failed; deciding without past jobs",
                       job.job_id, exc_info=True)
        similar = []
    return {"similar": similar}


def evaluate_node(state: JobState, agent: JobAgent) -> dict:
    """Ask the model. A failure is recorded in the state, never raised out of the graph."""
    job = state["job"]
    try:
        return {"decision": agent.evaluate(job, state.get("similar", [])), "error": None}
    except AgentError as exc:
        logger.error("Job %s: %s", job.job_id, exc)
        return {"decision": None, "error": str(exc)}


def gate_node(state: JobState) -> dict:
    """Apply the confidence thresholds that decide where Odoo files the lead.

    The job goes in as well as the decision, because a job about Odoo is never
    rejected however the model voted.
    """
    return {"ai_decision": to_odoo_decision(state["decision"], state["job"])}


def report_node(state: JobState) -> dict:
    """Hand the verdict to Odoo. A failed callback leaves the lead in "New" for a person.

    The verdict `gate` settled on is passed along rather than worked out again, so
    there is one place that decides it.
    """
    job = state["job"]
    try:
        send_evaluation(job.job_id, state["decision"], ai_decision=state["ai_decision"])
    except OdooCallbackError as exc:
        logger.error("Job %s: %s", job.job_id, exc)
        return {"delivered": False}
    return {"delivered": True}


# --- routing --------------------------------------------------------------

def after_evaluate(state: JobState) -> str:
    """A job with no decision has nothing left to gate or report."""
    return "gate" if state.get("decision") is not None else END


def after_gate(state: JobState) -> str:
    return "report" if state.get("report") else END


# --- assembly -------------------------------------------------------------

@lru_cache(maxsize=8)
def build_graph(agent: JobAgent, memory: Memory):
    """Compile the pipeline for one agent/memory pair.

    Cached because both are long-lived singletons and a compiled graph is reusable
    across requests; the cache is keyed on the objects, so a test that swaps in a
    fake gets its own graph.
    """
    builder = StateGraph(JobState)
    # Both dependencies are closed over rather than read from a global, so a test
    # can hand the graph a fake memory or a fake model.
    builder.add_node("recall", lambda state: recall_node(state, memory))
    builder.add_node("evaluate", lambda state: evaluate_node(state, agent))
    builder.add_node("gate", gate_node)
    builder.add_node("report", report_node)

    builder.add_edge(START, "recall")
    builder.add_edge("recall", "evaluate")
    builder.add_conditional_edges("evaluate", after_evaluate, {"gate": "gate", END: END})
    builder.add_conditional_edges("gate", after_gate, {"report": "report", END: END})
    builder.add_edge("report", END)

    return builder.compile()


def run(job: Job, agent: JobAgent, memory: Memory, report: bool = False) -> JobState:
    """Put one job through the graph and return the state it comes out with.

    Raises AgentError when the model produced no decision, so the HTTP layer can
    answer 502 for a caller that is still waiting.
    """
    state: JobState = build_graph(agent, memory).invoke({"job": job, "report": report})
    if state.get("error"):
        raise AgentError(state["error"])
    return state
