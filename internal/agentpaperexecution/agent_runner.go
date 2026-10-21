package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type AgentSessionConfig struct {
	RepositoryRoot         string
	WorkspaceRoot          string
	DBPath                 string
	TaskContextPath        string
	PremarketDecision      string
	PremarketInputSnapshot string
	IntradayDecision       string
	IntradayInputSnapshot  string
	RunningImageDigest     string
	FailureTriggered       bool
	newSafetyBroker        func(ShioajiBrokerConfig) (agentSafetyBroker, error)
	TradingDates           []string
	Now                    func() time.Time
	OperationLog           operationlog.Recorder
	OperationMode          string
	Replay                 bool
}

type agentSafetyBroker interface {
	Broker
	Cleanup() error
}

type AgentSessionResult struct {
	Session    agentpaper.SessionResult `json:"session"`
	Progress   agentpaper.Progress      `json:"progress"`
	Simulation bool                     `json:"simulation"`
	LiveEffect string                   `json:"live_effect"`
}

type AgentEODSafetyResult struct {
	ExecutionCleanupReady bool   `json:"execution_cleanup_ready"`
	TradingDate           string `json:"trading_date"`
	WasOpen               bool   `json:"was_open"`
	Flattened             bool   `json:"flattened"`
	Reconciled            bool   `json:"reconciled"`
	Simulation            bool   `json:"simulation"`
	LiveEffect            string `json:"live_effect"`
}

// sessionEntryGuard is the session's evidence gate. The entry is the session's
// only path that adds risk, so it is refused while the canonical evidence
// chain is recorded invalid or fails verification; the reduce-only paths
// (close, Safety, Snapshot, Reconcile) never consult it.
func sessionEntryGuard(dbPath string) func(context.Context) error {
	return func(ctx context.Context) error { return opsruntime.RequireVerifiedEvidence(ctx, dbPath) }
}

