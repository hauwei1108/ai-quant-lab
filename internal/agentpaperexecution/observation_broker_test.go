package agentpaperexecution

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

func TestObservationBrokerCannotMutateExecution(t *testing.T) {
	at := time.Date(2026, 9, 23, 15, 1, 0, 0, taipei())
	request := portfolioOpenRequest(t, "TMF202610")
	request.Risk.EvaluatedAt = at
	request.Risk.Snapshot = paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at, EquityTWD: 370_000, AccountHighWaterTWD: 370_000, AvailableMarginTWD: 370_000}
	request.Account = multidaypaper.AccountSnapshot{SnapshotID: "before", CapturedAt: at, VerifiedEquityTWD: 370_000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	request.Opening.OpenedAt = at
	decision, err := paperrisk.EvaluateTMFPortfolio(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("risk: %v", err)
	}
	cycle := "agent-paper-20260923"
	order, err := portfolioAuthorizedOrder(cycle, cycle+"-day-entry-1", PortfolioEvaluation{Decision: decision, Request: request})
	if err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	config := ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: cycle, TaskID: "paper-portfolio-runtime", Now: func() time.Time { return at }, HostTool: &fakeHostTool{}}
	active, err := NewShioajiBroker(config)
	if err != nil {
		t.Fatal(err)
	}
	prepared, err := active.PrepareOrder(order)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(config.WorkspaceRoot, "execution", "authorizations", prepared.ClientOrderID+".json")
	before, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	host := &fakeHostTool{}
	config.TaskID, config.ReadOnly, config.HostTool = "paper-daily-selection", true, host
	observer, err := NewShioajiBroker(config)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	if _, err = observer.PrepareOrder(order); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("prepare: %v", err)
	}
	if _, err = observer.Submit(ctx, order); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("submit: %v", err)
	}
	if _, err = observer.SubmitPrepared(ctx, prepared); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("prepared submit: %v", err)
	}
	if err = observer.DiscardPrepared(prepared); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("discard: %v", err)
	}
	if _, err = observer.Cancel(ctx, prepared.ClientOrderID); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("cancel: %v", err)
	}
	if _, err = observer.Reconcile(ctx, prepared.ClientOrderID); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("reconcile: %v", err)
	}
	if len(host.calls) != 0 {
		t.Fatalf("observation reached Host: %v", host.calls)
	}
	if err = observer.Cleanup(); err != nil {
		t.Fatal(err)
	}
	after, err := os.ReadFile(path)
	if err != nil || !bytes.Equal(before, after) {
		t.Fatalf("active authorization changed: %v", err)
	}
}

func TestObservationContextsAndArtifactsAreOwnedPerInvocation(t *testing.T) {
	root := t.TempDir()
	config := ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: "agent-paper-20260924", TaskID: "daily", ReadOnly: true, HostTool: &fakeHostTool{}}
	first, err := NewShioajiBroker(config)
	if err != nil {
		t.Fatal(err)
	}
	second, err := NewShioajiBroker(config)
	if err != nil {
		t.Fatal(err)
	}
	for _, directory := range []string{"risk/snapshots", "data/market/realtime"} {
		one, two := first.observationOutput(directory, "-partial.json"), second.observationOutput(directory, "-partial.json")
		if one == two {
			t.Fatal("observers share an output")
		}
		if err = os.MkdirAll(filepath.Dir(one), 0o750); err != nil {
			t.Fatal(err)
		}
		for _, path := range []string{one, two} {
			if err = os.WriteFile(path, []byte("{}"), 0o600); err != nil {
				t.Fatal(err)
			}
		}
	}
	if first.contextPath == second.contextPath || first.marketContextPath == second.marketContextPath {
		t.Fatal("observers share Context")
	}
	if err = first.Cleanup(); err != nil {
		t.Fatal(err)
	}
	for _, path := range append([]string{second.contextPath, second.marketContextPath}, second.observationFiles...) {
		if _, err = os.Stat(path); err != nil {
			t.Fatalf("other observer state removed: %v", err)
		}
	}
	for _, path := range append([]string{first.contextPath, first.marketContextPath}, first.observationFiles...) {
		if _, err = os.Stat(path); !errors.Is(err, os.ErrNotExist) {
			t.Fatalf("owned state retained: %v", err)
		}
	}
	if err = second.Cleanup(); err != nil {
		t.Fatal(err)
	}
	config.RiskReducingOnly = true
	if _, err = NewShioajiBroker(config); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("safety mixed with observation: %v", err)
	}
	config.RiskReducingOnly, config.RehearsalOnly = false, true
	if _, err = NewShioajiBroker(config); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("rehearsal mixed with observation: %v", err)
	}
}
