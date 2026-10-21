package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type portfolioActiveConfig struct {
	RepositoryRoot       string
	DBPath               string
	ProgramContextPath   string
	SelectionContextPath string
	SignalPath           string
	TradingDate          string
	Session              string
	CloseReason          string
	RunningImageDigest   string
	Now                  func() time.Time
	OperationLog         operationlog.Recorder
}

func openPortfolio(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	return openPortfolioWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

// portfolioNotSubmittedError marks an open failure that provably happened
// before the Broker order call. The Host may then clear its command intent
// instead of treating the result as unknown; it never authorizes a resend.
type portfolioNotSubmittedError struct {
	code string
	err  error
}

func (e *portfolioNotSubmittedError) Error() string { return e.err.Error() }
func (e *portfolioNotSubmittedError) Unwrap() error { return e.err }

func notSubmitted(code string, err error) error {
	return &portfolioNotSubmittedError{code: code, err: err}
}

// writeNotSubmittedTerminal prints the explicit pre-submission terminal only
// for a proven pre-submission failure; any other failure prints nothing and
// the Host keeps treating it as unknown.
func writeNotSubmittedTerminal(stdout io.Writer, err error) {
	var failure *portfolioNotSubmittedError
	if !errors.As(err, &failure) {
		return
	}
	_ = json.NewEncoder(stdout).Encode(map[string]any{"status": "rejected", "code": failure.code, "order_submission_attempted": false, "transaction_authority": false, "simulation": true, "live_effect": "none"})
}

func openPortfolioWithBroker(ctx context.Context, config portfolioActiveConfig, newBroker portfolioBrokerFactory) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil || config.SignalPath == "" || newBroker == nil {
		return nil, notSubmitted("program_unavailable", activePortfolioError(err))
	}
	now := config.Now().In(portfolioTaipei())
	strategy, signal, err := agentpaperexecution.LoadPortfolioSignalForProgram(config.SignalPath, program, now)
	if err != nil {
		return nil, notSubmitted("signal_invalid", err)
	}
	return executePortfolioOpen(ctx, config, program, strategy, signal, newBroker)
}

func openDailyPortfolio(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	return openDailyPortfolioWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

func openDailyPortfolioWithBroker(ctx context.Context, config portfolioActiveConfig, newBroker portfolioBrokerFactory) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil || config.SelectionContextPath == "" || config.TradingDate == "" || newBroker == nil {
		return nil, notSubmitted("program_unavailable", activePortfolioError(err))
	}
	selection, contextSHA, err := agentpaper.LoadExecutionContext(config.SelectionContextPath, config.RepositoryRoot, program.ExactImageDigest, config.Now())
	if err != nil || !selection.IsDailySelection() || selection.ReleaseID() != program.OperationalReleaseID {
		return nil, notSubmitted("selection_context_invalid", fmt.Errorf("daily selection Context differs from the active portfolio program"))
	}
	store, err := opsruntime.OpenReadOnly(ctx, config.DBPath)
	if err != nil {
		return nil, notSubmitted("database_unavailable", err)
	}
	accepted, found, err := store.AcceptedDailyDecision(ctx, config.TradingDate, agentpaper.PhasePremarket)
	_ = store.Close()
	if err != nil || !found || len(accepted.ProposalBytes) == 0 {
		return nil, notSubmitted("selection_unavailable", fmt.Errorf("accepted daily selection is unavailable"))
	}
	var decision agentpaper.Decision
	var input agentpaper.InputSnapshot
	var proposal agentpaper.DailyProposal
	if json.Unmarshal(accepted.DecisionBytes, &decision) != nil || json.Unmarshal(accepted.InputBytes, &input) != nil || json.Unmarshal(accepted.ProposalBytes, &proposal) != nil {
		return nil, notSubmitted("selection_invalid", fmt.Errorf("accepted daily selection is invalid"))
	}
	inputDigest := sha256.Sum256(accepted.InputBytes)
	inputSHA := hex.EncodeToString(inputDigest[:])
	decisionDigest := sha256.Sum256(accepted.DecisionBytes)
	decisionSHA := hex.EncodeToString(decisionDigest[:])
	if agentpaper.ValidateInputSnapshotForContext(config.RepositoryRoot, input, selection, input.IssuedAt) != nil || proposal.Validate(input, inputSHA) != nil || agentpaper.ValidateDecisionInput(input, inputSHA, decision) != nil || selection.ValidateDecision(config.RepositoryRoot, contextSHA, decision, decision.IssuedAt) != nil {
		return nil, notSubmitted("selection_revalidation_failed", fmt.Errorf("accepted daily selection failed exact revalidation"))
	}
	if decision.Action == agentpaper.ActionCash {
		return map[string]any{"status": "cash", "release_id": program.OperationalReleaseID, "program_sha256": program.SHA256(), "trading_date": config.TradingDate, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}, nil
	}
	strategy, ok := program.Strategy(decision.Strategy.ID, decision.Strategy.Version)
	if !ok {
		return nil, notSubmitted("selection_strategy_absent", fmt.Errorf("selected daily strategy is absent from the active portfolio program"))
	}
	signal, err := agentpaperexecution.PortfolioSignalFromDailySelection("sqlite://agent-paper/"+decision.CycleID+"/premarket", decisionSHA, strategy, decision, input, proposal)
	if err != nil {
		return nil, notSubmitted("signal_invalid", err)
	}
	return executePortfolioOpen(ctx, config, program, strategy, signal, newBroker)
}

