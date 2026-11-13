package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

type lifecycleFixture struct {
	root, source, python, statePath string
	at                              time.Time
	config                          portfolioActiveConfig
	factory                         portfolioBrokerFactory
	steps                           []map[string]string
	ctx                             context.Context
	cancel                          context.CancelFunc
	interruptStatus                 bool
	// brokerSilent makes every account snapshot read end as a dropped
	// connection, the way a Broker that does not answer looks to the Runtime.
	brokerSilent bool
	// realCapture makes acceptEntry replace the prepared premarket input with
	// one the production capture writes from the fixture's Broker and ledger.
	realCapture bool
}

// The quote transport is synthetic. Orders, Risk authorizations, Snapshot bytes,
// execution chains, fill reconciliation and the SQLite ledger use real code.
type lifecycleBroker struct {
	*agentpaperexecution.ShioajiBroker
	fixture *lifecycleFixture
}

func (b *lifecycleBroker) ReferencePrice(context.Context, string) (float64, error) { return 45000, nil }
func (b *lifecycleBroker) OpeningObservation(context.Context, string, string) (agentpaperexecution.OpeningObservation, error) {
	f := b.fixture
	return agentpaperexecution.OpeningObservation{Contract: "TMFR1", DeliveryMonth: f.deliveryMonth(), ObservedAt: f.at.Add(-time.Minute), EvaluatedAt: f.at, Open: 44990, Close: 45000, Completed: true}, nil
}
func (b *lifecycleBroker) IntradayQuote(context.Context) (agentpaper.MarketQuote, error) {
	mark, _ := b.fixture.state()["mark"].(float64)
	return agentpaper.MarketQuote{Contract: "TMFR1", DeliveryMonth: b.fixture.deliveryMonth(), ObservedAt: b.fixture.at, Verified: true, Open: 45000, High: 45500, Low: 44500, Last: mark}, nil
}

// deliveryMonth is the synthetic SDK's front month, shared with the Python
// transport through the state file; October 2026 unless a test moves it.
func (f *lifecycleFixture) deliveryMonth() string {
	if value, ok := f.state()["delivery_month"].(string); ok && value != "" {
		return value
	}
	return "202610"
}

func (f *lifecycleFixture) Run(ctx context.Context, tool string, args ...string) (hosttool.Result, error) {
	if tool != "broker" {
		return hosttool.Result{}, fmt.Errorf("unexpected transport: %s", tool)
	}
	if f.brokerSilent && args[0] == "simulation-snapshot" {
		return hosttool.Result{}, fmt.Errorf("synthetic Broker did not answer: %w", io.ErrUnexpectedEOF)
	}
	if f.interruptStatus && args[0] == "execution-status" && f.submissions() > 0 {
		f.cancel()
		return hosttool.Result{}, ctx.Err()
	}
	argv := append([]string{"-B", "-m", "tools.broker.tests.portfolio_lifecycle_fixture", f.statePath, f.at.Format(time.RFC3339Nano)}, args...)
	command := exec.CommandContext(ctx, f.python, argv...)
	command.Dir = f.source
	// No inherited Broker, AWS, OpenAI secrets or socket capabilities.
	for _, key := range []string{"PATH", "SystemRoot", "WINDIR", "TEMP", "TMP"} {
		if value := os.Getenv(key); value != "" {
			command.Env = append(command.Env, key+"="+value)
		}
	}
	command.Env = append(command.Env, "PYTHONUTF8=1", "PYTHONDONTWRITEBYTECODE=1")
	out, err := command.CombinedOutput()
	code := 0
	if err != nil {
		if terminal, ok := err.(*exec.ExitError); ok {
			code = terminal.ExitCode()
		} else {
			return hosttool.Result{}, err
		}
	}
	var envelope map[string]any
	if json.Unmarshal(out, &envelope) != nil {
		return hosttool.Result{}, fmt.Errorf("synthetic SDK transport returned invalid JSON: %s", out)
	}
	if data, ok := envelope["data"].(map[string]any); ok {
		if artifact, ok := data["artifact"].(string); ok {
			relative, relErr := filepath.Rel(filepath.Join(f.root, "workspace"), artifact)
			if relErr != nil {
				return hosttool.Result{}, relErr
			}
			data["artifact"] = filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative)
		}
	}
	out, err = json.Marshal(envelope)
	return hosttool.Result{ExitCode: code, Stdout: out}, err
}

