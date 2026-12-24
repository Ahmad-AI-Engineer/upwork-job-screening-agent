import httpx
import pytest

from app import odoo
from app.models import Decision
from app.odoo import OdooCallbackError, evaluation_payload, send_evaluation, to_odoo_decision

ENDPOINT = "https://odoo.test/api/upwork/ai-evaluation"


def decision(verdict, confidence, reason="r"):
    return Decision(decision=verdict, confidence=confidence, reason=reason)


# --- the gate -------------------------------------------------------------
# Rejecting is the one-way door, so it needs confidence 5; accepting still
# passes a person, so it needs 4. Everything else goes to a human as "maybe".

@pytest.mark.parametrize(
    "verdict,confidence,expected",
    [
        ("rejected", 5, "rejected"),
        ("rejected", 4, "maybe"),
        ("rejected", 3, "maybe"),
        ("rejected", 1, "maybe"),
        ("accepted", 5, "accept"),
        ("accepted", 4, "accept"),
        ("accepted", 3, "maybe"),
        ("accepted", 1, "maybe"),
    ],
)
def test_confidence_decides_the_odoo_state(verdict, confidence, expected):
    assert to_odoo_decision(decision(verdict, confidence)) == expected


def test_a_four_confidence_reject_is_never_filed_as_rejected():
    # The expensive mistake: a good job thrown away on less than full confidence.
    assert to_odoo_decision(decision("rejected", 4)) != "rejected"


def test_thresholds_are_settings_not_code(monkeypatch):
    monkeypatch.setattr(odoo, "REJECT_MIN_CONFIDENCE", 4)
    assert to_odoo_decision(decision("rejected", 4)) == "rejected"


# --- the payload ----------------------------------------------------------

def test_payload_carries_the_three_fields_odoo_fills_in():
    payload = evaluation_payload("~01abc", decision("rejected", 5, "Shopify build, not our work"))
    assert payload == {
        "upwork_job_id": "~01abc",
        "ai_decision": "rejected",
        "ai_confidence": 5,
        "ai_reason": "Shopify build, not our work",
    }


def test_id_field_name_is_a_setting(monkeypatch):
    # Waiz may key the lead by lead_id instead; that is a config change, not a code one.
    monkeypatch.setattr(odoo, "ODOO_JOB_ID_FIELD", "lead_id")
    assert "lead_id" in evaluation_payload("42", decision("accepted", 5))


# --- delivery -------------------------------------------------------------

def transport(*statuses):
    """A client whose POSTs return the given statuses in order."""
    seen = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(statuses[min(len(seen) - 1, len(statuses) - 1)])

    return httpx.Client(transport=httpx.MockTransport(handle)), seen


def test_sends_the_decision_to_odoo(monkeypatch):
    monkeypatch.setattr(odoo, "ODOO_UPDATE_ENDPOINT", ENDPOINT)
    monkeypatch.setattr(odoo, "ODOO_API_KEY", "secret")
    client, seen = transport(200)

    send_evaluation("~01abc", decision("accepted", 5), client=client)

    assert len(seen) == 1
    assert str(seen[0].url) == ENDPOINT
    assert seen[0].headers["X-API-Key"] == "secret"


def test_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr(odoo, "ODOO_UPDATE_ENDPOINT", ENDPOINT)
    monkeypatch.setattr(odoo, "ODOO_RETRY_DELAY", 0)
    client, seen = transport(503, 200)

    send_evaluation("~01abc", decision("accepted", 5), client=client)

    assert len(seen) == 2  # a brief outage must not lose a decision


def test_gives_up_after_the_last_attempt(monkeypatch):
    monkeypatch.setattr(odoo, "ODOO_UPDATE_ENDPOINT", ENDPOINT)
    monkeypatch.setattr(odoo, "ODOO_RETRY_DELAY", 0)
    monkeypatch.setattr(odoo, "ODOO_MAX_RETRIES", 3)
    client, seen = transport(500)

    with pytest.raises(OdooCallbackError):
        send_evaluation("~01abc", decision("accepted", 5), client=client)
    assert len(seen) == 3


def test_refuses_when_no_endpoint_is_configured(monkeypatch):
    monkeypatch.setattr(odoo, "ODOO_UPDATE_ENDPOINT", "")
    with pytest.raises(OdooCallbackError):
        send_evaluation("~01abc", decision("accepted", 5))


# --- shadow mode: judge everything, move nothing -------------------------------

def _shadow(monkeypatch, field="ai_shadow_decision", neutral="maybe"):
    from app import odoo as mod

    monkeypatch.setattr(mod, "ODOO_SHADOW_MODE", True)
    monkeypatch.setattr(mod, "ODOO_SHADOW_FIELD", field)
    monkeypatch.setattr(mod, "ODOO_SHADOW_NEUTRAL", neutral)
    return mod


@pytest.mark.parametrize("verdict, confidence, expected", [
    ("accepted", 5, "accept"),
    ("rejected", 5, "rejected"),
    ("accepted", 2, "maybe"),
])
def test_shadow_mode_files_nothing_but_records_the_verdict(
        monkeypatch, verdict, confidence, expected):
    mod = _shadow(monkeypatch)

    payload = mod.evaluation_payload("~01a", decision(verdict, confidence))

    # Odoo acts on ai_decision, so it must never carry a verdict that moves a lead.
    assert payload["ai_decision"] == "maybe"
    # The real verdict is kept beside it, which is the whole point of the mode.
    assert payload["ai_shadow_decision"] == expected
    assert payload["ai_confidence"] == confidence
    assert payload["ai_reason"]


def test_shadow_mode_keeps_the_reason_and_confidence_intact(monkeypatch):
    # The analysis is worthless if the agent stops explaining itself.
    mod = _shadow(monkeypatch)
    d = Decision(decision="rejected", confidence=4, reason="Shopify build, outside our services.")

    payload = mod.evaluation_payload("~01a", d)

    assert payload["ai_reason"] == "Shopify build, outside our services."
    assert payload["ai_confidence"] == 4


def test_the_shadow_field_name_is_a_setting(monkeypatch):
    # Waiz names the field on his side; agreeing on one is a line in .env.
    mod = _shadow(monkeypatch, field="x_agent_opinion")

    payload = mod.evaluation_payload("~01a", decision("accepted", 5))

    assert payload["x_agent_opinion"] == "accept"
    assert "ai_shadow_decision" not in payload


def test_without_shadow_mode_the_payload_is_unchanged():
    payload = evaluation_payload("~01a", decision("accepted", 5))

    assert payload["ai_decision"] == "accept"
    assert "ai_shadow_decision" not in payload
