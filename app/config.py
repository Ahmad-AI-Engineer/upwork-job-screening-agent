from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

def _number(name: str, default: float) -> float:
    """Read a numeric setting, falling back to the default rather than failing to start."""
    try:
        return float(os.getenv(name) or default)
    except ValueError:
        return default


AGENT_MODEL = os.getenv("AGENT_MODEL", "gpt-5.5")
# Reasoning effort for the model: low, medium or high. Leave empty for models without reasoning.
AGENT_EFFORT = os.getenv("AGENT_EFFORT", "medium").strip()
AGENT_TIMEOUT = _number("AGENT_TIMEOUT", 120)
AGENT_MAX_RETRIES = int(_number("AGENT_MAX_RETRIES", 2))

# A ceiling on what one call may return, so a model that starts rambling cannot run
# up the bill. Measured on real job posts, one job's answer averages ~420 output
# tokens and the longest seen was ~680, so this leaves room to spare. Set it too low
# and the JSON is cut off mid-answer, which fails the whole call and spends the input
# tokens for nothing: the bulk script raises it in step with its batch size.
AGENT_MAX_OUTPUT_TOKENS = int(_number("AGENT_MAX_OUTPUT_TOKENS", 1500))
# How the model is made to answer in the Decision shape. json_schema is strongest;
# switch to function_calling for a provider whose models do not support it.
AGENT_STRUCTURED_METHOD = os.getenv("AGENT_STRUCTURED_METHOD", "json_schema")

# The provider is a setting, not a code change: leave LLM_BASE_URL unset for OpenAI,
# or set it to https://openrouter.ai/api/v1 for OpenRouter.
LLM_BASE_URL = os.getenv("LLM_BASE_URL") or None
LLM_API_KEY = os.getenv("LLM_API_KEY") or os.getenv("OPENROUTER_API_KEY") or os.getenv("OPENAI_API_KEY")

# Testing only. With this off the endpoints answer anyone who finds the URL, which
# on a public tunnel means the internet. Turn it back on before production.
AGENT_REQUIRE_API_KEY = (os.getenv("AGENT_REQUIRE_API_KEY", "true").strip().lower()
                         not in ("false", "0", "no", "off"))

# How sure the agent must be before Odoo files the lead without a person seeing it.
# Rejecting is the one-way door, so it asks for more certainty than accepting does.
# Both are settings: tightening or loosening the gate is a number here, not a code change.
REJECT_MIN_CONFIDENCE = int(_number("REJECT_MIN_CONFIDENCE", 5))
ACCEPT_MIN_CONFIDENCE = int(_number("ACCEPT_MIN_CONFIDENCE", 4))

# Axiom takes every kind of Odoo work, so a job that names Odoo is never rejected
# by the agent: it is applied for or put in front of a person. The bar to apply
# without a person is higher here than the ordinary accept, because the rule holds
# the job back from rejection rather than vouching for it.
# The budget and location rules upstream still apply to these jobs; this only
# governs what the agent does with the ones that reach it.
ODOO_WORK_KEYWORDS = tuple(
    word.strip().lower()
    for word in os.getenv("ODOO_WORK_KEYWORDS", "odoo").split(",")
    if word.strip()
)
ODOO_WORK_NEVER_REJECT = (os.getenv("ODOO_WORK_NEVER_REJECT", "true").strip().lower()
                          not in ("false", "0", "no", "off"))
ODOO_WORK_ACCEPT_MIN_CONFIDENCE = int(_number("ODOO_WORK_ACCEPT_MIN_CONFIDENCE", 5))

# Where the decision is sent back to Odoo, which files the lead on what it says.
ODOO_UPDATE_ENDPOINT = os.getenv("ODOO_UPDATE_ENDPOINT", "").strip()
ODOO_API_KEY = os.getenv("ODOO_API_KEY", "").strip()
# Odoo identifies the lead by one of these; the name is still to be confirmed with Waiz.
ODOO_JOB_ID_FIELD = os.getenv("ODOO_JOB_ID_FIELD", "upwork_job_id").strip()
# An Odoo serving several databases cannot tell from the hostname which one a request
# is for, and answers 404 "No database is selected" before it ever looks for the
# route. Naming the database in this header is how it is told. Left empty for an Odoo
# that serves one database or picks it from the host.
ODOO_DATABASE = os.getenv("ODOO_DATABASE", "").strip()

# Two Odoo instances post to this service at once, and a verdict can only go back to
# one of them, so jobs from the other are judged and then thrown away. Nothing in the
# payload says which instance sent it -- the two are field-for-field identical -- and
# the only thing that separates them is that their lead ids run in different ranges.
# A job whose lead id falls below this is skipped before it costs anything.
#
# This is a stopgap and it will stop working: the lower instance is catching up, and
# once it passes this number both will be let through again. A "source" field in the
# payload would settle it properly. 0 accepts everything.
ODOO_MIN_LEAD_ID = int(_number("ODOO_MIN_LEAD_ID", 0))

# Shadow mode: judge every job as usual, but leave every lead in New for a person.
#
# The point is to watch the BD team. They move leads to "To Apply" or "Rejected"
# themselves, the agent's verdict is recorded beside them without acting, and the
# two can then be compared: what the agent would have done against what the team
# actually did. An agent that moved the leads would be grading its own work.
#
# ai_decision is the field Odoo files the lead on, so in this mode it always carries
# the one value that moves nothing, and the real verdict goes in ODOO_SHADOW_FIELD.
ODOO_SHADOW_MODE = (os.getenv("ODOO_SHADOW_MODE", "").strip().lower()
                    in ("1", "true", "yes", "on"))
# Odoo's field for the agent's own opinion. Waiz is adding it; the name is a setting
# so agreeing on one is a line in .env rather than a change here.
ODOO_SHADOW_FIELD = os.getenv("ODOO_SHADOW_FIELD", "ai_shadow_decision").strip()
# What ai_decision carries while shadow mode is on. "maybe" is what Odoo already
# understands as "leave it in New for a person".
ODOO_SHADOW_NEUTRAL = os.getenv("ODOO_SHADOW_NEUTRAL", "maybe").strip()
ODOO_TIMEOUT = _number("ODOO_TIMEOUT", 30)
ODOO_MAX_RETRIES = int(_number("ODOO_MAX_RETRIES", 3))
ODOO_RETRY_DELAY = _number("ODOO_RETRY_DELAY", 2)

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
POSTGRES_USER = os.getenv("POSTGRES_USER", "upwork").strip()
POSTGRES_DB = os.getenv("POSTGRES_DB", "upwork").strip()
POSTGRES_HOST = os.getenv("POSTGRES_HOST", "127.0.0.1").strip()
POSTGRES_PORT = os.getenv("POSTGRES_PORT", "5432").strip()
POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "").strip()
MEMORY_FALLBACK_TIMEOUT = _number("MEMORY_FALLBACK_TIMEOUT", 10)


def database_url() -> str | None:
    """Where the standby memory lives, or None when it is not configured."""
    if DATABASE_URL:
        return DATABASE_URL
    if not POSTGRES_PASSWORD:
        return None
    return (f"postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}"
            f"@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}")


SYSTEM_PROMPT_PATH = Path(os.getenv("SYSTEM_PROMPT_PATH", BASE_DIR / "prompts" / "system_prompt.md"))


def load_system_prompt() -> str:
    """Read the prompt from its file, so a new version is a file swap, not a code change."""
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()
