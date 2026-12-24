-- Storage for the rejected Upwork jobs and the work-type classification of each.
-- Docker runs this once, when the database volume is first created.

CREATE TABLE IF NOT EXISTS rejected_jobs (
    job_id             TEXT PRIMARY KEY,
    title              TEXT    NOT NULL,
    description        TEXT    NOT NULL DEFAULT '',
    skills             TEXT[]  NOT NULL DEFAULT '{}',
    job_type           TEXT,
    upwork_state       TEXT,
    upwork_flagged     TEXT,
    rejection_reason   TEXT,
    rejection_notes    TEXT,
    -- TRUE when a filter rule rejected the job and no person ever judged the work.
    rule_rejected      BOOLEAN NOT NULL DEFAULT FALSE,
    loaded_to_hivemind BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS classifications (
    job_id         TEXT PRIMARY KEY REFERENCES rejected_jobs(job_id) ON DELETE CASCADE,
    -- mismatch = the work type does not fit Axiom; match = it fits, so it was
    -- rejected for budget or location only.
    classification TEXT        NOT NULL CHECK (classification IN ('mismatch', 'match')),
    reason         TEXT        NOT NULL,
    model          TEXT        NOT NULL,
    classified_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS classifications_classification_idx
    ON classifications (classification);
CREATE INDEX IF NOT EXISTS rejected_jobs_rule_rejected_idx
    ON rejected_jobs (rule_rejected);

-- The review table: one row per classified job, job details and verdict together.
CREATE OR REPLACE VIEW classified_jobs AS
SELECT j.job_id,
       j.title,
       c.classification,
       c.reason AS classification_reason,
       j.rejection_reason,
       j.skills,
       j.job_type,
       j.loaded_to_hivemind,
       c.model,
       c.classified_at,
       j.description
FROM rejected_jobs j
JOIN classifications c USING (job_id);
