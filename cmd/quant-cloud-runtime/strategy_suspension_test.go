package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func writeSuspensionPolicyFixture(t *testing.T, root string, bankDrawdown float64) {
	t.Helper()
	body := "strategy_suspension_policy_schema_version: 1\npolicy_id: tmf-day-strategy-suspension\nversion: 1.0.0\nstatus: frozen\nproduct: TMF\nsession: day\nrules:\n  max_drawdown:\n    baseline_multiplier: 2.0\n  losing_streak:\n    extra_losses: 3\nsuspension_effect: roster_ineligible\nbaselines:\n  - strategy_id: bank\n    version: 0.1.0\n    run_id: bt-0123456789abcdef0123\n    artifact_sha256: " + strings.Repeat("b", 64) + "\n    round_trips: 10\n    max_drawdown_twd: " + strconv.FormatFloat(bankDrawdown, 'f', -1, 64) + "\n    longest_losing_streak: 1\nselector_effect: none\npaper_effect: none\nrisk_effect: none\nbroker_effect: none\nlive_effect: none\n"
	path := filepath.Join(root, "rules", "strategy-suspension-tmf-day-1.0.0.yaml")
	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(body), 0o640); err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256([]byte(body))
	pointer := "selection_schema_version: 1\npolicy_id: tmf-day-strategy-suspension\nversion: 1.0.0\npath: rules/strategy-suspension-tmf-day-1.0.0.yaml\nsha256: " + hex.EncodeToString(sum[:]) + "\nstatus: active\n"
	if err := os.WriteFile(filepath.Join(root, filepath.FromSlash(paperday.SuspensionPolicyPointer)), []byte(pointer), 0o640); err != nil {
		t.Fatal(err)
	}
}

