package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

type paperControlTestFixture struct {
	f       *lifecycleFixture
	binding papercontract.RuntimeBinding
	plan    paperday.Plan
}

func newPaperControlTestFixture(t *testing.T) *paperControlTestFixture {
	t.Helper()
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	daily, _, _ := f.dailyInputFixture(t)
	f.config.SelectionContextPath = daily
	prior := runtimeNow
	runtimeNow = func() time.Time { return f.at }
	t.Cleanup(func() { runtimeNow = prior })
	p := &paperControlTestFixture{f: f}
	p.refresh(t)
	return p
}

func (p *paperControlTestFixture) arguments(action string, extra ...string) []string {
	a := []string{action, "--db", p.f.config.DBPath, "--repository-root", p.f.root, "--task-context", p.f.config.ProgramContextPath, "--daily-context", p.f.config.SelectionContextPath}
	return append(a, extra...)
}
func (p *paperControlTestFixture) call(t *testing.T, action string, input any, extra ...string) (int, []byte) {
	t.Helper()
	var raw []byte
	var err error
	if input != nil {
		if b, ok := input.([]byte); ok {
			raw = b
		} else {
			raw, err = json.Marshal(input)
			if err != nil {
				t.Fatal(err)
			}
		}
		extra = append(extra, "--input-stdin")
	}
	var out, diagnostic bytes.Buffer
	code := runPaperControl(p.arguments(action, extra...), bytes.NewReader(raw), &out, &diagnostic)
	if strings.Contains(out.String(), "PRIVATE_SECRET_SENTINEL") || strings.Contains(diagnostic.String(), "PRIVATE_SECRET_SENTINEL") {
		t.Fatal("private payload escaped CLI")
	}
	return code, out.Bytes()
}
func (p *paperControlTestFixture) refresh(t *testing.T) {
	t.Helper()
	code, raw := p.call(t, "plan", nil)
	if code != 0 {
		t.Fatalf("plan: %s", raw)
	}
	var value struct {
		Status               string                       `json:"status"`
		Binding              papercontract.RuntimeBinding `json:"binding"`
		Plan                 paperday.Plan                `json:"plan"`
		Work                 []paperday.PortfolioWork     `json:"work"`
		Timers               []paperday.TimerSpec         `json:"timers"`
		TransactionAuthority bool                         `json:"transaction_authority"`
	}
	if json.Unmarshal(raw, &value) != nil || value.Status != "observed" || len(value.Timers) != 1 || value.Timers[0].Persistent || value.TransactionAuthority {
		t.Fatalf("plan contract %s", raw)
	}
	p.binding, p.plan = value.Binding, value.Plan
}
func (p *paperControlTestFixture) expected() []string {
	return []string{"--release-id", p.binding.ReleaseID, "--context-sha256", p.binding.ContextSHA256, "--program-sha256", p.binding.ProgramSHA256, "--image-digest", p.binding.ImageDigest}
}
func (p *paperControlTestFixture) receipt(t *testing.T) opsruntime.PaperWorkerReceipt {
	t.Helper()
	directive, err := p.plan.Resolve(paperday.ActionPremarketDecision, p.f.at)
	if err != nil {
		t.Fatal(err)
	}
	return opsruntime.PaperWorkerReceipt{ReleaseID: p.binding.ReleaseID, TradingDate: p.f.at.Format(time.DateOnly), Phase: "premarket", ContextSHA256: p.binding.ContextSHA256, ProgramSHA256: p.binding.ProgramSHA256, ImageDigest: p.binding.ImageDigest, InvocationID: strings.Repeat("a", 32), ScheduledAt: directive.DueAt, DeadlineAt: directive.DeadlineAt, StartedAt: p.f.at}
}

