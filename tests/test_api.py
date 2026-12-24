import pytest
from fastapi.testclient import TestClient

from app import graph, main
from app.agent import AgentError
from app.main import app, get_agent, get_memory
from app.models import Decision, PastJob
from app.odoo import OdooCallbackError

KEY = "test-key"
JOB = {"job_id": "123", "title": "Power BI dashboard", "description": "Build a sales dashboard."}


class FakeAgent:
    def __init__(self, result):
        self.result = result
        self.seen_similar = None

    def evaluate(self, job, similar):
        self.seen_similar = list(similar)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class FakeMemory:
    def __init__(self, jobs):
        self.jobs = jobs

    def find_similar(self, job, limit=3):
        return self.jobs


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("AGENT_API_KEY", KEY)
    # Test the shipped default, whatever a developer happens to have in .env.
    monkeypatch.setattr(main, "AGENT_REQUIRE_API_KEY", True)
    yield TestClient(app)
    app.dependency_overrides.clear()


def use(agent, memory=None):
    app.dependency_overrides[get_agent] = lambda: agent
    app.dependency_overrides[get_memory] = lambda: memory or FakeMemory([])


def test_health_needs_no_key(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_evaluate_returns_decision_json(client):
    past = PastJob(job_id="9", title="Old job", reason="r")
    agent = FakeAgent(Decision(decision="accepted", confidence=4, reason="Fits Power BI."))
    use(agent, FakeMemory([past]))

    response = client.post("/evaluate", json=JOB, headers={"X-API-Key": KEY})

    assert response.status_code == 200
    assert response.json() == {
        "decision": "accepted",
        "confidence": 4,
        "reason": "Fits Power BI.",
        "job_id": "123",
        "similar_jobs_used": 1,
        "ai_decision": "accept",
    }
    assert agent.seen_similar == [past]


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}])
def test_evaluate_rejects_missing_or_wrong_key(client, headers):
    use(FakeAgent(None))
    assert client.post("/evaluate", json=JOB, headers=headers).status_code == 401


def test_no_key_needed_while_the_check_is_switched_off(client, captured, monkeypatch):
    # Testing only: Waiz integrates first, the key goes back on for production.
    monkeypatch.setattr(main, "AGENT_REQUIRE_API_KEY", False)
    monkeypatch.setattr(graph, "send_evaluation", lambda job_id, d, ai_decision=None: None)
    use(FakeAgent(Decision(decision="accepted", confidence=5, reason="Fits.")))
    assert client.post("/webhook/job", json=BATCH).status_code == 202


def test_evaluate_refuses_when_server_key_not_set(client, monkeypatch):
    monkeypatch.delenv("AGENT_API_KEY")
    use(FakeAgent(None))
    assert client.post("/evaluate", json=JOB, headers={"X-API-Key": KEY}).status_code == 503


def test_evaluate_validates_body(client):
    use(FakeAgent(None))
    headers = {"X-API-Key": KEY}
    assert client.post("/evaluate", json={"title": "no id"}, headers=headers).status_code == 422
    assert client.post("/evaluate", json={**JOB, "title": "  "}, headers=headers).status_code == 422


def test_memory_failure_still_returns_a_decision(client):
    class BrokenMemory:
        def find_similar(self, job, limit=3):
            raise ConnectionError("Hive Mind down")

    agent = FakeAgent(Decision(decision="rejected", confidence=3, reason="r"))
    use(agent, BrokenMemory())
    response = client.post("/evaluate", json=JOB, headers={"X-API-Key": KEY})
    assert response.status_code == 200
    assert response.json()["similar_jobs_used"] == 0


def test_agent_failure_returns_502(client):
    use(FakeAgent(AgentError("No decision returned for job 123")))
    response = client.post("/evaluate", json=JOB, headers={"X-API-Key": KEY})
    assert response.status_code == 502
    assert "No decision" in response.json()["detail"]


# --- the webhook Odoo dispatches to ---------------------------------------

BATCH = {"jobs": [
    {"upwork_job_id": "~01a", "title": "Data Engineer", "description": "Build pipelines."},
    {"upwork_job_id": "~01b", "title": "Power BI Developer", "description": "Dashboards."},
]}


@pytest.fixture
def captured(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "capture", lambda body: tmp_path / "saved.json")


def test_webhook_answers_before_the_decisions_are_made(client, captured, monkeypatch):
    sent = []
    monkeypatch.setattr(graph, "send_evaluation", lambda job_id, d, ai_decision=None: sent.append(job_id))
    use(FakeAgent(Decision(decision="rejected", confidence=5, reason="Shopify build.")))

    response = client.post("/webhook/job", json=BATCH, headers={"X-API-Key": KEY})

    assert response.status_code == 202
    assert response.json() == {"status": "accepted", "jobs_accepted": 2, "jobs_unreadable": 0, "jobs_skipped": 0}
    # TestClient runs background work once the response is out: one callback per job.
    assert sent == ["~01a", "~01b"]


def test_webhook_reports_rows_it_could_not_read(client, captured, monkeypatch):
    monkeypatch.setattr(graph, "send_evaluation", lambda job_id, d, ai_decision=None: None)
    use(FakeAgent(Decision(decision="accepted", confidence=5, reason="Fits.")))
    body = {"jobs": [BATCH["jobs"][0], {"upwork_job_id": "~01c"}]}

    response = client.post("/webhook/job", json=body, headers={"X-API-Key": KEY})

    assert response.json() == {"status": "accepted", "jobs_accepted": 1, "jobs_unreadable": 1, "jobs_skipped": 0}


def test_webhook_needs_a_key(client):
    use(FakeAgent(None))
    assert client.post("/webhook/job", json=BATCH).status_code == 401


def test_webhook_rejects_a_shape_it_cannot_read(client, captured):
    use(FakeAgent(None))
    response = client.post("/webhook/job", json={"unexpected": 1}, headers={"X-API-Key": KEY})
    assert response.status_code == 422
    assert "No jobs could be read" in response.json()["detail"]


def test_webhook_swallows_an_agent_failure(client, captured, monkeypatch):
    # The caller is already gone, so a failure must not escape; the lead just
    # stays in "New" for a person.
    monkeypatch.setattr(graph, "send_evaluation", lambda job_id, d, ai_decision=None: None)
    use(FakeAgent(AgentError("model refused")))
    assert client.post("/webhook/job", json=BATCH, headers={"X-API-Key": KEY}).status_code == 202


def test_webhook_swallows_a_failed_callback(client, captured, monkeypatch):
    def boom(job_id, d, ai_decision=None):
        raise OdooCallbackError("Odoo unreachable")

    monkeypatch.setattr(graph, "send_evaluation", boom)
    use(FakeAgent(Decision(decision="accepted", confidence=5, reason="Fits.")))
    assert client.post("/webhook/job", json=BATCH, headers={"X-API-Key": KEY}).status_code == 202


def test_one_bad_job_does_not_stop_the_rest(client, captured, monkeypatch):
    sent = []
    monkeypatch.setattr(graph, "send_evaluation", lambda job_id, d, ai_decision=None: sent.append(job_id))

    class FlakyAgent:
        def evaluate(self, job, similar):
            if job.job_id == "~01a":
                raise AgentError("model refused")
            return Decision(decision="accepted", confidence=5, reason="Fits.")

    use(FlakyAgent())
    client.post("/webhook/job", json=BATCH, headers={"X-API-Key": KEY})
    assert sent == ["~01b"]