func TestDailyReviewSuspendsOneStrategyAndOwnerResumesIt(t *testing.T) {
	p := newPaperControlTestFixture(t)
	ctx := context.Background()
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: p.f.config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	candidates := []agentpaper.DailyCandidate{
		{DailyStrategy: agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: "bank", Version: "0.1.0"}}, Eligible: true},
		{DailyStrategy: agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: "sector", Version: "0.1.2"}}, Eligible: true},
	}
	days := []string{}
	for i, loss := range []float64{-300, -300} {
		at := p.f.at.AddDate(0, 0, -2+i)
		day := at.Format(time.DateOnly)
		days = append(days, day)
		decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: day, Phase: agentpaper.PhasePremarket, CycleID: "agent-paper-" + strings.ReplaceAll(day, "-", ""), IssuedAt: at, ExpiresAt: at.Add(10 * time.Minute), Action: agentpaper.ActionCash, Simulation: true, LiveEffect: "none", Binding: agentpaper.InputBinding{OperationalReleaseID: p.binding.ReleaseID}}
		input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: day, Phase: agentpaper.PhasePremarket, OperationalReleaseID: p.binding.ReleaseID, Candidates: candidates}
		decisionRaw, _ := json.Marshal(decision)
		inputRaw, _ := json.Marshal(input)
		proposalRaw, _ := json.Marshal(agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "cash"})
		if _, err = store.AcceptDailyDecision(ctx, p.binding.ReleaseID, decision, opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: inputRaw, ProposalBytes: proposalRaw}, at); err != nil {
			t.Fatal(err)
		}
		net, entry, exit := loss, 24000.0, 23970.0
		record := opsruntime.StrategyShadowRecord{SchemaVersion: 1, TradingDate: day, StrategyID: "bank", StrategyVersion: "0.1.0", Session: "day", CandidateEligible: true, Regime: opsruntime.StrategyShadowRegime{Status: "observed", Source: "regime_shadow_stored", SpecSHA256: strings.Repeat("c", 64), Direction: "Sideway", Volatility: "Normal", EvidenceSHA256: strings.Repeat("d", 64)}, Signal: opsruntime.StrategyShadowSignal{Status: "observed", SignalID: "sig-01234567890123456789", ArtifactSHA256: strings.Repeat("e", 64), Raw: "long", Effective: "long", DecisionReason: "rule"}, Fill: opsruntime.StrategyShadowFill{Status: "filled", FillProgram: "day_flat_fixed_stop_fill", Direction: "long", EntryPrice: &entry, ExitPrice: &exit, NetPNLTWD: &net}, SelectorEffect: "none", PaperEffect: "none", RiskEffect: "none", BrokerEffect: "none", LiveEffect: "none"}
		if _, _, err = store.RecordStrategyShadow(ctx, record, at.Add(time.Hour)); err != nil {
			t.Fatal(err)
		}
	}
	// No policy: nothing is suspended and the summary says why.
	skipped := checkStrategySuspensions(ctx, store, p.f.root, days[1], candidates, p.f.at)
	if skipped["status"] != "skipped" || skipped["reason"] != "suspension_policy_unavailable" || skipped["attention"] != false {
		t.Fatalf("missing policy suspended something: %+v", skipped)
	}
	// Baseline drawdown 350 → threshold 700; the ledger drawdown is 600 → within limits.
	writeSuspensionPolicyFixture(t, p.f.root, 350)
	within := checkStrategySuspensions(ctx, store, p.f.root, days[1], candidates, p.f.at)
	strategies := within["strategies"].([]map[string]any)
	if within["status"] != "checked" || within["attention"] != false || strategies[0]["status"] != "within_limits" || strategies[0]["ledger_days"] != 2 || strategies[1]["status"] != "baseline_unavailable" {
		t.Fatalf("within-limits check: %+v", within)
	}
	// Baseline drawdown 300 → threshold 600 → the ledger drawdown of 600 suspends bank only.
	writeSuspensionPolicyFixture(t, p.f.root, 300)
	fired := checkStrategySuspensions(ctx, store, p.f.root, days[1], candidates, p.f.at)
	strategies = fired["strategies"].([]map[string]any)
	if fired["status"] != "checked" || fired["attention"] != true || strategies[0]["status"] != "suspended" || strategies[0]["revision"] != 1 || strategies[1]["status"] != "baseline_unavailable" || len(fired["suspended"].([]string)) != 1 {
		t.Fatalf("suspension did not fire for bank only: %+v", fired)
	}
	active, found, err := store.ActiveStrategySuspension(ctx, "bank", "0.1.0")
	if err != nil || !found || active.Rule != "max_drawdown" || active.Threshold != 600 || active.ObservedValue != 600 || active.TradingDate != days[1] || active.PolicyPath != "rules/strategy-suspension-tmf-day-1.0.0.yaml" {
		t.Fatalf("active suspension: %+v %v %v", active, found, err)
	}
	again := checkStrategySuspensions(ctx, store, p.f.root, days[1], candidates, p.f.at.Add(time.Hour))
	if again["attention"] != false || again["strategies"].([]map[string]any)[0]["status"] != "already_suspended" {
		t.Fatalf("second review re-fired: %+v", again)
	}
	store.Close()

	var out, stderr bytes.Buffer
	if code := run([]string{"paper-portfolio", "resume-strategy", "--environment", "paper", "--repository-root", p.f.root, "--db", p.f.config.DBPath, "--strategy-id", "bank"}, &out, &stderr); code != 2 {
		t.Fatalf("resume without a version was accepted: %s", out.String())
	}
	out.Reset()
	stderr.Reset()
	if code := run([]string{"paper-portfolio", "resume-strategy", "--environment", "paper", "--repository-root", p.f.root, "--db", p.f.config.DBPath, "--strategy-id", "bank", "--strategy-version", "0.1.0"}, &out, &stderr); code != 0 {
		t.Fatalf("resume failed: code=%d stderr=%s", code, stderr.String())
	}
	var resumed map[string]any
	if json.Unmarshal(out.Bytes(), &resumed) != nil || resumed["status"] != "resumed" || resumed["ledger_since_exclusive"] != p.f.at.Format(time.DateOnly) {
		t.Fatalf("resume output: %s", out.String())
	}
	out.Reset()
	stderr.Reset()
	if code := run([]string{"paper-portfolio", "resume-strategy", "--environment", "paper", "--repository-root", p.f.root, "--db", p.f.config.DBPath, "--strategy-id", "bank", "--strategy-version", "0.1.0"}, &out, &stderr); code != 0 || !strings.Contains(out.String(), `"status":"rejected"`) {
		t.Fatalf("double resume: code=%d out=%s", code, out.String())
	}
	out.Reset()
	stderr.Reset()
	if code := run([]string{"paper-portfolio", "shadow-ledger", "--environment", "paper", "--repository-root", p.f.root, "--db", p.f.config.DBPath, "--trading-date", days[1]}, &out, &stderr); code != 0 {
		t.Fatalf("shadow-ledger read failed: %s", stderr.String())
	}
	var read map[string]any
	if json.Unmarshal(out.Bytes(), &read) != nil || len(read["suspensions"].([]any)) != 1 || read["suspensions"].([]any)[0].(map[string]any)["status"] != "resumed" {
		t.Fatalf("shadow-ledger suspensions: %s", out.String())
	}
	// After the resume the ledger restarts after the resume day: the old losses no longer count.
	store, err = opsruntime.Open(ctx, opsruntime.OpenConfig{Path: p.f.config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	after := checkStrategySuspensions(ctx, store, p.f.root, days[1], candidates, p.f.at.Add(2*time.Hour))
	if after["attention"] != false || after["strategies"].([]map[string]any)[0]["status"] != "within_limits" || after["strategies"].([]map[string]any)[0]["ledger_days"] != 0 {
		t.Fatalf("resumed strategy was re-suspended from the old ledger: %+v", after)
	}
}
