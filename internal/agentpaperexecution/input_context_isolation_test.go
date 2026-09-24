package agentpaperexecution

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// Exercise the real daily capture caller after Portfolio has established its
// differently owned Context, including capture failure and repeated invocation.
func TestDailyInputCapturePreservesPortfolioContext(t *testing.T) {
	for _, failSnapshot := range []bool{false, true} {
		t.Run(map[bool]string{false: "snapshot", true: "snapshot_failure"}[failSnapshot], func(t *testing.T) {
			config := dailyInputIsolationFixture(t)
			active, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: "agent-paper-20260924", TaskID: "paper-portfolio-runtime", HostTool: &fakeHostTool{}})
			if err != nil {
				t.Fatal(err)
			}
			before := map[string][]byte{}
			for _, path := range []string{active.contextPath, active.marketContextPath} {
				before[path], err = os.ReadFile(path)
				if err != nil {
					t.Fatal(err)
				}
			}
			for attempt := 0; attempt < 2; attempt++ {
				tool := &inputObservationTool{t: t, now: config.Now(), fail: failSnapshot}
				var observation *ShioajiBroker
				factory := func(value ShioajiBrokerConfig) (*ShioajiBroker, error) {
					value.HostTool = tool
					observation, err = NewShioajiBroker(value)
					return observation, err
				}
				config.Output = filepath.Join(config.WorkspaceRoot, "input-"+string(rune('0'+attempt))+".json")
				config.PreserveBrokerContext = attempt == 1
				input, _, captureErr := captureAgentPaperInput(context.Background(), config, factory)
				if failSnapshot {
					if !errors.Is(captureErr, ErrBrokerStateUnknown) {
						t.Fatalf("snapshot failure: %v", captureErr)
					}
				} else if captureErr != nil || input.SchemaVersion != 3 || !input.Position.Verified {
					t.Fatalf("daily capture after Portfolio: input=%+v err=%v", input, captureErr)
				}
				if tool.calls != 1 {
					t.Fatalf("snapshot calls=%d; capture failed before reaching the Broker", tool.calls)
				}
				for path, expected := range before {
					actual, readErr := os.ReadFile(path)
					if readErr != nil || !bytes.Equal(expected, actual) {
						t.Fatalf("active Context changed: %s, %v", path, readErr)
					}
				}
				for _, path := range []string{observation.contextPath, observation.marketContextPath} {
					if _, statErr := os.Stat(path); !errors.Is(statErr, os.ErrNotExist) {
						t.Fatalf("input Context retained: %s: %v", path, statErr)
					}
				}
			}
		})
	}
}

type inputObservationTool struct {
	t     *testing.T
	now   time.Time
	fail  bool
	calls int
}

func (f *inputObservationTool) Run(_ context.Context, tool string, arguments ...string) (hosttool.Result, error) {
	f.calls++
	if tool != "broker" || arguments[0] != "simulation-snapshot" {
		f.t.Fatalf("unexpected observation call: %s %v", tool, arguments)
	}
	if !slices.Contains(arguments, "--check-orders") {
		f.t.Fatal("new-risk input did not verify existing orders")
	}
	arg := func(name string) string {
		for i, value := range arguments {
			if value == name && i+1 < len(arguments) {
				return arguments[i+1]
			}
		}
		return ""
	}
	raw, err := os.ReadFile(arg("--context"))
	if err != nil {
		f.t.Fatal(err)
	}
	var value map[string]any
	if json.Unmarshal(raw, &value) != nil || value["trading"] != false || value["mode"] != "simulation" {
		f.t.Fatalf("input capture has trading capability: %s", raw)
	}
	if f.fail {
		return hosttool.Result{}, errors.New("snapshot unavailable")
	}
	output := arg("--output")
	snapshot := simulationSnapshot{SchemaVersion: 1, SourceTool: "broker", Verified: true, Simulation: true, Environment: "simulation", SnapshotID: "input-isolation", AsOf: f.now.Format(time.RFC3339Nano), Equity: paperriskCapitalTWD, EquityAmount: paperriskCapitalTWD, AvailableMargin: paperriskCapitalTWD, IdentifiersRedacted: true, OrdersVerified: true, ActiveStopConditions: []string{}, Positions: []simulationPosition{}}
	raw, _ = json.Marshal(snapshot)
	if err = os.MkdirAll(filepath.Dir(output), 0o750); err != nil {
		f.t.Fatal(err)
	}
	if err = os.WriteFile(output, raw, 0o600); err != nil {
		f.t.Fatal(err)
	}
	raw, _ = json.Marshal(map[string]any{"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "ok", "data": map[string]any{"artifact": filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace/risk/snapshots"), filepath.Base(output)), "production_accessed": false}})
	return hosttool.Result{Stdout: raw}, nil
}