func (f *lifecycleFixture) state() map[string]any {
	raw, err := os.ReadFile(f.statePath)
	if err != nil {
		panic(err)
	}
	var value map[string]any
	if err = json.Unmarshal(raw, &value); err != nil {
		panic(err)
	}
	return value
}
func (f *lifecycleFixture) update(values map[string]any) {
	value := f.state()
	for key, item := range values {
		value[key] = item
	}
	raw, _ := json.Marshal(value)
	if err := os.WriteFile(f.statePath, raw, 0600); err != nil {
		panic(err)
	}
}
func (f *lifecycleFixture) ledger(t *testing.T) opsruntime.PortfolioLedger {
	t.Helper()
	store, err := opsruntime.OpenReadOnly(context.Background(), f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	value, found, err := store.PortfolioLedger(context.Background())
	if err != nil || !found {
		t.Fatalf("ledger unavailable: %v", err)
	}
	return value
}
func (f *lifecycleFixture) clock(hour, minute int) {
	day := f.config.TradingDate
	if day == "" {
		day = "2026-10-13"
	}
	parsed, _ := time.ParseInLocation(time.DateOnly, day, portfolioTaipei())
	f.at = time.Date(parsed.Year(), parsed.Month(), parsed.Day(), hour, minute, 0, 0, portfolioTaipei())
}

func newLifecycleFixture(t *testing.T, side agentpaperexecution.Side, syntheticImage ...string) *lifecycleFixture {
	t.Helper()
	source := os.Getenv("AIQL_VALIDATION_REPOSITORY_ROOT")
	if source == "" {
		var err error
		source, err = filepath.Abs(filepath.Join("..", ".."))
		if err != nil {
			t.Fatal(err)
		}
	}
	python, err := exec.LookPath("python")
	if err != nil {
		python, err = exec.LookPath("python3")
		if err == nil {
			// The production local CLI resolves python. Supply that spelling only
			// inside this disposable fixture on python3-only Linux hosts.
			bin := t.TempDir()
			if err := os.Symlink(python, filepath.Join(bin, "python")); err != nil {
				t.Fatal(err)
			}
			t.Setenv("PATH", bin+string(os.PathListSeparator)+os.Getenv("PATH"))
		}
	}
	if err != nil {
		t.Fatal("Python is required for the real Broker producer")
	}
	f := &lifecycleFixture{root: t.TempDir(), source: source, python: python, ctx: context.Background()}
	f.clock(8, 47)
	calendar, err := os.ReadFile(filepath.Join(source, "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	calendarPath := filepath.Join(f.root, "rules/calendars/taifex-2026.json")
	_ = os.MkdirAll(filepath.Dir(calendarPath), 0750)
	_ = os.WriteFile(calendarPath, calendar, 0600)
	ref := func(path string, value any) agentpaperexecution.PortfolioEvidenceRef {
		target := filepath.Join(f.root, filepath.FromSlash(path))
		if err := os.MkdirAll(filepath.Dir(target), 0750); err != nil {
			t.Fatal(err)
		}
		writeCommandJSON(t, target, value)
		raw, _ := os.ReadFile(target)
		digest := sha256.Sum256(raw)
		return agentpaperexecution.PortfolioEvidenceRef{Path: path, SHA256: hex.EncodeToString(digest[:])}
	}
	state := ref("strategies/state/fixture/1.0.0.json", map[string]any{"strategy_id": "fixture", "version": "1.0.0", "stage": "experimental_paper"})
	evidence := ref("workspace/fixture-evidence.json", map[string]any{"synthetic": true})
	release := "portfolio-rehearsal-batch"
	strategy := ref("workspace/automation/runtime-control/contexts/strategy.json", agentpaperexecution.PortfolioRuntimeContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-runtime", Version: "1.0.0", TaskID: "fixture-paper", Mode: "paper", Status: "active", Product: "TMF", StrategyID: "fixture", StrategyVersion: "1.0.0", StrategyStage: "experimental_paper", Lane: multidaypaper.DayLane, ExecutionSession: multidaypaper.DaySession,
		MaximumContracts: 1, PlannedLossTWD: 3960, RoundTripCostsTWD: 160, StopDistancePoints: 380, MaximumHoldingDays: 1, RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, HeldRegimes: []string{"Sideway"}, RegimeThreshold: .7, OperationalReleaseID: release, StrategyStateReference: state, RepositoryEvidence: []agentpaperexecution.PortfolioEvidenceRef{evidence}, Simulation: true, BrokerOrders: true, AutomationInitialState: "ACTIVE", LiveEffect: "none",
	})
	image := "sha256:" + strings.Repeat("d", 64)
	if len(syntheticImage) > 0 {
		if len(syntheticImage) != 1 || syntheticImage[0] != "sha256:"+strings.Repeat("d", 64) {
			t.Fatal("invalid synthetic Host image")
		}
		image = syntheticImage[0]
	}
	limits := ref("workspace/decisions/contract-cap.md", "Owner contract-cap Decision fixture")
	program := ref("workspace/automation/runtime-control/contexts/program.json", agentpaperexecution.PortfolioProgramContext{
		MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumTotalPlannedLossTWD: 16000, LimitsDecision: limits,
		SchemaVersion: 1, ContextID: "tmf-portfolio-program", Version: "1.1.0", TaskID: "portfolio-active", Mode: "paper", Status: "active", Product: "TMF", OperationalReleaseID: release, ExactImageDigest: image, NotBefore: f.at.Add(-time.Hour), ExpiresAt: f.at.Add(48 * time.Hour), StrategyContexts: []agentpaperexecution.PortfolioEvidenceRef{strategy}, Simulation: true, BrokerOrders: true, AutomationInitialState: "ACTIVE", LiveEffect: "none",
	})
	signalPath := filepath.Join(f.root, "signal.json")
	writeCommandJSON(t, signalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: "fixture", StrategyVersion: "1.0.0", TradingDate: "2026-10-13", ContractID: "TMF202610", Side: side, ObservedAt: f.at.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
	f.config = portfolioActiveConfig{RepositoryRoot: f.root, DBPath: filepath.Join(f.root, "runtime.sqlite3"), ProgramContextPath: filepath.Join(f.root, filepath.FromSlash(program.Path)), SignalPath: signalPath, TradingDate: "2026-10-13", Session: "day", CloseReason: "session_end", RunningImageDigest: image, Now: func() time.Time { return f.at }}
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: f.config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	err = store.InitializePortfolioRehearsalRelease(context.Background(), opsruntime.PortfolioRehearsalReleaseInput{ReleaseID: release, ContextPath: "workspace/context/program.json", ContextSHA256: program.SHA256, At: f.at})
	_ = store.Close()
	if err != nil {
		t.Fatal(err)
	}
	f.statePath = filepath.Join(f.root, "sdk-state.json")
	_ = os.WriteFile(f.statePath, []byte(`{"mark":45000,"net":0}`), 0600)
	f.factory = func(config agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		config.HostTool = f
		reader, err := agentpaperexecution.NewShioajiBroker(config)
		if err != nil {
			return nil, err
		}
		return &lifecycleBroker{ShioajiBroker: reader, fixture: f}, nil
	}
	return f
}

func (f *lifecycleFixture) dailyInputFixture(t *testing.T, extraRoots ...string) (string, string, string) {
	t.Helper()
	source, database, contextPath, inputPath, proposalPath := activeCashRehearsalFixture(t, "", extraRoots...)
	err := filepath.WalkDir(source, func(path string, entry fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if entry.IsDir() || path == database {
			return nil
		}
		relative, err := filepath.Rel(source, path)
		if err != nil {
			return err
		}
		raw, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		target := filepath.Join(f.root, relative)
		if err = os.MkdirAll(filepath.Dir(target), 0750); err != nil {
			return err
		}
		return os.WriteFile(target, raw, 0600)
	})
	if err != nil {
		t.Fatal(err)
	}
	translate := func(path string) string {
		relative, _ := filepath.Rel(source, path)
		return filepath.Join(f.root, relative)
	}
	contextPath, inputPath, proposalPath = translate(contextPath), translate(inputPath), translate(proposalPath)
	var selection agentpaper.DailyRuntimeContext
	raw, _ := os.ReadFile(contextPath)
	if json.Unmarshal(raw, &selection) != nil {
		t.Fatal("invalid cash fixture")
	}
	selection.OperationalReleaseID = "portfolio-rehearsal-batch"
	selection.ExactImageDigest = f.config.RunningImageDigest
	t.Setenv("AIQL_IMAGE_DIGEST", f.config.RunningImageDigest)
	selection.NotBefore, selection.ExpiresAt = f.at.Add(-time.Hour), f.at.Add(24*time.Hour)
	writeCommandJSON(t, contextPath, selection)
	raw, _ = os.ReadFile(contextPath)
	contextSHA := sha256.Sum256(raw)
	var input agentpaper.InputSnapshot
	raw, _ = os.ReadFile(inputPath)
	if json.Unmarshal(raw, &input) != nil {
		t.Fatal("invalid cash input")
	}
	f.clock(8, 20)
	input.TradingDate, input.IssuedAt, input.ExpiresAt = f.config.TradingDate, f.at.Add(-time.Minute), f.at.Add(15*time.Minute)
	input.OperationalReleaseID, input.ExactImageDigest, input.TaskContextSHA256 = selection.OperationalReleaseID, selection.ExactImageDigest, hex.EncodeToString(contextSHA[:])
	input.Position.AsOf = f.at.Add(-time.Minute)
	writeCommandJSON(t, inputPath, input)
	raw, _ = os.ReadFile(inputPath)
	inputSHA := sha256.Sum256(raw)
	var proposal agentpaper.DailyProposal
	raw, _ = os.ReadFile(proposalPath)
	if json.Unmarshal(raw, &proposal) != nil {
		t.Fatal("invalid cash proposal")
	}
	proposal.TradingDate, proposal.InputSHA256 = f.config.TradingDate, hex.EncodeToString(inputSHA[:])
	writeCommandJSON(t, proposalPath, proposal)
	return contextPath, inputPath, proposalPath
}

func (f *lifecycleFixture) acceptCash(t *testing.T) {
	t.Helper()
	contextPath, inputPath, proposalPath := f.dailyInputFixture(t)
	_, _, err := acceptDailySelection(context.Background(), f.root, f.config.DBPath, contextPath, inputPath, proposalPath, func() time.Time { return f.at }, nil)
	if err != nil {
		t.Fatalf("cash acceptance: %v", err)
	}
	f.steps = append(f.steps, map[string]string{"step": "premarket_accept", "status": "passed"})
	f.config.SelectionContextPath = contextPath
	f.clock(8, 47)
	result := f.step(t, "cash_open", func() (map[string]any, error) {
		return openDailyPortfolioWithBroker(context.Background(), f.config, func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
			t.Fatal("cash attempted Broker access")
			return nil, nil
		})
	}, false)
	if result["status"] != "cash" || result["broker_order_created"] != false {
		t.Fatalf("invalid cash result: %v", result)
	}
}

func (f *lifecycleFixture) step(t *testing.T, name string, call func() (map[string]any, error), wantError bool) map[string]any {
	t.Helper()
	result, err := call()
	status := "passed"
	if (err != nil) != wantError {
		status = "failed"
	}
	f.steps = append(f.steps, map[string]string{"step": name, "status": status})
	if status == "failed" {
		t.Fatalf("%s unexpected result: error=%v result=%v", name, err, result)
	}
	return result
}
func (f *lifecycleFixture) open(t *testing.T, wantError bool) {
	f.step(t, "open", func() (map[string]any, error) {
		return openPortfolioWithBroker(f.ctx, f.config, f.factory)
	}, wantError)
}
func (f *lifecycleFixture) finish(t *testing.T) {
	f.clock(13, 43)
	f.step(t, "primary_close", func() (map[string]any, error) {
		return closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	}, false)
	f.backupAndFinalize(t)
}
func (f *lifecycleFixture) backupAndFinalize(t *testing.T) {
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
	if ledger.Pending != nil || len(ledger.State.Book().Positions()) != 0 || f.state()["net"] != float64(0) {
		t.Fatal("final ledger and SDK exposure are not both flat")
	}
}
func (f *lifecycleFixture) poll(t *testing.T, wantError bool) {
	f.clock(11, 0)
	f.step(t, "poll", func() (map[string]any, error) {
		return pollPortfolioRiskWithBroker(context.Background(), f.config, f.factory)
	}, wantError)
}
func (f *lifecycleFixture) submissions() int {
	value, _ := f.state()["submit_count"].(float64)
	return int(value)
}

func TestPortfolioValidationBatch(t *testing.T) {
	cases := []struct {
		id, terminal string
		side         agentpaperexecution.Side
		run          func(*testing.T, *lifecycleFixture)
	}{
		{"cash_full_day", "cash_flat_reconciled", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.acceptCash(t)
			f.finish(t)
			if f.submissions() != 0 {
				t.Fatal("cash created an order")
			}
		}},
		{"normal_long", "flat_reconciled", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.open(t, false)
			f.poll(t, false)
			f.finish(t)
			if f.submissions() != 2 {
				t.Fatal("unexpected order count")
			}
		}},
		{"normal_short", "flat_reconciled", agentpaperexecution.Sell, func(t *testing.T, f *lifecycleFixture) {
			f.open(t, false)
			f.poll(t, false)
			f.finish(t)
			if f.submissions() != 2 {
				t.Fatal("unexpected order count")
			}
		}},
		{"snapshot_timeout_recovers", "flat_reconciled", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.open(t, false)
			f.update(map[string]any{"snapshot_failures": 1})
			f.poll(t, false)
			f.finish(t)
			if f.submissions() != 2 {
				t.Fatal("read failure resubmitted an order")
			}
		}},
		{"snapshot_timeout_stops", "safe_close_after_read_failure", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.open(t, false)
			f.update(map[string]any{"snapshot_failures": 2})
			f.poll(t, true)
			if f.submissions() != 1 || len(f.ledger(t).State.Book().Day) == 0 {
				t.Fatal("failed read changed position ownership")
			}
			f.finish(t)
		}},
		{"fill_ack_lost_restart", "filled_once_then_flat", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.update(map[string]any{"lose_entry_ack": true})
			f.ctx, f.cancel = context.WithCancel(context.Background())
			f.interruptStatus = true
			f.open(t, true)
			if f.submissions() != 1 || f.ledger(t).Pending == nil {
				t.Fatal("lost acknowledgement did not retain intent")
			}
			f.clock(8, 48)
			f.ctx, f.interruptStatus = context.Background(), false
			f.step(t, "restart_recover", func() (map[string]any, error) {
				return recoverPortfolioWithBroker(context.Background(), f.config, f.factory)
			}, false)
			if f.submissions() != 1 || len(f.ledger(t).State.Book().Day) == 0 {
				t.Fatal("recovery resent entry or lost fill")
			}
			f.finish(t)
		}},
		{"unknown_position_contract", "new_risk_rejected", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.update(map[string]any{"net": 1, "entry": 45000, "position_code": "TMFUNKNOWN"})
			f.open(t, true)
			if f.submissions() != 0 {
				t.Fatal("unknown contract permitted entry")
			}
		}},
		{"stale_snapshot", "new_risk_rejected", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.update(map[string]any{"snapshot_age_seconds": 120})
			f.open(t, true)
			if f.submissions() != 0 {
				t.Fatal("stale evidence permitted entry")
			}
		}},
		{"context_expired", "new_risk_rejected", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.at = f.at.Add(72 * time.Hour)
			f.open(t, true)
			if f.submissions() != 0 {
				t.Fatal("expired Context permitted entry")
			}
		}},
		{"expired_program_held_close", "expired_program_flat_reconciled", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.expireProgramAtClose(t)
			f.open(t, false)
			originalFactory := f.factory
			f.factory = func(config agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
				if !config.RiskReducingOnly {
					t.Fatal("expired safety action obtained opening capability")
				}
				return originalFactory(config)
			}
			f.finish(t)
			if f.submissions() != 2 || f.ledger(t).State.LastCountedTradingDate != f.config.TradingDate {
				t.Fatal("expired Program did not complete the original position lifecycle")
			}
			contexts, err := filepath.Glob(filepath.Join(f.root, "workspace/automation/agent-paper-safety-*.json"))
			if err != nil || len(contexts) != 0 {
				t.Fatalf("safety Context residue: %v %v", contexts, err)
			}
		}},
		{"expired_program_pending_close", "accepted_entry_closed_without_resubmit", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.expireProgramAtClose(t)
			f.update(map[string]any{"lose_entry_ack": true})
			f.ctx, f.cancel = context.WithCancel(context.Background())
			f.interruptStatus = true
			f.open(t, true)
			if f.submissions() != 1 || f.ledger(t).Pending == nil {
				t.Fatal("accepted entry did not retain its pending intent")
			}
			f.ctx, f.interruptStatus = context.Background(), false
			f.clock(13, 43)
			f.step(t, "expired_recover_rejected", func() (map[string]any, error) {
				return recoverPortfolioWithBroker(context.Background(), f.config, f.factory)
			}, true)
			f.finish(t)
			if f.submissions() != 2 {
				t.Fatal("expired safety recovery resubmitted an entry")
			}
		}},
		{"late_day_finalize", "late_flat_reconciled_once", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.open(t, false)
			for _, minute := range []int{46, 59} {
				f.clock(13, minute)
				f.step(t, "late_finalize", func() (map[string]any, error) {
					return closePortfolioSessionWithBroker(context.Background(), f.config, f.factory)
				}, false)
			}
			ledger := f.ledger(t)
			if f.submissions() != 2 || f.state()["net"] != float64(0) || ledger.Pending != nil || len(ledger.State.Book().Day) > 0 || ledger.State.LastCountedTradingDate != f.config.TradingDate {
				t.Fatal("late completion did not preserve a single close and completed ledger")
			}
		}},
		{"late_day_finalize_unavailable", "unproven_close_not_counted", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.open(t, false)
			f.clock(13, 46)
			f.update(map[string]any{"snapshot_failures": 2})
			f.step(t, "late_finalize_failed", func() (map[string]any, error) {
				return closePortfolioSessionWithBroker(context.Background(), f.config, f.factory)
			}, true)
			ledger := f.ledger(t)
			if f.submissions() != 1 || f.state()["snapshot_failures"] != float64(0) || len(ledger.State.Book().Day) == 0 || ledger.State.LastCountedTradingDate != "" {
				t.Fatal("failed late close lost exposure or falsely completed the day")
			}
		}},
		{"protective_stop", "flat_reconciled", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.open(t, false)
			f.update(map[string]any{"mark": 44600})
			f.poll(t, false)
			if len(f.ledger(t).State.Book().Day) > 0 {
				t.Fatal("protective stop did not close the lane")
			}
			f.finish(t)
			if f.submissions() != 2 {
				t.Fatal("backup repeated the stop exit")
			}
		}},
		{"primary_close_failure_backup", "flat_reconciled", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.open(t, false)
			f.update(map[string]any{"snapshot_failures": 2})
			f.clock(13, 43)
			f.step(t, "primary_close", func() (map[string]any, error) {
				return closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
			}, true)
			if f.submissions() != 1 {
				t.Fatal("failed primary read created an exit")
			}
			f.backupAndFinalize(t)
			if f.submissions() != 2 {
				t.Fatal("backup did not issue exactly one exit")
			}
		}},
		{"missing_ledger_position", "unowned_exposure_rejected", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.rejectUnownedExposure(t, false, "position") }},
		{"missing_ledger_active_order", "unowned_exposure_rejected", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.rejectUnownedExposure(t, false, "active_order") }},
		{"missing_ledger_unknown_order", "unowned_exposure_rejected", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.rejectUnownedExposure(t, false, "unknown_order") }},
		{"flat_ledger_position", "unowned_exposure_rejected", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.rejectUnownedExposure(t, true, "position") }},
		{"flat_ledger_active_order", "unowned_exposure_rejected", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.rejectUnownedExposure(t, true, "active_order") }},
		{"flat_ledger_unknown_order", "unowned_exposure_rejected", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.rejectUnownedExposure(t, true, "unknown_order") }},
		{"cancelled_exit_recovery", "bounded_recovery_or_safe_refusal", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.cancelledCloseRecovery(t, "") }},
		{"cancelled_exit_recovery_cancelled", "bounded_recovery_or_safe_refusal", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.cancelledCloseRecovery(t, "recovery_cancelled") }},
		{"cancelled_exit_account_mismatch", "bounded_recovery_or_safe_refusal", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.cancelledCloseRecovery(t, "account_mismatch") }},
		{"cancelled_exit_active_order", "bounded_recovery_or_safe_refusal", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.cancelledCloseRecovery(t, "active_order") }},
		{"contradictory_fill_recovery", "original_fill_owned_then_flat", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.contradictoryFillRecovery(t) }},
		{"accepted_enter_buy", "accepted_entry_flat_eod", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.acceptEntry(t, agentpaperexecution.Buy)
			f.openAccepted(t)
			f.poll(t, false)
			f.finish(t)
			if f.submissions() != 2 {
				t.Fatal("unexpected submit count")
			}
		}},
		{"accepted_enter_sell", "accepted_entry_flat_eod", agentpaperexecution.Sell, func(t *testing.T, f *lifecycleFixture) {
			f.acceptEntry(t, agentpaperexecution.Sell)
			f.openAccepted(t)
			f.poll(t, false)
			f.finish(t)
			if f.submissions() != 2 {
				t.Fatal("unexpected submit count")
			}
		}},
		{"sqlite_failure_authorized_order_intent", "restarted_without_resubmit_dashboard_consistent", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.writeFailureRestart(t, "authorized_order_intent") }},
		{"sqlite_failure_confirmed_open", "restarted_without_resubmit_dashboard_consistent", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) { f.writeFailureRestart(t, "confirmed_open") }},
		{"next_day_readiness", "two_days_flat_reconciled", agentpaperexecution.Buy, func(t *testing.T, f *lifecycleFixture) {
			f.open(t, false)
			f.finish(t)
			f.config.TradingDate = "2026-10-14"
			f.config.CloseReason = "session_end"
			f.clock(8, 47)
			writeCommandJSON(t, f.config.SignalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: "fixture", StrategyVersion: "1.0.0", TradingDate: f.config.TradingDate, ContractID: "TMF202610", Side: agentpaperexecution.Buy, ObservedAt: f.at.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
			f.open(t, false)
			f.finish(t)
			if f.submissions() != 4 || f.ledger(t).State.LastCountedTradingDate != "2026-10-14" {
				t.Fatal("next day failed to use the persistent ledger")
			}
		}},
	}
	plan := make([]string, 0, len(cases))
	for _, scenario := range cases {
		plan = append(plan, scenario.id)
	}
	raw, _ := json.Marshal(plan)
	fmt.Printf("PAPER_VALIDATION_PLAN %s\n", raw)
	for _, scenario := range cases {
		t.Run(scenario.id, func(t *testing.T) {
			var fixture *lifecycleFixture
			finished := false
			defer func() {
				status := "passed"
				if t.Failed() || !finished {
					status = "failed"
				}
				if t.Skipped() {
					status = "not_run"
				}
				var steps []map[string]string
				if fixture != nil {
					steps = fixture.steps
				}
				output, _ := json.Marshal(map[string]any{"scenario_id": scenario.id, "status": status, "expected_terminal": scenario.terminal, "steps": steps, "clock": "simulated", "sdk": "synthetic_at_sdk_boundary", "external_orders_submitted": false, "live_effect": "none"})
				fmt.Printf("PAPER_VALIDATION_CASE %s\n", output)
			}()
			fixture = newLifecycleFixture(t, scenario.side)
			if runValidationScenario(func() { scenario.run(t, fixture) }) {
				t.Error("isolated scenario panicked before its expected terminal")
			} else {
				finished = true
			}
		})
	}
}

