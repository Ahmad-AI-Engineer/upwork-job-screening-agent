# Upwork Job Agent

Decides whether a new Upwork job in the Odoo "New" stage is worth applying to.

The screening pipeline is a **LangGraph** state machine ([app/graph.py](app/graph.py)).
Each step is a node; the two dashed edges are conditional.

```
__start__ -> recall -> evaluate -.-> gate -.-> report -> __end__
                               '-> __end__  '-> __end__

recall    find similar past rejected jobs in Hive Mind (agent memory)
evaluate  the model decides: accepted / rejected + confidence 1-5 + reason
gate      confidence thresholds pick the Odoo state: accept / maybe / rejected
report    post the verdict to Odoo's callback
```

A job the model could not judge leaves after `evaluate`, and `report` only runs for
the webhook; the synchronous `/evaluate` endpoint returns the verdict instead.
Odoo files an `accept` under "To Apply", a `rejected` under "Rejected", and leaves
a `maybe` in "New" for a person.

### Odoo jobs are never rejected

Axiom takes every kind of Odoo work, so `gate` never returns `rejected` for a job
post that names Odoo. It returns `accept` when the model said accepted with
confidence 5, and `maybe` otherwise, which puts the job in front of a person.

The budget and location rules in the poller (`upwork-bd-agent-ui`, rules R1-R21)
still run on these jobs first and are deliberately left alone: every job is
filtered on budget and location, and this rule only governs what the agent does
with the ones that reach it.

Settings: `ODOO_WORK_KEYWORDS` (default `odoo`, comma-separated),
`ODOO_WORK_ACCEPT_MIN_CONFIDENCE` (default `5`), and `ODOO_WORK_NEVER_REJECT=false`
to switch the rule off.

Run `python scripts/show_graph.py` to print the graph as a Mermaid diagram.

One-time setup step: the existing rejected jobs are loaded from Odoo into
Hive Mind, so the agent has past examples to compare against.

This is a separate project. It does not change the existing poller
(`upwork-bd-agent-ui`).

## Layout

| Path | Purpose |
|---|---|
| `app/main.py` | FastAPI app: `POST /evaluate`, `GET /health` |
| `app/agent.py` | Builds the prompt and asks the LLM for a decision |
| `app/models.py` | `Job`, `PastJob` and `Decision` (the JSON returned to Odoo) |
| `app/memory.py` | Saves jobs to and searches Hive Mind, limited to the `upwork-job` tag |
| `app/hivemind.py` | Hive Mind MCP connection and OAuth (PKCE) sign-in |
| `app/reasons.py` | Plain-English text for the poller's R1-R21 rejection rules |
| `app/rejected_jobs.py` | Reads exported rejected jobs (JSON or CSV) |
| `app/config.py` | Settings read from `.env` |
| `prompts/system_prompt.md` | The agent's instructions; replace this file to change the prompt |
| `scripts/try_agent.py` | Runs the agent on three sample jobs (calls the LLM) |
| `scripts/hivemind_check.py` | Signs in to Hive Mind and lists its tools (writes nothing) |
| `scripts/load_rejected_jobs.py` | One-time load of rejected jobs into Hive Mind (resumable) |
| `tests/` | Offline tests; no LLM or network calls |

Hive Mind is a personal memory bank. Jobs are saved with the `upwork-job` tag and
searches use only that tag, so the agent never reads the account owner's other memories.

## Setup

```bash
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
```

Fill in `.env`: `OPENAI_API_KEY`, and `AGENT_API_KEY` (any long random string;
Odoo sends it in the `X-API-Key` header).

## Settings

Everything lives in `.env`; the defaults are in [app/config.py](app/config.py) and
the sections below explain the ones that need explaining.

