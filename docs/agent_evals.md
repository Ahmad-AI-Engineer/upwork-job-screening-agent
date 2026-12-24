# Agent Evaluation Guide

## What does the agent do?

The agent looks at new Upwork jobs and decides: should we apply or not?

It returns three things:
- **Decision**: accepted or rejected
- **Confidence**: 1 to 5 (how sure it is)
- **Reason**: one sentence explaining why

**Auto-reject rule** (confirmed by Nofel):
- Confidence **4–5** → Agent automatically moves job to "Rejected"
- Confidence **1–3** → Job stays in "New" for BD team to review manually

---

## Tests we ran

### Test 1: Real jobs with memory

We tested the agent with Hive Mind memory connected:

| Job | Decision | Confidence | Why | Correct? |
|-----|----------|------------|-----|----------|
| Shopify store setup | Rejected | 5 | Past Shopify jobs were "Irrelevant" | ✅ Yes |
| Power BI finance dashboards | Accepted | 4 | Past Power BI rejections were only for low budget | ✅ Yes |

**The Power BI test is the most important one.** The agent saw that old Power BI jobs were rejected, but understood it was because of **budget**, not because the **work** was wrong. So it correctly accepted the new Power BI job. This means the agent won't make the mistake of rejecting good work just because a similar job had a low budget before.

### Test 2: Classification check (10 jobs)

We classified 10 rule-rejected jobs and checked each one:

| Job | Result | Correct? |
|-----|--------|----------|
| Google Business Profile / SEO | Mismatch | ✅ |
| Spanish AI Dubbing | Mismatch | ✅ |
| Korean AI Dubbing | Mismatch | ✅ |
| DevOps CI/CD setup | Match | ✅ |
| AI-Powered SaaS Platform | Match | ✅ |
| Customer Service Interview | Mismatch | ✅ |
| AI CRM Automation | Match | ✅ |
| Full-Stack Code Review | Mismatch | ✅ |
| SEO WordPress Website | Mismatch | ✅ |
| Gambling Content Writer | Mismatch | ✅ |

**10 out of 10 correct.**

---

## What we recommend next

### 1. Advice-only mode (1–2 weeks)

Before turning on full auto-reject:
- Let the agent run but **don't auto-reject** anything
- BD team makes the final call as usual
- Compare agent's decisions with human decisions
- Fix any issues before going live

### 2. Backtest on Applied jobs

- Take the ~1,676 jobs the BD team already applied to
- Run the agent on them
- The agent should accept most of them
- Any wrong rejection = a problem to fix
- **Target**: 90%+ acceptance rate on these known-good jobs

### 3. Golden set (future)

- Pick ~200 jobs by hand (clear accepts, clear rejects, tricky ones)
- Re-run the agent on this set after any changes to the prompt or memory
- Only go live with a new version if it passes this test

---

## Numbers to watch

| What | Meaning | Target |
|------|---------|--------|
| Precision | Of jobs agent rejected, how many were truly bad? | 95%+ |
| Recall | Of truly bad jobs, how many did the agent catch? | 80%+ |
| False negatives | Good jobs the agent wrongly rejected | Less than 5% |
| Confidence accuracy | High-confidence decisions should be more accurate | Yes |