func executePortfolioOpen(ctx context.Context, config portfolioActiveConfig, program agentpaperexecution.PortfolioProgramContext, strategy agentpaperexecution.PortfolioRuntimeContext, signal agentpaperexecution.PortfolioSignal, newBroker portfolioBrokerFactory) (map[string]any, error) {
	calendar, err := loadPortfolioCalendar(config.RepositoryRoot, signal.TradingDate)
	if err != nil {
		return nil, notSubmitted("calendar_unavailable", err)
	}
	cycleID, err := portfolioCycleID(signal.TradingDate)
	if err != nil {
		return nil, notSubmitted("cycle_invalid", err)
	}
	if err = requireVerifiedEvidence(ctx, config.DBPath); err != nil {
		return nil, notSubmitted("runtime_evidence_invalid", err)
	}
	store, broker, runtime, err := activePortfolioRuntime(ctx, config, program, cycleID, newBroker)
	if err != nil {
		return nil, notSubmitted("runtime_unavailable", err)
	}
	defer store.Close()
	entry, err := agentpaperexecution.ObservePortfolioEntry(ctx, broker, strategy.ExecutionSession, signal.TradingDate, signal.ContractID, config.Now)
	if err != nil {
		return nil, notSubmitted("entry_quote_unavailable", err)
	}
	request, err := strategy.OpenRequest(signal, entry.PricePoints)
	if err != nil {
		return nil, notSubmitted("open_request_invalid", err)
	}
	// Every failure from here on may follow a Broker order call and stays
	// unknown to the Host.
	result, err := runtime.Open(ctx, agentpaperexecution.PortfolioOpenCommand{ClientOrderID: portfolioOrderID(cycleID, strategy.Lane, strategy.ExecutionSession, true), TradingDate: signal.TradingDate, Calendar: &calendar, Risk: request})
	if err != nil {
		return nil, err
	}
	extra := map[string]any{
		"strategy_id": strategy.StrategyID, "strategy_version": strategy.StrategyVersion, "lane": strategy.Lane,
		"execution_session": strategy.ExecutionSession, "trading_date": signal.TradingDate,
		"broker_order_created": result.State == "submitted" || result.State == "filled", "transaction_authority": result.State != "rejected",
	}
	if result.State == "rejected" {
		decision := result.RiskDecision
		if decision == nil || decision.Allowed() || result.PendingOrder || !opsruntime.ValidPortfolioRiskRejection(decision.ReasonCode(), string(decision.RiskState())) {
			return nil, agentpaperexecution.ErrInvalidRequest
		}
		at := config.Now()
		if err = store.RecordPortfolioRiskRejection(ctx, opsruntime.PortfolioRiskRejection{SchemaVersion: 1, ReleaseID: program.OperationalReleaseID, CycleID: cycleID, TradingDate: signal.TradingDate, Session: string(strategy.ExecutionSession), ProgramSHA256: program.SHA256(), StrategyID: strategy.StrategyID, StrategyVersion: strategy.StrategyVersion, Lane: string(strategy.Lane), LedgerRevision: result.Revision, EvidenceSHA256: decision.Evidence().SHA256(), ReasonCode: decision.ReasonCode(), State: string(decision.RiskState()), ObservedAt: at}); err != nil {
			return nil, err
		}
		extra["risk_allowed"], extra["risk_reason_code"], extra["risk_state"] = false, decision.ReasonCode(), string(decision.RiskState())
		if config.OperationLog != nil {
			config.OperationLog.Record(operationlog.Event{Mode: "paper", TradingDate: signal.TradingDate, CycleID: cycleID, Component: "risk", Stage: "risk.evaluate", Status: "skipped", OccurredAt: at, Details: map[string]any{"reason_code": decision.ReasonCode(), "risk_state": string(decision.RiskState()), "risk_allowed": false, "strategy_id": strategy.StrategyID, "strategy_version": strategy.StrategyVersion}})
		}
	}
	return activePortfolioOutput(program, result, extra), nil
}