| Setting | Default | What it does |
|---|---|---|
| `AGENT_MODEL` | `gpt-5.5` | Which model decides |
| `LLM_BASE_URL` | OpenAI | The provider, e.g. `https://openrouter.ai/api/v1` |
| `LLM_API_KEY` | — | Provider key; `OPENROUTER_API_KEY` or `OPENAI_API_KEY` are used if unset |
| `AGENT_EFFORT` | `medium` | Reasoning effort; empty for models without it |
| `AGENT_STRUCTURED_METHOD` | `json_schema` | `function_calling` for a model that cannot follow a schema |
| `AGENT_MAX_OUTPUT_TOKENS` | `1500` | Ceiling on one call's answer |
| `AGENT_TIMEOUT` | `120` | Seconds to wait for the model |
| `AGENT_MAX_RETRIES` | `2` | Retries on a provider error |
| `AGENT_API_KEY` | — | The key callers send as `X-API-Key` |
| `AGENT_REQUIRE_API_KEY` | `true` | **Off means the endpoints answer anyone who finds the URL.** Testing only |
| `ACCEPT_MIN_CONFIDENCE` | `4` | Confidence needed to apply without a person |
| `REJECT_MIN_CONFIDENCE` | `5` | Confidence needed to reject without a person |
| `ODOO_WORK_KEYWORDS` | `odoo` | Words that mark a job as Odoo work |
| `ODOO_WORK_NEVER_REJECT` | `true` | Odoo work is never rejected |
| `ODOO_WORK_ACCEPT_MIN_CONFIDENCE` | `5` | Confidence needed to apply to Odoo work |
| `ODOO_UPDATE_ENDPOINT` | — | Where the verdict is posted |
| `ODOO_DATABASE` | — | `X-Odoo-Database` header; empty for a host that resolves it itself |
| `ODOO_MIN_LEAD_ID` | `0` | Ignore jobs from the other Odoo instance; `0` accepts all |
| `ODOO_JOB_ID_FIELD` | `upwork_job_id` | The field Odoo identifies the lead by |
| `ODOO_API_KEY` | — | Sent to Odoo as `X-API-Key`, if it wants one |
| `ODOO_TIMEOUT` | `30` | Seconds to wait for the callback |
| `ODOO_MAX_RETRIES` | `3` | Callback attempts before giving up |
| `ODOO_RETRY_DELAY` | `2` | Seconds between them, multiplied by the attempt |

## Changing the LLM provider

The `evaluate` node talks to the model through `langchain-openai` over the Chat
Completions API (LangGraph is built on langchain-core and uses it for the model
call), so any OpenAI-compatible provider works without a code change. To move to
OpenRouter,
put this in `.env`:

```bash
LLM_BASE_URL=https://openrouter.ai/api/v1
OPENROUTER_API_KEY=sk-or-...
AGENT_MODEL=openai/gpt-5.5        # or any model OpenRouter lists
```

Two settings matter when the new model is not an OpenAI reasoning model:
leave `AGENT_EFFORT` empty (it has no reasoning setting to send), and set
`AGENT_STRUCTURED_METHOD=function_calling` if it cannot follow a JSON schema.
Run `scripts\try_agent.py` after switching to confirm decisions still look right.

### What a model costs here

`AGENT_MAX_OUTPUT_TOKENS` (1,500) caps what one call may return, so a model that
starts rambling cannot run up the bill. The figures come from measuring real job
posts rather than estimating: **273 input and 136 output tokens per job**, which on
`claude-haiku-5.5` put the whole 19,443-job backlog at **$0.75**. The bulk script
raises the cap in step with its batch size (`CLASSIFY_OUTPUT_TOKENS_PER_JOB`, 400).

Set the cap too low and the JSON is cut off mid-answer, which fails the call and
spends the input tokens for nothing — so it sits at roughly triple the measured
average, not at the average.

Before committing to a model, `scripts\compare_models.py` scores it against the
classifications already on record and reports the agreement, so the choice rests on
measured accuracy rather than price alone. `claude-haiku-5.5` agreed 90% of the
time against `gpt-5.5`, `mistral-nemo` 86%.

## Run

```bash
.venv\Scripts\python -m pytest -q                     # offline tests
.venv\Scripts\python -m uvicorn app.main:app --port 8000
.venv\Scripts\python scripts\hivemind_check.py        # first run opens a Zoho sign-in
```