func (f *lifecycleFixture) expireProgramAtClose(t *testing.T) {
	t.Helper()
	raw, err := os.ReadFile(f.config.ProgramContextPath)
	if err != nil {
		t.Fatal(err)
	}
	var program agentpaperexecution.PortfolioProgramContext
	if err = json.Unmarshal(raw, &program); err != nil {
		t.Fatal(err)
	}
	openedAt := f.at
	f.clock(13, 42)
	program.ExpiresAt, f.at = f.at, openedAt
	writeCommandJSON(t, f.config.ProgramContextPath, program)
}

func runValidationScenario(run func()) (panicked bool) {
	defer func() {
		if recover() != nil {
			panicked = true
		}
	}()
	run()
	return false
}

func TestValidationScenarioPanicDoesNotHideIndependentCases(t *testing.T) {
	called := 0
	for index := 0; index < 3; index++ {
		failed := runValidationScenario(func() {
			called++
			if index == 0 {
				panic("synthetic isolated failure")
			}
		})
		if failed != (index == 0) {
			t.Fatalf("wrong isolated verdict for %d", index)
		}
	}
	if called != 3 {
		t.Fatal("panic hid subsequent independent scenarios")
	}
}

// The Host reads the full Portfolio ledger through this read instead of
// opening the Runtime store (workspace/plans/2026-10-27-storage-single-owner.md).
// It needs only the store, so an expired Program or another image's binding
// cannot block a repair rollback or recovery.
func TestPortfolioLedgerReadCarriesTheStoredLedger(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	if status, err := portfolioLedgerRead(context.Background(), f.config.DBPath); err != nil || status["status"] != "not_initialized" {
		t.Fatalf("empty ledger = %#v %v", status, err)
	}
	f.open(t, false)
	status, err := portfolioLedgerRead(context.Background(), f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	if status["status"] != "observed" || !reflect.DeepEqual(status["portfolio_ledger"], f.ledger(t)) {
		t.Fatalf("status ledger = %#v", status["portfolio_ledger"])
	}
}