// requireVerifiedEvidence refuses to add risk on a store whose event chain is
// recorded invalid (opsruntime.ChainInvalidPath, written by any verification
// that found a definitive failure) or fails its incremental verification now.
// Only the two paths that open a position call it, before any Broker call;
// cancel, close, reconcile, snapshot and recovery keep working on an invalid
// store so the exposure can still be reduced. The store is opened read-only,
// so this verification writes no mark and cannot mask a later finding.
func requireVerifiedEvidence(ctx context.Context, dbPath string) error {
	store, err := opsruntime.OpenReadOnly(ctx, dbPath)
	if err != nil {
		return err
	}
	defer store.Close()
	recovery, err := store.Recover(ctx)
	if err != nil {
		return err
	}
	if !recovery.IntegrityVerified {
		return opsruntime.ErrEventChainInvalid
	}
	return nil
}

func recoverPortfolio(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	return recoverPortfolioWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

func recoverPortfolioWithBroker(ctx context.Context, config portfolioActiveConfig, newBroker portfolioBrokerFactory) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil || newBroker == nil {
		return nil, activePortfolioError(err)
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return nil, err
	}
	ledger, found, err := store.PortfolioLedger(ctx)
	_ = store.Close()
	if err != nil || !found || ledger.Pending == nil || !program.OwnsTask(ledger.Pending.TaskID) {
		return nil, fmt.Errorf("active portfolio pending order is unavailable")
	}
	store, _, runtime, err := activePortfolioRuntime(ctx, config, program, ledger.Pending.CycleID, newBroker)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	result, err := runtime.Recover(ctx)
	if err != nil {
		return nil, err
	}
	return activePortfolioOutput(program, result, map[string]any{"cycle_id": ledger.Pending.CycleID, "recovered_client_order_id": ledger.Pending.ClientOrderID}), nil
}

func reconcilePortfolio(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	return reconcilePortfolioWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

func reconcilePortfolioWithBroker(ctx context.Context, config portfolioActiveConfig, newBroker portfolioBrokerFactory) (output map[string]any, resultErr error) {
	program, err := loadPortfolioConfig(config, true)
	if err != nil || newBroker == nil {
		return nil, activePortfolioError(err)
	}
	cycleID, err := portfolioCycleID(config.TradingDate)
	if err != nil {
		return nil, err
	}
	store, broker, runtime, err := activePortfolioRuntime(ctx, config, program, cycleID, newBroker)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	defer cleanupPortfolioBroker(broker, &resultErr)
	ledger, err := runtime.Reconcile(ctx)
	if err != nil {
		return nil, err
	}
	return activePortfolioOutput(program, agentpaperexecution.PortfolioRuntimeResult{State: "reconciled", Revision: ledger.Revision, DayLaneFlat: ledger.State.Book().Day == nil, MultiDayHeld: ledger.State.Book().MultiDay != nil, PendingOrder: ledger.Pending != nil, LiveEffect: "none"}, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate}), nil
}

