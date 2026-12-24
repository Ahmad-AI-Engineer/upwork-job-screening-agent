"""Check a cheaper model against the gpt-5.5 classifications we already trust.

Runs a sample of already-classified jobs through another model and reports how
often the two agree, so a model is chosen on evidence rather than on price alone.

    .venv\\Scripts\\python scripts\\compare_models.py --model anthropic/claude-haiku-5.5
    .venv\\Scripts\\python scripts\\compare_models.py --model openai/gpt-5-mini --sample 200
"""
from __future__ import annotations

import argparse
import logging
import random
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import build_llm  # noqa: E402
from app.config import AGENT_STRUCTURED_METHOD, BASE_DIR, load_dotenv  # noqa: E402
from scripts.classify_rule_rejected import (  # noqa: E402
    BatchResult,
    classify_batch,
    get_rule_rejected_jobs,
    load_results,
    load_snapshot,
)

load_dotenv(BASE_DIR / ".env")

logger = logging.getLogger("compare")

CLASSIFY_PROMPT_PATH = BASE_DIR / "prompts" / "classify_prompt.md"


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare a model against the existing classifications")
    parser.add_argument("--model", required=True, help="Model to test, e.g. anthropic/claude-haiku-5.5")
    parser.add_argument("--sample", type=int, default=100, help="How many classified jobs to re-check")
    parser.add_argument("--batch-size", type=int, default=10, help="Jobs per API call")
    parser.add_argument("--delay", type=float, default=3.0, help="Seconds between calls (3 suits free models)")
    parser.add_argument("--effort", default="", help="Reasoning effort; leave empty for models without it")
    parser.add_argument("--seed", type=int, default=7, help="Sample seed, so runs stay comparable")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    baseline = load_results()
    if not baseline:
        raise SystemExit("No existing classifications to compare against")

    by_id = {str(r["upwork_job_id"]): r for r in get_rule_rejected_jobs(load_snapshot())}
    shared = sorted(set(baseline) & set(by_id))
    random.Random(args.seed).shuffle(shared)
    sample_ids = shared[: args.sample]
    logger.info("Comparing %s against gpt-5.5 on %d jobs", args.model, len(sample_ids))

    system_prompt = CLASSIFY_PROMPT_PATH.read_text(encoding="utf-8").strip()
    chain = build_llm(args.model, args.effort).with_structured_output(
        BatchResult, method=AGENT_STRUCTURED_METHOD
    )

    agree = 0
    checked = 0
    failed = 0
    disagreements: list[tuple[str, str, str]] = []
    rows = [by_id[j] for j in sample_ids]
    batches = [rows[i:i + args.batch_size] for i in range(0, len(rows), args.batch_size)]

    for n, batch in enumerate(batches, 1):
        try:
            results = classify_batch(chain, batch, system_prompt)
        except Exception as exc:
            logger.error("Batch %d failed: %s", n, exc)
            failed += 1
            time.sleep(args.delay)
            continue

        for c in results:
            if not 0 <= c.index < len(batch):
                continue
            job_id = str(batch[c.index]["upwork_job_id"])
            expected = baseline[job_id]["classification"]
            checked += 1
            if c.classification == expected:
                agree += 1
            else:
                disagreements.append((batch[c.index].get("title", ""), expected, c.classification))

        logger.info("Batch %d/%d | agreement so far: %d/%d", n, len(batches), agree, checked)
        time.sleep(args.delay)

    if not checked:
        raise SystemExit(f"{args.model} returned nothing usable ({failed} failed batches)")

    print(f"\n=== {args.model} vs gpt-5.5 ===")
    print(f"Agreement: {agree}/{checked} ({100 * agree / checked:.1f}%)")
    if failed:
        print(f"Failed batches: {failed}")
    if disagreements:
        print(f"\nDisagreements (showing up to 15 of {len(disagreements)}):")
        for title, expected, got in disagreements[:15]:
            print(f"  gpt-5.5={expected:<9} {args.model.split('/')[-1]}={got:<9} {title[:60]}")


if __name__ == "__main__":
    main()
