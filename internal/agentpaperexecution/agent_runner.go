package agentpaperexecution

import (
	"context"
	"fmt"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

type AgentSessionConfig struct {
	RepositoryRoot     string
	WorkspaceRoot      string
	DBPath             string
	TaskContextPath    string
	PremarketDecision  string
	IntradayDecision   string
	RunningImageDigest string
	TradingDates       []string
	Now                func() time.Time
}

type AgentSessionResult struct {
	Session    agentpaper.SessionResult `json:"session"`
	Progress   agentpaper.Progress      `json:"progress"`
	AutoPause  bool                     `json:"auto_pause"`
	Simulation bool                     `json:"simulation"`
	LiveEffect string                   `json:"live_effect"`
}

type AgentEODSafetyResult struct {
	TradingDate string `json:"trading_date"`
	WasOpen     bool   `json:"was_open"`
	Flattened   bool   `json:"flattened"`
	Reconciled  bool   `json:"reconciled"`
	Simulation  bool   `json:"simulation"`
	LiveEffect  string `json:"live_effect"`
}

func RunAgentSession(ctx context.Context, config AgentSessionConfig) (AgentSessionResult, error) {
	if config.RepositoryRoot == "" || config.WorkspaceRoot == "" || config.DBPath == "" || config.TaskContextPath == "" || config.PremarketDecision == "" || config.IntradayDecision == "" {
		return AgentSessionResult{}, ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	now := config.Now().In(agentTaipei())
	contextValue, contextSHA, err := agentpaper.LoadRuntimeContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil {
		return AgentSessionResult{}, fmt.Errorf("active Agent Paper context required")
	}
	premarket, err := agentpaper.LoadDecision(config.PremarketDecision)
	if err != nil || agentpaper.ValidateDecision(config.RepositoryRoot, premarket, now) != nil || agentpaper.ValidateContextDecision(contextValue, contextSHA, premarket) != nil || premarket.Phase != agentpaper.PhasePremarket {
		return AgentSessionResult{}, fmt.Errorf("valid premarket Agent decision required")
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return AgentSessionResult{}, err
	}
	defer store.Close()
	operationalCycle, err := store.OpenAgentPaperCycle(ctx, opsruntime.CycleInput{ReleaseID: contextValue.OperationalReleaseID, TradingDate: premarket.TradingDate, At: now})
	if err != nil {
		return AgentSessionResult{}, err
	}
	claim, err := store.Claim(ctx, opsruntime.ClaimInput{CycleID: operationalCycle.CycleID, ScheduleID: "agent-paper-aws-runtime", Claimant: "aws-systemd", Attempt: 1, ScheduledAt: time.Date(now.Year(), now.Month(), now.Day(), 8, 30, 0, 0, agentTaipei()), At: now, Lease: 15 * time.Minute})
	if err != nil {
		return AgentSessionResult{}, err
	}
	journal := &agentRuntimeJournal{store: store, releaseID: contextValue.OperationalReleaseID, cycleID: premarket.CycleID, contextSHA: contextSHA}
	if err = journal.Record(ctx, "premarket_decision_accepted", map[string]any{"action": premarket.Action, "strategy_id": premarket.Strategy.ID, "strategy_version": premarket.Strategy.Version, "context_sha256": contextSHA}, now); err != nil {
		return AgentSessionResult{}, err
	}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: premarket.CycleID, TaskID: contextValue.TaskID, Now: config.Now})
	if err != nil {
		return AgentSessionResult{}, err
	}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: premarket.CycleID, TaskID: contextValue.TaskID, Broker: broker, Journal: journal, Now: config.Now})
	if err != nil {
		return AgentSessionResult{}, err
	}
	review := fileReview{path: config.IntradayDecision, repositoryRoot: config.RepositoryRoot, runtimeContext: contextValue, contextSHA: contextSHA, now: config.Now}
	clock := &leaseClock{store: store, cycleID: operationalCycle.CycleID, scheduleID: "agent-paper-aws-runtime", token: claim.Token, attempt: 1, now: config.Now}
	session, err := agentpaper.NewSession(agentpaper.SessionDependencies{Executor: executor, Review: review, Clock: clock})
	if err != nil {
		return AgentSessionResult{}, err
	}
	// The host stages the 11:00 Agent decision at 11:05. Apply it one minute
	// later so simultaneous systemd timers cannot create a false missing file.
	openAt := time.Date(now.Year(), now.Month(), now.Day(), 8, 47, 0, 0, agentTaipei())
	reviewAt := time.Date(now.Year(), now.Month(), now.Day(), 11, 6, 0, 0, agentTaipei())
	closeAt := time.Date(now.Year(), now.Month(), now.Day(), 13, 45, 0, 0, agentTaipei())
	sessionResult, runErr := session.Run(ctx, agentpaper.SessionRequest{Premarket: premarket, OpenAt: openAt, ReviewAt: reviewAt, CloseAt: closeAt})
	day := agentpaper.DayResult{TradingDate: sessionResult.TradingDate, IntradayRechecked: sessionResult.IntradayRechecked, EndOfDayFlat: sessionResult.EndOfDayFlat, Reconciled: sessionResult.Reconciled, FillCount: sessionResult.FillCount}
	if sessionResult.EndOfDayFlat && sessionResult.Reconciled {
		if recordErr := store.RecordAgentPaperDayResult(ctx, opsruntime.AgentPaperDayResultInput{ReleaseID: contextValue.OperationalReleaseID, CycleID: premarket.CycleID, Result: day, At: config.Now()}); recordErr != nil && runErr == nil {
			runErr = recordErr
		}
	}
	results, progressErr := store.AgentPaperDayResults(ctx, contextValue.OperationalReleaseID)
	if progressErr != nil && runErr == nil {
		runErr = progressErr
	}
	progress := agentpaper.EvaluateProgress(config.TradingDates, results)
	outcome := "completed"
	transactionState := "transaction_safe"
	governanceState := "completed"
	if runErr != nil {
		outcome, governanceState = "failed_closed", "failed_closed"
	}
	if _, terminalErr := store.Terminal(ctx, opsruntime.TerminalInput{CycleID: operationalCycle.CycleID, ScheduleID: "agent-paper-aws-runtime", Attempt: 1, Token: claim.Token, Outcome: outcome, TransactionState: transactionState, GovernanceState: governanceState, At: config.Now()}); terminalErr != nil && runErr == nil {
		runErr = terminalErr
	}
	if runErr == nil {
		if cleanupErr := broker.Cleanup(); cleanupErr != nil {
			runErr = cleanupErr
		}
	}
	return AgentSessionResult{Session: sessionResult, Progress: progress, AutoPause: progress.AutoPause, Simulation: true, LiveEffect: "none"}, runErr
}

