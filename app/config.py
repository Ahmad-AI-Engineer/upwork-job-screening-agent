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

# Where the decision is sent back to Odoo, which files the lead on what it says.
ODOO_UPDATE_ENDPOINT = os.getenv("ODOO_UPDATE_ENDPOINT", "").strip()
ODOO_API_KEY = os.getenv("ODOO_API_KEY", "").strip()
# Odoo identifies the lead by one of these; the name is still to be confirmed with Waiz.
ODOO_JOB_ID_FIELD = os.getenv("ODOO_JOB_ID_FIELD", "upwork_job_id").strip()
ODOO_TIMEOUT = _number("ODOO_TIMEOUT", 30)
ODOO_MAX_RETRIES = int(_number("ODOO_MAX_RETRIES", 3))
ODOO_RETRY_DELAY = _number("ODOO_RETRY_DELAY", 2)

SYSTEM_PROMPT_PATH = Path(os.getenv("SYSTEM_PROMPT_PATH", BASE_DIR / "prompts" / "system_prompt.md"))


def load_system_prompt() -> str:
    """Read the prompt from its file, so a new version is a file swap, not a code change."""
    return SYSTEM_PROMPT_PATH.read_text(encoding="utf-8").strip()