func pollPortfolioRisk(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	return pollPortfolioRiskWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

func pollPortfolioRiskWithBroker(ctx context.Context, config portfolioActiveConfig, newBroker portfolioBrokerFactory) (map[string]any, error) {
	program, session, calendar, cycleID, err := loadActivePortfolioSession(config)
	if err != nil || newBroker == nil {
		return nil, activePortfolioError(err)
	}
	store, _, runtime, err := activePortfolioRuntime(ctx, config, program, cycleID, newBroker)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil {
		return nil, err
	}
	closes := map[multidaypaper.Lane]agentpaperexecution.PortfolioLaneClose{}
	if found {
		for _, held := range ledger.State.Book().Positions() {
			strategy, ok := program.Strategy(held.StrategyID, held.StrategyVersion)
			if !ok {
				return nil, fmt.Errorf("held portfolio strategy is absent from the active program")
			}
			request, requestErr := strategy.CloseRequest(held, session)
			if requestErr != nil {
				return nil, requestErr
			}
			closes[held.Lane] = agentpaperexecution.PortfolioLaneClose{ClientOrderID: portfolioOrderID(cycleID, held.Lane, session, false), Risk: request}
		}
	}
	result, err := runtime.PollRisk(ctx, agentpaperexecution.PortfolioRiskPoll{Session: session, TradingDate: config.TradingDate, Calendar: &calendar, CloseByLane: closes})
	if err != nil {
		return nil, err
	}
	return activePortfolioOutput(program, result.Runtime, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session, "risk_action": result.Decision.Action, "exit_lanes": result.Decision.ExitLanes, "next_check_at": result.Decision.NextCheckAt}), nil
}

func closePortfolioSession(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	return closePortfolioSessionWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

func closePortfolioDay(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	return closePortfolioDayWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

func closePortfolioDayWithBroker(ctx context.Context, config portfolioActiveConfig, newBroker portfolioBrokerFactory) (output map[string]any, resultErr error) {
	program, session, _, cycleID, err := loadPortfolioSession(config, true)
	if err != nil || newBroker == nil || config.CloseReason != "strategy_exit" && config.CloseReason != "session_end" && config.CloseReason != "safety_flatten" {
		return nil, activePortfolioError(err)
	}
	store, broker, runtime, err := activePortfolioRuntime(ctx, config, program, cycleID, newBroker)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	defer cleanupPortfolioBroker(broker, &resultErr)
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil {
		return nil, err
	}
	held, closeMayBeRequired := portfolioDayClosePosition(ledger)
	if !found || !closeMayBeRequired {
		// Local absence is not proof of external flatness. Preserve unknown
		// ownership and pending orders until the real account reconciles.
		ledger, err = runtime.Reconcile(ctx)
		if err != nil {
			return nil, err
		}
		held, closeMayBeRequired = portfolioDayClosePosition(ledger)
		if !closeMayBeRequired {
			return activePortfolioOutput(program, agentpaperexecution.PortfolioRuntimeResult{State: "day_lane_flat", Revision: ledger.Revision, DayLaneFlat: true, MultiDayHeld: ledger.State.Book().MultiDay != nil, PendingOrder: ledger.Pending != nil, LiveEffect: "none"}, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session, "close_reason": config.CloseReason}), nil
		}
	}
	strategy, ok := program.Strategy(held.StrategyID, held.StrategyVersion)
	if !ok {
		return nil, fmt.Errorf("held day-lane strategy is absent from the active program")
	}
	request, err := strategy.CloseRequest(held, session)
	if err != nil {
		return nil, err
	}
	result, err := runtime.CloseDayLane(ctx, agentpaperexecution.PortfolioDayClose{ClientOrderID: portfolioOrderID(cycleID, multidaypaper.DayLane, session, false), Reason: config.CloseReason, Risk: request})
	if err != nil {
		return nil, err
	}
	return activePortfolioOutput(program, result, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session, "close_reason": config.CloseReason}), nil
}

