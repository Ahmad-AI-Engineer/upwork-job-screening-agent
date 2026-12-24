"""Classify the 19,446 rule-rejected jobs by work-type fit using gpt-5.5.

Jobs whose work type does NOT match Axiom's services ("mismatch") are useful
negative examples and will be loaded into Hive Mind.  Jobs whose work type
DOES match ("match") were rejected only for budget or location, so loading
them would teach the agent the wrong lesson.

Processes jobs in batches of 10 for efficiency.  Safe to stop and re-run:
results are saved after every batch to data/classifications.json.

    .venv\\Scripts\\python scripts\\classify_rule_rejected.py --dry-run
    .venv\\Scripts\\python scripts\\classify_rule_rejected.py --limit 50
    .venv\\Scripts\\python scripts\\classify_rule_rejected.py
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import build_llm  # noqa: E402
from app.config import AGENT_STRUCTURED_METHOD, BASE_DIR, load_dotenv  # noqa: E402
from app.hivemind import hivemind_session  # noqa: E402
from app.memory import retain_arguments, tool_payload  # noqa: E402
from app.models import PastJob  # noqa: E402
from app.rejected_jobs import is_rule_rejected, is_useful_example  # noqa: E402

load_dotenv(BASE_DIR / ".env")

logger = logging.getLogger("classify")

SNAPSHOT_PATH = BASE_DIR / "data" / "rejected_jobs.json"
RESULTS_PATH = BASE_DIR / "data" / "classifications.json"
LOADED_IDS_PATH = BASE_DIR / "data" / "loaded_job_ids.txt"
CLASSIFY_PROMPT_PATH = BASE_DIR / "prompts" / "classify_prompt.md"

BATCH_SIZE = 10
DEFAULT_MODEL = os.getenv("AGENT_MODEL", "gpt-5.5")
# Measured on real job posts: a verdict averages ~136 output tokens, the longest
# batch of ten came to ~1,560. 400 per job is roughly triple the average, which
# caps a runaway answer without ever cutting off a real one.
OUTPUT_TOKENS_PER_JOB = int(os.getenv("CLASSIFY_OUTPUT_TOKENS_PER_JOB", "400"))


# ---------------------------------------------------------------------------
# Pydantic models for structured output
# ---------------------------------------------------------------------------

class SingleClassification(BaseModel):
    index: int = Field(description="The job's position in the batch (0-based)")
    classification: Literal["mismatch", "match"] = Field(
        description="mismatch = work type does not fit Axiom, match = work type fits"
    )
    reason: str = Field(description="One sentence naming the deciding factor")


class BatchResult(BaseModel):
    results: list[SingleClassification]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def load_snapshot() -> list[dict]:
    if not SNAPSHOT_PATH.exists():
        raise FileNotFoundError(f"Snapshot not found: {SNAPSHOT_PATH}")
    return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))


def load_results() -> dict[str, dict]:
    if RESULTS_PATH.exists():
        return json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    return {}


def save_results(results: dict[str, dict]) -> None:
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")


def load_already_loaded_ids() -> set[str]:
    if not LOADED_IDS_PATH.exists():
        return set()
    return {line.strip() for line in LOADED_IDS_PATH.read_text().splitlines() if line.strip()}


def get_rule_rejected_jobs(rows: list[dict]) -> list[dict]:
    seen: set[str] = set()
    jobs = []
    for row in rows:
        if not is_rule_rejected(row) or not is_useful_example(row):
            continue
        job_id = str(row.get("upwork_job_id") or "").strip()
        title = str(row.get("title") or "").strip()
        if not job_id or not title or job_id in seen:
            continue
        seen.add(job_id)
        jobs.append(row)
    return jobs


def build_batch_message(batch: list[dict]) -> str:
    parts = ["Classify these jobs:\n"]
    for i, row in enumerate(batch):
        title = str(row.get("title") or "").strip()
        desc = str(row.get("description") or "").strip()[:500]
        skills = row.get("skills") or []
        skill_str = ", ".join(map(str, skills)) if skills else "none listed"
        parts.append(
            f'<job index="{i}">\n'
            f"Title: {title}\n"
            f"Description: {desc}\n"
            f"Skills: {skill_str}\n"
            f"</job>\n"
        )
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Classification via OpenAI
# ---------------------------------------------------------------------------

def classify_batch(chain, batch: list[dict], system_prompt: str) -> list[SingleClassification]:
    result = chain.invoke([
        SystemMessage(content=system_prompt),
        HumanMessage(content=build_batch_message(batch)),
    ])
    if not isinstance(result, BatchResult):
        raise RuntimeError("Model returned no usable classification")
    return result.results


# ---------------------------------------------------------------------------
# Hive Mind loading
# ---------------------------------------------------------------------------

def to_past_job_from_classification(row: dict, reason: str) -> PastJob | None:
    job_id = str(row.get("upwork_job_id") or "").strip()
    title = str(row.get("title") or "").strip()
    if not job_id or not title:
        return None
    description = str(row.get("description") or "").strip()
    skills = row.get("skills") or []
    if skills:
        description += "\nSkills: " + ", ".join(map(str, skills))
    return PastJob(
        job_id=job_id,
        title=title,
        description=description,
        decision="rejected",
        reason=f"Work type mismatch: {reason}",
    )


async def load_to_hivemind(jobs: list[PastJob], delay: float, workers: int = 1) -> int:
    """Save each job to Hive Mind, several at a time.

    One save takes seconds, so running them one after another would take most of a
    day. Progress is written as each job lands, which is what makes a stopped run
    resumable.
    """
    LOADED_IDS_PATH.parent.mkdir(parents=True, exist_ok=True)
    saved = 0
    limit = asyncio.Semaphore(workers)
    write_lock = asyncio.Lock()

    async with hivemind_session() as session:
        with LOADED_IDS_PATH.open("a") as progress:

            async def save(job: PastJob) -> None:
                nonlocal saved
                async with limit:
                    try:
                        tool_payload(await session.call_tool("retain", retain_arguments(job)))
                    except Exception as exc:
                        logger.error("Job %s not saved: %s", job.job_id, exc)
                        return
                    if delay:
                        await asyncio.sleep(delay)
                async with write_lock:
                    progress.write(job.job_id + "\n")
                    progress.flush()
                    saved += 1
                    if saved % 50 == 0:
                        logger.info("Loaded %d/%d to Hive Mind", saved, len(jobs))

            await asyncio.gather(*(save(job) for job in jobs))
    return saved


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Classify rule-rejected jobs by work-type fit")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"OpenAI model (default: {DEFAULT_MODEL})")
    parser.add_argument("--limit", type=int, help="Classify at most this many jobs")
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE, help="Jobs per API call")
    parser.add_argument("--delay", type=float, default=0.3, help="Seconds between API calls")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be sent, classify nothing")
    parser.add_argument("--load", action="store_true", help="After classifying, load mismatches into Hive Mind")
    parser.add_argument("--load-only", action="store_true",
                        help="Skip classifying and only load what is already classified")
    parser.add_argument("--load-delay", type=float, default=0.5, help="Seconds between Hive Mind saves")
    parser.add_argument("--workers", type=int, default=1, help="Hive Mind saves to run at once")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    system_prompt = CLASSIFY_PROMPT_PATH.read_text(encoding="utf-8").strip()
    rows = load_snapshot()
    logger.info("Snapshot: %d rows", len(rows))

    rule_jobs = get_rule_rejected_jobs(rows)
    logger.info("Rule-rejected (useful): %d", len(rule_jobs))

    already_done = load_results()
    already_loaded = load_already_loaded_ids()
    remaining = [r for r in rule_jobs if str(r["upwork_job_id"]) not in already_done
                 and str(r["upwork_job_id"]) not in already_loaded]
    pending = remaining[: args.limit] if args.limit else remaining
    logger.info("Already classified: %d | Already in Hive Mind: %d | To classify now: %d",
                len(already_done), len(already_loaded), len(pending))

    if args.dry_run:
        sample = pending[:args.batch_size]
        print("\n--- Sample batch message ---")
        print(build_batch_message(sample))
        print(f"\n--- Would classify {len(pending)} jobs in {-(-len(pending) // args.batch_size)} batches ---")
        return

    if args.load_only:
        logger.info("Load only: leaving %d job(s) unclassified", len(pending))
    elif not pending:
        logger.info("Nothing to classify")
    else:
        # One job's verdict runs ~136 output tokens on real posts, so the cap is set
        # per job with room to spare; too tight a cap truncates the JSON and loses
        # the whole batch along with the input tokens already paid for.
        chain = build_llm(
            args.model, max_output_tokens=args.batch_size * OUTPUT_TOKENS_PER_JOB
        ).with_structured_output(BatchResult, method=AGENT_STRUCTURED_METHOD)

        batches = [pending[i:i + args.batch_size] for i in range(0, len(pending), args.batch_size)]
        results = already_done.copy()
        classified = 0
        errors = 0
        t0 = time.time()

        for batch_num, batch in enumerate(batches, 1):
            try:
                classifications = classify_batch(chain, batch, system_prompt)
                for c in classifications:
                    if 0 <= c.index < len(batch):
                        job_id = str(batch[c.index]["upwork_job_id"])
                        results[job_id] = {
                            "classification": c.classification,
                            "reason": c.reason,
                            "title": str(batch[c.index].get("title") or ""),
                        }
                        classified += 1
            except Exception as e:
                logger.error("Batch %d failed: %s", batch_num, e)
                errors += 1

            if batch_num % 10 == 0 or batch_num == len(batches):
                save_results(results)
                elapsed = time.time() - t0
                logger.info("Batch %d/%d | classified: %d | errors: %d | %.0fs elapsed",
                            batch_num, len(batches), classified, errors, elapsed)

            time.sleep(args.delay)

        save_results(results)

    # Summary
    all_results = load_results()
    mismatch = sum(1 for v in all_results.values() if v["classification"] == "mismatch")
    match = sum(1 for v in all_results.values() if v["classification"] == "match")
    logger.info("Classification totals: %d mismatch, %d match, %d total", mismatch, match, len(all_results))

    if not (args.load or args.load_only):
        logger.info("Pass --load to load %d mismatch jobs into Hive Mind", mismatch)
        return

    # Load mismatches to Hive Mind
    to_load = []
    for row in rule_jobs:
        job_id = str(row["upwork_job_id"])
        if job_id in already_loaded:
            continue
        entry = all_results.get(job_id)
        if entry and entry["classification"] == "mismatch":
            pj = to_past_job_from_classification(row, entry["reason"])
            if pj:
                to_load.append(pj)

    logger.info("Loading %d mismatch jobs to Hive Mind (skipping %d already loaded)",
                len(to_load), len(already_loaded))

    # A dropped connection kills the whole session, so the run picks itself up from
    # what is already on disk rather than losing the jobs still to go.
    total = 0
    while to_load:
        try:
            total += asyncio.run(load_to_hivemind(to_load, args.load_delay, args.workers))
            break
        except Exception as exc:
            logger.warning("Load interrupted (%s); retrying in 30s", exc)
            time.sleep(30)
            done = load_already_loaded_ids()
            to_load = [job for job in to_load if job.job_id not in done]
            logger.info("Resuming with %d job(s) left", len(to_load))
    logger.info("Done: %d job(s) saved to Hive Mind", total)


if __name__ == "__main__":
    main()
