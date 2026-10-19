package main

import (
	"bytes"
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type paperControlFlags struct {
	db, root, program, daily, day, session, phase              string
	nonce, invocation, signalDate, strategyID, strategyVersion string
	failureStage, errorCode                                    string
	expected                                                   papercontract.RuntimeBinding
	input                                                      bool
}

var paperControlImagePattern = regexp.MustCompile(`^[^[:space:]@]+@sha256:[a-f0-9]{64}$`)

type paperControlBinding struct {
	metadata papercontract.RuntimeBinding
	program  agentpaperexecution.PortfolioProgramContext
	plan     paperday.Plan
	planSHA  string
}

func loadPaperControlBinding(f paperControlFlags, now time.Time) (paperControlBinding, error) {
	program, err := agentpaperexecution.LoadActivePortfolioProgramContext(f.program, f.root, os.Getenv("AIQL_IMAGE_DIGEST"), now)
	if err != nil {
		return paperControlBinding{}, err
	}
	daily, contextSHA, err := agentpaper.LoadExecutionContext(f.daily, f.root, program.ExactImageDigest, now)
	if err != nil || !daily.IsDailySelection() || daily.ReleaseID() != program.OperationalReleaseID {
		return paperControlBinding{}, fmt.Errorf("active binding invalid")
	}
	profile, err := paperday.LoadExecutionProfile(f.root, daily)
	if err != nil {
		return paperControlBinding{}, err
	}
	return paperControlBinding{metadata: papercontract.RuntimeBinding{ReleaseID: program.OperationalReleaseID, ContextSHA256: contextSHA, ProgramSHA256: program.SHA256(), ImageDigest: program.ExactImageDigest}, program: program, plan: profile.Plan(), planSHA: profile.PlanSHA256()}, nil
}

func paperControlReadInput(stdin io.Reader, maximum int64, target any) ([]byte, error) {
	if stdin == nil {
		return nil, fmt.Errorf("input required")
	}
	raw, err := io.ReadAll(io.LimitReader(stdin, maximum+1))
	if err != nil || len(raw) == 0 || int64(len(raw)) > maximum {
		return nil, fmt.Errorf("input size invalid")
	}
	if target != nil {
		decoder := json.NewDecoder(bytes.NewReader(raw))
		decoder.DisallowUnknownFields()
		var trailing any
		if decoder.Decode(target) != nil || decoder.Decode(&trailing) != io.EOF {
			return nil, fmt.Errorf("input schema invalid")
		}
	}
	return raw, nil
}

func paperControlStore(ctx context.Context, path string, write bool) (*opsruntime.Store, error) {
	if !write {
		return opsruntime.OpenReadOnly(ctx, path)
	}
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() {
		return nil, fmt.Errorf("existing runtime database required")
	}
	return opsruntime.Open(ctx, opsruntime.OpenConfig{Path: path})
}

func workerRuntimeBinding(v opsruntime.PaperWorkerReceipt) papercontract.RuntimeBinding {
	return papercontract.RuntimeBinding{ReleaseID: v.ReleaseID, ContextSHA256: v.ContextSHA256, ProgramSHA256: v.ProgramSHA256, ImageDigest: v.ImageDigest}
}

func explicitDeferredWakeProof(raw []byte) bool {
	var fields map[string]json.RawMessage
	if json.Unmarshal(raw, &fields) != nil || len(fields) != 9 {
		return false
	}
	for _, key := range []string{"status", "binding", "gate_nonce", "gate_stamp_ns", "invocation_id", "observed_at", "transaction_authority", "work_started", "live_effect"} {
		if _, ok := fields[key]; !ok {
			return false
		}
	}
	if string(bytes.TrimSpace(fields["transaction_authority"])) != "false" || string(bytes.TrimSpace(fields["work_started"])) != "false" {
		return false
	}
	var binding map[string]json.RawMessage
	if json.Unmarshal(fields["binding"], &binding) != nil || len(binding) != 4 {
		return false
	}
	for _, key := range []string{"release_id", "context_sha256", "program_sha256", "image_digest"} {
		if _, ok := binding[key]; !ok {
			return false
		}
	}
	return true
}

func safePaperWorkerReason(value string) bool {
	switch value {
	case "decision_accepted", "worker_failed", "worker_interrupted", "worker_timeout", "worker_cancelled", "capture_failed", "acceptance_failed", "input_unavailable", "chooser_unavailable", "selection_rejected", "deadline", "not_due", "superseded":
		return true
	}
	return false
}

// runPaperControl exposes bounded metadata/observation operations only. It
// imports no Host controller and cannot start systemd, AWS, Risk or Broker work.
func runPaperControl(arguments []string, stdin io.Reader, stdout, stderr io.Writer) int {
	fail := func(code string, exit int) int {
		fmt.Fprintln(stderr, "Paper control failed closed:", code)
		_ = json.NewEncoder(stdout).Encode(map[string]any{"status": "failed", "error_code": code, "transaction_authority": false, "live_effect": "none"})
		return exit
	}
	if len(arguments) == 0 {
		return fail("command_required", 2)
	}
	action := arguments[0]
	allowed := map[string]bool{"plan": true, "worker": true, "start-worker": true, "finish-worker": true, "record-deferred-wake": true, "deferred-wake": true, "record-night-signal": true, "record-night-input-cash": true, "observe-session": true}
	if !allowed[action] {
		return fail("unsupported_command", 2)
	}
	f := paperControlFlags{}
	flags := flag.NewFlagSet("paper-control", flag.ContinueOnError)
	flags.SetOutput(io.Discard)
	flags.StringVar(&f.db, "db", "/var/lib/aiql/runtime.sqlite3", "")
	flags.StringVar(&f.root, "repository-root", "/opt/aiql", "")
	flags.StringVar(&f.program, "task-context", "", "")
	flags.StringVar(&f.daily, "daily-context", "/var/lib/aiql/agent-paper-runtime-context.json", "")
	flags.StringVar(&f.day, "trading-date", "", "")
	flags.StringVar(&f.session, "session", "day", "")
	flags.StringVar(&f.phase, "phase", "", "")
	flags.StringVar(&f.nonce, "gate-nonce", "", "")
	flags.StringVar(&f.invocation, "invocation-id", "", "")
	flags.StringVar(&f.signalDate, "signal-date", "", "")
	flags.StringVar(&f.strategyID, "strategy-id", "", "")
	flags.StringVar(&f.strategyVersion, "strategy-version", "", "")
	flags.StringVar(&f.failureStage, "failure-stage", "", "")
	flags.StringVar(&f.errorCode, "error-code", "", "")
	flags.StringVar(&f.expected.ReleaseID, "release-id", "", "")
	flags.StringVar(&f.expected.ContextSHA256, "context-sha256", "", "")
	flags.StringVar(&f.expected.ProgramSHA256, "program-sha256", "", "")
	flags.StringVar(&f.expected.ImageDigest, "image-digest", "", "")
	flags.BoolVar(&f.input, "input-stdin", false, "")
	environment := flags.String("environment", "paper", "")
	if flags.Parse(arguments[1:]) != nil || flags.NArg() != 0 || *environment != "paper" || f.session != "day" && f.session != "night" || f.phase != "" && f.phase != "premarket" && f.phase != "intraday" {
		return fail("invalid_flags", 2)
	}
	if f.day != "" {
		parsed, err := time.Parse(time.DateOnly, f.day)
		if err != nil || parsed.Format(time.DateOnly) != f.day {
			return fail("invalid_trading_date", 2)
		}
	}
	ctx := context.Background()
	now := runtimeNow().In(paperday.Taipei())
	if now.IsZero() {
		return fail("clock_unavailable", 1)
	}
	// Read a specific immutable deferral without requiring a current Context.
	if action == "deferred-wake" {
		store, err := paperControlStore(ctx, f.db, false)
		if err != nil {
			return fail("database_unavailable", 1)
		}
		defer store.Close()
		value, found, err := store.DeferredControlWake(ctx, f.nonce, f.invocation)
		if err != nil {
			return fail("deferred_wake_invalid", 1)
		}
		if !found {
			return encode(stdout, stderr, map[string]any{"status": "not_observed", "found": false, "transaction_authority": false, "live_effect": "none"})
		}
		return encode(stdout, stderr, value)
	}
	// Finishing records an already-started worker's terminal fact, even when
	// its lease has expired. The stored binding/invocation remain mandatory.
	if action == "finish-worker" {
		if !f.input {
			return fail("input_required", 2)
		}
		var input opsruntime.PaperWorkerReceipt
		if _, err := paperControlReadInput(stdin, 32*1024, &input); err != nil {
			return fail("invalid_input", 2)
		}
		image := os.Getenv("AIQL_IMAGE_DIGEST")
		interruptedOldImage := paperControlImagePattern.MatchString(image) && input.Status == "failed" && input.Reason == "worker_interrupted" && input.ExitCode > 0
		if !safePaperWorkerReason(input.Reason) || input.ImageDigest != image && !interruptedOldImage || input.CompletedAt.After(now.Add(2*time.Second)) || f.day != "" && f.day != input.TradingDate || f.phase != "" && f.phase != input.Phase || f.invocation != "" && f.invocation != input.InvocationID {
			return fail("worker_completion_binding_invalid", 1)
		}
		if f.expected != (papercontract.RuntimeBinding{}) && f.expected != workerRuntimeBinding(input) {
			return fail("binding_mismatch", 1)
		}
		store, err := paperControlStore(ctx, f.db, true)
		if err != nil {
			return fail("database_unavailable", 1)
		}
		defer store.Close()
		started, found, err := store.PaperWorker(ctx, input.ReleaseID, input.TradingDate, input.Phase)
		if err != nil || !found || workerRuntimeBinding(started) != workerRuntimeBinding(input) || started.InvocationID != input.InvocationID || !started.StartedAt.Equal(input.StartedAt) {
			return fail("worker_start_receipt_required", 1)
		}
		if err = store.FinishPaperWorker(ctx, input); err != nil {
			return fail("worker_completion_rejected", 1)
		}
		return encode(stdout, stderr, map[string]any{"status": "recorded", "transaction_authority": false, "live_effect": "none"})
	}
	bound, err := loadPaperControlBinding(f, now)
	if err != nil {
		return fail("active_binding_invalid", 1)
	}
	if action == "worker" {
		if f.expected.ReleaseID != "" && f.expected.ReleaseID != bound.metadata.ReleaseID || f.expected.ContextSHA256 != "" && f.expected.ContextSHA256 != bound.metadata.ContextSHA256 || f.expected.ProgramSHA256 != "" && f.expected.ProgramSHA256 != bound.metadata.ProgramSHA256 || f.expected.ImageDigest != "" && f.expected.ImageDigest != bound.metadata.ImageDigest {
			return fail("binding_mismatch", 1)
		}
	} else if f.expected != (papercontract.RuntimeBinding{}) && f.expected != bound.metadata {
		return fail("binding_mismatch", 1)
	}
	if action == "plan" {
		calendar, err := tradingcalendar.Load(filepath.Join(f.root, "rules", "calendars", "taifex-"+paperday.PortfolioCalendarDate(now).Format("2006")+".json"))
		if err != nil {
			return fail("calendar_unavailable", 1)
		}
		work, err := bound.plan.PortfolioWork(calendar, now)
		if err != nil {
			return fail("plan_unavailable", 1)
		}
		timers, err := bound.plan.PortfolioTimers()
		if err != nil {
			return fail("plan_unavailable", 1)
		}
		return encode(stdout, stderr, map[string]any{"status": "observed", "binding": bound.metadata, "plan": bound.plan, "plan_sha256": bound.planSHA, "work": work, "timers": timers, "observed_at": now, "transaction_authority": false, "live_effect": "none"})
	}
	write := action != "worker" && action != "observe-session"
	store, err := paperControlStore(ctx, f.db, write)
	if err != nil {
		return fail("database_unavailable", 1)
	}
	defer store.Close()
	switch action {
	case "worker":
		value, found, err := store.PaperWorker(ctx, bound.metadata.ReleaseID, f.day, f.phase)
		if err != nil {
			return fail("worker_receipt_invalid", 1)
		}
		if found && workerRuntimeBinding(value) != bound.metadata {
			return fail("binding_mismatch", 1)
		}
		return encode(stdout, stderr, map[string]any{"status": "observed", "found": found, "receipt": value, "transaction_authority": false, "live_effect": "none"})
	case "start-worker":
		if !f.input {
			return fail("input_required", 2)
		}
		var input opsruntime.PaperWorkerReceipt
		if _, err = paperControlReadInput(stdin, 32*1024, &input); err != nil {
			return fail("invalid_input", 2)
		}
		if workerRuntimeBinding(input) != bound.metadata || input.TradingDate != now.Format(time.DateOnly) || input.StartedAt.After(now.Add(2*time.Second)) || now.Sub(input.StartedAt) > 30*time.Second || f.day != "" && f.day != input.TradingDate || f.phase != "" && f.phase != input.Phase || f.invocation != "" && f.invocation != input.InvocationID {
			return fail("worker_start_binding_invalid", 1)
		}
		action := paperday.ActionPremarketDecision
		if input.Phase == "intraday" {
			action = paperday.ActionIntradayDecision
		} else if input.Phase != "premarket" {
			return fail("worker_phase_invalid", 2)
		}
		directive, err := bound.plan.Resolve(action, now)
		if err != nil || !input.ScheduledAt.Equal(directive.DueAt) || !input.DeadlineAt.Equal(directive.DeadlineAt) {
			return fail("worker_not_due", 1)
		}
		claimed, err := store.StartPaperWorker(ctx, input)
		if err != nil {
			return fail("worker_start_rejected", 1)
		}
		receipt, found, err := store.PaperWorker(ctx, input.ReleaseID, input.TradingDate, input.Phase)
		if err != nil || !found {
			return fail("worker_receipt_unavailable", 1)
		}
		return encode(stdout, stderr, map[string]any{"status": "observed", "claimed": claimed, "receipt": receipt, "transaction_authority": false, "live_effect": "none"})
	case "record-deferred-wake":
		if !f.input {
			return fail("input_required", 2)
		}
		var input opsruntime.DeferredControlWake
		raw, readErr := paperControlReadInput(stdin, 8*1024, &input)
		if readErr != nil || !explicitDeferredWakeProof(raw) {
			return fail("invalid_input", 2)
		}
		if input.Binding != bound.metadata || input.ObservedAt.After(now.Add(2*time.Second)) || now.Sub(input.ObservedAt) > 30*time.Second || f.nonce != "" && f.nonce != input.GateNonce || f.invocation != "" && f.invocation != input.InvocationID {
			return fail("deferred_wake_binding_invalid", 1)
		}
		if err = store.RecordDeferredControlWake(ctx, input); err != nil {
			return fail("deferred_wake_rejected", 1)
		}
		return encode(stdout, stderr, input)
	case "record-night-signal", "record-night-input-cash":
		if f.session != "night" || f.expected != bound.metadata {
			return fail("night_binding_required", 1)
		}
		calendar, err := tradingcalendar.Load(filepath.Join(f.root, "rules", "calendars", "taifex-"+now.Format("2006")+".json"))
		if err != nil {
			return fail("calendar_unavailable", 1)
		}
		day, err := calendar.ExchangeTradingDateAt(now, "night")
		if err != nil || f.day != day.Format(time.DateOnly) {
			return fail("night_session_invalid", 1)
		}
		if action == "record-night-input-cash" {
			ledger, found, err := store.PortfolioLedger(ctx)
			if err != nil || !found || ledger.Pending != nil || len(ledger.State.Positions) != 0 {
				return fail("flat_ledger_required", 1)
			}
			if err = store.RecordPortfolioNightInputCash(ctx, opsruntime.PortfolioNightInputCash{TradingDate: f.day, ReleaseID: bound.metadata.ReleaseID, ProgramSHA256: bound.metadata.ProgramSHA256, LedgerRevision: ledger.Revision, FailureStage: f.failureStage, ErrorCode: f.errorCode, ObservedAt: now}); err != nil {
				return fail("input_cash_proof_rejected", 1)
			}
			return encode(stdout, stderr, map[string]any{"status": "recorded", "cash_category": "tool_failure_cash", "transaction_authority": false, "live_effect": "none"})
		}
		window, err := calendar.Window(day, "night")
		if err != nil || f.signalDate != window.OpenAt.Format(time.DateOnly) {
			return fail("signal_date_invalid", 1)
		}
		strategy, found := bound.program.Strategy(f.strategyID, f.strategyVersion)
		if !found || string(strategy.ExecutionSession) != "night" {
			return fail("night_strategy_invalid", 1)
		}
		if !f.input {
			return fail("input_required", 2)
		}
		raw, err := paperControlReadInput(stdin, 256*1024, nil)
		if err != nil {
			return fail("invalid_input", 2)
		}
		evidence, err := agentpaper.NewNightSignalEvidence(raw, agentpaper.NightSignalBinding{StrategyID: f.strategyID, StrategyVersion: f.strategyVersion, SignalDate: f.signalDate})
		if err != nil {
			return fail("night_signal_invalid", 1)
		}
		summary, err := evidence.Observation(agentpaper.NightSignalBinding{StrategyID: f.strategyID, StrategyVersion: f.strategyVersion, SignalDate: f.signalDate})
		if err != nil {
			return fail("night_signal_invalid", 1)
		}
		value := opsruntime.PortfolioNightSignalObservation{TradingDate: f.day, SignalDate: f.signalDate, ReleaseID: bound.metadata.ReleaseID, ProgramSHA256: bound.metadata.ProgramSHA256, StrategyID: f.strategyID, StrategyVersion: f.strategyVersion, RawSignal: summary.RawSignal, SourceSHA256: evidence.EnvelopeSHA256, ObservedAt: now}
		if err = store.RecordPortfolioNightSignalEvidence(ctx, value, evidence); err != nil {
			return fail("night_evidence_rejected", 1)
		}
		return encode(stdout, stderr, map[string]any{"status": "recorded", "signal": summary, "transaction_authority": false, "live_effect": "none"})
	case "observe-session":
		var host *paperday.PortfolioHostObservation
		if f.input {
			var value paperday.PortfolioHostObservation
			if _, err = paperControlReadInput(stdin, 32*1024, &value); err != nil {
				return fail("invalid_host_snapshot", 2)
			}
			host = &value
		}
		if f.day == "" {
			return fail("trading_date_required", 2)
		}
		calendar, err := tradingcalendar.Load(filepath.Join(f.root, "rules", "calendars", "taifex-"+f.day[:4]+".json"))
		if err != nil {
			return fail("calendar_unavailable", 1)
		}
		evidence, err := store.ObservePortfolioSession(ctx, opsruntime.PortfolioSessionQuery{TradingDate: f.day, Session: f.session, Now: now, Calendar: calendar, Binding: opsruntime.PortfolioReviewBinding{ReleaseID: bound.metadata.ReleaseID, ProgramSHA256: bound.metadata.ProgramSHA256, Strategies: bound.program.StrategyKeys()}})
		if err != nil {
			return fail("session_observation_unavailable", 1)
		}
		return encode(stdout, stderr, paperday.ObservePortfolioSession(now, evidence, host))
	}
	return fail("unsupported_command", 2)
}
