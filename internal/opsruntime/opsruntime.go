// Package opsruntime 擁有離線 SQLite 營運生命週期；公開介面只暴露生命週期操作，
// 不揭露 SQL、Migration、Transaction、Token、Event Chain Hash 或 Outbox 細節。
package opsruntime

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	_ "modernc.org/sqlite"
)

var (
	ErrConflict = errors.New("opsruntime conflict")
	ErrExpired  = errors.New("opsruntime lease expired")
	ErrToken    = errors.New("opsruntime claim token invalid")
)

var (
	identifierPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)
	sha256Pattern     = regexp.MustCompile(`^[0-9a-f]{64}$`)
	// imageIDPattern is the Runtime image identity: the Docker image ID of a
	// local build, never a registry reference.
	imageIDPattern = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)
)

type migrationSpec struct {
	Name string
	SHA  string
}

var expectedMigrations = map[int]migrationSpec{
	1: {Name: "001_initial.sql", SHA: "3821ecbce0dafcb2590b4d69d23649d349968f702e95a09fa000201d09164910"},
	2: {Name: "002_operational_qa_gate.sql", SHA: "c0f72137895c72e00016ecd08e2dd3f68d35a5144af85b7d0906d1065a5610a2"},
	3: {Name: "003_alert_delivery.sql", SHA: "81208f19f671cc03691174c09af6530b1106673bae6ea11eed19a379ece63a21"},
}

type OpenConfig struct {
	Path string
}

type Store struct {
	db        *sql.DB
	path      string
	readOnly  bool
	closeOnce sync.Once
	closeErr  error
}

type CycleInput struct {
	ReleaseID, TradingDate string
	At                     time.Time
}

type Cycle struct{ CycleID, ReleaseID, State string }

type ClaimInput struct {
	CycleID, ScheduleID, Claimant string
	Attempt                       int
	ScheduledAt, At               time.Time
	Lease                         time.Duration
}

type Claim struct {
	Token      string
	LeaseUntil time.Time
}

type HeartbeatInput struct {
	CycleID, ScheduleID, Token string
	Attempt                    int
	At                         time.Time
	Lease                      time.Duration
}

type TerminalInput struct {
	CycleID, ScheduleID, Token                 string
	Attempt                                    int
	Outcome, TransactionState, GovernanceState string
	ArtifactPath, ArtifactSHA256               string
	At                                         time.Time
}

type Recovery struct {
	IntegrityVerified bool
	EventCount        int
	PendingArtifacts  int
}

// ScheduleStatusInput 在指定離線時間識別一組已持久化的 Schedule Attempt；
// 它只讀且永不變更 Lease 狀態。
type ScheduleStatusInput struct {
	CycleID, ScheduleID string
	At                  time.Time
}

// ScheduleStatus 只暴露 Runtime Task 重啟判斷所需資訊。
// State 只會是 missing、terminal、active 或 expired。
type ScheduleStatus struct {
	State      string
	Attempt    int
	LeaseUntil time.Time
}

type eventChain struct {
	Valid bool
	Count int
}

func Open(ctx context.Context, config OpenConfig) (*Store, error) {
	migrationsDir, err := defaultMigrationsDir()
	if err != nil {
		return nil, err
	}
	return open(ctx, config, migrationsDir)
}

// OpenReadOnly is used by candidate preparation against canonical evidence.
// It cannot create a database, migrate a schema or append a runtime event.
func OpenReadOnly(ctx context.Context, path string) (*Store, error) {
	absolute, err := filepath.Abs(path)
	if err != nil {
		return nil, err
	}
	uri := url.URL{Scheme: "file", Path: filepath.ToSlash(absolute), RawQuery: "mode=ro", OmitHost: true}
	db, err := sql.Open("sqlite", uri.String())
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	// A writer's brief exclusive lock (the WAL checkpoint a closing process
	// runs, or WAL recovery) is waited out as the writer waits out others, so
	// the healthcheck, the entry guard, a manual close or the Dashboard never
	// fail on it with SQLITE_BUSY.
	if _, err = db.ExecContext(ctx, "PRAGMA busy_timeout = 5000"); err != nil {
		db.Close()
		return nil, err
	}
	if _, err = db.ExecContext(ctx, "PRAGMA query_only = ON"); err != nil {
		db.Close()
		return nil, err
	}
	if err = db.PingContext(ctx); err != nil {
		db.Close()
		return nil, err
	}
	return &Store{db: db, path: absolute, readOnly: true}, nil
}