Load rejected jobs (CSV/JSON columns: `job_id, title, description, flag_reasons, rejected_by`):

```bash
.venv\Scripts\python scripts\load_rejected_jobs.py rejected.csv --dry-run   # preview, saves nothing
.venv\Scripts\python scripts\load_rejected_jobs.py rejected.csv --limit 5   # small trial
.venv\Scripts\python scripts\load_rejected_jobs.py rejected.csv             # everything; safe to re-run
```

## Docker

Sign in to Hive Mind once on a machine with a browser (`scripts\hivemind_check.py`),
then copy `.secrets/` to the server next to `docker-compose.yml`.

```bash
docker compose up -d --build
```

The port binds to `127.0.0.1` by default; set `AGENT_BIND=0.0.0.0` in the shell to
expose it, ideally behind HTTPS.

## Database

Postgres holds the rejected jobs and the work-type classification of each, so the
results can be reviewed and queried rather than read out of a JSON file.

```bash
docker compose up -d db                               # starts Postgres on 127.0.0.1:5432
.venv\Scripts\python scripts\load_to_postgres.py      # loads data; safe to re-run
```

Set `POSTGRES_PASSWORD` in `.env` before the first start — the volume keeps whatever
password it was created with. `schema.sql` runs once, when that volume is created.

| Table | Rows |
|---|---|
| `rejected_jobs` | every rejected job, with `rule_rejected` and `loaded_to_hivemind` flags |
| `classifications` | the `mismatch` / `match` verdict and its reason, one row per job |
| `classified_jobs` | view joining the two: the table to review |

```sql
SELECT classification, count(*) FROM classifications GROUP BY 1;

SELECT title, classification, classification_reason
FROM classified_jobs WHERE classification = 'match' LIMIT 20;
```

## API

`POST /evaluate` with header `X-API-Key: <AGENT_API_KEY>`:

```json
{"job_id": "1020522728", "title": "AWS Cloud Infrastructure Specialist Needed", "description": "..."}
```

Response:

```json
{"job_id": "1020522728", "decision": "accepted", "confidence": 5,
 "reason": "Long-term AWS/Terraform role that fits our DevOps services.", "similar_jobs_used": 0}
```

Errors: `401` wrong or missing key, `422` invalid body, `502` the LLM gave no
usable answer, `503` `AGENT_API_KEY` not set on the server.

`POST /webhook/job` (or `/webhook`) answers straight away and judges afterwards:

```json
{"status": "accepted", "jobs_accepted": 2, "jobs_unreadable": 0, "jobs_skipped": 1}
```

`jobs_unreadable` counts rows with no id or no title. `jobs_skipped` counts jobs
from the other Odoo instance (see **Two Odoo instances** below). A request whose
rows were all skipped is still `202`: it was understood, not refused.

## Talking to Odoo

Odoo dispatches each new job to `POST /webhook/job` and does not wait: the LLM call
takes longer than a webhook should be held open, so the verdict goes back on Odoo's
own callback endpoint (`ODOO_UPDATE_ENDPOINT`) once it is ready.

```
Odoo  ──▶  POST /webhook/job        (202 Accepted, straight away)
agent ──▶  POST <ODOO_UPDATE_ENDPOINT>   (the verdict, when it is ready)
```

`/webhook` is accepted as well, because Odoo's cron posts there.

### Reaching the agent from outside

Odoo needs a public address for it, which `scripts/tunnel.py` provides with
Cloudflare:

```bash
.venv\Scripts\python scripts\tunnel.py --port 8000
```

It holds the tunnel open, writes the address to `data/tunnel_url.txt`, and starts a
new one if the tunnel drops. Two things are worth knowing. Cloudflare hands out a
**new URL every time**, so Odoo's configuration has to be updated whenever this
restarts — read the file, do not assume the old one. And registration goes through
`api.trycloudflare.com`, which from this network answers in about six seconds while
cloudflared waits five, so most attempts fail and the script simply keeps trying;
several failures in the log before one succeeds are normal, not a fault.