func closePortfolioSessionWithBroker(ctx context.Context, config portfolioActiveConfig, newBroker portfolioBrokerFactory) (output map[string]any, resultErr error) {
	program, session, calendar, cycleID, err := loadPortfolioSession(config, true)
	if err != nil || newBroker == nil {
		return nil, activePortfolioError(err)
	}
	closeInput := agentpaperexecution.PortfolioSessionClose{Session: session, TradingDate: config.TradingDate, ClosedAt: config.Now().In(portfolioTaipei()), Calendar: &calendar}
	// The finalize wake repeats every minute until its timer window ends. A
	// session whose close is already recorded is answered from the ledger
	// without a Broker process or another snapshot event.
	if recorded, closed, err := recordedSessionClose(ctx, config, program, closeInput); err != nil {
		return nil, err
	} else if closed {
		return activePortfolioOutput(program, recorded, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session, "already_closed": true}), nil
	}
	store, broker, runtime, err := activePortfolioRuntime(ctx, config, program, cycleID, newBroker)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	defer cleanupPortfolioBroker(broker, &resultErr)
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil {
		return nil, err
	}
	if found {
		held, closeMayBeRequired := portfolioDayClosePosition(ledger)
		if !closeMayBeRequired {
			result, endErr := runtime.EndSession(ctx, closeInput)
			if endErr != nil {
				return nil, endErr
			}
			return activePortfolioOutput(program, result, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session}), nil
		}
		strategy, ok := program.Strategy(held.StrategyID, held.StrategyVersion)
		if !ok {
			return nil, fmt.Errorf("held day-lane strategy is absent from the active program")
		}
		closeInput.ClientOrderID = portfolioOrderID(cycleID, multidaypaper.DayLane, session, false)
		closeInput.Risk, err = strategy.CloseRequest(held, session)
		if err != nil {
			return nil, err
		}
	}
	result, err := runtime.EndSession(ctx, closeInput)
	if err != nil {
		return nil, err
	}
	return activePortfolioOutput(program, result, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session}), nil
}

// recordedSessionClose answers a repeated finalize from the canonical ledger
// alone. It opens no Broker and appends nothing; the Release binding is still
// verified so a stale or foreign database cannot report a close.
func recordedSessionClose(ctx context.Context, config portfolioActiveConfig, program agentpaperexecution.PortfolioProgramContext, input agentpaperexecution.PortfolioSessionClose) (agentpaperexecution.PortfolioRuntimeResult, bool, error) {
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return agentpaperexecution.PortfolioRuntimeResult{}, false, err
	}
	defer store.Close()
	if err = store.VerifyPortfolioRelease(ctx, program.OperationalReleaseID); err != nil {
		return agentpaperexecution.PortfolioRuntimeResult{}, false, err
	}
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil || !found || !agentpaperexecution.SessionAlreadyClosed(ledger, input, config.Now()) {
		return agentpaperexecution.PortfolioRuntimeResult{}, false, err
	}
	return agentpaperexecution.SessionClosedResult(ledger), true, nil
}

func portfolioDayClosePosition(ledger opsruntime.PortfolioLedger) (multidaypaper.Position, bool) {
	if ledger.State.Book().Day != nil {
		return *ledger.State.Book().Day, true
	}
	if ledger.Pending != nil && ledger.Pending.PositionEffect == "Open" && ledger.Pending.Opening.Lane == multidaypaper.DayLane {
		opening := ledger.Pending.Opening
		return multidaypaper.Position{PositionID: opening.PositionID, Lane: opening.Lane, StrategyID: opening.StrategyID, StrategyVersion: opening.StrategyVersion, ContractID: opening.ContractID, Side: opening.Side, Contracts: opening.Contracts, PlannedLossTWD: opening.PlannedLossTWD}, true
	}
	return multidaypaper.Position{}, false
}

func portfolioStatus(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil {
		return nil, err
	}
	store, err := opsruntime.OpenReadOnly(ctx, config.DBPath)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil {
		return nil, err
	}
	if !found {
		return map[string]any{"status": "not_initialized", "release_id": program.OperationalReleaseID, "program_sha256": program.SHA256(), "strategy_count": len(program.StrategyContexts), "simulation": true, "live_effect": "none"}, nil
	}
	book := ledger.State.Book()
	return map[string]any{"status": "observed", "release_id": program.OperationalReleaseID, "program_sha256": program.SHA256(), "strategy_count": len(program.StrategyContexts), "revision": ledger.Revision, "day_lane_flat": book.Day == nil, "multi_day_held": book.MultiDay != nil, "pending_order": ledger.Pending != nil, "ledger": ledger.State, "simulation": true, "live_effect": "none"}, nil
}

func loadActivePortfolioConfig(config portfolioActiveConfig) (agentpaperexecution.PortfolioProgramContext, error) {
	return loadPortfolioConfig(config, false)
}

