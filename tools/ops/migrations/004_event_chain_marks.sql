-- A verified prefix of the append-only runtime_events chain. The Runtime
-- rewrites this single row after every successful verification so routine
-- readers (health check, tick status, Dashboard) hash only the events appended
-- after it. It is a cache, not evidence: runtime_events stays append-only and
-- a full verification from the first row ignores this table.
CREATE TABLE IF NOT EXISTS runtime_event_chain_marks (
    mark_id INTEGER PRIMARY KEY CHECK (mark_id = 1),
    event_sequence INTEGER NOT NULL,
    event_hash TEXT NOT NULL,
    event_count INTEGER NOT NULL,
    verified_at TEXT NOT NULL
);