func open(ctx context.Context, config OpenConfig, migrationsDir string) (*Store, error) {
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if strings.TrimSpace(config.Path) == "" {
		return nil, fmt.Errorf("opsruntime database path is required")
	}
	if err := os.MkdirAll(filepath.Dir(config.Path), 0o755); err != nil {
		return nil, fmt.Errorf("create database directory: %w", err)
	}
	absolute, err := filepath.Abs(config.Path)
	if err != nil {
		return nil, fmt.Errorf("resolve database path: %w", err)
	}
	// Every mutation reads the current state inside its transaction before it
	// writes. BEGIN IMMEDIATE takes the write lock up front and waits on the busy
	// timeout, so a concurrent writer (the Host tick next to a long session
	// process) delays this transaction instead of failing it with
	// SQLITE_BUSY_SNAPSHOT after the read.
	uri := url.URL{Scheme: "file", Path: filepath.ToSlash(absolute), RawQuery: "_txlock=immediate", OmitHost: true}
	db, err := sql.Open("sqlite", uri.String())
	if err != nil {
		return nil, fmt.Errorf("open sqlite: %w", err)
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	store := &Store{db: db, path: config.Path}
	if _, err := db.ExecContext(ctx, "PRAGMA foreign_keys = ON"); err != nil {
		db.Close()
		return nil, fmt.Errorf("enable foreign keys: %w", err)
	}
	if _, err := db.ExecContext(ctx, "PRAGMA busy_timeout = 5000"); err != nil {
		db.Close()
		return nil, fmt.Errorf("set busy timeout: %w", err)
	}
	if _, err := db.ExecContext(ctx, "PRAGMA journal_mode = WAL"); err != nil {
		db.Close()
		return nil, fmt.Errorf("enable WAL: %w", err)
	}
	if err := store.applyAndVerifyMigrations(ctx, migrationsDir); err != nil {
		db.Close()
		return nil, err
	}
	return store, nil
}

func (s *Store) Close() error {
	if s == nil || s.db == nil {
		return nil
	}
	s.closeOnce.Do(func() { s.closeErr = s.db.Close() })
	return s.closeErr
}

// OpenCycle 建立僅供程序內演練的 Cycle；它不變更外部 Release，
// 也不啟用任何營運排程。
func (s *Store) OpenCycle(ctx context.Context, input CycleInput) (Cycle, error) {
	if err := validCycleInput(input); err != nil {
		return Cycle{}, err
	}
	cycleID := input.ReleaseID + ":" + input.TradingDate
	tx, err := s.begin(ctx)
	if err != nil {
		return Cycle{}, err
	}
	defer rollback(tx)
	var releaseState string
	err = tx.QueryRowContext(ctx, "SELECT state FROM releases WHERE release_id=?", input.ReleaseID).Scan(&releaseState)
	if errors.Is(err, sql.ErrNoRows) {
		return Cycle{}, fmt.Errorf("%w: release does not exist", ErrConflict)
	}
	if err != nil {
		return Cycle{}, err
	}
	if releaseState != "frozen" && releaseState != "canary" && releaseState != "operational_ready" {
		return Cycle{}, fmt.Errorf("%w: release is not rehearsal eligible", ErrConflict)
	}
	var state string
	err = tx.QueryRowContext(ctx, "SELECT state FROM cycles WHERE cycle_id=?", cycleID).Scan(&state)
	if err == nil {
		return Cycle{CycleID: cycleID, ReleaseID: input.ReleaseID, State: state}, tx.Commit()
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return Cycle{}, err
	}
	timestamp := stamp(input.At)
	if _, err = tx.ExecContext(ctx, `INSERT INTO cycles(cycle_id,release_id,trading_date,state,runtime_mode,required_sessions_json,canary_eligible,created_at,updated_at) VALUES(?,?,?,'running','rehearsal','["day","night","cross_midnight"]',0,?,?)`, cycleID, input.ReleaseID, input.TradingDate, timestamp, timestamp); err != nil {
		return Cycle{}, fmt.Errorf("create cycle: %w", err)
	}
	snapshot, err := rowSnapshot(ctx, tx, "SELECT * FROM cycles WHERE cycle_id=?", cycleID)
	if err != nil {
		return Cycle{}, err
	}
	if err = s.recordEvent(ctx, tx, "cycle.opened", input.ReleaseID, cycleID, "", map[string]any{"snapshot": map[string]any{"cycle": snapshot}}, input.At); err != nil {
		return Cycle{}, err
	}
	if err = tx.Commit(); err != nil {
		return Cycle{}, err
	}
	return Cycle{CycleID: cycleID, ReleaseID: input.ReleaseID, State: "running"}, nil
}

func (s *Store) Claim(ctx context.Context, input ClaimInput) (Claim, error) {
	if err := validClaimInput(input); err != nil {
		return Claim{}, err
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return Claim{}, err
	}
	defer rollback(tx)
	var releaseID, state string
	if err = tx.QueryRowContext(ctx, "SELECT release_id,state FROM cycles WHERE cycle_id=?", input.CycleID).Scan(&releaseID, &state); err != nil {
		return Claim{}, fmt.Errorf("find cycle: %w", err)
	}
	if state != "running" {
		return Claim{}, fmt.Errorf("%w: cycle is not running", ErrConflict)
	}
	var exists int
	if err = tx.QueryRowContext(ctx, "SELECT COUNT(1) FROM schedule_runs WHERE release_id=? AND cycle_id=? AND schedule_id=? AND attempt=?", releaseID, input.CycleID, input.ScheduleID, input.Attempt).Scan(&exists); err != nil {
		return Claim{}, err
	}
	if exists != 0 {
		return Claim{}, fmt.Errorf("%w: schedule attempt already claimed", ErrConflict)
	}
	if input.Attempt > 1 {
		var prior string
		if err = tx.QueryRowContext(ctx, "SELECT state FROM schedule_runs WHERE cycle_id=? AND schedule_id=? AND attempt=?", input.CycleID, input.ScheduleID, input.Attempt-1).Scan(&prior); err != nil || prior != "expired" {
			return Claim{}, fmt.Errorf("%w: retry is not authorized", ErrConflict)
		}
	}
	token, err := newToken()
	if err != nil {
		return Claim{}, err
	}
	leaseUntil := input.At.Add(input.Lease)
	runID := "ops-schedule-" + digest(releaseID + "|" + input.CycleID + "|" + input.ScheduleID + fmt.Sprintf("|%d", input.Attempt))[:20]
	ts := stamp(input.At)
	_, err = tx.ExecContext(ctx, `INSERT INTO schedule_runs(schedule_run_id,release_id,cycle_id,schedule_id,attempt,scheduled_at,state,claimant,claim_token_hash,claimed_at,lease_until,created_at,updated_at) VALUES(?,?,?,?,?,?,'claimed',?,?,?,?,?,?)`, runID, releaseID, input.CycleID, input.ScheduleID, input.Attempt, stamp(input.ScheduledAt), input.Claimant, digest(token), ts, stamp(leaseUntil), ts, ts)
	if err != nil {
		return Claim{}, fmt.Errorf("claim schedule: %w", err)
	}
	snapshot, err := scheduleSnapshot(ctx, tx, input.CycleID, input.ScheduleID, input.Attempt)
	if err != nil {
		return Claim{}, err
	}
	if err = s.recordEvent(ctx, tx, "schedule.claimed", releaseID, input.CycleID, input.ScheduleID, map[string]any{"snapshot": map[string]any{"schedule": snapshot}}, input.At); err != nil {
		return Claim{}, err
	}
	if err = tx.Commit(); err != nil {
		return Claim{}, err
	}
	return Claim{Token: token, LeaseUntil: leaseUntil}, nil
}

func (s *Store) Heartbeat(ctx context.Context, input HeartbeatInput) (Claim, error) {
	if !validLease(input.Lease) {
		return Claim{}, fmt.Errorf("lease must be between 15 and 3600 seconds")
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return Claim{}, err
	}
	defer rollback(tx)
	releaseID, runID, err := s.authenticate(ctx, tx, input.CycleID, input.ScheduleID, input.Attempt, input.Token)
	if err != nil {
		return Claim{}, err
	}
	var claimedAt, leaseUntil, state string
	if err = tx.QueryRowContext(ctx, "SELECT claimed_at,lease_until,state FROM schedule_runs WHERE schedule_run_id=?", runID).Scan(&claimedAt, &leaseUntil, &state); err != nil {
		return Claim{}, err
	}
	if state != "claimed" && state != "running" {
		return Claim{}, fmt.Errorf("%w: schedule is not active", ErrConflict)
	}
	claimedTime, err := parseDBTime("claimed_at", claimedAt)
	if err != nil {
		return Claim{}, err
	}
	if input.At.Before(claimedTime) {
		return Claim{}, fmt.Errorf("heartbeat precedes claim")
	}
	leaseTime, err := parseDBTime("lease_until", leaseUntil)
	if err != nil {
		return Claim{}, err
	}
	if leaseTime.Before(input.At) {
		if err = s.expire(ctx, tx, releaseID, input.CycleID, input.ScheduleID, runID, input.Attempt, input.At); err != nil {
			return Claim{}, err
		}
		if err = tx.Commit(); err != nil {
			return Claim{}, err
		}
		return Claim{}, ErrExpired
	}
	until := input.At.Add(input.Lease)
	if _, err = tx.ExecContext(ctx, "UPDATE schedule_runs SET state='running',last_heartbeat_at=?,lease_until=?,updated_at=? WHERE schedule_run_id=?", stamp(input.At), stamp(until), stamp(input.At), runID); err != nil {
		return Claim{}, err
	}
	snapshot, err := scheduleSnapshot(ctx, tx, input.CycleID, input.ScheduleID, input.Attempt)
	if err != nil {
		return Claim{}, err
	}
	if err = s.recordEvent(ctx, tx, "schedule.heartbeat", releaseID, input.CycleID, input.ScheduleID, map[string]any{"snapshot": map[string]any{"schedule": snapshot}}, input.At); err != nil {
		return Claim{}, err
	}
	if err = tx.Commit(); err != nil {
		return Claim{}, err
	}
	return Claim{LeaseUntil: until}, nil
}

func (s *Store) Terminal(ctx context.Context, input TerminalInput) (bool, error) {
	if strings.TrimSpace(input.Outcome) == "" || strings.TrimSpace(input.TransactionState) == "" || strings.TrimSpace(input.GovernanceState) == "" {
		return false, fmt.Errorf("terminal fields are required")
	}
	if (input.ArtifactPath == "") != (input.ArtifactSHA256 == "") {
		return false, fmt.Errorf("terminal artifact path and sha256 must be provided together")
	}
	if input.ArtifactSHA256 != "" && !sha256Pattern.MatchString(input.ArtifactSHA256) {
		return false, fmt.Errorf("terminal artifact sha256 is invalid")
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return false, err
	}
	defer rollback(tx)
	releaseID, runID, err := s.authenticate(ctx, tx, input.CycleID, input.ScheduleID, input.Attempt, input.Token)
	if err != nil {
		return false, err
	}
	var state, claimedAt, leaseUntil, outcome, transaction, governance, artifactPath, artifactSHA string
	if err = tx.QueryRowContext(ctx, "SELECT state,claimed_at,lease_until,COALESCE(outcome,''),COALESCE(transaction_state,''),COALESCE(governance_state,''),COALESCE(artifact_path,''),COALESCE(artifact_sha256,'') FROM schedule_runs WHERE schedule_run_id=?", runID).Scan(&state, &claimedAt, &leaseUntil, &outcome, &transaction, &governance, &artifactPath, &artifactSHA); err != nil {
		return false, err
	}
	if state == "terminal" {
		if outcome == input.Outcome && transaction == input.TransactionState && governance == input.GovernanceState && artifactSHA == input.ArtifactSHA256 {
			if err = tx.Commit(); err != nil {
				return false, err
			}
			return true, nil
		}
		return false, fmt.Errorf("%w: terminal conflict", ErrConflict)
	}
	if state != "claimed" && state != "running" {
		return false, fmt.Errorf("%w: schedule is not active", ErrConflict)
	}
	claimedTime, err := parseDBTime("claimed_at", claimedAt)
	if err != nil {
		return false, err
	}
	if input.At.Before(claimedTime) {
		return false, fmt.Errorf("terminal precedes claim")
	}
	leaseTime, err := parseDBTime("lease_until", leaseUntil)
	if err != nil {
		return false, err
	}
	late := leaseTime.Before(input.At)
	if _, err = tx.ExecContext(ctx, "UPDATE schedule_runs SET state='terminal',terminal_at=?,late=?,outcome=?,transaction_state=?,governance_state=?,artifact_path=?,artifact_sha256=?,updated_at=? WHERE schedule_run_id=?", stamp(input.At), boolInt(late), input.Outcome, input.TransactionState, input.GovernanceState, nullString(input.ArtifactPath), nullString(input.ArtifactSHA256), stamp(input.At), runID); err != nil {
		return false, err
	}
	snapshot, err := scheduleSnapshot(ctx, tx, input.CycleID, input.ScheduleID, input.Attempt)
	if err != nil {
		return false, err
	}
	if err = s.recordEvent(ctx, tx, "schedule.terminal", releaseID, input.CycleID, input.ScheduleID, map[string]any{"snapshot": map[string]any{"schedule": snapshot}}, input.At); err != nil {
		return false, err
	}
	if err = tx.Commit(); err != nil {
		return false, err
	}
	if late {
		return false, ErrExpired
	}
	return false, nil
}

// Recover verifies the event chain from the last recorded verification mark
// and counts pending outbox artifacts. The mark is a cache: the marked row must
// still carry the hash that was verified, otherwise the chain is reported
// invalid. RecoverFull ignores the mark and re-hashes every row.
func (s *Store) Recover(ctx context.Context) (Recovery, error) {
	return s.recover(ctx, false)
}

// RecoverFull re-verifies every event from the first row. The container host
// runs it at start and once a day; routine readers use Recover.
func (s *Store) RecoverFull(ctx context.Context) (Recovery, error) {
	return s.recover(ctx, true)
}

func (s *Store) recover(ctx context.Context, full bool) (Recovery, error) {
	if err := ctx.Err(); err != nil {
		return Recovery{}, err
	}
	chain, err := s.verifyEventChain(ctx, full)
	if err != nil {
		return Recovery{}, err
	}
	var pending int
	if err = s.db.QueryRowContext(ctx, "SELECT COUNT(1) FROM artifact_outbox WHERE status='pending'").Scan(&pending); err != nil {
		return Recovery{}, err
	}
	return Recovery{IntegrityVerified: chain.Valid, EventCount: chain.Count, PendingArtifacts: pending}, nil
}

// ScheduleStatus 讀取最新 Attempt，不記錄 Event、不寫入 Lease，
// 也不修改既有 SQLite Schema。
func (s *Store) ScheduleStatus(ctx context.Context, input ScheduleStatusInput) (ScheduleStatus, error) {
	if ctx.Err() != nil {
		return ScheduleStatus{}, ctx.Err()
	}
	if input.CycleID == "" || !validIdentifier(input.ScheduleID) || input.At.IsZero() {
		return ScheduleStatus{}, fmt.Errorf("schedule status input is invalid")
	}
	var state, leaseUntil string
	var attempt int
	err := s.db.QueryRowContext(ctx, `SELECT state,attempt,lease_until FROM schedule_runs WHERE cycle_id=? AND schedule_id=? ORDER BY attempt DESC LIMIT 1`, input.CycleID, input.ScheduleID).Scan(&state, &attempt, &leaseUntil)
	if errors.Is(err, sql.ErrNoRows) {
		return ScheduleStatus{State: "missing"}, nil
	}
	if err != nil {
		return ScheduleStatus{}, err
	}
	if state == "terminal" {
		return ScheduleStatus{State: "terminal", Attempt: attempt}, nil
	}
	if state != "claimed" && state != "running" && state != "expired" {
		return ScheduleStatus{}, fmt.Errorf("schedule status is invalid")
	}
	until, err := parseDBTime("lease_until", leaseUntil)
	if err != nil {
		return ScheduleStatus{}, err
	}
	if state == "expired" || until.Before(input.At) {
		return ScheduleStatus{State: "expired", Attempt: attempt, LeaseUntil: until}, nil
	}
	return ScheduleStatus{State: "active", Attempt: attempt, LeaseUntil: until}, nil
}

func (s *Store) begin(ctx context.Context) (*sql.Tx, error) {
	return s.db.BeginTx(ctx, &sql.TxOptions{})
}
func rollback(tx *sql.Tx) { _ = tx.Rollback() }

func (s *Store) applyAndVerifyMigrations(ctx context.Context, root string) error {
	if _, err := s.db.ExecContext(ctx, `CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY,name TEXT NOT NULL,sha256 TEXT NOT NULL,applied_at TEXT NOT NULL)`); err != nil {
		return err
	}
	entries, err := os.ReadDir(root)
	if err != nil {
		return fmt.Errorf("read migrations: %w", err)
	}
	files := make(map[int]string, len(expectedMigrations))
	for _, entry := range entries {
		name := entry.Name()
		if entry.IsDir() || !strings.HasSuffix(name, ".sql") {
			continue
		}
		var version int
		if _, err := fmt.Sscanf(name, "%03d_", &version); err != nil {
			return fmt.Errorf("migration name invalid: %s", name)
		}
		expected, known := expectedMigrations[version]
		if !known || expected.Name != name || files[version] != "" {
			return fmt.Errorf("migration version drift %d", version)
		}
		files[version] = filepath.Join(root, name)
	}
	versions := make([]int, 0, len(expectedMigrations))
	for version := range expectedMigrations {
		versions = append(versions, version)
	}
	sort.Ints(versions)
	for _, version := range versions {
		file := files[version]
		if file == "" {
			return fmt.Errorf("migration %d missing", version)
		}
		content, err := os.ReadFile(file)
		if err != nil {
			return err
		}
		checksum := digestBytes(content)
		if checksum != expectedMigrations[version].SHA {
			return fmt.Errorf("migration %d hash mismatch", version)
		}
		var storedName, storedSHA string
		err = s.db.QueryRowContext(ctx, "SELECT name,sha256 FROM schema_migrations WHERE version=?", version).Scan(&storedName, &storedSHA)
		if errors.Is(err, sql.ErrNoRows) {
			tx, txErr := s.begin(ctx)
			if txErr != nil {
				return txErr
			}
			if _, txErr = tx.ExecContext(ctx, string(content)); txErr != nil {
				rollback(tx)
				return fmt.Errorf("apply migration %d: %w", version, txErr)
			}
			if _, txErr = tx.ExecContext(ctx, "INSERT INTO schema_migrations(version,name,sha256,applied_at) VALUES(?,?,?,?)", version, filepath.Base(file), checksum, stamp(time.Now())); txErr != nil {
				rollback(tx)
				return txErr
			}
			if txErr = tx.Commit(); txErr != nil {
				return fmt.Errorf("commit migration %d: %w", version, txErr)
			}
		} else if err != nil {
			return err
		} else if storedName != expectedMigrations[version].Name || storedSHA != checksum {
			return fmt.Errorf("migration %d stored contract mismatch", version)
		}
	}
	rows, err := s.db.QueryContext(ctx, "SELECT version,name,sha256 FROM schema_migrations")
	if err != nil {
		return err
	}
	defer rows.Close()
	seen := map[int]bool{}
	for rows.Next() {
		var version int
		var name, checksum string
		if err = rows.Scan(&version, &name, &checksum); err != nil {
			return err
		}
		expected, ok := expectedMigrations[version]
		if !ok || name != expected.Name || checksum != expected.SHA {
			return fmt.Errorf("migration version drift %d", version)
		}
		seen[version] = true
	}
	if err = rows.Err(); err != nil {
		return err
	}
	if len(seen) != len(expectedMigrations) {
		return fmt.Errorf("migration version incomplete")
	}
	return nil
}

func (s *Store) authenticate(ctx context.Context, tx *sql.Tx, cycleID, scheduleID string, attempt int, token string) (string, string, error) {
	var releaseID, runID, hash string
	err := tx.QueryRowContext(ctx, "SELECT release_id,schedule_run_id,claim_token_hash FROM schedule_runs WHERE cycle_id=? AND schedule_id=? AND attempt=?", cycleID, scheduleID, attempt).Scan(&releaseID, &runID, &hash)
	if err != nil {
		return "", "", fmt.Errorf("find schedule run: %w", err)
	}
	if hash != digest(token) {
		return "", "", ErrToken
	}
	return releaseID, runID, nil
}

func scheduleSnapshot(ctx context.Context, tx *sql.Tx, cycleID, scheduleID string, attempt int) (map[string]any, error) {
	return rowSnapshot(ctx, tx, "SELECT * FROM schedule_runs WHERE cycle_id=? AND schedule_id=? AND attempt=?", cycleID, scheduleID, attempt)
}

func rowSnapshot(ctx context.Context, tx *sql.Tx, query string, args ...any) (map[string]any, error) {
	rows, err := tx.QueryContext(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	columns, err := rows.Columns()
	if err != nil {
		return nil, err
	}
	if !rows.Next() {
		if err = rows.Err(); err != nil {
			return nil, err
		}
		return nil, sql.ErrNoRows
	}
	values := make([]any, len(columns))
	pointers := make([]any, len(columns))
	for index := range values {
		pointers[index] = &values[index]
	}
	if err = rows.Scan(pointers...); err != nil {
		return nil, err
	}
	snapshot := make(map[string]any, len(columns))
	for index, column := range columns {
		if bytes, ok := values[index].([]byte); ok {
			snapshot[column] = string(bytes)
		} else {
			snapshot[column] = values[index]
		}
	}
	return snapshot, rows.Err()
}
func (s *Store) expire(ctx context.Context, tx *sql.Tx, releaseID, cycleID, scheduleID, runID string, attempt int, at time.Time) error {
	if _, err := tx.ExecContext(ctx, "UPDATE schedule_runs SET state='expired',updated_at=? WHERE schedule_run_id=?", stamp(at), runID); err != nil {
		return err
	}
	snapshot, err := scheduleSnapshot(ctx, tx, cycleID, scheduleID, attempt)
	if err != nil {
		return err
	}
	return s.recordEvent(ctx, tx, "schedule.expired", releaseID, cycleID, scheduleID, map[string]any{"snapshot": map[string]any{"schedule": snapshot}}, at)
}

func (s *Store) recordEvent(ctx context.Context, tx *sql.Tx, eventType, releaseID, cycleID, scheduleID string, payload map[string]any, at time.Time) error {
	payloadJSON, err := canonicalJSON(payload)
	if err != nil {
		return err
	}
	var previous sql.NullString
	if err = tx.QueryRowContext(ctx, "SELECT event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1").Scan(&previous); err != nil && !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	eventID := "ops-event-"
	token, err := newToken()
	if err != nil {
		return err
	}
	eventID += token
	created := stamp(at)
	previousHash := previous.String
	eventHash := eventDigest(eventID, eventType, releaseID, cycleID, scheduleID, payloadJSON, previousHash, created)
	result, err := tx.ExecContext(ctx, `INSERT INTO runtime_events(event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?)`, eventID, eventType, nullString(releaseID), nullString(cycleID), nullString(scheduleID), string(payloadJSON), nullString(previousHash), eventHash, created)
	if err != nil {
		return err
	}
	sequence, err := result.LastInsertId()
	if err != nil {
		return fmt.Errorf("read runtime event sequence: %w", err)
	}
	event := map[string]any{"runtime_event_schema_version": 1, "event_sequence": sequence, "event_id": eventID, "event_type": eventType, "release_id": nullValue(releaseID), "cycle_id": nullValue(cycleID), "schedule_id": nullValue(scheduleID), "payload": payload, "previous_event_hash": nullValue(previousHash), "event_hash": eventHash, "created_at": created}
	encoded, err := canonicalJSON(event)
	if err != nil {
		return err
	}
	_, err = tx.ExecContext(ctx, `INSERT INTO artifact_outbox(outbox_id,idempotency_key,event_id,artifact_kind,payload_json,status,created_at) VALUES(?,?,?,?,?,'pending',?)`, `ops-outbox-`+eventHash[:20], `runtime_event:`+eventID, eventID, "runtime_event", string(encoded), created)
	return err
}

// ChainMark records the runtime_events prefix whose hash chain was last
// verified. It lives in a sidecar file next to the database, never in the
// schema: an older Runtime image ignores the file, so no migration is applied
// and a rollback to the previous image still opens the store. The mark is a
// rewritable cache. A definitive failure (a verified row that is missing or
// rewritten, a row whose hash does not match, or an integrity_check result the
// host reports) is recorded in a second sidecar that mark writers never touch;
// every reader honours that record, whatever the mark says, until an operator
// repairs the evidence and removes the file.
type ChainMark struct {
	SchemaVersion int    `json:"schema_version"`
	Sequence      int64  `json:"event_sequence,omitempty"`
	Hash          string `json:"event_hash,omitempty"`
	Count         int    `json:"event_count,omitempty"`
	VerifiedAt    string `json:"verified_at,omitempty"`
	Invalid       bool   `json:"invalid,omitempty"`
	Reason        string `json:"reason,omitempty"`
	RecordedAt    string `json:"recorded_at,omitempty"`
}

const chainMarkSchemaVersion = 1

// ChainMarkPath is the sidecar that holds the verification mark of the database
// at dbPath.
func ChainMarkPath(dbPath string) string { return dbPath + ".chain-mark.json" }

// ChainInvalidPath is the sidecar that records a definitive verification
// failure of the database at dbPath. Its existence alone is the record: a
// malformed or unreadable file still reads as invalid.
func ChainInvalidPath(dbPath string) string { return dbPath + ".chain-invalid.json" }

// ReadChainMark returns the recorded state for the database at dbPath. An
// invalid record wins over any mark. Without one, a missing or malformed mark
// file is no mark at all and the caller verifies fully.
func ReadChainMark(dbPath string) (ChainMark, bool, error) {
	if content, err := os.ReadFile(ChainInvalidPath(dbPath)); err == nil {
		mark := ChainMark{SchemaVersion: chainMarkSchemaVersion, Invalid: true}
		var recorded ChainMark
		if json.Unmarshal(content, &recorded) == nil && recorded.Invalid {
			mark.Reason, mark.RecordedAt = recorded.Reason, recorded.RecordedAt
		}
		return mark, true, nil
	} else if !errors.Is(err, os.ErrNotExist) {
		return ChainMark{}, false, fmt.Errorf("read event chain invalid record: %w", err)
	}
	content, err := os.ReadFile(ChainMarkPath(dbPath))
	if errors.Is(err, os.ErrNotExist) {
		return ChainMark{}, false, nil
	}
	if err != nil {
		return ChainMark{}, false, fmt.Errorf("read event chain mark: %w", err)
	}
	var mark ChainMark
	if json.Unmarshal(content, &mark) != nil || mark.SchemaVersion != chainMarkSchemaVersion || mark.Invalid {
		return ChainMark{}, false, nil
	}
	if mark.Sequence <= 0 || mark.Count <= 0 || !sha256Pattern.MatchString(mark.Hash) {
		return ChainMark{}, false, nil
	}
	return mark, true, nil
}

// InvalidateChainMark records that a verification found the database at dbPath
// invalid. The first record is kept as written (its reason names the original
// finding); every later verification, incremental or full, reports the chain
// invalid until the file is removed.
func InvalidateChainMark(dbPath, reason string) error {
	if _, err := os.Stat(ChainInvalidPath(dbPath)); err == nil {
		return nil
	}
	return writeSidecar(ChainInvalidPath(dbPath), ChainMark{SchemaVersion: chainMarkSchemaVersion, Invalid: true, Reason: reason, RecordedAt: stamp(time.Now())})
}

// createSidecarTemp opens the temporary file a sidecar is written through; tests
// replace it to exercise a record that cannot be written.
var createSidecarTemp = func(directory string) (*os.File, error) {
	return os.CreateTemp(directory, ".chain-record-*.json")
}

func writeSidecar(path string, mark ChainMark) error {
	content, err := json.Marshal(mark)
	if err != nil {
		return fmt.Errorf("encode event chain record: %w", err)
	}
	temporary, err := createSidecarTemp(filepath.Dir(path))
	if err != nil {
		return fmt.Errorf("create event chain record: %w", err)
	}
	temporaryPath := temporary.Name()
	defer os.Remove(temporaryPath)
	if err = temporary.Chmod(0o644); err == nil {
		_, err = temporary.Write(append(content, '\n'))
	}
	if err == nil {
		err = temporary.Sync()
	}
	if closeErr := temporary.Close(); err == nil {
		err = closeErr
	}
	if err == nil {
		err = os.Rename(temporaryPath, path)
	}
	if err != nil {
		return fmt.Errorf("write event chain record: %w", err)
	}
	return nil
}

// InvalidateChainMark records an invalid record for a writable store.
func (s *Store) InvalidateChainMark(reason string) error {
	if s.readOnly {
		return nil
	}
	return InvalidateChainMark(s.path, reason)
}

// writeChainMark advances the verified mark. It never touches the invalid
// record, so a concurrent verification that read an older mark cannot undo a
// recorded failure.
func (s *Store) writeChainMark(mark ChainMark) error {
	if s.readOnly || mark.Sequence <= 0 || mark.Count <= 0 {
		return nil
	}
	mark.SchemaVersion, mark.VerifiedAt = chainMarkSchemaVersion, stamp(time.Now())
	return writeSidecar(ChainMarkPath(s.path), mark)
}

// verifyEventChain hashes the events appended after the verified mark, or every
// event when full is set or no mark exists. The marked row must still carry the
// recorded hash: a missing or rewritten marked row means the verified prefix
// was truncated or changed. Every definitive failure is recorded by a writable
// store before it is reported, so a rebuilt container, the health check and the
// Dashboard all keep failing closed until an operator removes the record. A
// successful pass on a writable store advances the mark.
func (s *Store) verifyEventChain(ctx context.Context, full bool) (eventChain, error) {
	mark, found, err := ReadChainMark(s.path)
	if err != nil {
		return eventChain{}, err
	}
	if found && mark.Invalid {
		return eventChain{Valid: false, Count: mark.Count}, nil
	}
	if found {
		var hash string
		err = s.db.QueryRowContext(ctx, "SELECT event_hash FROM runtime_events WHERE event_sequence=?", mark.Sequence).Scan(&hash)
		switch {
		case errors.Is(err, sql.ErrNoRows), err == nil && hash != mark.Hash:
			return s.invalidChain(fmt.Sprintf("event chain: verified row %d is missing or rewritten", mark.Sequence), mark.Count, false)
		case err != nil:
			return eventChain{}, err
		}
	}
	previous, afterSequence, count := "", int64(0), 0
	if found && !full {
		previous, afterSequence, count = mark.Hash, mark.Sequence, mark.Count
	}
	rows, err := s.db.QueryContext(ctx, "SELECT event_sequence,event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at FROM runtime_events WHERE event_sequence>? ORDER BY event_sequence", afterSequence)
	if err != nil {
		return eventChain{}, err
	}
	tail := ChainMark{Sequence: afterSequence, Hash: previous, Count: count}
	for rows.Next() {
		var sequence int64
		var id, typ, payload, hash, created string
		var release, cycle, schedule, storedPrevious sql.NullString
		if err = rows.Scan(&sequence, &id, &typ, &release, &cycle, &schedule, &payload, &storedPrevious, &hash, &created); err != nil {
			rows.Close()
			return eventChain{}, err
		}
		if storedPrevious.String != previous || hash != eventDigest(id, typ, release.String, cycle.String, schedule.String, payload, storedPrevious.String, created) {
			rows.Close()
			return s.invalidChain(fmt.Sprintf("event chain: row %d does not match its hash or its predecessor", sequence), count+1, true)
		}
		previous = hash
		count++
		tail = ChainMark{Sequence: sequence, Hash: hash, Count: count}
	}
	if err = rows.Err(); err != nil {
		rows.Close()
		return eventChain{}, err
	}
	// The single connection must be free before the mark is written.
	if err = rows.Close(); err != nil {
		return eventChain{}, err
	}
	if beforeMarkWrite != nil {
		beforeMarkWrite()
	}
	// A mark that existed when this incremental pass started and is gone now
	// was removed by a pass that found a hash mismatch it could not record.
	// Trusting the prefix it covered, or re-creating it, would hide that
	// finding from every incremental reader; the next pass verifies the whole
	// chain instead. A full pass has just verified every row itself, so it
	// keeps its own result and may write the mark.
	if found && !full {
		if _, statErr := os.Stat(ChainMarkPath(s.path)); errors.Is(statErr, os.ErrNotExist) {
			return eventChain{Valid: false, Count: count}, fmt.Errorf("%w: the verified mark was removed during this pass", ErrEventChainInvalid)
		}
	}
	if tail.Sequence > afterSequence || full && tail.Sequence > 0 {
		if err = s.writeChainMark(tail); err != nil {
			return eventChain{}, fmt.Errorf("record event chain mark: %w", err)
		}
	}
	return eventChain{Valid: true, Count: count}, nil
}

// ErrEventChainInvalid marks a definitive event chain failure whose invalid
// record could not be written. Callers that treat a recorded failure as
// definitive must treat this error the same way: the finding is just as real,
// only the record that would keep later checks failing closed is missing.
var ErrEventChainInvalid = errors.New("runtime event chain is invalid")

// EvidenceRefusalCode names why an entry guard refused new risk:
// runtime_evidence_invalid when the chain is recorded or verified invalid,
// runtime_evidence_unverified when the verification itself could not run
// (the database is unreadable). Both refuse; the Portfolio terminal and the
// Trial Operation Log use the same code for the same cause.
func EvidenceRefusalCode(err error) string {
	if errors.Is(err, ErrEventChainInvalid) {
		return "runtime_evidence_invalid"
	}
	return "runtime_evidence_unverified"
}

// RequireVerifiedEvidence is the check every path that adds risk runs before
// its first Broker call: the event chain of the database at dbPath must verify
// now. A recorded definitive failure, a chain that fails its incremental
// verification, or a store that cannot be read all refuse. The store is opened
// read-only, so the check writes no mark and cannot mask a later finding.
// Cancel, close, reconcile, snapshot and recovery paths never call it.
func RequireVerifiedEvidence(ctx context.Context, dbPath string) error {
	store, err := OpenReadOnly(ctx, dbPath)
	if err != nil {
		return err
	}
	defer store.Close()
	recovery, err := store.Recover(ctx)
	if err != nil {
		return err
	}
	if !recovery.IntegrityVerified {
		return ErrEventChainInvalid
	}
	return nil
}

// beforeMarkWrite runs after a verification pass and before it advances the
// mark; tests use it to remove the mark under a running pass.
var beforeMarkWrite func()

// invalidChain records a definitive failure (writable stores only) and reports
// the chain invalid. A record that cannot be written is still a definitive
// failure of this pass: the error wraps ErrEventChainInvalid and says why the
// record is missing, so the caller never mistakes it for a transient error.
//
// Without the record every incremental reader would keep trusting the mark.
// For a hash mismatch (dropMark) the mark is removed as well: an unlink needs
// no new inode or block, and every later pass then verifies the whole chain,
// which finds the mismatched row again. For a marked row that is missing or
// rewritten the mark is the only witness (a truncated chain verifies clean on
// its own), so it stays and every later pass keeps failing on it.
func (s *Store) invalidChain(reason string, count int, dropMark bool) (eventChain, error) {
	if err := s.InvalidateChainMark(reason); err != nil {
		if dropMark {
			if removeErr := os.Remove(ChainMarkPath(s.path)); removeErr != nil && !errors.Is(removeErr, os.ErrNotExist) {
				err = errors.Join(err, removeErr)
			}
		}
		return eventChain{Valid: false, Count: count}, fmt.Errorf("%w (%s); the invalid record was not written: %w", ErrEventChainInvalid, reason, err)
	}
	return eventChain{Valid: false, Count: count}, nil
}

func validCycleInput(input CycleInput) error {
	tradingDate, dateErr := time.Parse("2006-01-02", input.TradingDate)
	if !validIdentifier(input.ReleaseID) || dateErr != nil || tradingDate.Format("2006-01-02") != input.TradingDate || input.At.IsZero() {
		return fmt.Errorf("cycle input is required")
	}
	return nil
}

func defaultMigrationsDir() (string, error) {
	current, err := os.Getwd()
	if err != nil {
		return "", err
	}
	for {
		candidate := filepath.Join(current, "tools", "ops", "migrations")
		if info, statErr := os.Stat(candidate); statErr == nil && info.IsDir() {
			return candidate, nil
		}
		parent := filepath.Dir(current)
		if parent == current {
			return "", fmt.Errorf("existing ops migrations not found from working directory")
		}
		current = parent
	}
}
func validClaimInput(input ClaimInput) error {
	if input.CycleID == "" || !validIdentifier(input.ScheduleID) || !validIdentifier(input.Claimant) || input.Attempt < 1 || !validLease(input.Lease) || input.At.IsZero() || input.ScheduledAt.IsZero() {
		return fmt.Errorf("claim input is invalid")
	}
	return nil
}
func validIdentifier(value string) bool { return identifierPattern.MatchString(value) }
func validLease(lease time.Duration) bool {
	return lease >= 15*time.Second && lease <= 3600*time.Second
}
func newToken() (string, error) {
	value := make([]byte, 16)
	if _, err := rand.Read(value); err != nil {
		return "", err
	}
	return hex.EncodeToString(value), nil
}
func digest(value string) string      { return digestBytes([]byte(value)) }
func digestBytes(value []byte) string { sum := sha256.Sum256(value); return hex.EncodeToString(sum[:]) }
func eventDigest(eventID, eventType, releaseID, cycleID, scheduleID, payload, previous, created string) string {
	value := map[string]any{"event_id": eventID, "event_type": eventType, "release_id": nullValue(releaseID), "cycle_id": nullValue(cycleID), "schedule_id": nullValue(scheduleID), "payload_json": payload, "previous_event_hash": nullValue(previous), "created_at": created}
	encoded, _ := canonicalJSON(value)
	return digestBytes([]byte(encoded))
}
func stamp(value time.Time) string {
	taipei := time.FixedZone("Asia/Taipei", 8*60*60)
	return value.In(taipei).Truncate(time.Microsecond).Format("2006-01-02T15:04:05.999999Z07:00")
}
func canonicalJSON(value any) (string, error) {
	var builder strings.Builder
	encoder := json.NewEncoder(&builder)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		return "", err
	}
	return strings.TrimSuffix(builder.String(), "\n"), nil
}
func parseDBTime(field, value string) (time.Time, error) {
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil {
		return time.Time{}, fmt.Errorf("%s is invalid: %w", field, err)
	}
	return parsed, nil
}
func nullString(value string) any {
	if value == "" {
		return nil
	}
	return value
}
func nullValue(value string) any {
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