func loadPortfolioConfig(config portfolioActiveConfig, riskReducingOnly bool) (agentpaperexecution.PortfolioProgramContext, error) {
	if config.RepositoryRoot == "" || config.DBPath == "" || config.ProgramContextPath == "" || config.Now == nil {
		return agentpaperexecution.PortfolioProgramContext{}, fmt.Errorf("active portfolio configuration is incomplete")
	}
	image := config.RunningImageDigest
	if image == "" {
		image = os.Getenv("AIQL_IMAGE_DIGEST")
	}
	if riskReducingOnly {
		return agentpaperexecution.LoadPortfolioProgramForRiskReduction(config.ProgramContextPath, config.RepositoryRoot, image, config.Now())
	}
	return agentpaperexecution.LoadActivePortfolioProgramContext(config.ProgramContextPath, config.RepositoryRoot, image, config.Now())
}

func loadActivePortfolioSession(config portfolioActiveConfig) (agentpaperexecution.PortfolioProgramContext, multidaypaper.Session, tradingcalendar.Calendar, string, error) {
	return loadPortfolioSession(config, false)
}

func loadPortfolioSession(config portfolioActiveConfig, riskReducingOnly bool) (agentpaperexecution.PortfolioProgramContext, multidaypaper.Session, tradingcalendar.Calendar, string, error) {
	program, err := loadPortfolioConfig(config, riskReducingOnly)
	if err != nil {
		return program, "", tradingcalendar.Calendar{}, "", err
	}
	session := multidaypaper.Session(config.Session)
	if session != multidaypaper.DaySession && session != multidaypaper.NightSession {
		return program, "", tradingcalendar.Calendar{}, "", fmt.Errorf("portfolio session is invalid")
	}
	calendar, err := loadPortfolioCalendar(config.RepositoryRoot, config.TradingDate)
	if err != nil {
		return program, "", tradingcalendar.Calendar{}, "", err
	}
	cycleID, err := portfolioCycleID(config.TradingDate)
	return program, session, calendar, cycleID, err
}

func activePortfolioRuntime(ctx context.Context, config portfolioActiveConfig, program agentpaperexecution.PortfolioProgramContext, cycleID string, newBroker portfolioBrokerFactory) (*opsruntime.Store, agentpaperexecution.Broker, *agentpaperexecution.PortfolioRuntime, error) {
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		return nil, nil, nil, err
	}
	if err = store.VerifyPortfolioRelease(ctx, program.OperationalReleaseID); err != nil {
		_ = store.Close()
		return nil, nil, nil, err
	}
	broker, err := newBroker(agentpaperexecution.ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: filepath.Join(config.RepositoryRoot, "workspace"), CycleID: cycleID, TaskID: program.TaskID, Now: config.Now, RiskReducingOnly: program.RiskReducingOnly()})
	if err != nil {
		_ = store.Close()
		return nil, nil, nil, err
	}
	observeRead := func(attempt int, failure error) {
		if config.OperationLog == nil {
			return
		}
		date, dateErr := time.Parse("20060102", strings.TrimPrefix(cycleID, "agent-paper-"))
		if dateErr != nil {
			return
		}
		status, code := "succeeded", ""
		if failure != nil {
			status, code = "failed", "broker_snapshot_read"
		}
		details := agentpaperexecution.SnapshotFailureDetails(failure)
		if details == nil {
			details = map[string]any{}
		}
		details["read_attempt"] = attempt
		config.OperationLog.Record(operationlog.Event{Mode: "paper", TradingDate: date.Format(time.DateOnly), CycleID: cycleID,
			Component: "broker", Stage: "broker.snapshot_read", Status: status, ErrorCode: code, OccurredAt: config.Now(), Details: details})
	}
	caller, err := agentpaperexecution.NewPortfolioCaller(agentpaperexecution.PortfolioCallerConfig{ReleaseID: program.OperationalReleaseID, CycleID: cycleID, SourceSHA256: program.SHA256(), Broker: broker, Store: store, Now: config.Now, ObserveSnapshotRead: observeRead})
	if err != nil {
		_ = store.Close()
		cleanupPortfolioBroker(broker, &err)
		return nil, nil, nil, err
	}
	runtime, err := agentpaperexecution.NewPortfolioRuntime(caller)
	if err != nil {
		_ = store.Close()
		cleanupPortfolioBroker(broker, &err)
		return nil, nil, nil, err
	}
	return store, broker, runtime, nil
}

