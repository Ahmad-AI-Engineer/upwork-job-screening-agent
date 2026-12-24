# Upwork Job Screening Agent

A LangGraph state machine that automatically decides whether a new Upwork job is worth applying to. Integrates with Odoo CRM and a semantic memory store (Hive Mind) to make confident, consistent decisions at scale.

```
__start__ → recall → evaluate ──→ gate ──→ report → __end__
                              ↘ __end__  ↘ __end__
```

| Node | What it does |
|---|---|
| `recall` | Finds similar past rejected jobs in semantic memory (Hive Mind) |
| `evaluate` | LLM decides: accepted / rejected + confidence 1–5 + reason |
| `gate` | Confidence threshold routes to: accept / maybe / rejected |
| `report` | Posts verdict back to Odoo via webhook |

---

## Tech Stack

| Layer | Technology |
|---|---|
| Agent | LangGraph state machine |
| LLM | Configurable (OpenRouter) |
| Memory | Hive Mind — semantic vector store of past rejected jobs |
| Integration | Odoo CRM (webhook in + verdict out) |
| API | FastAPI (sync `/evaluate` + async `/webhook`) |
| Deployment | Docker Compose |

---

## How it works

1. Odoo sends a new job to `/webhook` → `202 Accepted` immediately
2. Agent recalls similar past rejections from semantic memory
3. LLM evaluates fit: accepted / rejected with confidence 1–5
4. Gate applies thresholds: high confidence → `accept`/`reject`, low → `maybe`
5. Verdict posted back to Odoo CRM stage

A job the model cannot confidently judge exits after `evaluate` with no stage change — no false positives.

---

## Project Structure

```
app/
  graph.py        — LangGraph state machine (the core pipeline)
  nodes/          — Individual node implementations
  models.py       — Data models
db/               — Database schema and migrations
prompts/          — LLM prompt templates
scripts/          — Utility scripts
tests/            — Test suite
docs/             — Architecture documentation
```

---

## Quickstart

```bash
cp .env.example .env        # configure Odoo + LLM keys
docker compose up --build
```

---

## License

MIT
