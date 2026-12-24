### Complete End-to-End Pipeline
    [Upwork MCP Ingestion]
            │
            ├──▶ QUALIFICATION RULES (21 Rules)
            │         │
            │         ├── [UNFILTERED / DISQUALIFIED]
            │         │         │
            │         │         ▼
            │         │   Shifts directly to "Rejected" state (upwork_state = 'rejected')
            │         │   ├── Category: "Disqualified by Qualification Rules" (crm.lost.reason)
            │         │   └── Notes: Exact rule(s) that matched (e.g. "R14: Hire rate < 30%")
            │         │   └── Ready for /api/upwork/rejected-jobs training export
            │         │
            │         └── [FILTERED / QUALIFIED]
            │                   │
            │                   ▼
            │             Enters "New" state (upwork_state = 'new', upwork_flagged = 'filtered')
            │                   │
            │                   ▼
            └─────────────▶ [Auto-Dispatch to AI Agent Webhook] (upwork_desk.webhook_url)
                                        │
                                        ▼
                                [AI Agent Evaluates]
                                        │
                                        ▼
    [Inbound Callback: /api/upwork/ai-evaluation]
            │  (ai_decision, ai_confidence, ai_reason)
            ▼
    [Automatic State Shift]:
      ├── "accept"   ➔ Shifts to "To Apply" (ready for proposal creation)
      ├── "maybe"    ➔ Stays in "New" (for human review)
      └── "rejected" ➔ Shifts to "Rejected"
                         ├── Category: "Rejected by AI Agent" (crm.lost.reason)
                         └── Notes: ai_reason provided by the agent
  ──────
