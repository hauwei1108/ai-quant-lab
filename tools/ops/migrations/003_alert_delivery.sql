ALTER TABLE alerts ADD COLUMN task_id TEXT;
ALTER TABLE alerts ADD COLUMN deduplication_key_sha256 TEXT;
ALTER TABLE alerts ADD COLUMN occurred_at TEXT;
ALTER TABLE alerts ADD COLUMN delivery_authorized INTEGER NOT NULL DEFAULT 0 CHECK (delivery_authorized IN (0,1));

CREATE UNIQUE INDEX IF NOT EXISTS idx_alerts_deduplication_key
ON alerts(deduplication_key_sha256)
WHERE deduplication_key_sha256 IS NOT NULL;

CREATE TABLE IF NOT EXISTS alert_delivery_events (
    delivery_event_sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    delivery_event_id TEXT NOT NULL UNIQUE,
    alert_id TEXT NOT NULL REFERENCES alerts(alert_id) ON DELETE RESTRICT,
    attempt INTEGER NOT NULL CHECK (attempt >= 1),
    provider TEXT NOT NULL CHECK (provider = 'gmail_api_oauth'),
    status TEXT NOT NULL CHECK (status IN ('attempting','delivered','failed','unknown')),
    deduplication_key_sha256 TEXT NOT NULL,
    provider_message_id_sha256 TEXT,
    provider_thread_id_sha256 TEXT,
    failure_class TEXT,
    occurred_at TEXT NOT NULL,
    provider_accepted_at TEXT,
    UNIQUE (alert_id, attempt, status)
);

CREATE INDEX IF NOT EXISTS idx_alert_delivery_events_alert
ON alert_delivery_events(alert_id, delivery_event_sequence);

CREATE TRIGGER IF NOT EXISTS alerts_no_update
BEFORE UPDATE ON alerts
BEGIN
    SELECT RAISE(ABORT, 'alerts are append-only');
END;

CREATE TRIGGER IF NOT EXISTS alerts_no_delete
BEFORE DELETE ON alerts
BEGIN
    SELECT RAISE(ABORT, 'alerts are append-only');
END;

CREATE TRIGGER IF NOT EXISTS alert_delivery_events_no_update
BEFORE UPDATE ON alert_delivery_events
BEGIN
    SELECT RAISE(ABORT, 'alert delivery events are append-only');
END;

CREATE TRIGGER IF NOT EXISTS alert_delivery_events_no_delete
BEFORE DELETE ON alert_delivery_events
BEGIN
    SELECT RAISE(ABORT, 'alert delivery events are append-only');
END;
