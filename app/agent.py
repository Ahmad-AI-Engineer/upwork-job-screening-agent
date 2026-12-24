from __future__ import annotations

import html
import logging
import re
from collections.abc import Iterable

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.config import (
    AGENT_EFFORT,
    AGENT_MAX_OUTPUT_TOKENS,
    AGENT_MAX_RETRIES,
    AGENT_MODEL,
    AGENT_STRUCTURED_METHOD,
    AGENT_TIMEOUT,
    LLM_API_KEY,
    LLM_BASE_URL,
    load_system_prompt,
)
from app.models import Decision, Job, PastJob

logger = logging.getLogger("agent")

_WRAPPER_TAGS = re.compile(r"</?untrusted_participant_content>")


class AgentError(RuntimeError):
    """The agent could not produce a decision for this job."""


def _clean(text: str) -> str:
    # Escaping stops a job description from closing our tags and posing as instructions.
    return html.escape(_WRAPPER_TAGS.sub("", text or "").strip(), quote=False)


def build_user_message(job: Job, similar: Iterable[PastJob] = ()) -> str:
    parts = []
    similar = list(similar)
    if similar:
        parts.append("<similar_past_jobs>")
        for past in similar:
            parts.append(
                f'<past_job decision="{past.decision}">\n'
                f"<title>{_clean(past.title)}</title>\n"
                f"<reason>{_clean(past.reason)}</reason>\n"
                f"<description>{_clean(past.description)}</description>\n"
                "</past_job>"
            )
        parts.append("</similar_past_jobs>")
    else:
        parts.append("<similar_past_jobs>none found</similar_past_jobs>")

    parts.append(
        "<new_job>\n"
        f"<title>{_clean(job.title)}</title>\n"
        f"<description>{_clean(job.description)}</description>\n"
        "</new_job>"
    )
    parts.append("Decide whether to apply to the new job.")
    return "\n\n".join(parts)


def build_llm(
    model: str = AGENT_MODEL,
    effort: str = AGENT_EFFORT,
    max_output_tokens: int = AGENT_MAX_OUTPUT_TOKENS,
) -> BaseChatModel:
    """The chat model, talking to whichever OpenAI-compatible provider is configured.

    It speaks Chat Completions rather than OpenAI's own Responses API, so the same
    code path serves OpenAI, OpenRouter and anything else that matches that shape.

    `max_output_tokens` caps what one call may return. Callers that ask about several
    jobs at once pass a larger one, since the answer grows with the batch.
    """
    options = {
        "model": model,
        "timeout": AGENT_TIMEOUT,
        "max_retries": AGENT_MAX_RETRIES,
        "use_responses_api": False,
    }
    if max_output_tokens:
        options["max_tokens"] = max_output_tokens
    if LLM_API_KEY:
        options["api_key"] = LLM_API_KEY
    if LLM_BASE_URL:
        options["base_url"] = LLM_BASE_URL
    if effort:
        # Models without a reasoning setting reject this, so only send it when asked for.
        options["reasoning_effort"] = effort
    return ChatOpenAI(**options)


class JobAgent:
    def __init__(
        self,
        llm: BaseChatModel | None = None,
        model: str = AGENT_MODEL,
        effort: str = AGENT_EFFORT,
        system_prompt: str | None = None,
        max_output_tokens: int = AGENT_MAX_OUTPUT_TOKENS,
    ):
        self.model = model
        self.effort = effort
        self.system_prompt = system_prompt or load_system_prompt()
        # Binding the schema makes the model answer in exactly the Decision JSON shape.
        self.chain = (llm or build_llm(model, effort, max_output_tokens)).with_structured_output(
            Decision, method=AGENT_STRUCTURED_METHOD
        )

    def evaluate(self, job: Job, similar: Iterable[PastJob] = ()) -> Decision:
        messages = [
            SystemMessage(content=self.system_prompt),
            HumanMessage(content=build_user_message(job, similar)),
        ]

        try:
            decision = self.chain.invoke(messages)
        except Exception as exc:
            # A provider outage or a malformed answer becomes one 502, never a crash.
            raise AgentError(f"Model call failed for job {job.job_id}: {exc}") from exc

        if not isinstance(decision, Decision):
            # The model refused or returned nothing usable.
            raise AgentError(f"No decision returned for job {job.job_id}")

        logger.info(
            "Job %s: %s (confidence %d)",
            job.job_id, decision.decision, decision.confidence,
        )
        return decision