func RunAgentSession(ctx context.Context, config AgentSessionConfig) (AgentSessionResult, error) {
	if config.RepositoryRoot == "" || config.WorkspaceRoot == "" || config.DBPath == "" || config.TaskContextPath == "" || config.PremarketDecision == "" || config.PremarketInputSnapshot == "" || config.IntradayDecision == "" || config.IntradayInputSnapshot == "" {
		return AgentSessionResult{}, ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	now := config.Now().In(agentTaipei())
	contextValue, contextSHA, err := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil {
		return AgentSessionResult{}, fmt.Errorf("active Agent Paper context required")
	}
	profile, err := paperday.LoadExecutionProfile(config.RepositoryRoot, contextValue)
	if err != nil {
		return AgentSessionResult{}, err
	}
	plan := profile.Plan()
	if _, err = plan.Resolve(paperday.ActionSession, now); err != nil {
		return AgentSessionResult{}, err
	}
	premarket, premarketSHA, err := agentpaper.LoadDecisionWithSHA(config.PremarketDecision)
	if err != nil || contextValue.ValidateDecision(config.RepositoryRoot, contextSHA, premarket, now) != nil || premarket.Phase != agentpaper.PhasePremarket {
		return AgentSessionResult{}, fmt.Errorf("valid premarket Agent decision required")
	}
	if err = validateRuntimeDecisionInput(config.RepositoryRoot, config.PremarketInputSnapshot, config.RunningImageDigest, "", contextValue, contextSHA, premarket); err != nil {
		return AgentSessionResult{}, fmt.Errorf("valid premarket Agent input binding required")
	}
	contextValue, err = contextValue.ForDecision(premarket)
	if err != nil {
		return AgentSessionResult{}, err
	}
	var calendar *tradingcalendar.Calendar
	if profile.ExecutionSession() == "night" {
		loaded, calendarErr := tradingcalendar.Load(filepath.Join(config.RepositoryRoot, "rules", "calendars", "taifex-"+premarket.TradingDate[0:4]+".json"))
		if calendarErr != nil {
			return AgentSessionResult{}, calendarErr
		}
		calendar = &loaded
	}
	schedule, err := profile.SessionSchedule(premarket.TradingDate, calendar)
	if err != nil {
		return AgentSessionResult{}, err
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return AgentSessionResult{}, err
	}
	defer store.Close()
	if contextValue.IsDailySelection() {
		accepted, found, readErr := store.AcceptedDailyDecision(ctx, premarket.TradingDate, premarket.Phase)
		decisionDigest, inputDigest := sha256.Sum256(accepted.DecisionBytes), sha256.Sum256(accepted.InputBytes)
		if readErr != nil || !found || hex.EncodeToString(decisionDigest[:]) != premarketSHA || hex.EncodeToString(inputDigest[:]) != premarket.Binding.InputSnapshotSHA256 {
			return AgentSessionResult{}, fmt.Errorf("canonical daily decision is required before opening the execution path")
		}
	}
	operationalCycle, err := store.OpenAgentPaperCycle(ctx, opsruntime.CycleInput{ReleaseID: contextValue.ReleaseID(), TradingDate: premarket.TradingDate, At: now})
	if err != nil {
		return AgentSessionResult{}, err
	}
	claim, err := store.Claim(ctx, opsruntime.ClaimInput{CycleID: operationalCycle.CycleID, ScheduleID: plan.Schedules.RuntimeID, Claimant: "aws-systemd", Attempt: 1, ScheduledAt: plan.Phases.Session.StartAt.On(now, agentTaipei()), At: now, Lease: 15 * time.Minute})
	if err != nil {
		return AgentSessionResult{}, err
	}
	journal := &agentRuntimeJournal{store: store, releaseID: contextValue.ReleaseID(), cycleID: premarket.CycleID, contextSHA: contextSHA}
	if err = journal.Record(ctx, "premarket_decision_accepted", map[string]any{"action": premarket.Action, "strategy_id": premarket.Strategy.ID, "strategy_version": premarket.Strategy.Version, "context_sha256": contextSHA}, now); err != nil {
		return AgentSessionResult{}, err
	}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: premarket.CycleID, TaskID: contextValue.TaskID(), Now: config.Now})
	if err != nil {
		return AgentSessionResult{}, err
	}
	entryGuard := sessionEntryGuard(config.DBPath)
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: premarket.CycleID, TaskID: contextValue.TaskID(), Broker: broker, Journal: journal, OpeningObservationAt: plan.Phases.Session.OpeningObservationAt.On(now, agentTaipei()), TradingDate: premarket.TradingDate, OperationLog: config.OperationLog, OperationMode: config.OperationMode, Replay: config.Replay, Now: config.Now, MaximumPlannedLossTWD: contextValue.MaximumPlannedLossTWD(), RoundTripCostsTWD: contextValue.RoundTripCostsTWD(), EligibleStrategyStage: contextValue.StrategyStage(), OpeningGapFilter: contextValue.OpeningGapFilter(), EntryGuard: entryGuard})
	if err != nil {
		return AgentSessionResult{}, err
	}
	review := fileReview{path: config.IntradayDecision, inputPath: config.IntradayInputSnapshot, premarketPath: config.PremarketDecision, runningImageDigest: config.RunningImageDigest, repositoryRoot: config.RepositoryRoot, runtimeContext: contextValue, contextSHA: contextSHA, now: config.Now}
	clock := &leaseClock{store: store, cycleID: operationalCycle.CycleID, scheduleID: plan.Schedules.RuntimeID, token: claim.Token, attempt: 1, now: config.Now}
	session, err := agentpaper.NewSession(agentpaper.SessionDependencies{Executor: executor, Review: review, Clock: clock, Observer: journal})
	if err != nil {
		return AgentSessionResult{}, err
	}
	openAt, reviewAt, closeAt := schedule.OpenAt, schedule.ReviewAt, schedule.CloseAt
	pollInterval := time.Duration(plan.Phases.Session.ProtectiveStopPollSeconds) * time.Second
	recordAgentSessionSchedule(config, premarket, openAt, reviewAt, closeAt, now)
	sessionResult, runErr := session.Run(ctx, agentpaper.SessionRequest{Premarket: premarket, OpenAt: openAt, ReviewAt: reviewAt, CloseAt: closeAt, PollInterval: pollInterval, IntradayAdviceOnly: plan.Phases.IntradayDecision.AdviceOnly, ExecutionSession: schedule.Session, Calendar: calendar})
	day := agentpaper.DayResult{TradingDate: sessionResult.TradingDate, IntradayRechecked: sessionResult.IntradayRechecked, EndOfDayFlat: sessionResult.EndOfDayFlat, Reconciled: sessionResult.Reconciled, FillCount: sessionResult.FillCount}
	if sessionResult.EndOfDayFlat && sessionResult.Reconciled {
		if archiveErr := broker.ArchiveExecutionEvidence(ctx, journal); archiveErr != nil && runErr == nil {
			runErr = archiveErr
		}
		if recordErr := store.RecordAgentPaperDayResult(ctx, opsruntime.AgentPaperDayResultInput{ReleaseID: contextValue.ReleaseID(), CycleID: premarket.CycleID, Result: day, At: config.Now()}); recordErr != nil && runErr == nil {
			runErr = recordErr
		}
	}
	results, progressErr := store.AgentPaperDayResults(ctx, contextValue.ReleaseID())
	if progressErr != nil && runErr == nil {
		runErr = progressErr
	}
	progress := agentpaper.EvaluateProgress(config.TradingDates, results)
	outcome := "completed"
	transactionState := "flat_reconciled"
	governanceState := "completed"
	if runErr != nil {
		outcome, transactionState, governanceState = "failed_closed", "unsafe_or_unknown", "failed_closed"
	}
	if _, terminalErr := store.Terminal(ctx, opsruntime.TerminalInput{CycleID: operationalCycle.CycleID, ScheduleID: plan.Schedules.RuntimeID, Attempt: 1, Token: claim.Token, Outcome: outcome, TransactionState: transactionState, GovernanceState: governanceState, At: config.Now()}); terminalErr != nil && runErr == nil {
		runErr = terminalErr
	}
	// Shared execution files remain available to concurrent independent safety.
	// The Host owns final cleanup after durable safety evidence and stopped services.
	return AgentSessionResult{Session: sessionResult, Progress: progress, Simulation: true, LiveEffect: "none"}, runErr
}

