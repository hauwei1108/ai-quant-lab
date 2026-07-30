CREATE TABLE IF NOT EXISTS releases (
    release_id TEXT PRIMARY KEY,
    version TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('draft','frozen','canary','operational_ready','retired')),
    manifest_path TEXT NOT NULL,
    manifest_sha256 TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS release_bindings (
    release_id TEXT NOT NULL REFERENCES releases(release_id) ON DELETE RESTRICT,
    binding_name TEXT NOT NULL,
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    PRIMARY KEY (release_id, binding_name)
);

CREATE TABLE IF NOT EXISTS cycles (
    cycle_id TEXT PRIMARY KEY,
    release_id TEXT NOT NULL REFERENCES releases(release_id) ON DELETE RESTRICT,
    trading_date TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('planned','running','transaction_safe','governance_pending','completed','failed_closed')),
    runtime_mode TEXT NOT NULL CHECK (runtime_mode IN ('rehearsal','canary')),
    required_sessions_json TEXT NOT NULL,
    canary_eligible INTEGER NOT NULL DEFAULT 0 CHECK (canary_eligible IN (0,1)),
    failure_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (release_id, trading_date)
);

CREATE TABLE IF NOT EXISTS schedule_runs (
    schedule_run_id TEXT PRIMARY KEY,
    release_id TEXT NOT NULL REFERENCES releases(release_id) ON DELETE RESTRICT,
    cycle_id TEXT NOT NULL REFERENCES cycles(cycle_id) ON DELETE RESTRICT,
    schedule_id TEXT NOT NULL,
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    scheduled_at TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('due','claimed','running','terminal','expired')),
    claimant TEXT NOT NULL,
    claim_token_hash TEXT NOT NULL,
    claimed_at TEXT NOT NULL,
    lease_until TEXT NOT NULL,
    last_heartbeat_at TEXT,
    terminal_at TEXT,
    late INTEGER NOT NULL DEFAULT 0 CHECK (late IN (0,1)),
    outcome TEXT,
    transaction_state TEXT,
    governance_state TEXT,
    artifact_path TEXT,
    artifact_sha256 TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (release_id, cycle_id, schedule_id, attempt)
);

CREATE TABLE IF NOT EXISTS runtime_events (
    event_sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    release_id TEXT,
    cycle_id TEXT,
    schedule_id TEXT,
    payload_json TEXT NOT NULL,
    previous_event_hash TEXT,
    event_hash TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dependency_observations (
    observation_id TEXT PRIMARY KEY,
    release_id TEXT NOT NULL REFERENCES releases(release_id) ON DELETE RESTRICT,
    cycle_id TEXT NOT NULL REFERENCES cycles(cycle_id) ON DELETE RESTRICT,
    schedule_id TEXT NOT NULL,
    dependency_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('passed','failed','unknown')),
    evidence_path TEXT,
    evidence_sha256 TEXT,
    observed_at TEXT NOT NULL,
    UNIQUE (cycle_id, schedule_id, dependency_id)
);

CREATE TABLE IF NOT EXISTS artifact_outbox (
    outbox_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    event_id TEXT NOT NULL REFERENCES runtime_events(event_id) ON DELETE RESTRICT,
    artifact_kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending','exported','failed')),
    artifact_path TEXT,
    artifact_sha256 TEXT,
    created_at TEXT NOT NULL,
    exported_at TEXT
);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY,
    release_id TEXT REFERENCES releases(release_id) ON DELETE RESTRICT,
    cycle_id TEXT REFERENCES cycles(cycle_id) ON DELETE RESTRICT,
    schedule_id TEXT,
    severity TEXT NOT NULL CHECK (severity IN ('warning','critical','major_anomaly')),
    code TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open','acknowledged','resolved')),
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (release_id, cycle_id, schedule_id, code)
);

CREATE INDEX IF NOT EXISTS idx_schedule_cycle ON schedule_runs(cycle_id, schedule_id);
CREATE INDEX IF NOT EXISTS idx_schedule_lease ON schedule_runs(state, lease_until);
CREATE INDEX IF NOT EXISTS idx_events_cycle ON runtime_events(cycle_id, event_sequence);
CREATE INDEX IF NOT EXISTS idx_outbox_status ON artifact_outbox(status, created_at);

CREATE TRIGGER IF NOT EXISTS runtime_events_no_update
BEFORE UPDATE ON runtime_events
BEGIN
    SELECT RAISE(ABORT, 'runtime_events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS runtime_events_no_delete
BEFORE DELETE ON runtime_events
BEGIN
    SELECT RAISE(ABORT, 'runtime_events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS frozen_release_bindings_no_update
BEFORE UPDATE ON release_bindings
WHEN (SELECT state FROM releases WHERE release_id = OLD.release_id) <> 'draft'
BEGIN
    SELECT RAISE(ABORT, 'frozen release bindings are immutable');
END;

CREATE TRIGGER IF NOT EXISTS frozen_release_bindings_no_delete
BEFORE DELETE ON release_bindings
WHEN (SELECT state FROM releases WHERE release_id = OLD.release_id) <> 'draft'
BEGIN
    SELECT RAISE(ABORT, 'frozen release bindings are immutable');
END;
