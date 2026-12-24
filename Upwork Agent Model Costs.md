# Upwork Agent — Ingestion Cost by Volume

What it costs to classify Upwork jobs and ingest the useful ones into Hive Mind, priced per volume of jobs rather than per run.

---

## What we measured

Every job is read by the model once: its title, description and skills go in, a verdict comes back. From the real data:

| | |
|---|---|
| Input per job | **203 tokens** — measured from the actual job posts |
| Output per job | **40 tokens** — the verdict, confidence and reason |
| Jobs still to classify | **10,313** |
| Already classified and ingested | 9,130 classified, 7,256 in Hive Mind |

Cost scales linearly with the number of jobs, so the table below is given per 1,000 jobs and can be read off for any volume.

---

## Cost by volume

All models below are accessed **through OpenRouter**, which hosts them and bills per token. We do not deploy or host any model ourselves.

| Model (via OpenRouter) | 1,000 jobs | 10,313 jobs | 50,000 jobs | 100,000 jobs |
|---|---|---|---|---|
| `mistralai/mistral-nemo` | $0.007 | **$0.07** | $0.35 | $0.70 |
| `google/gemma-3-12b-it` | $0.016 | $0.17 | $0.80 | $1.60 |
| `nvidia/nemotron-3.5-lightning` | $0.022 | $0.23 | $1.10 | $2.20 |
| `deepseek/deepseek-v4-flash` | $0.025 | $0.26 | $1.25 | $2.50 |
| `openai/gpt-5-nano` | $0.026 | $0.27 | $1.30 | $2.60 |
| `google/gemini-2.5-flash-lite` | $0.036 | $0.37 | $1.80 | $3.60 |
| `anthropic/claude-haiku-5.5` | $0.040 | **$0.41** | $2.00 | $4.00 |
| `nvidia/nemotron-3.5-super-vl` | $0.050 | $0.52 | $2.50 | $5.00 |
| `openai/gpt-5-mini` | $0.130 | $1.34 | $6.50 | $13.00 |
| `google/gemini-2.5-flash` | $0.160 | $1.65 | $8.00 | $16.00 |
| `mistralai/mistral-medium-3.1` | $0.177 | $1.82 | $8.85 | $17.70 |
| `anthropic/claude-sonnet-5.5` | $0.803 | $8.28 | $40.15 | $80.30 |
| `openai/gpt-5.5` — used previously | $2.206 | **$22.75** | $110.30 | $220.60 |

GPT-5.5 is a reasoning model and bills hidden thinking tokens on top of the visible answer, so its real figure runs roughly two to three times the row above — about **$57** for the 10,313 jobs. Every other model in the table bills only what it returns, so those figures hold.

---

## What "free" means on OpenRouter

Several models carry a `:free` listing alongside their paid one — for example `nvidia/nemotron-3.5-super-vl` at $0.150/$0.500 per million tokens and `nvidia/nemotron-3.5-super-vl:free` at $0. These are **not** models we download and run ourselves. They are the same hosted models, offered by OpenRouter at no token cost under a shared quota.

That quota is the limitation, and it applies **per account, not per model**:

| | |
|---|---|
| Requests per day | **50** until $10 of credits is purchased, then **1,000** |
| Requests per minute | 20 |
| Scope | One shared cap across every `:free` model on the account |

We verified this: once the daily cap was reached, every `:free` model returned the same rate-limit error, including all four Nemotron variants. Switching between free models does not reset anything.

So the `:free` listings are usable for testing and low volume, but they are not a route to ingesting 10,313 jobs at speed.

---

## Where we are now

The agent currently runs on **Google AI Studio (Gemini)**, which is a separate service from OpenRouter with its own free quota. End-to-end testing is complete on it: jobs arrive from Odoo, the agent decides, and the verdict moves the lead. Cost so far is **$0**.

---

## Recommendation

1. **Continue on the current setup** while volumes stay low. No spend is required today.
2. **For the 10,313-job ingestion**, the cheapest credible option is `mistralai/mistral-nemo` at **$0.07**, or `anthropic/claude-haiku-5.5` at **$0.41** if we prefer a better-known model.
3. **If we move to OpenRouter's paid models**, $10 of credits covers the full ingestion many times over and also lifts the shared free cap from 50 to 1,000 requests per day.

Before committing to any model we check it against the 9,130 jobs already classified and report its agreement percentage, so the choice rests on measured accuracy rather than price alone.

**These are estimates.** Input tokens are measured from the real job data and are reliable. Output tokens are projected, so actual spend will vary.