func recordAgentSessionSchedule(config AgentSessionConfig, decision agentpaper.Decision, openAt, reviewAt, closeAt, at time.Time) {
	recorder := config.OperationLog
	if recorder == nil {
		recorder = operationlog.Noop()
	}
	mode := config.OperationMode
	if mode == "" {
		mode = "paper"
	}
	recorder.Record(operationlog.Event{
		Mode: mode, TradingDate: decision.TradingDate, CycleID: decision.CycleID,
		Component: "runtime", Stage: "runtime.session_schedule", Status: "succeeded",
		OccurredAt: at, Replay: config.Replay,
		Details: map[string]any{
			"entry_window_at":          openAt.Format(time.RFC3339),
			"intraday_review_at":       reviewAt.Format(time.RFC3339),
			"eod_flat_at":              closeAt.Format(time.RFC3339),
			"strategy_id":              decision.Strategy.ID,
			"strategy_version":         decision.Strategy.Version,
			"maximum_contracts":        decision.Limits.MaximumContracts,
			"maximum_planned_loss_twd": decision.Limits.MaximumPlannedLossTWD,
		},
	})
}

// A position found by failure safety while no Context is valid belongs to no
// strategy the Runtime can name; the close adopts it under this explicit
// identity so the evidence says what happened. The adoption is close-only and
// stays inside the installed daily plan's one-contract and TWD 4,000 limits.
const (
	contextUnavailableStrategyID      = "context-unavailable-risk-reducing-close"
	contextUnavailableStrategyVersion = "0.0.0"
	contextUnavailableStrategyStage   = "paper"
	contextUnavailableTaskID          = "context-unavailable-risk-reducing-close"
)

