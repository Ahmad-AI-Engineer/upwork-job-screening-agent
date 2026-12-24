"""Axiom takes every kind of Odoo work, so the agent never rejects such a job.

The budget and location rules upstream still run on these jobs; this rule only
governs what the agent does with the ones that reach it.
"""
import pytest

from app import graph
from app.graph import run
from app.models import Decision, Job
from app.odoo import evaluation_payload, is_odoo_work, to_odoo_decision


def job(title, description=""):
    return Job(job_id="~01a", title=title, description=description)


def decision(verdict, confidence):
    return Decision(decision=verdict, confidence=confidence, reason="r")


# --- finding Odoo in the post ---------------------------------------------

@pytest.mark.parametrize("title, description", [
    ("Odoo developer needed", ""),
    ("ERP consultant", "We run Odoo 17 and need a custom module."),
    ("ODOO 16 migration", ""),
    ("odoo accounting setup", ""),
    ("Need help with our Odoo-based ERP", ""),
])
def test_a_post_naming_odoo_is_odoo_work(title, description):
    assert is_odoo_work(job(title, description)) is True


@pytest.mark.parametrize("title, description", [
    ("Power BI dashboard", "Build a sales dashboard."),
    ("NetSuite implementation", "Finance module rollout."),
    ("Shopify store build", ""),
    # Not the word on its own: a longer word that merely contains the letters.
    ("Kodoologist wanted", ""),
])
def test_other_posts_are_not(title, description):
    assert is_odoo_work(job(title, description)) is False


# --- what the gate does with one ------------------------------------------

def test_an_odoo_job_is_applied_for_only_when_the_model_is_certain():
    odoo = job("Odoo 17 custom module")
    assert to_odoo_decision(decision("accepted", 5), odoo) == "accept"
    # One short of certain is not enough on its own, so a person looks.
    assert to_odoo_decision(decision("accepted", 4), odoo) == "maybe"


@pytest.mark.parametrize("confidence", [1, 2, 3, 4, 5])
def test_an_odoo_job_is_never_rejected(confidence):
    assert to_odoo_decision(decision("rejected", confidence), job("Odoo migration")) == "maybe"


@pytest.mark.parametrize("confidence", [1, 2, 3, 4, 5])
def test_a_non_odoo_job_still_follows_the_ordinary_thresholds(confidence):
    other = job("Shopify store build")
    expected = "rejected" if confidence >= 5 else "maybe"
    assert to_odoo_decision(decision("rejected", confidence), other) == expected
    expected = "accept" if confidence >= 4 else "maybe"
    assert to_odoo_decision(decision("accepted", confidence), other) == expected


def test_without_a_job_the_ordinary_thresholds_apply():
    # The rule needs the post to read; the thresholds alone cannot tell.
    assert to_odoo_decision(decision("rejected", 5)) == "rejected"


# --- end to end through the graph and on to Odoo --------------------------

class FakeAgent:
    def __init__(self, result):
        self.result = result

    def evaluate(self, job, similar=()):
        return self.result


class FakeMemory:
    def find_similar(self, job, limit=3):
        return []


def test_the_graph_holds_a_rejected_odoo_job_as_maybe(monkeypatch):
    sent = []
    monkeypatch.setattr(graph, "send_evaluation",
                        lambda job_id, d, ai_decision=None: sent.append(ai_decision))

    state = run(job("Odoo payroll module"), FakeAgent(decision("rejected", 5)),
                FakeMemory(), report=True)

    assert state["ai_decision"] == "maybe"
    # The verdict reaching Odoo is the one the gate settled on, not a fresh guess.
    assert sent == ["maybe"]


def test_the_callback_body_carries_the_gate_verdict():
    # Recomputing here would turn this back into "rejected" and lose the rule.
    payload = evaluation_payload("~01a", decision("rejected", 5), "maybe")
    assert payload["ai_decision"] == "maybe"
    assert payload["ai_confidence"] == 5
