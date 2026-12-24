# Agent Memory Setup

## What is this?

Our Upwork Job Agent has a memory — it remembers past rejected jobs. When a new job comes in, it checks: "Have we seen something like this before?" If yes, it uses that past experience to make a better decision.

We use **Hive Mind** (an MCP-based memory server) for this.

---

## How it works (simple version)

```
New job arrives → Agent searches memory → Finds similar past jobs → Makes decision
```

1. A new Upwork job lands in Odoo "New" stage
2. The agent asks Hive Mind: "Show me jobs similar to this one"
3. Hive Mind returns the top 3 matches
4. The agent reads why those were rejected and decides accordingly

---

## What we loaded into memory

### Phase 1 — Human-labeled jobs (1,666 jobs) ✅

These are jobs the BD team rejected **by hand** with a clear reason:

| Reason | Count |
|--------|-------|
| Irrelevant (wrong type of work) | 1,029 |
| Budget Too Low | 453 |
| We don't have the skills | 115 |
| Other reasons | 69 |
| **Total** | **1,666** |

**What we skipped:**
- "Found another Vendor", "Customer not responding" etc. — these don't tell us if the job was bad, just that we lost it.

### Phase 2 — Auto-rejected jobs, classified by LLM (19,443 jobs) 🔄

These jobs were rejected by automatic rules (low budget or wrong location). No human ever looked at them. We used **gpt-5.5** to check each one:

- **Mismatch** → The work itself doesn't fit Axiom (e.g., SEO, video editing) → Added to memory
- **Match** → The work fits Axiom, was rejected only for budget/location (e.g., Power BI with low budget) → Skipped

**Why skip "match" jobs?** If we loaded them, the agent would learn "Power BI jobs are bad" — but the problem was only the low budget, not the work type.

---

## How each job is stored

Every job in memory has:
- **Title** and **description** of the job
- **Reason** it was rejected
- **Tag**: `upwork-job` (keeps job data separate from personal memories)
- **Unique ID**: prevents duplicates if we run the loader again

---

## Key settings

| Setting | Value | Why |
|---------|-------|-----|
| Search returns | Top 3 matches | Enough context without overloading |
| Tag filter | `upwork-job` only | Agent only sees job data, not personal notes |
| Token limit | 2,000 | Fits 3 jobs with descriptions |

---

## Maintenance

- **Safe to re-run**: the loader skips jobs already in memory
- **Growing memory**: every new agent decision can be saved to memory too
- **Token refresh**: happens automatically. If expired after 90 days of no use, just re-authenticate once
