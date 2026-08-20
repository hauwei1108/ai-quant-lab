package agentpaperexecution

import (
	"context"
	"database/sql"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestTerminalMissingAgentPaperRuntimeRecordsSafeCashPrimarySchedule(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })

	now := time.Date(2026, 8, 21, 8, 30, 0, 0, agentTaipei())
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	const releaseID = "agent-paper-safe-cash-test"
	const sha = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	stamp := now.Format(time.RFC3339Nano)
	if _, err = db.ExecContext(ctx, `INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`,
		releaseID, "1.0.0", "canary", "workspace/releases/agent-paper.yaml", sha, sha, stamp, stamp); err != nil {
		_ = db.Close()
		t.Fatal(err)
	}
	if err = db.Close(); err != nil {
		t.Fatal(err)
	}

	cycle, err := store.OpenAgentPaperCycle(ctx, opsruntime.CycleInput{ReleaseID: releaseID, TradingDate: "2026-08-21", At: now})
	if err != nil {
		t.Fatal(err)
	}
	if err = terminalMissingAgentPaperRuntime(ctx, store, cycle, AgentEODSafetyResult{}, now); err != nil {
		t.Fatal(err)
	}
	status, err := store.ScheduleStatus(ctx, opsruntime.ScheduleStatusInput{CycleID: cycle.CycleID, ScheduleID: "agent-paper-aws-runtime", At: now})
	if err != nil || status.State != "terminal" {
		t.Fatalf("status=%+v err=%v", status, err)
	}
	// A repeated failure-safety trigger must remain idempotent.
	if err = terminalMissingAgentPaperRuntime(ctx, store, cycle, AgentEODSafetyResult{}, now.Add(time.Second)); err != nil {
		t.Fatal(err)
	}

	query, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer query.Close()
	var outcome, transactionState string
	if err = query.QueryRowContext(ctx, `SELECT outcome,transaction_state FROM schedule_runs WHERE cycle_id=? AND schedule_id='agent-paper-aws-runtime'`, cycle.CycleID).Scan(&outcome, &transactionState); err != nil {
		t.Fatal(err)
	}
	if outcome != "safe_cash" || transactionState != "safe_cash" {
		t.Fatalf("outcome=%q transaction_state=%q", outcome, transactionState)
	}
}