A **named** tunnel would avoid both problems — a fixed hostname and no retrying,
since it registers against `api.cloudflare.com`, which answers in well under a
second from here. It needs a domain served by Cloudflare's nameservers, which none
of ours are.

The callback body carries the three fields Odoo fills in on the lead:

```json
{"upwork_job_id": "~01abc", "ai_decision": "rejected",
 "ai_confidence": 5, "ai_reason": "Shopify store build, outside our services."}
```

`ai_decision` decides where the lead goes, and confidence decides how sure the
agent had to be to send the lead there unseen:

| `ai_decision` | Odoo moves the lead to | Sent when |
|---|---|---|
| `accept` | To Apply | accepted, confidence ≥ `ACCEPT_MIN_CONFIDENCE` (4) |
| `rejected` | Rejected, with the reason | rejected, confidence ≥ `REJECT_MIN_CONFIDENCE` (5) |
| `maybe` | stays in New, for a person | anything short of either |

A rejected lead is never looked at again, while an accepted one still passes the
person writing the proposal — so rejecting asks for more confidence than accepting.
Both thresholds are settings in `.env`.

If the agent fails or Odoo cannot be reached after `ODOO_MAX_RETRIES`, nothing is
sent and the lead stays in New, which is the safe resting place.

### Shadow mode: judge everything, move nothing

`ODOO_SHADOW_MODE=true` leaves **every** lead in New. The agent still does all of its
work — the same memory lookup, the same decision, the same confidence and reason —
but nothing it says moves a lead.

```json
{"upwork_job_id": "2125141293865157299", "ai_decision": "maybe",
 "ai_confidence": 5, "ai_reason": "Odoo 17 custom module development, a core service.",
 "ai_shadow_decision": "accept"}
```

`ai_decision` is the field Odoo files the lead on, so it carries the one value that
moves nothing. The verdict the agent actually reached goes in `ODOO_SHADOW_FIELD`
beside it.

This exists to watch the BD team rather than replace them. They move leads to "To
Apply" and "Rejected" themselves; the agent's opinion sits next to each lead without
acting on it; afterwards the two can be compared — which jobs the team applies to,
which it rejects, and where the agent agreed. An agent that moved the leads would be
marking its own work.

| Setting | Default | What it does |
|---|---|---|
| `ODOO_SHADOW_MODE` | `false` | On: no lead is ever moved |
| `ODOO_SHADOW_FIELD` | `ai_shadow_decision` | Odoo's field for the agent's own opinion |
| `ODOO_SHADOW_NEUTRAL` | `maybe` | What `ai_decision` carries instead |

Odoo needs that field to exist, or it arrives and is dropped — and the comparison
this mode is for cannot be made.

### Which database the callback reaches

One Odoo host can serve several databases, and it cannot tell from the hostname
which one a request is for: it answers `404 No database is selected` before it ever
looks for the route. `ODOO_DATABASE` names it in the `X-Odoo-Database` header.

Leave it **empty** for a host that resolves the database itself — sending the header
to one of those breaks it, which is the same `404` from the opposite cause. The two
Odoo instances we talk to differ on this, so it is worth probing a new endpoint both
ways before trusting either.

### Two Odoo instances

Staging and a developer's local instance both post here, and a verdict can only go
back to whichever `ODOO_UPDATE_ENDPOINT` names — so the other instance's jobs are
judged and then thrown away as `CRM Lead not found`.

Nothing in the payload says where a job came from; the two are field-for-field
identical. The only thing separating them is that their lead ids run in different
ranges, so `ODOO_MIN_LEAD_ID` drops anything below the line before it reaches the
model, and the webhook reports the count as `jobs_skipped`. A row with no lead id is
still judged — silence is not evidence it came from the other instance.

**Set it to match whichever instance `ODOO_UPDATE_ENDPOINT` points at, and set it to
`0` when there is only one.** Pointing the callback at one instance while the
threshold admits the other blocks everything.

This is a stopgap. The lower instance is catching up, and once it passes the
threshold both are let through again; a `source` field in the payload would settle
it properly.
