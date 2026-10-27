package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestAlertRecordIsAFileAndAJournalLineWithoutPrivateFields(t *testing.T) {
	state := t.TempDir()
	journal := [][]byte{}
	cfg := Config{StateDir: state, Runner: recoveryTestRunner(func(ctx context.Context, cmd Command) (CommandResult, error) {
		if cmd.Name != "systemd-cat" || strings.Join(cmd.Args, " ") != "-t aiql-alert -p err" || cmd.ExtraFiles == nil || len(cmd.ExtraFiles) != 0 {
			t.Fatal("unexpected journal command", cmd)
		}
		journal = append(journal, cmd.Input)
		return CommandResult{}, nil
	})}
	first := map[string]any{"component": "session", "status": "failed", "observed_at": "2026-10-23T01:02:03.5+08:00", "transaction_authority": false}
	name, logged, err := recordAlert(context.Background(), cfg, first)
	if err != nil || !logged || name != "20261022T170203Z-session-failed-"+name[len("20261022T170203Z-session-failed-"):] || !strings.HasSuffix(name, ".json") {
		t.Fatalf("name=%q logged=%v err=%v", name, logged, err)
	}
	later := map[string]any{"component": "PRIVATE ADDRESS", "status": "x\ny", "observed_at": "not-a-time"}
	second, _, err := recordAlert(context.Background(), cfg, later)
	if err != nil || !strings.HasPrefix(second, "00000000T000000Z-alert-unknown-") {
		t.Fatalf("unsafe names must fall back: %q %v", second, err)
	}
	dir := filepath.Join(state, "alerts")
	info, err := os.Stat(dir)
	if err != nil || info.Mode().Perm() != 0o700 {
		t.Fatalf("alert directory %v %v", info, err)
	}
	raw, err := os.ReadFile(filepath.Join(dir, name))
	if err != nil || string(raw) != string(journal[0]) || !strings.HasSuffix(string(raw), "\n") {
		t.Fatalf("file and journal differ: %q %q %v", raw, journal[0], err)
	}
	if info, _ := os.Stat(filepath.Join(dir, name)); info.Mode().Perm() != 0o600 {
		t.Fatalf("alert file mode %v", info.Mode())
	}
	var recorded map[string]any
	if json.Unmarshal(raw, &recorded) != nil || recorded["component"] != "session" || recorded["status"] != "failed" {
		t.Fatal(string(raw))
	}
	pending, latest, code := alertSummary(cfg)
	if pending != 2 || code != "" || len(latest) != 2 || latest[0].File != name || latest[0].Component != "session" || latest[0].ObservedAt != "2026-10-23T01:02:03.5+08:00" || latest[1].File != second {
		t.Fatalf("pending=%d latest=%+v", pending, latest)
	}
	// Other entries are not alerts: a symlink, a temporary file, a directory.
	_ = os.Symlink(filepath.Join(dir, name), filepath.Join(dir, "zz-linked.json"))
	_ = os.WriteFile(filepath.Join(dir, ".alert-partial"), []byte("{"), 0o600)
	if pending, _, _ := alertSummary(cfg); pending != 2 {
		t.Fatalf("pending=%d", pending)
	}
	// An unreadable record is never reported as "no alerts".
	if pending, _, code := alertSummary(Config{}); pending != "unknown" || code != "alerts_unreadable" {
		t.Fatalf("pending=%v code=%q", pending, code)
	}
	if err := os.WriteFile(filepath.Join(state, "blocked"), nil, 0o600); err != nil {
		t.Fatal(err)
	}
	if pending, _, code := alertSummary(Config{StateDir: filepath.Join(state, "blocked")}); pending != "unknown" || code != "alerts_unreadable" {
		t.Fatalf("pending=%v code=%q", pending, code)
	}
}

