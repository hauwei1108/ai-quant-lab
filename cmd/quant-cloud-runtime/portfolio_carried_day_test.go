package main

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

// capturePremarket runs the production premarket capture against the
// fixture's synthetic Broker and its real SQLite ledger.
func (f *lifecycleFixture) capturePremarket(t *testing.T, contextPath, output, bundleSHA string) (agentpaper.InputSnapshot, string) {
	t.Helper()
	input, sha, err := f.tryCapturePremarket(contextPath, output, bundleSHA)
	if err != nil {
		t.Fatalf("premarket capture: %v", err)
	}
	return input, sha
}

func (f *lifecycleFixture) tryCapturePremarket(contextPath, output, bundleSHA string) (agentpaper.InputSnapshot, string, error) {
	return agentpaperexecution.CaptureAgentPaperInput(context.Background(), agentpaperexecution.AgentInputConfig{
		RepositoryRoot: f.root, WorkspaceRoot: filepath.Join(f.root, "workspace"), DBPath: f.config.DBPath, TaskContextPath: contextPath,
		RunningImageDigest: f.config.RunningImageDigest, Phase: agentpaper.PhasePremarket, MarketBundleSHA256: bundleSHA, Output: output, Now: f.config.Now, HostTool: f,
	})
}

// A multi-day lot opened yesterday is still held this morning. The whole day
// must run as if the day lane were flat (issue #279): the 08:15 input is
// usable, the 08:47 daily entry opens beside the carried lot, the risk poll
// and both closes leave the carried lot alone, the session close ages it, and
// the capture a release switch repeats after the close is still usable. Any
// Broker holding other than exactly the carried lot stays an unknown account.
func TestCarriedMultiDayLotRunsAWholeDay(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	multi := f.addMultiDayStrategy(t)

	// Day one: only the multi-day strategy enters, and the day ends holding it.
	writeCommandJSON(t, f.config.SignalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: multi.StrategyID, StrategyVersion: multi.StrategyVersion, TradingDate: f.config.TradingDate, ContractID: "TMF202610", Side: agentpaperexecution.Buy, ObservedAt: f.at.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
	f.open(t, false)
	f.endDayHolding(t, 1)
	agedBefore := f.ledger(t).State.Book().MultiDay[0].HoldingTradingDays

	// Day two, 08:15: the production capture reads one long lot at the Broker,
	// matches it to the ledger's multi-day lot and reports a free day lane.
	f.config.TradingDate, f.config.CloseReason = "2026-10-14", "session_end"
	f.clock(8, 0)
	f.realCapture = true
	f.acceptEntry(t, agentpaperexecution.Buy)
	var accepted agentpaper.InputSnapshot
	readCommandJSON(t, filepath.Join(f.root, "fixture", "input.json"), &accepted)
	if accepted.Position.Contracts != 0 || !accepted.NewRiskPermitted || accepted.CashOnlyReason != "" {
		t.Fatalf("carried lot blocked the premarket input: %+v", accepted)
	}

	// 08:47: the accepted daily entry opens its own lot beside the carried one.
	f.step(t, "daily_entry_beside_carried_lot", func() (map[string]any, error) {
		return openDailyPortfolioWithBroker(context.Background(), f.config, f.factory)
	}, false)
	book := f.ledger(t).State.Book()
	if len(book.Day) != 1 || len(book.MultiDay) != 1 || f.submissions() != 2 || f.state()["net"] != float64(2) {
		t.Fatalf("day=%d multi=%d submissions=%d net=%v", len(book.Day), len(book.MultiDay), f.submissions(), f.state()["net"])
	}
	// With a day lot held the day lane is not free, although the Broker and
	// the ledger agree: a capture now must not call the account flat.
	if _, _, err := f.tryCapturePremarket(f.config.SelectionContextPath, filepath.Join(f.root, "fixture", "day-lot.input.json"), accepted.MarketBundleSHA256); !errors.Is(err, agentpaperexecution.ErrBrokerStateUnknown) {
		t.Fatalf("a held day lot was reported as a free day lane: %v", err)
	}
	// A capture that refuses the account also withdraws the reconciled marker
	// (the flat-outage rule must not trust the account until the next read
	// that reconciles), and the poll's reconciling read writes it back.
	marker := agentpaperexecution.AccountReconciledPath(f.config.DBPath)
	if _, err := os.Lstat(marker); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("the refused capture left the reconciled marker: %v", err)
	}
	f.poll(t, false)
	if _, err := os.Lstat(marker); err != nil {
		t.Fatalf("the reconciling poll did not restore the marker: %v", err)
	}
	if book = f.ledger(t).State.Book(); len(book.Day) != 1 || len(book.MultiDay) != 1 {
		t.Fatal("risk poll changed a healthy book")
	}

	// 13:43 to 13:45: only the day lot is flattened; the carried lot ages.
	f.endDayHolding(t, 1)
	carried := f.ledger(t).State.Book().MultiDay[0]
	if carried.StrategyID != multi.StrategyID || carried.HoldingTradingDays != agedBefore+1 || f.submissions() != 3 {
		t.Fatalf("carried lot after day two: %+v submissions=%d", carried, f.submissions())
	}

	// After the close a release switch repeats the day's capture.
	contextPath := f.config.SelectionContextPath
	f.clock(14, 0)
	output := func(name string) string { return filepath.Join(f.root, "fixture", name+".input.json") }
	replay, _ := f.capturePremarket(t, contextPath, output("switch"), accepted.MarketBundleSHA256)
	if replay.Position.Contracts != 0 || !replay.NewRiskPermitted {
		t.Fatalf("carried lot blocked the switch replay: %+v", replay)
	}

	// Anything but exactly the carried lot is an unknown account, as before.
	healthy := f.state()
	for name, fault := range map[string]map[string]any{
		"one_lot_more":  {"net": 2},
		"one_lot_fewer": {"net": 0},
		"opposite_side": {"net": -1},
		"working_order": {"trades": append(append([]any{}, healthy["trades"].([]any)...), map[string]any{"id": "fixture-working", "custom_field": "working", "action": "Buy", "price": 45000.0, "filled_at": f.at.Format(time.RFC3339Nano), "status": "Submitted"})},
	} {
		t.Run(name, func(t *testing.T) {
			f.update(fault)
			defer writeCommandJSON(t, f.statePath, healthy)
			_, _, err := f.tryCapturePremarket(contextPath, output(name), accepted.MarketBundleSHA256)
			// The read itself must succeed; the refusal is the capture's (the lane rule,
			// or for a working order the order check that precedes it).
			if !errors.Is(err, agentpaperexecution.ErrBrokerStateUnknown) || strings.Contains(err.Error(), "simulation-snapshot failed") {
				t.Fatalf("%s was accepted as a free day lane: %v", name, err)
			}
		})
	}
	if _, _, err := f.tryCapturePremarket(contextPath, output("restored"), accepted.MarketBundleSHA256); err != nil {
		t.Fatalf("restored account: %v", err)
	}
}