func dailyInputIsolationFixture(t *testing.T) AgentInputConfig {
	t.Helper()
	root := t.TempDir()
	now := time.Date(2026, 9, 24, 8, 20, 0, 0, paperday.Taipei())
	image := "example/runtime@sha256:" + strings.Repeat("a", 64)
	write := func(path string, value any) agentpaper.EvidenceReference {
		raw, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		target := filepath.Join(root, filepath.FromSlash(path))
		if err = os.MkdirAll(filepath.Dir(target), 0o750); err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(target, raw, 0o640); err != nil {
			t.Fatal(err)
		}
		sum := sha256.Sum256(raw)
		return agentpaper.EvidenceReference{Path: path, SHA256: hex.EncodeToString(sum[:])}
	}
	source, _ := filepath.Abs(filepath.Join("..", ".."))
	copyInputSnapshotFixture(t, source, root, "rules/calendars/taifex-2026.json")
	decision := write("workspace/decisions/2026-09-23-portfolio-runtime-paper-activation.md", map[string]any{"approved": "test"})
	plan := write(paperday.DailyPlanPath, map[string]any{"plan": "fixture"})
	signal := write("workspace/research/cycles/fixture/config.json", map[string]any{"frozen": true})
	contract := write("workspace/research/cycles/fixture/execution.json", map[string]any{"paper_execution_contract_schema_version": 1, "strategy_id": "A", "version": "1.0.0", "status": "frozen", "product": "TMF", "session": "day", "signal_config_reference": signal, "market_evidence_roots": []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF"}, "risk": map[string]any{"maximum_contracts": 1, "maximum_planned_loss_twd": 4000, "round_trip_costs_twd": 80, "simulation": true, "live_effect": "none"}})
	definition := write("strategies/library/A/1.0.0.yaml", map[string]any{"strategy_id": "A", "version": "1.0.0"})
	state := write("strategies/state/A/1.0.0.json", map[string]any{"strategy_id": "A", "version": "1.0.0", "stage": "experimental_paper", "paper_execution_reference": contract})
	profile, err := agentpaper.ResolveDailyStrategy(root, agentpaper.StrategyBinding{ID: "A", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: definition.SHA256, StateSHA256: state.SHA256}, agentpaper.PaperObservation{ReleaseID: "proof", CycleID: "agent-paper-20260923", TradingDate: "2026-09-23"})
	if err != nil {
		t.Fatal(err)
	}
	roster := write("workspace/automation/runtime-control/rosters/fixture.json", agentpaper.DailyRoster{SchemaVersion: 1, Strategies: []agentpaper.DailyStrategy{profile}})
	contextRef := write("runtime/context.json", agentpaper.DailyRuntimeContext{SchemaVersion: 1, ContextID: "paper-daily-selection", TaskID: "paper-daily-selection", Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000, NotBefore: now.Add(-time.Hour), ExpiresAt: now.Add(24 * time.Hour), OperationalReleaseID: "daily-release", ExactImageDigest: image, DecisionSHA256: decision.SHA256, RosterReference: roster, PlanReference: plan, Simulation: true, LiveEffect: "none"})
	return AgentInputConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), TaskContextPath: filepath.Join(root, contextRef.Path), RunningImageDigest: image, Phase: agentpaper.PhasePremarket, MarketBundleSHA256: strings.Repeat("b", 64), DBPath: filepath.Join(root, "runtime.sqlite3"), Now: func() time.Time { return now }}
}