// performBoundAgentEODSafetyActions uses a valid Context for identity when
// available, and Broker-verified execution ownership for risk reduction.
// Missing Context never grants entry; safety actions precede SQLite work.
// Failure safety may instead use the installed daily plan's limits and the
// context-unavailable identity above to close an externally verified stale
// position after recovery has removed that Context; this fallback cannot open
// exposure.
func performBoundAgentEODSafetyActions(ctx context.Context, config AgentSessionConfig, cycleID string, now time.Time, result *AgentEODSafetyResult, journal Journal) error {
	contextValue, _, contextErr := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	taskID := contextUnavailableTaskID
	if contextErr == nil {
		taskID = contextValue.TaskID()
	}
	newBroker := config.newSafetyBroker
	if newBroker == nil {
		newBroker = func(brokerConfig ShioajiBrokerConfig) (agentSafetyBroker, error) {
			return NewShioajiBroker(brokerConfig)
		}
	}
	broker, err := newBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: cycleID, TaskID: taskID, Now: config.Now, RiskReducingOnly: true})
	if err != nil {
		return err
	}
	defer broker.Cleanup()
	if binding, ok := broker.(interface{ BindExecutionOwner(context.Context) error }); ok {
		if err := binding.BindExecutionOwner(ctx); err != nil {
			return err
		}
	}
	if owner, ok := broker.(interface{ ExecutionTaskID() string }); ok {
		taskID = owner.ExecutionTaskID()
	}
	if contextErr == nil && contextValue.IsDailySelection() {
		contextValue, err = contextValue.ForExecutionOwner(taskID)
		if err != nil {
			return err
		}
	}
	if contextErr != nil {
		if !config.FailureTriggered {
			return contextErr
		}
		plan, _, planErr := paperday.LoadDaily(config.RepositoryRoot)
		if planErr != nil {
			return errors.Join(contextErr, planErr)
		}
		// The daily schedule window cannot prevent emergency risk reduction.
		// Broker identity, verified positions, and Close-only execution still apply.
		return performAgentEODSafetyWithBroker(ctx, config, broker, plan, plan.Limits.MaximumPlannedLossTWD, cycleID, taskID, contextUnavailableStrategyID, contextUnavailableStrategyVersion, contextUnavailableStrategyStage, now, result, journal)
	}
	profile, err := paperday.LoadExecutionProfile(config.RepositoryRoot, contextValue)
	if err != nil {
		return err
	}
	plan := profile.Plan()
	if !config.FailureTriggered {
		if _, err = plan.Resolve(paperday.ActionEODSafety, now); err != nil {
			return err
		}
	}
	return performAgentEODSafetyWithBroker(ctx, config, broker, plan, contextValue.MaximumPlannedLossTWD(), cycleID, taskID, contextValue.StrategyID(), contextValue.StrategyVersion(), contextValue.StrategyStage(), now, result, journal)
}