func TestAlertRecordFailsClosedWhenTheDirectoryIsFullOrUnavailable(t *testing.T) {
	state := t.TempDir()
	journal := 0
	cfg := Config{StateDir: state, Runner: recoveryTestRunner(func(context.Context, Command) (CommandResult, error) {
		journal++
		return CommandResult{ExitCode: 1}, nil
	})}
	dir := filepath.Join(state, "alerts")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < alertMaximumPending; i++ {
		if err := os.WriteFile(filepath.Join(dir, "20260101T000000Z-session-failed-"+strings.Repeat("a", 7)+string(rune('a'+i%26))+strings.Repeat("b", i/26)+".json"), []byte("{}\n"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	message := map[string]any{"component": "session", "status": "failed", "observed_at": time.Now().Format(time.RFC3339Nano)}
	name, logged, err := recordAlert(context.Background(), cfg, message)
	if err == nil || PublicError(err, nil).Code != "alert_spool_full" || name != "" || logged || journal != 1 {
		t.Fatalf("name=%q logged=%v err=%v journal=%d", name, logged, err, journal)
	}
	if pending, _, _ := alertSummary(cfg); pending != alertMaximumPending {
		t.Fatalf("pending=%d", pending)
	}
	if _, _, err := recordAlert(context.Background(), Config{Runner: cfg.Runner}, message); err == nil || PublicError(err, nil).Code != "alert_record_failed" {
		t.Fatalf("missing state directory accepted: %v", err)
	}
	oversized := map[string]any{"component": "session", "status": "failed", "padding": strings.Repeat("x", alertMaximumBytes)}
	if _, _, err := recordAlert(context.Background(), cfg, oversized); err == nil || PublicError(err, nil).Code != "alert_message_invalid" {
		t.Fatalf("oversized alert accepted: %v", err)
	}
}

func TestAcknowledgeAlertsMovesPendingAndKeepsABoundedHistory(t *testing.T) {
	f := newDecisionFixture(t)
	cfg := f.c.cfg
	dir := filepath.Join(cfg.StateDir, "alerts")
	archive := filepath.Join(dir, "acknowledged")
	if err := os.MkdirAll(archive, 0o700); err != nil {
		t.Fatal(err)
	}
	for i := 0; i < alertMaximumAcknowledged+3; i++ {
		if err := os.WriteFile(filepath.Join(archive, time.Date(2026, 1, 1, 0, 0, i, 0, time.UTC).Format("20060102T150405Z")+"-session-failed-old.json"), []byte("{}\n"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	silent := recoveryTestRunner(func(context.Context, Command) (CommandResult, error) { return CommandResult{}, nil })
	cfg.Runner = silent
	for _, status := range []string{"failed", "attention"} {
		if _, _, err := recordAlert(context.Background(), cfg, map[string]any{"component": "review", "status": status, "observed_at": time.Now().UTC().Format(time.RFC3339Nano)}); err != nil {
			t.Fatal(err)
		}
	}
	result, err := f.c.AcknowledgeAlerts(context.Background(), "")
	if err != nil || result["status"] != "alerts_acknowledged" || result["acknowledged"] != 2 || result["pending"] != 0 || result["retained"] != alertMaximumAcknowledged || result["transaction_authority"] != false {
		t.Fatalf("result=%v err=%v", result, err)
	}
	if pending, latest, _ := alertSummary(cfg); pending != 0 || len(latest) != 0 {
		t.Fatalf("pending=%d latest=%v", pending, latest)
	}
	kept, _ := alertFiles(archive)
	review := 0
	for _, name := range kept {
		if strings.Contains(name, "-review-") {
			review++
		}
	}
	// 259 old entries plus two new ones: the five oldest are gone, the new ones kept.
	if len(kept) != alertMaximumAcknowledged || review != 2 || !strings.HasPrefix(kept[0], "20260101T000005Z") {
		t.Fatalf("history not bounded oldest-first: %d review=%d first=%s", len(kept), review, kept[0])
	}
	again, err := f.c.AcknowledgeAlerts(context.Background(), "")
	if err != nil || again["acknowledged"] != 0 || again["retained"] != alertMaximumAcknowledged {
		t.Fatalf("second acknowledgement %v %v", again, err)
	}
}

func TestAcknowledgeAlertsStopsAtTheNameTheOwnerSaw(t *testing.T) {
	f := newDecisionFixture(t)
	cfg := f.c.cfg
	dir := filepath.Join(cfg.StateDir, "alerts")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	names := []string{"20261023T010000Z-session-failed-0a0a0a0a.json", "20261023T020000Z-eod-failed-0b0b0b0b.json", "20261023T030000Z-review-attention-0c0c0c0c.json"}
	for _, name := range names {
		if err := os.WriteFile(filepath.Join(dir, name), []byte("{}\n"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := f.c.AcknowledgeAlerts(context.Background(), "../acknowledged/x.json"); err == nil || PublicError(err, nil).Code != "alert_name_invalid" {
		t.Fatalf("unsafe name accepted: %v", err)
	}
	// The Owner saw the first two in status; the third arrived since and stays pending.
	result, err := f.c.AcknowledgeAlerts(context.Background(), names[1])
	if err != nil || result["acknowledged"] != 2 || result["pending"] != 1 || result["retained"] != 2 {
		t.Fatalf("result=%v err=%v", result, err)
	}
	pending, latest, _ := alertSummary(cfg)
	if pending != 1 || len(latest) != 1 || latest[0].File != names[2] {
		t.Fatalf("pending=%v latest=%+v", pending, latest)
	}
	// A bound older than every pending alert moves nothing and creates nothing.
	if result, err := f.c.AcknowledgeAlerts(context.Background(), "20261023T000000Z-session-failed-00000000.json"); err != nil || result["acknowledged"] != 0 || result["pending"] != 1 {
		t.Fatalf("result=%v err=%v", result, err)
	}
}

func TestAlertPendingTodayMatchesOnlyTheSameTaipeiDayComponentAndStatus(t *testing.T) {
	state := t.TempDir()
	cfg := Config{StateDir: state}
	dir := filepath.Join(state, "alerts")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	// 2026-10-22T17:30Z is 2026-10-23 01:30 in Taipei.
	for _, name := range []string{"20261022T173000Z-session-failed-0a0a0a0a.json", "20261022T120000Z-eod-failed-0b0b0b0b.json", "20261023T040000Z-session-attention-0c0c0c0c.json", "oops-session-failed-0d0d0d0d.json"} {
		if err := os.WriteFile(filepath.Join(dir, name), []byte("{}\n"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	now := time.Date(2026, 10, 23, 14, 0, 0, 0, time.UTC) // 22:00 Taipei, same day as the first file
	if !alertPendingToday(cfg, "session", "failed", now) {
		t.Fatal("same-day duplicate not detected")
	}
	if alertPendingToday(cfg, "eod", "failed", now) {
		t.Fatal("yesterday's alert counted as today")
	}
	if alertPendingToday(cfg, "session", "ready", now) || alertPendingToday(cfg, "premarket", "failed", now) {
		t.Fatal("another component or status matched")
	}
	if alertPendingToday(cfg, "session", "failed", now.Add(24*time.Hour)) {
		t.Fatal("tomorrow matched today's file")
	}
	if alertPendingToday(Config{}, "session", "failed", now) {
		t.Fatal("no state directory must not claim a duplicate")
	}
}
