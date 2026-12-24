import json
import pytest

from app import intake


@pytest.fixture(autouse=True)
def ship_default_threshold(monkeypatch):
    """Test the shipped default, whatever a developer happens to have in .env."""
    monkeypatch.setattr(intake, "ODOO_MIN_LEAD_ID", 0)



from app.intake import capture, read_jobs


def test_reads_a_batch_under_a_wrapper_key():
    jobs, unreadable, _ = read_jobs({"jobs": [
        {"upwork_job_id": "~01a", "title": "Data Engineer"},
        {"upwork_job_id": "~01b", "title": "Power BI Developer"},
    ]})
    assert [j.job_id for j in jobs] == ["~01a", "~01b"]
    assert unreadable == 0


def test_reads_a_bare_list():
    jobs, _, _ = read_jobs([{"lead_id": 7, "name": "Azure pipelines"}])
    assert jobs[0].job_id == "7"
    assert jobs[0].title == "Azure pipelines"


def test_reads_one_job_sent_on_its_own():
    jobs, _, _ = read_jobs({"upwork_job_id": "~01a", "title": "Data Engineer"})
    assert len(jobs) == 1


def test_skills_are_kept_with_the_description():
    jobs, _, _ = read_jobs([{"job_id": "1", "title": "ETL", "description": "Build pipelines.",
                          "skills": ["Python", "Azure"]}])
    assert "Python, Azure" in jobs[0].description


def test_counts_rows_it_cannot_read():
    # A row with no title is no use to the agent, but losing it silently would hide
    # a field-name mismatch, so it is counted and reported.
    jobs, unreadable, _ = read_jobs({"jobs": [
        {"upwork_job_id": "~01a", "title": "Data Engineer"},
        {"upwork_job_id": "~01b"},
    ]})
    assert len(jobs) == 1
    assert unreadable == 1


def test_an_unknown_shape_reads_as_no_jobs():
    assert read_jobs({"unexpected": {"nested": 1}}) == ([], 0, 0)
    assert read_jobs("not json object") == ([], 0, 0)


def test_capture_writes_the_raw_body(tmp_path):
    body = {"jobs": [{"upwork_job_id": "~01a", "title": "Data Engineer"}]}
    path = capture(body, tmp_path)
    assert json.loads(path.read_text(encoding="utf-8")) == body


def test_a_capture_that_cannot_be_written_does_not_cost_the_delivery(tmp_path, caplog):
    # The container runs as a non-root user, so this is a real failure mode: it must
    # degrade to a log line, not a 500 on every webhook request.
    from app.intake import capture

    blocked = tmp_path / "file-not-a-dir"
    blocked.write_text("x")

    assert capture({"jobs": []}, blocked / "incoming") is None


# --- telling the two Odoo instances apart -------------------------------------

def _rows(*leads):
    return {"jobs": [{"upwork_job_id": f"~{n}", "lead_id": n,
                      "title": "Odoo module", "description": "d"} for n in leads]}


def test_without_a_threshold_every_job_is_judged():
    from app.intake import read_jobs

    jobs, unreadable, skipped = read_jobs(_rows(240124, 242539))
    assert len(jobs) == 2 and skipped == 0


def test_jobs_below_the_threshold_are_skipped(monkeypatch):
    # Both instances post here; only the one we answer to should cost anything.
    from app import intake

    monkeypatch.setattr(intake, "ODOO_MIN_LEAD_ID", 242000)
    jobs, unreadable, skipped = intake.read_jobs(_rows(240124, 242539, 240117))

    assert [j.job_id for j in jobs] == ["~242539"]
    assert skipped == 2 and unreadable == 0


def test_a_job_with_no_lead_id_is_still_judged(monkeypatch):
    # Silence is not evidence it came from the other instance.
    from app import intake

    monkeypatch.setattr(intake, "ODOO_MIN_LEAD_ID", 242000)
    jobs, _, skipped = intake.read_jobs(
        {"jobs": [{"upwork_job_id": "~x", "title": "Odoo module", "description": "d"}]})

    assert len(jobs) == 1 and skipped == 0
