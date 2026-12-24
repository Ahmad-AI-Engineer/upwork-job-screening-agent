"""One-time load of rejected jobs from Odoo into Hive Mind.

By default only jobs the BD team rejected by hand are loaded. Jobs rejected by the
automatic rules carry no detail on why, so they are added only with
--include-rule-rejected. Jobs lost after applying ("Found another Vendor",
"Customer not responding", "Too expensive", ...) are never loaded: they say
nothing about fit.

Safe to stop and re-run: finished job ids are recorded in data/loaded_job_ids.txt
and skipped next time, and Hive Mind's document_id turns any repeat into an update.

    .venv\\Scripts\\python scripts\\load_rejected_jobs.py --dry-run
    .venv\\Scripts\\python scripts\\load_rejected_jobs.py --limit 5
    .venv\\Scripts\\python scripts\\load_rejected_jobs.py
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import BASE_DIR  # noqa: E402
from app.hivemind import hivemind_session  # noqa: E402
from app.memory import retain_arguments, tool_payload  # noqa: E402
from app.models import PastJob  # noqa: E402
from app.rejected_jobs import (  # noqa: E402
    fetch_rejected_rows,
    is_rule_rejected,
    is_useful_example,
    to_past_job,
)

logger = logging.getLogger("loader")

PROGRESS_PATH = BASE_DIR / "data" / "loaded_job_ids.txt"
# The full export is ~40 MB; keep one copy so re-runs do not download it again.
SNAPSHOT_PATH = BASE_DIR / "data" / "rejected_jobs.json"


def get_rows(url: str | None, refresh: bool) -> list[dict]:
    if SNAPSHOT_PATH.exists() and not refresh:
        logger.info("Using saved export %s (pass --refresh to download again)", SNAPSHOT_PATH)
        return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    logger.info("Downloading rejected jobs from Odoo")
    rows = list(fetch_rejected_rows(url))
    SNAPSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SNAPSHOT_PATH.write_text(json.dumps(rows), encoding="utf-8")
    return rows


def read_progress() -> set[str]:
    if not PROGRESS_PATH.exists():
        return set()
    return {line.strip() for line in PROGRESS_PATH.read_text().splitlines() if line.strip()}


def select_jobs(rows, include_rule_rejected: bool) -> tuple[list[PastJob], Counter]:
    """Pick the rows to load, counting why the others were left out."""
    counts: Counter = Counter()
    jobs: dict[str, PastJob] = {}
    for row in rows:
        if not is_useful_example(row):
            counts["skipped: lost after applying"] += 1
        elif is_rule_rejected(row) and not include_rule_rejected:
            counts["skipped: rule-rejected"] += 1
        elif (job := to_past_job(row)) is None:
            counts["skipped: no id or title"] += 1
        elif job.job_id in jobs:
            counts["skipped: duplicate"] += 1
        else:
            jobs[job.job_id] = job
            counts["selected"] += 1
    return list(jobs.values()), counts


async def load(jobs: list[PastJob], delay: float) -> int:
    PROGRESS_PATH.parent.mkdir(parents=True, exist_ok=True)
    saved = 0
    async with hivemind_session() as session:
        with PROGRESS_PATH.open("a") as progress:
            for job in jobs:
                tool_payload(await session.call_tool("retain", retain_arguments(job)))
                progress.write(job.job_id + "\n")
                progress.flush()
                saved += 1
                if saved % 50 == 0:
                    logger.info("Saved %d/%d", saved, len(jobs))
                await asyncio.sleep(delay)
    return saved


def main() -> None:
    parser = argparse.ArgumentParser(description="Load rejected jobs from Odoo into Hive Mind")
    parser.add_argument("--url", default=os.getenv("ODOO_REJECTED_JOBS_ENDPOINT"),
                        help="Odoo rejected-jobs endpoint (default: ODOO_REJECTED_JOBS_ENDPOINT)")
    parser.add_argument("--refresh", action="store_true",
                        help=f"Download again instead of reusing {SNAPSHOT_PATH.name}")
    parser.add_argument("--include-rule-rejected", action="store_true",
                        help="Also load jobs rejected by the automatic rules")
    parser.add_argument("--limit", type=int, help="Load at most this many jobs (for a trial run)")
    parser.add_argument("--delay", type=float, default=0.5, help="Seconds between saves")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be saved, save nothing")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not args.url and (args.refresh or not SNAPSHOT_PATH.exists()):
        parser.error("set ODOO_REJECTED_JOBS_ENDPOINT in .env or pass --url")

    jobs, counts = select_jobs(get_rows(args.url, args.refresh), args.include_rule_rejected)
    done = read_progress()
    remaining = [job for job in jobs if job.job_id not in done]
    pending = remaining[: args.limit]
    logger.info("%s | already loaded: %d | to load now: %d",
                dict(counts), len(jobs) - len(remaining), len(pending))

    if args.dry_run:
        for job in pending[:3]:
            print(json.dumps(retain_arguments(job), indent=2))
        return

    saved = asyncio.run(load(pending, args.delay))
    logger.info("Done: %d job(s) saved to Hive Mind", saved)


if __name__ == "__main__":
    main()
