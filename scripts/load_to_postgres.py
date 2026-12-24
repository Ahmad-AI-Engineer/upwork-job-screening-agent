"""Load the rejected-jobs snapshot and their classifications into Postgres.

Safe to re-run: every row is an upsert, so running it again after more jobs are
classified just brings the database up to date.

    .venv\\Scripts\\python scripts\\load_to_postgres.py --dry-run
    .venv\\Scripts\\python scripts\\load_to_postgres.py
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import BASE_DIR, load_dotenv  # noqa: E402
from app.rejected_jobs import is_rule_rejected  # noqa: E402

load_dotenv(BASE_DIR / ".env")

logger = logging.getLogger("postgres")

SNAPSHOT_PATH = BASE_DIR / "data" / "rejected_jobs.json"
RESULTS_PATH = BASE_DIR / "data" / "classifications.json"
LOADED_IDS_PATH = BASE_DIR / "data" / "loaded_job_ids.txt"

UPSERT_JOB = """
INSERT INTO rejected_jobs (job_id, title, description, skills, job_type, upwork_state,
                           upwork_flagged, rejection_reason, rejection_notes,
                           rule_rejected, loaded_to_hivemind)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (job_id) DO UPDATE SET
    title = EXCLUDED.title,
    description = EXCLUDED.description,
    skills = EXCLUDED.skills,
    job_type = EXCLUDED.job_type,
    upwork_state = EXCLUDED.upwork_state,
    upwork_flagged = EXCLUDED.upwork_flagged,
    rejection_reason = EXCLUDED.rejection_reason,
    rejection_notes = EXCLUDED.rejection_notes,
    rule_rejected = EXCLUDED.rule_rejected,
    loaded_to_hivemind = EXCLUDED.loaded_to_hivemind
"""

# A job is classified once and then skipped on later runs, so a row that is already
# here holds the verdict of whichever model produced it, which is not necessarily the
# one running now: the 19,443 classifications were made by two models months apart.
# Overwriting `model` would relabel the older half and mislead anyone reading the
# review view, so an existing row keeps the model, the reason and the verdict it was
# stored with. Re-classifying a job on purpose means clearing its row first.
UPSERT_CLASSIFICATION = """
INSERT INTO classifications (job_id, classification, reason, model)
VALUES (%s, %s, %s, %s)
ON CONFLICT (job_id) DO NOTHING
"""


def database_url() -> str:
    """Connection string, from DATABASE_URL or the POSTGRES_* settings docker-compose uses."""
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise SystemExit("Set DATABASE_URL, or POSTGRES_PASSWORD, in .env")
    user = os.getenv("POSTGRES_USER", "upwork")
    name = os.getenv("POSTGRES_DB", "upwork")
    host = os.getenv("POSTGRES_HOST", "127.0.0.1")
    port = os.getenv("POSTGRES_PORT", "5432")
    return f"postgresql://{user}:{password}@{host}:{port}/{name}"


def read_json(path: Path):
    if not path.exists():
        raise SystemExit(f"Missing {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def job_rows(snapshot: list[dict], in_hivemind: set[str]) -> list[tuple]:
    rows, seen = [], set()
    for row in snapshot:
        job_id = str(row.get("upwork_job_id") or "").strip()
        title = str(row.get("title") or "").strip()
        if not job_id or not title or job_id in seen:
            continue
        seen.add(job_id)
        skills = [str(s) for s in (row.get("skills") or [])]
        rows.append((
            job_id,
            title,
            str(row.get("description") or ""),
            skills,
            row.get("job_type"),
            row.get("upwork_state"),
            row.get("upwork_flagged"),
            row.get("rejection_reason"),
            row.get("rejection_notes"),
            is_rule_rejected(row),
            job_id in in_hivemind,
        ))
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Load jobs and classifications into Postgres")
    parser.add_argument("--model", default="gpt-5.5", help="Model that produced the classifications")
    parser.add_argument("--dry-run", action="store_true", help="Count rows, write nothing")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    snapshot = read_json(SNAPSHOT_PATH)
    results = read_json(RESULTS_PATH)
    in_hivemind = set()
    if LOADED_IDS_PATH.exists():
        in_hivemind = {ln.strip() for ln in LOADED_IDS_PATH.read_text().splitlines() if ln.strip()}

    jobs = job_rows(snapshot, in_hivemind)
    known = {r[0] for r in jobs}
    classifications = [
        (job_id, v["classification"], v["reason"], args.model)
        for job_id, v in results.items()
        if job_id in known
    ]

    logger.info("Jobs: %d | classifications: %d | already in Hive Mind: %d",
                len(jobs), len(classifications), len(in_hivemind))
    skipped = len(results) - len(classifications)
    if skipped:
        logger.warning("Skipping %d classifications with no matching job row", skipped)

    if args.dry_run:
        logger.info("Dry run: nothing written")
        return

    with psycopg.connect(database_url()) as conn, conn.cursor() as cur:
        cur.executemany(UPSERT_JOB, jobs)
        logger.info("Wrote %d jobs", len(jobs))
        cur.executemany(UPSERT_CLASSIFICATION, classifications)
        logger.info("Wrote %d classifications", len(classifications))
        conn.commit()

        cur.execute("SELECT classification, count(*) FROM classifications GROUP BY 1 ORDER BY 1")
        for name, count in cur.fetchall():
            logger.info("  %s: %d", name, count)


if __name__ == "__main__":
    main()
