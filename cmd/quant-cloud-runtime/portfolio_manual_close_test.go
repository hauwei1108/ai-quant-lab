package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func manualCloseBothLanesFixture(t *testing.T) *lifecycleFixture {
	t.Helper()
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	strategy := f.addMultiDayStrategy(t)
	f.cli(t, "open", 0)
	writeCommandJSON(t, f.config.SignalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: strategy.StrategyID, StrategyVersion: strategy.StrategyVersion, TradingDate: f.config.TradingDate, ContractID: "TMF202610", Side: agentpaperexecution.Buy, ObservedAt: f.at.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
	f.cli(t, "open", 0)
	if f.submissions() != 2 || len(f.ledger(t).State.Book().Day) == 0 || len(f.ledger(t).State.Book().MultiDay) == 0 {
		t.Fatal("both lanes were not opened through actual CLI")
	}
	return f
}

// addMultiDayStrategy appends a signal-runtime multi-day strategy (three
// holding days) to the fixture's program and returns its Context.
func (f *lifecycleFixture) addMultiDayStrategy(t *testing.T) agentpaperexecution.PortfolioRuntimeContext {
	t.Helper()
	var program agentpaperexecution.PortfolioProgramContext
	raw, err := os.ReadFile(f.config.ProgramContextPath)
	if err != nil || json.Unmarshal(raw, &program) != nil {
		t.Fatal("program fixture")
	}
	var strategy agentpaperexecution.PortfolioRuntimeContext
	raw, err = os.ReadFile(filepath.Join(f.root, program.StrategyContexts[0].Path))
	if err != nil || json.Unmarshal(raw, &strategy) != nil {
		t.Fatal("strategy fixture")
	}
	publish := func(path string, value any) agentpaperexecution.PortfolioEvidenceRef {
		target := filepath.Join(f.root, path)
		if err := os.MkdirAll(filepath.Dir(target), 0750); err != nil {
			t.Fatal(err)
		}
		writeCommandJSON(t, target, value)
		raw, _ := os.ReadFile(target)
		sha := sha256.Sum256(raw)
		return agentpaperexecution.PortfolioEvidenceRef{Path: path, SHA256: hex.EncodeToString(sha[:])}
	}
	strategy.StrategyID, strategy.TaskID = "fixture-multi", "fixture-multi-paper"
	strategy.Lane, strategy.MaximumHoldingDays = multidaypaper.MultiDayLane, 3
	strategy.PlannedLossTWD, strategy.StopDistancePoints, strategy.OvernightStressTWD = 5960, 580, 6000
	strategy.Entry = agentpaperexecution.EntrySignalRuntime
	strategy.Generator = &agentpaperexecution.PortfolioGeneratorRule{ExpiryRule: agentpaperexecution.ExpiryRuleWindowAfterHolding, FlatReason: "fixture_flat", MinimumExpiryTradingDays: 3}
	signalConfig := publish("strategies/library/fixture-multi/signal-config.json", map[string]any{"strategy_id": "fixture-multi"})
	strategy.SignalConfig = &signalConfig
	strategy.StrategyStateReference = publish("strategies/state/fixture-multi/1.0.0.json", map[string]any{"strategy_id": strategy.StrategyID, "version": "1.0.0", "stage": "experimental_paper"})
	program.StrategyContexts = append(program.StrategyContexts, publish("workspace/automation/runtime-control/contexts/strategy-multi.json", strategy))
	writeCommandJSON(t, f.config.ProgramContextPath, program)
	return strategy
}

func TestPortfolioCloseAllCLI(t *testing.T) {
	t.Run("two_lanes", manualCloseAllCLIReduceOnly)
	t.Run("unknown_broker", manualCloseAllCLIUnknownBroker)
	t.Run("late_fill", manualCloseAllCLILateFill)
	t.Run("readonly_proof", manualPortfolioFlatProof)
}

func manualPortfolioFlatProof(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	before, err := os.ReadFile(f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	var output, diagnostic bytes.Buffer
	args := []string{"paper-portfolio", "flat-proof", "--environment", "paper", "--db", f.config.DBPath}
	if code := run(args, &output, &diagnostic); code != 0 {
		t.Fatal(code, diagnostic.String())
	}
	var proof map[string]any
	if json.Unmarshal(output.Bytes(), &proof) != nil || proof["ledger_initialized"] != false || proof["day_lane_flat"] != true || proof["multi_day_held"] != false || proof["pending_order"] != false || proof["transaction_authority"] != false {
		t.Fatal(output.String())
	}
	after, _ := os.ReadFile(f.config.DBPath)
	if !bytes.Equal(before, after) {
		t.Fatal("flat proof mutated canonical DB")
	}
	if _, err = os.Stat(filepath.Join(f.root, "operation-log.sqlite3")); !os.IsNotExist(err) {
		t.Fatal("read-only proof created an operation-log writer")
	}
	missing := filepath.Join(f.root, "missing.sqlite3")
	args[len(args)-1] = missing
	output.Reset()
	diagnostic.Reset()
	if run(args, &output, &diagnostic) == 0 {
		t.Fatal("missing DB was called an absent ledger")
	}
	if _, err = os.Stat(missing); !os.IsNotExist(err) {
		t.Fatal("missing DB initialized")
	}
}

func manualCloseAllCLIReduceOnly(t *testing.T) {
	for _, scenario := range []string{"both", "after_day_close", "expired"} {
		t.Run(scenario, func(t *testing.T) {
			f := manualCloseBothLanesFixture(t)
			f.clock(12, 0)
			if scenario == "after_day_close" {
				f.config.CloseReason = "safety_flatten"
				f.cli(t, "close-day", 0)
				if len(f.ledger(t).State.Book().MultiDay) == 0 || f.submissions() != 3 {
					t.Fatal("ordinary close-day changed MultiDay contract")
				}
			}
			if scenario == "expired" {
				raw, _ := os.ReadFile(f.config.ProgramContextPath)
				var program agentpaperexecution.PortfolioProgramContext
				_ = json.Unmarshal(raw, &program)
				program.ExpiresAt = f.at.Add(-time.Minute)
				writeCommandJSON(t, f.config.ProgramContextPath, program)
				f.cli(t, "open", 1)
			}
			output, err := f.cliCommand(t, "close-all").CombinedOutput()
			if err != nil {
				t.Fatalf("close-all public CLI: %v %s", err, output)
			}
			var result map[string]any
			objects := 0
			for _, line := range bytes.Split(bytes.TrimSpace(output), []byte("\n")) {
				if bytes.HasPrefix(line, []byte("{")) {
					objects++
					if json.Unmarshal(line, &result) != nil {
						t.Fatal("invalid public CLI result")
					}
				}
			}
			if objects != 1 || result["status"] != "portfolio_flat" || result["all_lanes_flat"] != true || result["risk_reducing_only"] != true || result["multi_day_held"] != false || result["pending_order"] != false {
				t.Fatalf("unverified close-all output %s", output)
			}
			if f.submissions() != 4 || len(f.ledger(t).State.Positions) != 0 || f.ledger(t).Pending != nil || f.ledger(t).State.LastCountedTradingDate != "" {
				t.Fatal("manual close did not preserve full ledger/holding clock")
			}
			f.cli(t, "close-all", 0)
			if f.submissions() != 4 {
				t.Fatal("duplicate manual close submitted again")
			}
			paths, _ := filepath.Glob(filepath.Join(f.root, "workspace/automation/agent-paper-safety-*.json"))
			if len(paths) != 0 {
				t.Fatal("reduce-only nonce Context remained", paths)
			}
		})
	}
}
func manualCloseAllCLIUnknownBroker(t *testing.T) {
	f := manualCloseBothLanesFixture(t)
	f.clock(12, 0)
	f.update(map[string]any{"net": 3})
	f.cli(t, "close-all", 1)
	if f.submissions() != 2 || len(f.ledger(t).State.Positions) != 2 {
		t.Fatal("unknown external position caused a speculative close")
	}
	f.assertDashboardFault(t, "close-all", false)
}

func manualCloseAllCLILateFill(t *testing.T) {
	f := manualCloseBothLanesFixture(t)
	f.clock(12, 0)
	f.update(map[string]any{"defer_close_count": 1})
	f.cli(t, "close-all", 1)
	if f.submissions() != 3 || f.ledger(t).Pending == nil || len(f.ledger(t).State.Positions) != 2 {
		t.Fatal("unfilled manual close claimed zero")
	}
	f.clock(12, 1)
	state := f.state()
	trades := state["trades"].([]any)
	last := trades[len(trades)-1].(map[string]any)
	last["status"], last["filled_at"] = "Filled", f.at.Format(time.RFC3339Nano)
	f.update(map[string]any{"trades": trades, "net": 1})
	f.cli(t, "close-all", 0)
	if f.submissions() != 4 || f.ledger(t).Pending != nil || len(f.ledger(t).State.Positions) != 0 {
		t.Fatal("late fill was resubmitted or not fully reconciled")
	}
}

func TestPortfolioLedgerProgramFindsTheExactOwner(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	t.Setenv("AIQL_IMAGE_DIGEST", f.config.RunningImageDigest)
	now := func() time.Time { return f.at }
	if value, err := portfolioLedgerProgram(f.ctx, f.root, f.config.DBPath, now); err != nil || value["status"] != "not_initialized" {
		t.Fatal(value, err)
	}
	f.cli(t, "open", 0)
	raw, err := os.ReadFile(f.config.ProgramContextPath)
	if err != nil {
		t.Fatal(err)
	}
	owned := filepath.Join(f.root, "workspace/automation/runtime-control/contexts/portfolio-rehearsal-batch-portfolio-program.json")
	if _, err = portfolioLedgerProgram(f.ctx, f.root, f.config.DBPath, now); err == nil {
		t.Fatal("a missing owner program was accepted")
	}
	if err = os.WriteFile(owned, raw, 0600); err != nil {
		t.Fatal(err)
	}
	value, err := portfolioLedgerProgram(f.ctx, f.root, f.config.DBPath, now)
	sha := sha256.Sum256(raw)
	if err != nil || value["status"] != "observed" || value["release_id"] != "portfolio-rehearsal-batch" || value["program_sha256"] != hex.EncodeToString(sha[:]) || value["risk_reducing_only"] != true || value["transaction_authority"] != false {
		t.Fatal(value, err)
	}
	if err = os.WriteFile(owned, append(raw, ' '), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err = portfolioLedgerProgram(f.ctx, f.root, f.config.DBPath, now); err == nil {
		t.Fatal("a changed program was accepted as the ledger owner")
	}
}
