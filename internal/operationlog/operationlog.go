// Package operationlog records passive, redacted Paper/Live diagnostic events.
// Its interface deliberately has no error return: logging can observe a
// trading action but can never approve, reject, delay, or change that action.
package operationlog

import (
	"context"
	"crypto/rand"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"modernc.org/sqlite"
)

const SchemaVersion = 1

var tokenPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9._:-]{0,127}$`)
var forbiddenDetailKey = regexp.MustCompile(`(?i)(secret|password|credential|access.?key|session.?token|claim.?token|account.?id|account.?number|email|envelope|raw.?prompt|raw.?response|broker.?external.?id)`)

type Event struct {
	SchemaVersion int            `json:"operation_log_schema_version"`
	EventID       string         `json:"event_id"`
	Mode          string         `json:"mode"`
	TradingDate   string         `json:"trading_date"`
	CycleID       string         `json:"cycle_id"`
	Component     string         `json:"component"`
	Stage         string         `json:"stage"`
	Status        string         `json:"status"`
	ErrorCode     string         `json:"error_code,omitempty"`
	OccurredAt    time.Time      `json:"occurred_at"`
	DurationMS    int64          `json:"duration_ms,omitempty"`
	Replay        bool           `json:"replay"`
	Details       map[string]any `json:"details,omitempty"`
}

type Recorder interface{ Record(Event) }

type noopRecorder struct{}

func (noopRecorder) Record(Event) {}
func Noop() Recorder              { return noopRecorder{} }

type CaptureRecorder struct {
	mu     sync.Mutex
	events []Event
}

func NewCaptureRecorder() *CaptureRecorder { return &CaptureRecorder{} }
func (r *CaptureRecorder) Record(event Event) {
	if normalized, err := Normalize(event); err == nil {
		r.mu.Lock()
		r.events = append(r.events, normalized)
		r.mu.Unlock()
	}
}
func (r *CaptureRecorder) Events() []Event {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]Event(nil), r.events...)
}

type fanoutRecorder struct{ recorders []Recorder }

func Fanout(recorders ...Recorder) Recorder {
	filtered := make([]Recorder, 0, len(recorders))
	for _, recorder := range recorders {
		if recorder != nil {
			filtered = append(filtered, recorder)
		}
	}
	if len(filtered) == 0 {
		return Noop()
	}
	return fanoutRecorder{recorders: filtered}
}

func (f fanoutRecorder) Record(event Event) {
	for _, recorder := range f.recorders {
		recorder.Record(event)
	}
}

type JSONRecorder struct {
	writer io.Writer
	mu     sync.Mutex
}

func NewJSONRecorder(writer io.Writer) Recorder {
	if writer == nil {
		return Noop()
	}
	return &JSONRecorder{writer: writer}
}

func (r *JSONRecorder) Record(event Event) {
	event, err := Normalize(event)
	if err != nil {
		return
	}
	raw, err := json.Marshal(event)
	if err != nil {
		return
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	_, _ = fmt.Fprintf(r.writer, "AIQL_OPERATION_LOG %s\n", raw)
}

type SQLiteRecorder struct {
	db       *sql.DB
	events   chan Event
	done     chan struct{}
	close    sync.Once
	dropped  atomic.Uint64
	writeErr atomic.Value
}

func OpenSQLite(path string) (*SQLiteRecorder, error) {
	if strings.TrimSpace(path) == "" {
		return nil, fmt.Errorf("operation log path is required")
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		return nil, err
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	for _, statement := range []string{
		"PRAGMA journal_mode = WAL",
		"PRAGMA busy_timeout = 1000",
		`CREATE TABLE IF NOT EXISTS operation_log_events (
            event_sequence INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL UNIQUE,
            mode TEXT NOT NULL CHECK(mode IN ('paper','live','replay')),
            trading_date TEXT NOT NULL,
            cycle_id TEXT NOT NULL,
            component TEXT NOT NULL,
            stage TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('started','succeeded','failed','skipped')),
            error_code TEXT,
            occurred_at TEXT NOT NULL,
            duration_ms INTEGER NOT NULL DEFAULT 0,
            replay INTEGER NOT NULL CHECK(replay IN (0,1)),
            details_json TEXT NOT NULL
        )`,
		`CREATE INDEX IF NOT EXISTS idx_operation_log_day ON operation_log_events(mode,trading_date,event_sequence)`,
		`CREATE TRIGGER IF NOT EXISTS operation_log_events_no_update BEFORE UPDATE ON operation_log_events BEGIN SELECT RAISE(ABORT,'operation log events are append-only'); END`,
		`CREATE TRIGGER IF NOT EXISTS operation_log_events_no_delete BEFORE DELETE ON operation_log_events BEGIN SELECT RAISE(ABORT,'operation log events are append-only'); END`,
	} {
		if _, err = db.Exec(statement); err != nil {
			_ = db.Close()
			return nil, err
		}
	}
	// The dashboard mounts the database read-only. Keep the WAL index files
	// after the last writer closes so that its reader never needs filesystem
	// write access. This does not disable checkpointing or change SQL writes.
	connection, err := db.Conn(context.Background())
	if err == nil {
		err = connection.Raw(func(driverConnection any) error {
			control, ok := driverConnection.(sqlite.FileControl)
			if !ok {
				return fmt.Errorf("SQLite WAL file control unavailable")
			}
			_, controlErr := control.FileControlPersistWAL("main", 1)
			return controlErr
		})
		_ = connection.Close()
	}
	if err != nil {
		_ = db.Close()
		return nil, err
	}
	recorder := &SQLiteRecorder{db: db, events: make(chan Event, 512), done: make(chan struct{})}
	go recorder.writeLoop()
	return recorder, nil
}

func OpenBestEffort(path string) *SQLiteRecorder {
	recorder, err := OpenSQLite(path)
	if err != nil {
		return nil
	}
	return recorder
}

func (r *SQLiteRecorder) Record(event Event) {
	if r == nil {
		return
	}
	event, err := Normalize(event)
	if err != nil {
		return
	}
	select {
	case r.events <- event:
	default:
		r.dropped.Add(1)
	}
}

// RecordOnce durably acknowledges a fixed diagnostic event. A retry with the
// same identity and payload is harmless; a different payload cannot replace it.
func (r *SQLiteRecorder) RecordOnce(ctx context.Context, event Event) error {
	if r == nil || !tokenPattern.MatchString(event.EventID) {
		return fmt.Errorf("operation log diagnostic identity is invalid")
	}
	var err error
	event, err = Normalize(event)
	if err != nil {
		return err
	}
	details, err := json.Marshal(event.Details)
	if err != nil {
		return err
	}
	occurred := event.OccurredAt.Format(time.RFC3339)
	tx, err := r.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	result, err := tx.ExecContext(ctx, `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(event_id) DO NOTHING`,
		event.EventID, event.Mode, event.TradingDate, event.CycleID, event.Component, event.Stage, event.Status, nullable(event.ErrorCode), occurred, event.DurationMS, boolInt(event.Replay), string(details))
	if err != nil {
		return err
	}
	inserted, err := result.RowsAffected()
	if err != nil {
		return err
	}
	if inserted == 0 {
		var mode, tradingDate, cycleID, component, stage, status, errorCode, storedAt, storedDetails string
		var duration int64
		var replay int
		err = tx.QueryRowContext(ctx, `SELECT mode,trading_date,cycle_id,component,stage,status,COALESCE(error_code,''),occurred_at,duration_ms,replay,details_json FROM operation_log_events WHERE event_id=?`, event.EventID).
			Scan(&mode, &tradingDate, &cycleID, &component, &stage, &status, &errorCode, &storedAt, &duration, &replay, &storedDetails)
		if err != nil {
			return err
		}
		if mode != event.Mode || tradingDate != event.TradingDate || cycleID != event.CycleID || component != event.Component || stage != event.Stage || status != event.Status || errorCode != event.ErrorCode || storedAt != occurred || duration != event.DurationMS || replay != boolInt(event.Replay) || storedDetails != string(details) {
			return fmt.Errorf("operation log diagnostic identity conflicts with existing evidence")
		}
	}
	return tx.Commit()
}

func (r *SQLiteRecorder) Close(ctx context.Context) error {
	if r == nil {
		return nil
	}
	r.close.Do(func() { close(r.events) })
	select {
	case <-r.done:
	case <-ctx.Done():
		return ctx.Err()
	}
	if value := r.writeErr.Load(); value != nil {
		return value.(error)
	}
	return r.db.Close()
}

func (r *SQLiteRecorder) Dropped() uint64 {
	if r == nil {
		return 0
	}
	return r.dropped.Load()
}

func (r *SQLiteRecorder) writeLoop() {
	defer close(r.done)
	for event := range r.events {
		details, err := json.Marshal(event.Details)
		if err == nil {
			_, err = r.db.Exec(`INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)`,
				event.EventID, event.Mode, event.TradingDate, event.CycleID, event.Component, event.Stage, event.Status, nullable(event.ErrorCode), event.OccurredAt.Format(time.RFC3339), event.DurationMS, boolInt(event.Replay), string(details))
		}
		if err != nil && r.writeErr.Load() == nil {
			r.writeErr.Store(err)
		}
	}
}

func Timeline(ctx context.Context, path, mode, tradingDate string) ([]Event, error) {
	if mode != "paper" && mode != "live" && mode != "replay" {
		return nil, fmt.Errorf("operation log mode is invalid")
	}
	if _, err := time.Parse(time.DateOnly, tradingDate); err != nil {
		return nil, fmt.Errorf("operation log trading date is invalid")
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}
	defer db.Close()
	rows, err := db.QueryContext(ctx, `SELECT event_id,cycle_id,component,stage,status,COALESCE(error_code,''),occurred_at,duration_ms,replay,details_json FROM operation_log_events WHERE mode=? AND trading_date=? ORDER BY event_sequence`, mode, tradingDate)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []Event{}
	for rows.Next() {
		var event Event
		var occurred, details string
		var replay int
		event.SchemaVersion, event.Mode, event.TradingDate = SchemaVersion, mode, tradingDate
		if err = rows.Scan(&event.EventID, &event.CycleID, &event.Component, &event.Stage, &event.Status, &event.ErrorCode, &occurred, &event.DurationMS, &replay, &details); err != nil {
			return nil, err
		}
		event.OccurredAt, err = time.Parse(time.RFC3339, occurred)
		if err != nil || json.Unmarshal([]byte(details), &event.Details) != nil {
			return nil, fmt.Errorf("operation log event is invalid")
		}
		event.Replay = replay == 1
		result = append(result, event)
	}
	return result, rows.Err()
}

func Normalize(event Event) (Event, error) {
	if event.EventID == "" {
		event.EventID = newID()
	}
	if event.SchemaVersion == 0 {
		event.SchemaVersion = SchemaVersion
	}
	if event.SchemaVersion != SchemaVersion || event.Mode != "paper" && event.Mode != "live" && event.Mode != "replay" || !tokenPattern.MatchString(event.CycleID) || !tokenPattern.MatchString(event.Component) || !tokenPattern.MatchString(event.Stage) || event.Status != "started" && event.Status != "succeeded" && event.Status != "failed" && event.Status != "skipped" || event.OccurredAt.IsZero() || event.DurationMS < 0 {
		return Event{}, fmt.Errorf("operation log event is invalid")
	}
	date, err := time.Parse(time.DateOnly, event.TradingDate)
	if err != nil || date.Format(time.DateOnly) != event.TradingDate {
		return Event{}, fmt.Errorf("operation log trading date is invalid")
	}
	if event.Status == "failed" && !tokenPattern.MatchString(event.ErrorCode) {
		return Event{}, fmt.Errorf("operation log failed event requires an error code")
	}
	if event.Status != "failed" {
		event.ErrorCode = ""
	}
	event.Details = redactMap(event.Details)
	return event, nil
}

func redactMap(input map[string]any) map[string]any {
	if len(input) == 0 {
		return nil
	}
	output := make(map[string]any, len(input))
	for key, value := range input {
		if forbiddenDetailKey.MatchString(key) {
			output[key] = "[REDACTED]"
			continue
		}
		switch typed := value.(type) {
		case map[string]any:
			output[key] = redactMap(typed)
		case []any:
			copy := make([]any, len(typed))
			for index, item := range typed {
				if nested, ok := item.(map[string]any); ok {
					copy[index] = redactMap(nested)
				} else {
					copy[index] = item
				}
			}
			output[key] = copy
		default:
			output[key] = value
		}
	}
	return output
}

func newID() string {
	raw := make([]byte, 16)
	if _, err := rand.Read(raw); err != nil {
		return fmt.Sprintf("operation-log-%d", time.Now().UnixNano())
	}
	return hex.EncodeToString(raw)
}

func nullable(value string) any {
	if value == "" {
		return nil
	}
	return value
}
func boolInt(value bool) int {
	if value {
		return 1
	}
	return 0
}