// RunAgentEODSafety is an independent risk-reducing fallback. It never opens
// exposure: it verifies the same active context, checks the Broker snapshot,
// and closes/reconciles any remaining simulation position.
func RunAgentEODSafety(ctx context.Context, config AgentSessionConfig) (AgentEODSafetyResult, error) {
	if config.RepositoryRoot == "" || config.WorkspaceRoot == "" || config.DBPath == "" || config.TaskContextPath == "" || config.PremarketDecision == "" {
		return AgentEODSafetyResult{}, ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	now := config.Now().In(agentTaipei())
	contextValue, contextSHA, err := agentpaper.LoadRuntimeContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil {
		return AgentEODSafetyResult{}, fmt.Errorf("active Agent Paper context required")
	}
	premarket, err := agentpaper.LoadDecision(config.PremarketDecision)
	if err != nil || premarket.TradingDate != now.Format(time.DateOnly) || agentpaper.ValidateDecision(config.RepositoryRoot, premarket, premarket.IssuedAt) != nil || agentpaper.ValidateContextDecision(contextValue, contextSHA, premarket) != nil || premarket.Phase != agentpaper.PhasePremarket {
		return AgentEODSafetyResult{}, fmt.Errorf("valid premarket Agent decision required")
	}
	result := AgentEODSafetyResult{TradingDate: premarket.TradingDate, Simulation: true, LiveEffect: "none"}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return result, err
	}
	defer store.Close()
	if _, err = store.OpenAgentPaperCycle(ctx, opsruntime.CycleInput{ReleaseID: contextValue.OperationalReleaseID, TradingDate: premarket.TradingDate, At: now}); err != nil {
		return result, err
	}
	journal := &agentRuntimeJournal{store: store, releaseID: contextValue.OperationalReleaseID, cycleID: premarket.CycleID, contextSHA: contextSHA}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: premarket.CycleID, TaskID: contextValue.TaskID, Now: config.Now})
	if err != nil {
		return result, err
	}
	defer broker.Cleanup()
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: premarket.CycleID, TaskID: contextValue.TaskID, Broker: broker, Journal: journal, Now: config.Now})
	if err != nil {
		return result, err
	}
	if err = executor.RecoverPendingForRiskReduction(ctx); err != nil {
		return result, err
	}
	hasPosition, err := executor.HasPosition(ctx)
	if err != nil {
		return result, err
	}
	result.WasOpen = hasPosition
	if hasPosition {
		current := premarket
		if intraday, loadErr := agentpaper.LoadDecision(config.IntradayDecision); loadErr == nil && intraday.TradingDate == now.Format(time.DateOnly) && agentpaper.ValidateDecision(config.RepositoryRoot, intraday, intraday.IssuedAt) == nil && agentpaper.ValidateContextDecision(contextValue, contextSHA, intraday) == nil && intraday.Phase == agentpaper.PhaseIntraday && intraday.CycleID == premarket.CycleID && intraday.Action == agentpaper.ActionSwitch {
			current = intraday
		}
		if err = executor.AdoptForRiskReducingClose(ctx, current); err != nil {
			return result, err
		}
		if _, err = executor.Close(context.WithoutCancel(ctx), "end_of_day_safety"); err != nil {
			return result, err
		}
		result.Flattened = true
	}
	result.Reconciled, err = executor.Reconcile(context.WithoutCancel(ctx))
	if err != nil || !result.Reconciled {
		return result, ErrFinalPositionNotFlat
	}
	if recordErr := journal.Record(ctx, "agent_end_of_day_safety_completed", map[string]any{"was_open": result.WasOpen, "flattened": result.Flattened, "reconciled": result.Reconciled}, now); recordErr != nil {
		return result, recordErr
	}
	return result, nil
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
	path           string
	repositoryRoot string
	runtimeContext agentpaper.RuntimeContext
	contextSHA     string
	now            func() time.Time
}

func (r fileReview) Decision(_ context.Context, _ time.Time) (agentpaper.Decision, error) {
	decision, err := agentpaper.LoadDecision(r.path)
	if err != nil {
		return agentpaper.Decision{}, err
	}
	if err = agentpaper.ValidateDecision(r.repositoryRoot, decision, r.now()); err != nil {
		return agentpaper.Decision{}, err
	}
	if err = agentpaper.ValidateContextDecision(r.runtimeContext, r.contextSHA, decision); err != nil {
		return agentpaper.Decision{}, err
	}
	return decision, nil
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
