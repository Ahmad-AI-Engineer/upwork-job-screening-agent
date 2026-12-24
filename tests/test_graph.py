"""The graph's nodes and the two branches between them."""
import pytest

from app import graph
from app.agent import AgentError
from app.graph import build_graph, run
from app.models import Decision, Job, PastJob
from app.odoo import OdooCallbackError

JOB = Job(job_id="~01a", title="Power BI dashboard", description="Build a sales dashboard.")


class FakeAgent:
    def __init__(self, result):
        self.result = result
        self.seen_similar = None

    def evaluate(self, job, similar=()):
        self.seen_similar = list(similar)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeMemory:
    def __init__(self, jobs=()):
        self.jobs = list(jobs)

    def find_similar(self, job, limit=3):
        return self.jobs


class BrokenMemory:
    def find_similar(self, job, limit=3):
        raise ConnectionError("Hive Mind down")


def accepted(confidence=5):
    return Decision(decision="accepted", confidence=confidence, reason="Fits Power BI.")


def test_the_graph_has_the_four_steps_and_both_branches():
    compiled = build_graph(FakeAgent(accepted()), FakeMemory())
    drawn = compiled.get_graph()
    assert {"recall", "evaluate", "gate", "report"} <= set(drawn.nodes)


def test_recall_feeds_the_past_jobs_to_the_model():
    past = PastJob(job_id="9", title="Old job", reason="r")
    agent = FakeAgent(accepted())

    state = run(JOB, agent, FakeMemory([past]))

    assert agent.seen_similar == [past]
    assert state["similar"] == [past]


def test_gate_turns_confidence_into_the_odoo_state():
    # 4 clears the accept threshold, 3 does not and goes to a person.
    assert run(JOB, FakeAgent(accepted(4)), FakeMemory())["ai_decision"] == "accept"
    assert run(JOB, FakeAgent(accepted(3)), FakeMemory())["ai_decision"] == "maybe"


def test_a_memory_outage_does_not_stop_the_decision():
    state = run(JOB, FakeAgent(accepted()), BrokenMemory())
    assert state["similar"] == []
    assert state["decision"] is not None


def test_a_job_the_model_cannot_judge_leaves_after_evaluate(monkeypatch):
    sent = []
    monkeypatch.setattr(graph, "send_evaluation", lambda job_id, d, ai_decision=None: sent.append(job_id))

    with pytest.raises(AgentError, match="model refused"):
        run(JOB, FakeAgent(AgentError("model refused")), FakeMemory(), report=True)

    # Neither gate nor report ran, so nothing reached Odoo.
    assert sent == []


def test_report_runs_only_when_asked(monkeypatch):
    sent = []
    monkeypatch.setattr(graph, "send_evaluation", lambda job_id, d, ai_decision=None: sent.append(job_id))

    run(JOB, FakeAgent(accepted()), FakeMemory())
    assert sent == []

    state = run(JOB, FakeAgent(accepted()), FakeMemory(), report=True)
    assert sent == ["~01a"]
    assert state["delivered"] is True


def test_a_failed_callback_is_recorded_not_raised(monkeypatch):
    def boom(job_id, decision, ai_decision=None):
        raise OdooCallbackError("Odoo unreachable")

    monkeypatch.setattr(graph, "send_evaluation", boom)

    state = run(JOB, FakeAgent(accepted()), FakeMemory(), report=True)

    assert state["delivered"] is False
    assert state["decision"] is not None
