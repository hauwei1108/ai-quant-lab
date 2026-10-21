package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The Runtime's record of a definitive evidence failure beside the canonical
// SQLite refuses the entry before the decision worker or the Runtime open is
// called. Removing the record (the operator's repair step) lets the same entry
// minute proceed.
func TestTickRefusesTheEntryWhileTheEvidenceIsRecordedInvalid(t *testing.T) {
	f := newDecisionFixture(t)
	f.now = time.Date(2026, 10, 13, 8, 47, 10, 0, f.now.Location())
	record := f.c.recovery.evidenceInvalidPath()
	if !strings.HasSuffix(record, filepath.Join("paper", "runtime", "runtime.sqlite3.chain-invalid.json")) {
		t.Fatalf("the host must read the Runtime's record beside the mounted database: %s", record)
	}
	f.write(record, []byte(`{"schema_version":1,"invalid":true}`))
	actions := []string{}
	f.c.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		if c.Name == "docker" && c.Args[0] == "inspect" {
			return CommandResult{Stdout: []byte(strings.Repeat("c", 64))}, nil
		}
		if a := decisionCommand(c.Args, "paper-portfolio"); a != "" {
			actions = append(actions, a)
			if a == "open-daily" {
				return rejectedRiskTerminal(), nil
			}
			return recoveryTestObject(map[string]any{"status": "polled"}), nil
		}
		if a := decisionCommand(c.Args, "paper-day"); a == "ensure-decision" {
			actions = append(actions, a)
			return recoveryTestObject(recoveryObject{"status": "ready"}), nil
		}
		return f.run(ctx, c)
	})
	f.c.recovery.cfg.Runner = f.c.cfg.Runner
	_, err := f.c.Tick(context.Background())
	recoveryWantCode(t, err, "runtime_evidence_invalid")
	for _, a := range actions {
		if a == "ensure-decision" || a == "open-daily" {
			t.Fatalf("the entry must be refused before any decision or Runtime open call: %v", actions)
		}
	}
	if recoveryExists(f.c.runtimeCommandPath()) || recoveryExists(f.c.recovery.gate) {
		t.Fatal("a refused entry must not leave a Runtime command intent or a Gate behind")
	}
	if err = os.Remove(record); err != nil {
		t.Fatal(err)
	}
	actions = actions[:0]
	out, err := f.c.Tick(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	joined := "," + strings.Join(actions, ",") + ","
	if !strings.Contains(joined, ",ensure-decision,open-daily,") || len(out.Steps) == 0 || out.Steps[len(out.Steps)-1].Status != "rejected" {
		t.Fatalf("the entry must proceed once the record is removed: actions=%v steps=%+v", actions, out.Steps)
	}
}