// endDayHolding runs the 13:43 close, the 13:44 backup close, the reconcile and
// the 13:45 session close, and requires the day lane flat with exactly the
// given number of multi-day lots still held at the Broker and in the ledger.
func (f *lifecycleFixture) endDayHolding(t *testing.T, multiDayLots int) {
	t.Helper()
	f.clock(13, 43)
	f.config.CloseReason = "session_end"
	f.step(t, "primary_close", func() (map[string]any, error) {
		return closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	}, false)
	f.clock(13, 44)
	f.config.CloseReason = "safety_flatten"
	f.step(t, "backup_close", func() (map[string]any, error) {
		return closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	}, false)
	f.step(t, "reconcile", func() (map[string]any, error) {
		return reconcilePortfolioWithBroker(context.Background(), f.config, f.factory)
	}, false)
	f.clock(13, 45)
	f.step(t, "finalize", func() (map[string]any, error) {
		return closePortfolioSessionWithBroker(context.Background(), f.config, f.factory)
	}, false)
	ledger := f.ledger(t)
	if ledger.Pending != nil || len(ledger.State.Book().Day) != 0 || len(ledger.State.Book().MultiDay) != multiDayLots || f.state()["net"] != float64(multiDayLots) {
		t.Fatalf("after the close: pending=%v day=%d multi=%d net=%v", ledger.Pending != nil, len(ledger.State.Book().Day), len(ledger.State.Book().MultiDay), f.state()["net"])
	}
}

func readCommandJSON(t *testing.T, path string, target any) {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil || json.Unmarshal(raw, target) != nil {
		t.Fatalf("read %s: %v", path, err)
	}
}
