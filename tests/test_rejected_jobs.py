import io
import json
from unittest import mock

from app.rejected_jobs import (
    fetch_rejected_rows,
    is_rule_rejected,
    is_useful_example,
    to_past_job,
)

RULE_ROW = {
    "upwork_job_id": "111", "title": "Video editor", "description": "Edit vlogs",
    "skills": ["Video Editing", "YouTube"], "upwork_flagged": "unfiltered",
    "rejection_reason": "Disqualified by qualification rules (Unfiltered)", "rejection_notes": "",
}
MANUAL_ROW = {
    "upwork_job_id": "222", "title": "Shopify store", "description": "Build a store",
    "skills": [], "upwork_flagged": "unfiltered",
    "rejection_reason": "Irrelevant", "rejection_notes": "Pure website build",
}


def test_generic_label_on_rule_failed_job_counts_as_rule_rejected():
    assert is_rule_rejected({**RULE_ROW, "rejection_reason": "Manually rejected"})
    assert is_rule_rejected({**RULE_ROW, "rejection_notes": "Only freelancers located in the U.S."})


def test_generic_label_is_kept_when_it_was_a_human_call():
    human_call = {**RULE_ROW, "rejection_reason": "Manually rejected", "upwork_flagged": "filtered"}
    assert not is_rule_rejected(human_call)


def test_rule_rejected_row():
    job = to_past_job(RULE_ROW)
    assert is_rule_rejected(RULE_ROW)
    assert job.job_id == "111"
    assert job.description.endswith("Skills: Video Editing, YouTube")
    assert job.reason.startswith("Rejected by the automatic")


def test_manual_row_keeps_reason_and_notes():
    job = to_past_job(MANUAL_ROW)
    assert not is_rule_rejected(MANUAL_ROW)
    assert job.reason == "Rejected by the BD team: Irrelevant. Notes: Pure website build"


def test_lost_after_applying_is_not_an_example():
    assert not is_useful_example({"rejection_reason": "Found another Vendor"})
    assert not is_useful_example({"rejection_reason": "Customer not responding"})
    assert is_useful_example(MANUAL_ROW)


def test_rows_without_id_or_title_are_skipped():
    assert to_past_job({**MANUAL_ROW, "upwork_job_id": ""}) is None
    assert to_past_job({**MANUAL_ROW, "title": " "}) is None


def _page(rows, total):
    return io.BytesIO(json.dumps({"status": "success", "total_count": total, "jobs": rows}).encode())


def test_fetch_follows_pages_until_total():
    pages = [_page([RULE_ROW, MANUAL_ROW], 3), _page([MANUAL_ROW], 3)]
    with mock.patch("urllib.request.urlopen", side_effect=pages) as urlopen:
        rows = list(fetch_rejected_rows("https://odoo.test/rejected", page_size=2))
    assert len(rows) == 3
    urls = [call.args[0].full_url for call in urlopen.call_args_list]
    assert urls == ["https://odoo.test/rejected?limit=2&offset=0", "https://odoo.test/rejected?limit=2&offset=2"]
