import json
from types import SimpleNamespace

import pytest

from app.memory import JOB_TAG, parse_recall, recall_arguments, retain_arguments, tool_payload
from app.models import Job, PastJob

PAST = PastJob(job_id="42", title="Shopify store", description="Build a store", reason="R7: website work")


def test_retain_is_tagged_and_keyed_by_job():
    args = retain_arguments(PAST)
    assert args["document_id"] == "upwork-job-42"
    assert args["tags"] == [JOB_TAG, "decision:rejected"]
    assert args["metadata"]["reason"] == "R7: website work"
    assert "Shopify store" in args["content"]


def test_recall_only_searches_job_memories():
    args = recall_arguments(Job(job_id="1", title="Power BI", description="dashboards"))
    assert args["tags"] == [JOB_TAG]
    assert args["tags_match"] == "all_strict"


def test_parse_recall_groups_facts_by_job_in_rank_order():
    payload = {
        "results": [
            {"text": "Client wants a Shopify store.", "document_id": "upwork-job-42",
             "metadata": {"job_id": "42", "title": "Shopify store", "reason": "R7", "decision": "rejected"}},
            {"text": "Logo design needed.", "document_id": "upwork-job-7", "metadata": {}},
            {"text": "Store needs payments.", "document_id": "upwork-job-42",
             "metadata": {"job_id": "42", "title": "Shopify store", "reason": "R7", "decision": "rejected"}},
            {"text": "Unrelated memory without a document."},
        ]
    }
    jobs = parse_recall(payload, limit=3)
    assert [j.job_id for j in jobs] == ["42", "7"]
    assert jobs[0].description == "Client wants a Shopify store. Store needs payments."
    assert jobs[0].reason == "R7"
    assert jobs[1].title == "Logo design needed."


def test_parse_recall_respects_limit_and_empty():
    payload = {"results": [{"text": "x", "document_id": f"upwork-job-{i}"} for i in range(5)]}
    assert len(parse_recall(payload, limit=2)) == 2
    assert parse_recall({"results": []}, limit=3) == []


def test_tool_payload_reads_structured_or_text_and_raises_on_error():
    structured = SimpleNamespace(is_error=False, structured_content={"results": []}, content=[])
    assert tool_payload(structured) == {"results": []}

    text_only = SimpleNamespace(is_error=False, structured_content=None,
                                content=[SimpleNamespace(text=json.dumps({"ok": 1}))])
    assert tool_payload(text_only) == {"ok": 1}

    error = SimpleNamespace(is_error=True, structured_content=None, content=[SimpleNamespace(text="boom")])
    with pytest.raises(RuntimeError, match="boom"):
        tool_payload(error)
