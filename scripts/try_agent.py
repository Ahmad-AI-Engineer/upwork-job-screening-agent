"""Run the agent on a few sample jobs and print its decisions.

The titles come from real Odoo leads; the descriptions and the past job are
made up for testing. This calls the OpenAI API, so each run costs a few cents.

    .venv\\Scripts\\python scripts\\try_agent.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import JobAgent  # noqa: E402
from app.models import Job, PastJob  # noqa: E402

PAST_HUBSPOT = PastJob(
    job_id="past-1",
    title="HubSpot CRM workflow setup",
    description="Set up deal pipelines and email sequences in HubSpot.",
    reason="Other-CRM work (HubSpot); we only take Odoo and NetSuite CRM projects.",
)

SAMPLES = [
    (
        Job(
            job_id="1020514381",
            title="Business Data Analyst Needed - Data Analysis & Power BI Dashboard",
            description="We have sales data in Excel and SQL Server. Clean it and build an "
            "interactive Power BI dashboard with monthly KPIs. Ongoing work possible.",
        ),
        [],
    ),
    (
        Job(
            job_id="1020465300",
            title="HubSpot Specialist Needed for Minor Updates & Customization",
            description="Small updates to our HubSpot properties and a couple of workflows. "
            "About 3 hours of work.",
        ),
        [PAST_HUBSPOT],
    ),
    (
        Job(
            job_id="5221897",
            title="AI Automation Developer - Self-Hosted Trucking Payroll",
            description="Automate driver payroll: read trip sheets, calculate pay with an "
            "LLM-assisted workflow, and post results to our accounting system.",
        ),
        [],
    ),
]


def main() -> None:
    agent = JobAgent()
    for job, similar in SAMPLES:
        decision = agent.evaluate(job, similar)
        print(f"\n{job.title}")
        print(json.dumps(decision.model_dump(), indent=2))


if __name__ == "__main__":
    main()