// RunAgentEODSafety is an independent risk-reducing fallback. It never opens
// exposure. Broker cancellation, flattening, and reconciliation intentionally
// happen before governance and SQLite evidence so those dependencies cannot
// delay the safety action.
func RunAgentEODSafety(ctx context.Context, config AgentSessionConfig) (AgentEODSafetyResult, error) {
	if config.RepositoryRoot == "" || config.WorkspaceRoot == "" {
		return AgentEODSafetyResult{}, ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	now := config.Now().In(agentTaipei())
	tradingDate := now.Format(time.DateOnly)
	cycleID := "agent-paper-" + now.Format("20060102")
	result := AgentEODSafetyResult{TradingDate: tradingDate, Simulation: true, LiveEffect: "none"}
	journal := &deferredAgentJournal{}
	safetyErr := performBoundAgentEODSafetyActions(ctx, config, cycleID, now, &result, journal)
	contextValue, _, contextErr := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	var plan paperday.Plan
	var planErr error
	if contextErr == nil {
		profile, profileErr := paperday.LoadExecutionProfile(config.RepositoryRoot, contextValue)
		planErr = profileErr
		plan = profile.Plan()
	}
	if planErr != nil || contextErr != nil {
		return result, agentEODSafetyError(safetyErr, errors.Join(planErr, contextErr))
	}
	evidenceErr := recordAgentEODSafetyEvidence(context.WithoutCancel(ctx), config, plan, cycleID, contextValue.TaskID(), now, &result, journal, safetyErr)
	return result, agentEODSafetyError(safetyErr, evidenceErr)
}

func agentEODSafetyError(safetyErr, evidenceErr error) error {
	return errors.Join(safetyErr, evidenceErr)
}

func performAgentEODSafetyActions(ctx context.Context, config AgentSessionConfig, plan paperday.Plan, cycleID, taskID, strategyID, strategyVersion, strategyStage string, now time.Time, result *AgentEODSafetyResult, journal Journal) error {
	newBroker := config.newSafetyBroker
	if newBroker == nil {
		newBroker = func(brokerConfig ShioajiBrokerConfig) (agentSafetyBroker, error) {
			return NewShioajiBroker(brokerConfig)
		}
	}
	broker, err := newBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: cycleID, TaskID: taskID, Now: config.Now, RiskReducingOnly: true})
	if err != nil {
		return err
	}
	defer broker.Cleanup()
	return performAgentEODSafetyWithBroker(ctx, config, broker, plan, plan.Limits.MaximumPlannedLossTWD, cycleID, taskID, strategyID, strategyVersion, strategyStage, now, result, journal)
}

func performAgentEODSafetyWithBroker(ctx context.Context, config AgentSessionConfig, broker agentSafetyBroker, plan paperday.Plan, maximumPlannedLossTWD float64, cycleID, taskID, strategyID, strategyVersion, strategyStage string, now time.Time, result *AgentEODSafetyResult, journal Journal) error {
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: cycleID, TaskID: taskID, Broker: broker, Journal: journal, TradingDate: result.TradingDate, OperationLog: config.OperationLog, OperationMode: config.OperationMode, Replay: config.Replay, Now: config.Now, MaximumPlannedLossTWD: maximumPlannedLossTWD, EligibleStrategyStage: strategyStage})
	if err != nil {
		return err
	}
	if err = executor.RecoverPendingForRiskReduction(ctx); err != nil {
		return err
	}
	position, err := broker.Snapshot(ctx, cycleID)
	if err != nil {
		return errors.Join(ErrBrokerStateUnknown, err)
	}
	// The external snapshot is captured after the safety invocation starts, so
	// validate it against a fresh clock reading rather than the earlier cycle
	// timestamp. Otherwise every normal network response appears to come from
	// the future and the safety path fails closed incorrectly.
	if !validSnapshot(position, config.Now().In(agentTaipei())) {
		return ErrBrokerStateUnknown
	}
	result.WasOpen = position.Position != 0
	if result.WasOpen {
		side := agentpaper.SideBuy
		if position.Position < 0 {
			side = agentpaper.SideSell
		}
		current := agentpaper.Decision{
			CycleID: cycleID, TradingDate: result.TradingDate, Action: agentpaper.ActionEnter, Side: side,
			Strategy: agentpaper.StrategyBinding{ID: strategyID, Version: strategyVersion, Stage: strategyStage},
			Limits:   agentpaper.Limits{MaximumContracts: plan.Limits.MaximumTotalContracts, MaximumPlannedLossTWD: maximumPlannedLossTWD}, Simulation: true, LiveEffect: "none",
		}
		if err = executor.AdoptForRiskReducingClose(ctx, current); err != nil {
			return err
		}
		if _, err = executor.Close(context.WithoutCancel(ctx), "end_of_day_safety"); err != nil {
			return err
		}
		result.Flattened = true
	}
	result.Reconciled, err = executor.Reconcile(context.WithoutCancel(ctx))
	if err != nil {
		return errors.Join(ErrFinalPositionNotFlat, err)
	}
	if !result.Reconciled {
		return ErrFinalPositionNotFlat
	}
	if recordErr := journal.Record(context.WithoutCancel(ctx), "agent_end_of_day_safety_completed", map[string]any{"was_open": result.WasOpen, "flattened": result.Flattened, "reconciled": result.Reconciled}, now); recordErr != nil {
		return recordErr
	}
	if archive, ok := broker.(interface {
		ArchiveExecutionEvidence(context.Context, Journal) error
	}); ok {
		if err := archive.ArchiveExecutionEvidence(context.WithoutCancel(ctx), journal); err != nil {
			return err
		}
	}
	return nil
}