func TestPaperControlWorkerCLIIsBoundedAndCanFinishAfterExpiry(t *testing.T) {
	p := newPaperControlTestFixture(t)
	input := p.receipt(t)
	code, raw := p.call(t, "start-worker", input)
	if code != 0 {
		t.Fatalf("start: %s", raw)
	}
	var started struct {
		Claimed bool                          `json:"claimed"`
		Receipt opsruntime.PaperWorkerReceipt `json:"receipt"`
	}
	_ = json.Unmarshal(raw, &started)
	if !started.Claimed || started.Receipt.Status != "running" {
		t.Fatal("worker start not recorded")
	}
	if code, raw = p.call(t, "worker", nil, "--release-id", p.binding.ReleaseID, "--trading-date", input.TradingDate, "--phase", input.Phase); code != 0 {
		t.Fatalf("worker read: %s", raw)
	}
	if code, _ = p.call(t, "worker", nil, "--release-id", p.binding.ReleaseID, "--context-sha256", strings.Repeat("b", 64), "--trading-date", input.TradingDate, "--phase", input.Phase); code == 0 {
		t.Fatal("worker read ignored binding drift")
	}
	duplicate := input
	duplicate.InvocationID = strings.Repeat("b", 32)
	code, raw = p.call(t, "start-worker", duplicate)
	if code != 0 {
		t.Fatalf("duplicate: %s", raw)
	}
	var replay struct {
		Claimed bool `json:"claimed"`
	}
	_ = json.Unmarshal(raw, &replay)
	if replay.Claimed {
		t.Fatal("duplicate launched another worker")
	}
	bad := started.Receipt
	bad.InvocationID = duplicate.InvocationID
	bad.Status = "failed"
	bad.ExitCode = 1
	bad.Reason = "worker_interrupted"
	bad.CompletedAt = p.f.at
	if code, _ = p.call(t, "finish-worker", bad); code == 0 {
		t.Fatal("foreign invocation completed worker")
	}
	p.f.at = p.f.at.Add(49 * time.Hour)
	if code, _ = p.call(t, "start-worker", input); code == 0 {
		t.Fatal("expired Context started work")
	}
	finished := started.Receipt
	finished.Status = "failed"
	finished.ExitCode = 1
	finished.Reason = "worker_interrupted"
	finished.CompletedAt = p.f.at
	if code, raw = p.call(t, "finish-worker", finished); code != 0 {
		t.Fatalf("expired worker could not record terminal fact: %s", raw)
	}
	if code, raw = p.call(t, "finish-worker", finished); code != 0 {
		t.Fatalf("completion not idempotent: %s", raw)
	}
	store, err := opsruntime.OpenReadOnly(context.Background(), p.f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	observed, found, err := store.PaperWorker(context.Background(), input.ReleaseID, input.TradingDate, input.Phase)
	if err != nil || !found || observed.Status != "failed" || observed.InvocationID != input.InvocationID {
		t.Fatalf("%+v %v", observed, err)
	}
}

func TestPaperControlRejectsBindingDriftUnknownFieldsAndLateStart(t *testing.T) {
	p := newPaperControlTestFixture(t)
	input := p.receipt(t)
	for name, mutate := range map[string]func(*opsruntime.PaperWorkerReceipt){"release": func(v *opsruntime.PaperWorkerReceipt) { v.ReleaseID = "foreign" }, "context": func(v *opsruntime.PaperWorkerReceipt) { v.ContextSHA256 = strings.Repeat("c", 64) }, "program": func(v *opsruntime.PaperWorkerReceipt) { v.ProgramSHA256 = strings.Repeat("c", 64) }, "image": func(v *opsruntime.PaperWorkerReceipt) { v.ImageDigest = "other@sha256:" + strings.Repeat("c", 64) }, "deadline": func(v *opsruntime.PaperWorkerReceipt) { v.DeadlineAt = v.DeadlineAt.Add(time.Minute) }, "old_start": func(v *opsruntime.PaperWorkerReceipt) { v.StartedAt = v.StartedAt.Add(-time.Minute) }} {
		t.Run(name, func(t *testing.T) {
			bad := input
			mutate(&bad)
			if code, _ := p.call(t, "start-worker", bad); code == 0 {
				t.Fatal("invalid worker accepted")
			}
		})
	}
	raw, _ := json.Marshal(input)
	raw = append(raw[:len(raw)-1], []byte(`,"unknown":"PRIVATE_SECRET_SENTINEL"}`)...)
	if code, _ := p.call(t, "start-worker", raw); code == 0 {
		t.Fatal("unknown field accepted")
	}
	if code, _ := p.call(t, "start-worker", []byte(strings.Repeat("x", 32*1024+1))); code == 0 {
		t.Fatal("unbounded input accepted")
	}
	p.f.at = input.DeadlineAt
	if code, _ := p.call(t, "start-worker", input); code == 0 {
		t.Fatal("deadline start accepted")
	}
}

func TestPaperControlForeignImageCanOnlyRecordExactInterruptedWorker(t *testing.T) {
	p := newPaperControlTestFixture(t)
	input := p.receipt(t)
	code, raw := p.call(t, "start-worker", input)
	if code != 0 {
		t.Fatal(string(raw))
	}
	var reply struct {
		Receipt opsruntime.PaperWorkerReceipt `json:"receipt"`
	}
	_ = json.Unmarshal(raw, &reply)
	input = reply.Receipt
	input.CompletedAt = p.f.at
	input.Status = "succeeded"
	input.Reason = "decision_accepted"
	t.Setenv("AIQL_IMAGE_DIGEST", "example.invalid/next@sha256:"+strings.Repeat("f", 64))
	if code, _ = p.call(t, "finish-worker", input); code == 0 {
		t.Fatal("new image claimed old worker succeeded")
	}
	input.Status = "failed"
	input.Reason = "worker_interrupted"
	input.ExitCode = 1
	bad := input
	bad.ProgramSHA256 = strings.Repeat("b", 64)
	if code, _ = p.call(t, "finish-worker", bad); code == 0 {
		t.Fatal("new image rebound old worker")
	}
	bad = input
	bad.Reason = "worker_failed"
	if code, _ = p.call(t, "finish-worker", bad); code == 0 {
		t.Fatal("new image replaced historical failure reason")
	}
	if code, raw = p.call(t, "finish-worker", input); code != 0 {
		t.Fatalf("exact interrupted receipt rejected: %s", raw)
	}
}

func TestPaperControlDeferredWakeRequiresExplicitNoAuthorityProof(t *testing.T) {
	p := newPaperControlTestFixture(t)
	wake := opsruntime.DeferredControlWake{Status: "deferred_control", Binding: p.binding, GateNonce: strings.Repeat("d", 32), GateStampNS: p.f.at.UnixNano(), InvocationID: strings.Repeat("e", 32), ObservedAt: p.f.at, LiveEffect: "none"}
	raw, _ := json.Marshal(wake)
	for _, key := range []string{"work_started", "transaction_authority", "live_effect", "binding"} {
		t.Run("missing_"+key, func(t *testing.T) {
			var fields map[string]any
			_ = json.Unmarshal(raw, &fields)
			delete(fields, key)
			if code, _ := p.call(t, "record-deferred-wake", fields); code == 0 {
				t.Fatal("missing proof field accepted")
			}
		})
	}
	var fields map[string]any
	_ = json.Unmarshal(raw, &fields)
	fields["work_started"] = nil
	if code, _ := p.call(t, "record-deferred-wake", fields); code == 0 {
		t.Fatal("null work_started became false")
	}
	fields["work_started"] = false
	fields["unknown"] = "PRIVATE_SECRET_SENTINEL"
	if code, _ := p.call(t, "record-deferred-wake", fields); code == 0 {
		t.Fatal("unknown deferral field accepted")
	}
	_ = json.Unmarshal(raw, &fields)
	delete(fields["binding"].(map[string]any), "context_sha256")
	if code, _ := p.call(t, "record-deferred-wake", fields); code == 0 {
		t.Fatal("incomplete four-part binding accepted")
	}
	if code, raw := p.call(t, "record-deferred-wake", wake); code != 0 {
		t.Fatalf("valid proof: %s", raw)
	}
	// Reading this exact immutable receipt needs no current trading capability.
	_ = os.Remove(p.f.config.SelectionContextPath)
	code, raw := p.call(t, "deferred-wake", nil, "--gate-nonce", wake.GateNonce, "--invocation-id", wake.InvocationID)
	var actual opsruntime.DeferredControlWake
	if code != 0 || json.Unmarshal(raw, &actual) != nil || actual.Binding != wake.Binding || actual.WorkStarted || actual.TransactionAuthority {
		t.Fatalf("read-only receipt %s", raw)
	}
}

func TestPaperControlObserveMissingHostIsUnknownAndReadOnly(t *testing.T) {
	p := newPaperControlTestFixture(t)
	store, err := opsruntime.OpenReadOnly(context.Background(), p.f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	before, _ := store.Recover(context.Background())
	code, raw := p.call(t, "observe-session", nil, "--trading-date", p.f.config.TradingDate)
	var result paperday.PortfolioSessionObservation
	if code != 0 || json.Unmarshal(raw, &result) != nil || result.Outcome != "unknown" || result.FullCycleCompleted {
		t.Fatalf("missing Host invented completion %s", raw)
	}
	stale := paperday.PortfolioHostObservation{CapturedAt: p.f.at.Add(-2 * time.Minute), LiveStopped: true}
	if code, raw = p.call(t, "observe-session", stale, "--trading-date", p.f.config.TradingDate); code != 0 || json.Unmarshal(raw, &result) != nil || result.Outcome != "unknown" {
		t.Fatalf("stale Host: %s", raw)
	}
	after, _ := store.Recover(context.Background())
	if before.EventCount != after.EventCount {
		t.Fatal("read command wrote evidence")
	}
}

func TestPaperControlNightSignalPersistsExactEnvelopeWithoutPublicTrace(t *testing.T) {
	p := newPaperControlTestFixture(t)
	var program agentpaperexecution.PortfolioProgramContext
	raw, _ := os.ReadFile(p.f.config.ProgramContextPath)
	_ = json.Unmarshal(raw, &program)
	strategyPath := filepath.Join(p.f.root, filepath.FromSlash(program.StrategyContexts[0].Path))
	raw, _ = os.ReadFile(strategyPath)
	var strategy agentpaperexecution.PortfolioRuntimeContext
	_ = json.Unmarshal(raw, &strategy)
	strategy.ExecutionSession = multidaypaper.NightSession
	strategy.OvernightStressTWD = 4000
	writeCommandJSON(t, strategyPath, strategy)
	raw, _ = os.ReadFile(strategyPath)
	hash := sha256.Sum256(raw)
	program.StrategyContexts[0].SHA256 = hex.EncodeToString(hash[:])
	writeCommandJSON(t, p.f.config.ProgramContextPath, program)
	p.f.clock(15, 1)
	p.refresh(t)
	envelope := []byte(`{"schema_version":"1","tool":"backtest","command":"signal","status":"ok","error":null,"private":"PRIVATE_SECRET_SENTINEL","data":{"engine_id":"tx-day-price-shock-night-reversal","strategy_id":"fixture","strategy_version":"1.0.0","data_product":"TMF","portfolio_decision":false,"risk_approved":false,"execution_authorized":false,"lifecycle_effect":"none","signal":{"as_of":"2026-10-13","raw_signal":"flat","decision_reason":"reference_warmup_cash","effective_session":"next_exchange_trading_date_night_session_1500_to_0500","execution_contract_rule":"same_explicit_near_contract_if_still_near_and_expiry_safe","future_execution_prices_read":false,"regime_direction_evidence":"Bull","signal_contract_eligible":true,"ohlc_complete":true,"reference_ready":false,"shock_triggered":false,"true_range_filter_passed":true,"regime_applicable_evidence":true}}}`)
	args := append(p.expected(), "--session", "night", "--trading-date", "2026-10-14", "--signal-date", "2026-10-13", "--strategy-id", "fixture", "--strategy-version", "1.0.0")
	if code, raw := p.call(t, "record-night-signal", envelope, args...); code != 0 {
		t.Fatalf("night signal %s", raw)
	}
	store, err := opsruntime.OpenReadOnly(context.Background(), p.f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	// The public observation exposes a hash and fixed classification, not bytes.
	code, out := p.call(t, "observe-session", nil, "--session", "night", "--trading-date", "2026-10-14")
	var observation paperday.PortfolioSessionObservation
	if code != 0 || json.Unmarshal(out, &observation) != nil || observation.Evidence.DecisionReason != "reference_warmup_cash" || observation.Evidence.CashCategory != "data_insufficient_cash" {
		t.Fatalf("%s", out)
	}
	hash = sha256.Sum256(envelope)
	if observation.Evidence.NightSignal == nil || observation.Evidence.NightSignal.EnvelopeSHA256 != hex.EncodeToString(hash[:]) {
		t.Fatal("original envelope hash changed")
	}
	args[3] = strings.Repeat("b", 64)
	if code, _ := p.call(t, "record-night-signal", envelope, args...); code == 0 {
		t.Fatal("stale configuration rebound evidence")
	}
	if p.f.submissions() != 0 {
		t.Fatal("metadata CLI submitted an order")
	}
}

func TestPaperControlNightInputCashNeedsFreshCanonicalFlatProof(t *testing.T) {
	p := newPaperControlTestFixture(t)
	p.f.clock(15, 1)
	p.refresh(t)
	args := append(p.expected(), "--session", "night", "--trading-date", "2026-10-14", "--failure-stage", "night_signal", "--error-code", "tool_failed")
	if code, _ := p.call(t, "record-night-input-cash", nil, args...); code == 0 {
		t.Fatal("missing ledger accepted as cash")
	}
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: p.f.config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	initial := multidaypaper.Ledger{}
	ledger, err := store.RecordPortfolioLedger(context.Background(), opsruntime.PortfolioLedgerUpdate{ReleaseID: p.binding.ReleaseID, CycleID: "agent-paper-20261014", InitialState: &initial, Reason: "initial_reconciliation", SourceSHA256: p.binding.ProgramSHA256, At: p.f.at})
	if err != nil {
		t.Fatal(err)
	}
	if code, _ := p.call(t, "record-night-input-cash", nil, args...); code == 0 {
		t.Fatal("local flatness replaced Broker evidence")
	}
	proof := multidaypaper.AccountSnapshot{SnapshotID: "flat-proof", CapturedAt: p.f.at, VerifiedEquityTWD: 200000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	if _, err = store.RecordPortfolioLedger(context.Background(), opsruntime.PortfolioLedgerUpdate{ReleaseID: p.binding.ReleaseID, CycleID: "agent-paper-20261014", ExpectedRevision: ledger.Revision, Reason: "verified_account_snapshot", SourceSHA256: p.binding.ProgramSHA256, Account: &proof, At: p.f.at}); err != nil {
		t.Fatal(err)
	}
	if code, raw := p.call(t, "record-night-input-cash", nil, args...); code != 0 {
		t.Fatalf("valid flat proof rejected: %s", raw)
	}
	code, raw := p.call(t, "observe-session", nil, "--session", "night", "--trading-date", "2026-10-14")
	var observed paperday.PortfolioSessionObservation
	if code != 0 || json.Unmarshal(raw, &observed) != nil || observed.Evidence.CashCategory != "tool_failure_cash" || observed.Evidence.NightSignal != nil || observed.FullCycleCompleted {
		t.Fatalf("tool failure became a signal: %s", raw)
	}
	p.f.clock(15, 3)
	if code, _ = p.call(t, "record-night-input-cash", nil, args...); code == 0 {
		t.Fatal("stale proof accepted")
	}
	if p.f.submissions() != 0 {
		t.Fatal("cash observation called order capability")
	}
}
