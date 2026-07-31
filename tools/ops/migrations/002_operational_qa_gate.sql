CREATE TABLE IF NOT EXISTS release_qa_plans (
    release_id TEXT PRIMARY KEY REFERENCES releases(release_id) ON DELETE RESTRICT,
    qa_plan_id TEXT NOT NULL UNIQUE,
    plan_path TEXT NOT NULL,
    plan_sha256 TEXT NOT NULL,
    release_builder TEXT NOT NULL,
    qa_owner TEXT NOT NULL,
    bound_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS release_qa_decisions (
    release_id TEXT NOT NULL REFERENCES releases(release_id) ON DELETE RESTRICT,
    decision_target TEXT NOT NULL CHECK (decision_target IN ('canary_entry','operational_ready')),
    qa_decision_id TEXT NOT NULL UNIQUE,
    decision_path TEXT NOT NULL,
    decision_sha256 TEXT NOT NULL,
    qa_plan_id TEXT NOT NULL,
    qa_owner TEXT NOT NULL,
    bound_at TEXT NOT NULL,
    PRIMARY KEY (release_id, decision_target)
);

CREATE TRIGGER IF NOT EXISTS release_qa_plans_no_update
BEFORE UPDATE ON release_qa_plans
BEGIN
    SELECT RAISE(ABORT, 'release QA plans are immutable');
END;

CREATE TRIGGER IF NOT EXISTS release_qa_plans_no_delete
BEFORE DELETE ON release_qa_plans
BEGIN
    SELECT RAISE(ABORT, 'release QA plans are immutable');
END;

CREATE TRIGGER IF NOT EXISTS release_qa_decisions_no_update
BEFORE UPDATE ON release_qa_decisions
BEGIN
    SELECT RAISE(ABORT, 'release QA decisions are immutable');
END;

CREATE TRIGGER IF NOT EXISTS release_qa_decisions_no_delete
BEFORE DELETE ON release_qa_decisions
BEGIN
    SELECT RAISE(ABORT, 'release QA decisions are immutable');
END;

CREATE INDEX IF NOT EXISTS idx_release_qa_decisions_release
ON release_qa_decisions(release_id, decision_target);