func recordAgentEODSafetyEvidence(ctx context.Context, config AgentSessionConfig, plan paperday.Plan, cycleID, taskID string, now time.Time, result *AgentEODSafetyResult, journal *deferredAgentJournal, safetyErr error) error {
	contextValue, contextSHA, err := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil || contextValue.TaskID() != taskID {
		return fmt.Errorf("active Agent Paper context required after safety attempt")
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return err
	}
	defer store.Close()
	operationalCycle, err := store.OpenAgentPaperCycle(ctx, opsruntime.CycleInput{ReleaseID: contextValue.ReleaseID(), TradingDate: result.TradingDate, At: now})
	if err != nil {
		return err
	}
	safetyScheduleID := plan.Schedules.EndOfDaySafetyID
	claimant := "aws-systemd-eod-safety"
	if config.FailureTriggered {
		safetyScheduleID = plan.Schedules.FailureSafetyID
		claimant = "aws-systemd-failure-safety"
	}
	scheduledAt := plan.Phases.Close.IndependentSafetyAt.On(now, agentTaipei())
	if now.Before(scheduledAt) {
		scheduledAt = now
	}
	durableJournal := &agentRuntimeJournal{store: store, releaseID: contextValue.ReleaseID(), cycleID: cycleID, contextSHA: contextSHA}
	journalErr := journal.Flush(ctx, durableJournal)
	claim, claimErr := store.Claim(ctx, opsruntime.ClaimInput{
		CycleID: operationalCycle.CycleID, ScheduleID: safetyScheduleID, Claimant: claimant, Attempt: 1,
		ScheduledAt: scheduledAt, At: now, Lease: 15 * time.Minute,
	})
	if claimErr != nil {
		status, statusErr := store.ScheduleStatus(ctx, opsruntime.ScheduleStatusInput{CycleID: operationalCycle.CycleID, ScheduleID: safetyScheduleID, At: now})
		if statusErr == nil && status.State == "terminal" {
			var mainErr error
			if config.FailureTriggered {
				mainErr = terminalMissingAgentPaperRuntime(ctx, store, plan, operationalCycle, *result, safetyErr != nil, now)
			}
			primary, primaryErr := store.ScheduleStatus(ctx, opsruntime.ScheduleStatusInput{CycleID: operationalCycle.CycleID, ScheduleID: plan.Schedules.RuntimeID, At: now})
			result.ExecutionCleanupReady = primaryErr == nil && (primary.State == "terminal" || primary.State == "missing") && safetyErr == nil && journalErr == nil && mainErr == nil && result.Reconciled
			return errors.Join(journalErr, mainErr, primaryErr)
		}
		return errors.Join(journalErr, claimErr)
	}
	outcome := "safe_cash"
	transactionState := "safe_cash"
	governanceState := "completed"
	if safetyErr != nil {
		outcome, transactionState, governanceState = "failed_closed", "unsafe_or_unknown", "failed_closed"
	} else if result.WasOpen {
		outcome = "flat_reconciled"
		transactionState = "flat_reconciled"
	}
	_, terminalErr := store.Terminal(ctx, opsruntime.TerminalInput{
		CycleID: operationalCycle.CycleID, ScheduleID: safetyScheduleID, Attempt: 1, Token: claim.Token,
		Outcome: outcome, TransactionState: transactionState, GovernanceState: governanceState, At: now,
	})
	var mainTerminalErr error
	if config.FailureTriggered {
		mainTerminalErr = terminalMissingAgentPaperRuntime(ctx, store, plan, operationalCycle, *result, safetyErr != nil, now)
	}
	primary, primaryErr := store.ScheduleStatus(ctx, opsruntime.ScheduleStatusInput{CycleID: operationalCycle.CycleID, ScheduleID: plan.Schedules.RuntimeID, At: now})
	result.ExecutionCleanupReady = primaryErr == nil && (primary.State == "terminal" || primary.State == "missing") && safetyErr == nil && journalErr == nil && terminalErr == nil && mainTerminalErr == nil && result.Reconciled
	return errors.Join(journalErr, terminalErr, mainTerminalErr)
}