func cleanupPortfolioBroker(broker agentpaperexecution.Broker, resultErr *error) {
	if cleanup, ok := broker.(interface{ Cleanup() error }); ok {
		*resultErr = errors.Join(*resultErr, cleanup.Cleanup())
	}
}

func loadPortfolioCalendar(repositoryRoot, tradingDate string) (tradingcalendar.Calendar, error) {
	day, err := time.ParseInLocation(time.DateOnly, tradingDate, portfolioTaipei())
	if err != nil || day.Format(time.DateOnly) != tradingDate {
		return tradingcalendar.Calendar{}, fmt.Errorf("portfolio trading date is invalid")
	}
	return tradingcalendar.Load(filepath.Join(repositoryRoot, "rules", "calendars", "taifex-"+day.Format("2006")+".json"))
}

func portfolioExchangeDate(repositoryRoot, session string, now time.Time) (map[string]any, error) {
	if repositoryRoot == "" || now.IsZero() || session != string(multidaypaper.DaySession) && session != string(multidaypaper.NightSession) {
		return nil, fmt.Errorf("portfolio exchange-date configuration is incomplete")
	}
	local := now.In(portfolioTaipei())
	anchor := local
	if session == string(multidaypaper.NightSession) && local.Hour() < 5 {
		anchor = anchor.AddDate(0, 0, -1)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(repositoryRoot, "rules", "calendars", "taifex-"+anchor.Format("2006")+".json"))
	if err != nil {
		return nil, err
	}
	// The calendar's coverage travels with every answer so the Host status can
	// warn before the loaded year runs out (an unknown year fails closed).
	coverage := map[string]any{"calendar_version": calendar.Version(), "calendar_known_through": calendar.KnownThrough().Format(time.DateOnly)}
	day, err := calendar.ExchangeTradingDateAt(local, session)
	if err != nil {
		return map[string]any{"status": "closed_session", "session": session, "simulation": true, "live_effect": "none", "calendar_version": coverage["calendar_version"], "calendar_known_through": coverage["calendar_known_through"]}, nil
	}
	return map[string]any{"status": "resolved", "session": session, "trading_date": day.Format(time.DateOnly), "simulation": true, "live_effect": "none", "calendar_version": coverage["calendar_version"], "calendar_known_through": coverage["calendar_known_through"]}, nil
}

func portfolioCycleID(tradingDate string) (string, error) {
	day, err := time.ParseInLocation(time.DateOnly, tradingDate, portfolioTaipei())
	if err != nil || day.Format(time.DateOnly) != tradingDate {
		return "", fmt.Errorf("portfolio trading date is invalid")
	}
	return "agent-paper-" + day.Format("20060102"), nil
}

func portfolioOrderID(cycleID string, lane multidaypaper.Lane, session multidaypaper.Session, opening bool) string {
	if lane == multidaypaper.MultiDayLane {
		if opening {
			return cycleID + "-multi-day-entry"
		}
		return cycleID + "-multi-day-exit"
	}
	if session == multidaypaper.NightSession {
		if opening {
			return cycleID + "-entry"
		}
		return cycleID + "-exit"
	}
	if opening {
		return cycleID + "-day-entry"
	}
	return cycleID + "-day-exit"
}

func activePortfolioOutput(program agentpaperexecution.PortfolioProgramContext, result agentpaperexecution.PortfolioRuntimeResult, extra map[string]any) map[string]any {
	output := map[string]any{"status": result.State, "release_id": program.OperationalReleaseID, "program_sha256": program.SHA256(), "ledger_revision": result.Revision, "day_lane_flat": result.DayLaneFlat, "multi_day_held": result.MultiDayHeld, "pending_order": result.PendingOrder, "trading_day_aged": result.TradingDayAged, "simulation": true, "live_effect": "none"}
	for key, value := range extra {
		output[key] = value
	}
	return output
}

func activePortfolioError(err error) error {
	if err != nil {
		return err
	}
	return fmt.Errorf("active portfolio configuration is incomplete")
}

func portfolioTaipei() *time.Location { return time.FixedZone("Asia/Taipei", 8*60*60) }