func terminalMissingAgentPaperRuntime(ctx context.Context, store *opsruntime.Store, plan paperday.Plan, cycle opsruntime.Cycle, result AgentEODSafetyResult, safetyFailed bool, now time.Time) error {
	scheduleID := plan.Schedules.RuntimeID
	status, err := store.ScheduleStatus(ctx, opsruntime.ScheduleStatusInput{CycleID: cycle.CycleID, ScheduleID: scheduleID, At: now})
	if err != nil || status.State != "missing" {
		return err
	}
	scheduledAt := plan.Phases.Session.StartAt.On(now, agentTaipei())
	if now.Before(scheduledAt) {
		scheduledAt = now
	}
	claim, err := store.Claim(ctx, opsruntime.ClaimInput{
		CycleID: cycle.CycleID, ScheduleID: scheduleID, Claimant: "aws-systemd-failure-safety", Attempt: 1,
		ScheduledAt: scheduledAt, At: now, Lease: 15 * time.Minute,
	})
	if err != nil {
		return err
	}
	outcome := "safe_cash"
	transactionState := "safe_cash"
	governanceState := "completed"
	if safetyFailed || result.WasOpen {
		outcome = "failed_closed"
		transactionState = "unsafe_or_unknown"
		governanceState = "failed_closed"
	}
	_, err = store.Terminal(ctx, opsruntime.TerminalInput{
		CycleID: cycle.CycleID, ScheduleID: scheduleID, Attempt: 1, Token: claim.Token,
		Outcome: outcome, TransactionState: transactionState, GovernanceState: governanceState, At: now,
	})
	return err
}

type deferredAgentJournal struct {
	entries []deferredAgentJournalEntry
}

type deferredAgentJournalEntry struct {
	state   string
	details map[string]any
	at      time.Time
}

func (j *deferredAgentJournal) Record(_ context.Context, state string, details map[string]any, at time.Time) error {
	copyDetails := make(map[string]any, len(details))
	for key, value := range details {
		copyDetails[key] = value
	}
	j.entries = append(j.entries, deferredAgentJournalEntry{state: state, details: copyDetails, at: at})
	return nil
}

func (j *deferredAgentJournal) Flush(ctx context.Context, target Journal) error {
	if target == nil {
		return ErrInvalidRequest
	}
	for _, entry := range j.entries {
		if err := target.Record(ctx, entry.state, entry.details, entry.at); err != nil {
			return err
		}
	}
	return nil
}

type agentRuntimeJournal struct {
	store      *opsruntime.Store
	releaseID  string
	cycleID    string
	contextSHA string
}

func (j *agentRuntimeJournal) Record(ctx context.Context, state string, details map[string]any, at time.Time) error {
	if details == nil {
		details = map[string]any{}
	}
	details["task_context_sha256"] = j.contextSHA
	return j.store.RecordAgentPaperState(ctx, opsruntime.AgentPaperStateInput{ReleaseID: j.releaseID, CycleID: j.cycleID, State: state, Details: details, At: at})
}

type fileReview struct {
	path               string
	inputPath          string
	premarketPath      string
	runningImageDigest string
	repositoryRoot     string
	runtimeContext     agentpaper.ExecutionContext
	contextSHA         string
	now                func() time.Time
}

func (r fileReview) Decision(_ context.Context, _ time.Time) (agentpaper.Decision, error) {
	decision, err := agentpaper.LoadDecision(r.path)
	if err != nil {
		return agentpaper.Decision{}, err
	}
	if err = r.runtimeContext.ValidateDecision(r.repositoryRoot, r.contextSHA, decision, r.now()); err != nil {
		return agentpaper.Decision{}, err
	}
	if err = validateRuntimeDecisionInput(r.repositoryRoot, r.inputPath, r.runningImageDigest, r.premarketPath, r.runtimeContext, r.contextSHA, decision); err != nil {
		return agentpaper.Decision{}, err
	}
	return decision, nil
}

func validateRuntimeDecisionInput(repositoryRoot, inputPath, runningImageDigest, premarketPath string, runtimeContext agentpaper.ExecutionContext, contextSHA string, decision agentpaper.Decision) error {
	snapshot, snapshotSHA, err := agentpaper.LoadInputSnapshot(inputPath)
	if err != nil || agentpaper.ValidateInputSnapshotForContext(repositoryRoot, snapshot, runtimeContext, decision.IssuedAt) != nil || agentpaper.ValidateDecisionInput(snapshot, snapshotSHA, decision) != nil || agentpaper.ValidateInputRuntime(snapshot, runningImageDigest) != nil {
		return agentpaper.ErrInvalidDecision
	}
	if decision.Phase == agentpaper.PhaseIntraday {
		premarket, premarketErr := agentpaper.LoadDecision(premarketPath)
		premarketSHA, digestErr := fileSHA(premarketPath)
		if premarketErr != nil || digestErr != nil || premarket.Phase != agentpaper.PhasePremarket || premarket.TradingDate != decision.TradingDate || runtimeContext.ValidateDecision(repositoryRoot, contextSHA, premarket, premarket.IssuedAt) != nil || premarketSHA != snapshot.PremarketDecisionSHA256 {
			return agentpaper.ErrInvalidDecision
		}
	}
	return nil
}

func agentPaperDecisionPath(root, tradingDate, phase string) string {
	return filepath.Join(root, "automation", "agent-paper-inbox", tradingDate, phase+".json")
}

type leaseClock struct {
	store      *opsruntime.Store
	cycleID    string
	scheduleID string
	token      string
	attempt    int
	now        func() time.Time
}

func (c *leaseClock) Now() time.Time { return c.now().In(agentTaipei()) }
func (c *leaseClock) Wait(ctx context.Context, until time.Time) error {
	for c.Now().Before(until) {
		delay := until.Sub(c.Now())
		if delay > 5*time.Minute {
			delay = 5 * time.Minute
		}
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return ctx.Err()
		case <-timer.C:
		}
		if _, err := c.store.Heartbeat(ctx, opsruntime.HeartbeatInput{CycleID: c.cycleID, ScheduleID: c.scheduleID, Token: c.token, Attempt: c.attempt, At: c.Now(), Lease: 15 * time.Minute}); err != nil {
			return err
		}
	}
	return nil
}

func agentTaipei() *time.Location { return time.FixedZone("Asia/Taipei", 8*60*60) }
