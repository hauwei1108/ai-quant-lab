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
	if len(decision.Legs) == 0 {
		return nil, notSubmitted("selection_invalid", fmt.Errorf("accepted daily selection has no strategy legs"))
	}
	legs := make([]portfolioDailyLeg, 0, len(decision.Legs))
	for _, leg := range decision.Legs {
		strategy, ok := program.Strategy(leg.Strategy.ID, leg.Strategy.Version)
		slot, slotted := program.Slot(leg.Strategy.ID, leg.Strategy.Version)
		if !ok || !slotted || strategy.Lane != multidaypaper.DayLane || strategy.ExecutionSession != multidaypaper.DaySession {
			return nil, notSubmitted("selection_strategy_absent", fmt.Errorf("a selected daily strategy is absent from the active portfolio program"))
		}
		if dayGeneratorStrategy(strategy.StrategyID) {
			// A frozen generator's lot opens only through its own entry.
			return nil, notSubmitted("selection_strategy_absent", fmt.Errorf("a selected daily strategy is opened only by its own frozen generator"))
		}
		signal, signalErr := agentpaperexecution.PortfolioSignalFromDailyLeg("sqlite://agent-paper/"+decision.CycleID+"/premarket", decisionSHA, strategy, decision, leg, input, proposal)
		if signalErr != nil {
			return nil, notSubmitted("signal_invalid", signalErr)
		}
		legs = append(legs, portfolioDailyLeg{strategy: strategy, slot: slot, signal: signal})
	}
	return executePortfolioDayOpen(ctx, config, program, legs, newBroker)
}

// portfolioDailyLeg is one strategy's own day-lane entry: its program slot
// names its order identities.
type portfolioDailyLeg struct {
	strategy agentpaperexecution.PortfolioRuntimeContext
	slot     int
	signal   agentpaperexecution.PortfolioSignal
}

// executePortfolioDayOpen opens each strategy's own day lot from one shared
// opening observation. Offsetting lots are recorded virtually and only the
// net remainder reaches the Broker, one one-contract order at a time.
func executePortfolioDayOpen(ctx context.Context, config portfolioActiveConfig, program agentpaperexecution.PortfolioProgramContext, legs []portfolioDailyLeg, newBroker portfolioBrokerFactory) (map[string]any, error) {
	tradingDate, contractID := legs[0].signal.TradingDate, legs[0].signal.ContractID
	for _, leg := range legs {
		if leg.signal.TradingDate != tradingDate || leg.signal.ContractID != contractID {
			return nil, notSubmitted("signal_invalid", fmt.Errorf("daily strategy legs disagree on the trading date or contract"))
		}
	}
	calendar, err := loadPortfolioCalendar(config.RepositoryRoot, tradingDate)
	if err != nil {
		return nil, notSubmitted("calendar_unavailable", err)
	}
	cycleID, err := portfolioCycleID(tradingDate)
	if err != nil {
		return nil, notSubmitted("cycle_invalid", err)
	}
	// New risk requires the evidence chain verified now; cancel, close,
	// reconcile, snapshot and recovery never run this check.
	if err = opsruntime.RequireVerifiedEvidence(ctx, config.DBPath); err != nil {
		return nil, notSubmitted(opsruntime.EvidenceRefusalCode(err), err)
	}
	store, broker, runtime, err := activePortfolioRuntime(ctx, config, program, cycleID, newBroker)
	if err != nil {
		return nil, notSubmitted("runtime_unavailable", err)
	}
	defer store.Close()
	entry, err := agentpaperexecution.ObservePortfolioEntry(ctx, broker, multidaypaper.DaySession, tradingDate, contractID, config.Now)
	if err != nil {
		return nil, notSubmitted("entry_quote_unavailable", err)
	}
	limits := program.Limits()
	dayLegs := make([]agentpaperexecution.PortfolioDayLeg, 0, len(legs))
	for _, leg := range legs {
		request, requestErr := leg.strategy.OpenRequest(leg.signal, entry.PricePoints, limits)
		if requestErr != nil {
			return nil, notSubmitted("open_request_invalid", requestErr)
		}
		dayLegs = append(dayLegs, agentpaperexecution.PortfolioDayLeg{Slot: leg.slot, Risk: request})
	}
	// Every failure from here on may follow a Broker order call and stays
	// unknown to the Host.
	result, err := runtime.OpenDay(ctx, agentpaperexecution.PortfolioDayOpen{TradingDate: tradingDate, Calendar: &calendar, Legs: dayLegs, ObservationSHA256: entry.SHA256(), MaximumDayContracts: limits.MaximumDayContracts})
	if err != nil {
		return nil, err
	}
	at := config.Now()
	legOutput := make([]map[string]any, 0, len(result.Legs))
	brokerOrder := false
	for _, leg := range result.Legs {
		item := map[string]any{"slot": leg.Slot, "strategy_id": leg.StrategyID, "strategy_version": leg.StrategyVersion, "side": string(leg.Side), "state": leg.State}
		if leg.ClientOrderID != "" {
			item["client_order_id"] = leg.ClientOrderID
		}
		brokerOrder = brokerOrder || leg.State == "submitted" || leg.State == "filled"
		if leg.State == "rejected" {
			decision := leg.RiskDecision
			if decision == nil || decision.Allowed() || !opsruntime.ValidPortfolioRiskRejection(decision.ReasonCode(), string(decision.RiskState())) {
				return nil, agentpaperexecution.ErrInvalidRequest
			}
			item["risk_reason_code"], item["risk_state"] = decision.ReasonCode(), string(decision.RiskState())
			if !result.Runtime.PendingOrder {
				if err = store.RecordPortfolioRiskRejection(ctx, opsruntime.PortfolioRiskRejection{SchemaVersion: 1, ReleaseID: program.OperationalReleaseID, CycleID: cycleID, TradingDate: tradingDate, Session: string(multidaypaper.DaySession), ProgramSHA256: program.SHA256(), StrategyID: leg.StrategyID, StrategyVersion: leg.StrategyVersion, Lane: string(multidaypaper.DayLane), LedgerRevision: result.Runtime.Revision, EvidenceSHA256: decision.Evidence().SHA256(), ReasonCode: decision.ReasonCode(), State: string(decision.RiskState()), ObservedAt: at}); err != nil {
					return nil, err
				}
			}
			if config.OperationLog != nil {
				config.OperationLog.Record(operationlog.Event{Mode: "paper", TradingDate: tradingDate, CycleID: cycleID, Component: "risk", Stage: "risk.evaluate", Status: "skipped", OccurredAt: at, Details: map[string]any{"reason_code": decision.ReasonCode(), "risk_state": string(decision.RiskState()), "risk_allowed": false, "strategy_id": leg.StrategyID, "strategy_version": leg.StrategyVersion}})
			}
		}
		legOutput = append(legOutput, item)
	}
	return activePortfolioOutput(program, result.Runtime, map[string]any{
		"cycle_id": cycleID, "trading_date": tradingDate, "execution_session": multidaypaper.DaySession, "legs": legOutput, "day_lots": result.Runtime.DayLots,
		"broker_order_created": brokerOrder, "transaction_authority": result.Runtime.State == "opened" || result.Runtime.State == "submitted",
	}), nil
}

func executePortfolioOpen(ctx context.Context, config portfolioActiveConfig, program agentpaperexecution.PortfolioProgramContext, strategy agentpaperexecution.PortfolioRuntimeContext, signal agentpaperexecution.PortfolioSignal, newBroker portfolioBrokerFactory) (map[string]any, error) {
	if strategy.StrategyID == openingWeaknessStrategyID {
		// The Host ran D1's frozen rule; the Runtime re-derives its minute,
		// front contract and short-only side before any Broker or Risk call.
		if err := verifyOpeningWeaknessSignal(config, strategy, signal); err != nil {
			return nil, err
		}
	}
	if strategy.Lane == multidaypaper.DayLane && strategy.ExecutionSession == multidaypaper.DaySession {
		slot, ok := program.Slot(strategy.StrategyID, strategy.StrategyVersion)
		if !ok {
			return nil, notSubmitted("signal_invalid", agentpaperexecution.ErrInvalidRequest)
		}
		return executePortfolioDayOpen(ctx, config, program, []portfolioDailyLeg{{strategy: strategy, slot: slot, signal: signal}}, newBroker)
	}
	if strategy.Lane == multidaypaper.MultiDayLane && strategy.StrategyID == turnOfMonthStrategyID {
		// The Host's signal file asserts a month end; the Runtime re-derives
		// it and the long-only side before any Broker or Risk call, so a
		// forged or stale signal cannot open this frozen rule.
		if err := turnOfMonthGenerator(strategy); err != nil {
			return nil, notSubmitted("multi_day_entry_not_eligible", err)
		}
		contractID, _, reason, err := turnOfMonthEntry(config.RepositoryRoot, signal.TradingDate, config.Now(), strategy)
		if err != nil {
			return nil, notSubmitted("multi_day_entry_not_eligible", err)
		}
		if reason != "" || signal.Side != agentpaperexecution.Buy || signal.ContractID != contractID {
			if reason == "" {
				reason = "signal_contradicts_frozen_rule"
			}
			return nil, notSubmitted("multi_day_entry_not_eligible", fmt.Errorf("%s", reason))
		}
	}
	if strategy.Lane == multidaypaper.MultiDayLane && strategy.StrategyID == basisDeviationStrategyID {
		// The Host ran the frozen basis rule; the Runtime re-derives the
		// long-only side, the front contract and its expiry before any Broker
		// or Risk call.
		if err := basisDeviationGenerator(strategy); err != nil {
			return nil, notSubmitted("multi_day_entry_not_eligible", err)
		}
		contractID, _, reason, err := basisDeviationEntry(config.RepositoryRoot, signal.TradingDate, config.Now(), strategy)
		if err != nil {
			return nil, notSubmitted("multi_day_entry_not_eligible", err)
		}
		if reason != "" || signal.Side != agentpaperexecution.Buy || signal.ContractID != contractID {
			if reason == "" {
				reason = "signal_contradicts_frozen_rule"
			}
			return nil, notSubmitted("multi_day_entry_not_eligible", fmt.Errorf("%s", reason))
		}
	}
	holding := 0
	if strategy.Lane == multidaypaper.MultiDayLane && strategy.StrategyID == channelBreakoutStrategyID {
		// The Host ran the frozen breakout rule; the Runtime re-derives the
		// long-only side, the front contract, its expiry and the holding
		// clock before any Broker or Risk call.
		if err := channelBreakoutGenerator(strategy); err != nil {
			return nil, notSubmitted("multi_day_entry_not_eligible", err)
		}
		contractID, _, days, reason, err := channelBreakoutEntry(config.RepositoryRoot, signal.TradingDate, config.Now(), strategy)
		if err != nil {
			return nil, notSubmitted("multi_day_entry_not_eligible", err)
		}
		if reason != "" || signal.Side != agentpaperexecution.Buy || signal.ContractID != contractID {
			if reason == "" {
				reason = "signal_contradicts_frozen_rule"
			}
			return nil, notSubmitted("multi_day_entry_not_eligible", fmt.Errorf("%s", reason))
		}
		holding = days
	}
	calendar, err := loadPortfolioCalendar(config.RepositoryRoot, signal.TradingDate)
	if err != nil {
		return nil, notSubmitted("calendar_unavailable", err)
	}
	cycleID, err := portfolioCycleID(signal.TradingDate)
	if err != nil {
		return nil, notSubmitted("cycle_invalid", err)
	}
	// New risk requires the evidence chain verified now; cancel, close,
	// reconcile, snapshot and recovery never run this check.
	if err = opsruntime.RequireVerifiedEvidence(ctx, config.DBPath); err != nil {
		return nil, notSubmitted(opsruntime.EvidenceRefusalCode(err), err)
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
	request, err := strategy.OpenRequest(signal, entry.PricePoints, program.Limits())
	if err != nil {
		return nil, notSubmitted("open_request_invalid", err)
	}
	if holding > 0 {
		// Only shortens the Context's frozen window; never lengthens it.
		if holding > request.Opening.MaximumHoldingDays {
			return nil, notSubmitted("open_request_invalid", agentpaperexecution.ErrInvalidRequest)
		}
		request.Opening.MaximumHoldingDays = holding
	}
	clientOrderID, err := portfolioEntryOrderID(program, cycleID, strategy)
	if err != nil {
		return nil, notSubmitted("open_request_invalid", err)
	}
	if strategy.Lane == multidaypaper.MultiDayLane && multiDayExitIdentityUsed(broker.KnownOrder, program, cycleID, strategy) {
		// Only resuming this entry's own durable pending order is exempt.
		ledger, found, ledgerErr := store.PortfolioLedger(ctx)
		if ledgerErr != nil {
			return nil, notSubmitted("runtime_unavailable", ledgerErr)
		}
		if !found || ledger.Pending == nil || ledger.Pending.ClientOrderID != clientOrderID {
			return nil, notSubmitted("multi_day_entry_not_eligible", fmt.Errorf("exit_identity_used_this_cycle"))
		}
	}
	// Every failure from here on may follow a Broker order call and stays
	// unknown to the Host.
	result, err := runtime.Open(ctx, agentpaperexecution.PortfolioOpenCommand{ClientOrderID: clientOrderID, TradingDate: signal.TradingDate, Calendar: &calendar, Risk: request})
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
	return activePortfolioOutput(program, agentpaperexecution.PortfolioRuntimeResult{State: "reconciled", Revision: ledger.Revision, DayLaneFlat: len(ledger.State.Book().Day) == 0, MultiDayHeld: len(ledger.State.Book().MultiDay) > 0, PendingOrder: ledger.Pending != nil, LiveEffect: "none"}, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate}), nil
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
	closes := map[string]agentpaperexecution.PortfolioLaneClose{}
	if found {
		if closes, err = portfolioCloses(program, cycleID, session, ledger.State.Book().Positions()); err != nil {
			return nil, err
		}
	}
	result, err := runtime.PollRisk(ctx, agentpaperexecution.PortfolioRiskPoll{Session: session, TradingDate: config.TradingDate, Calendar: &calendar, CloseByPosition: closes, OffsetExitByOrder: portfolioOffsetExitByOrder(ctx, program, config.DBPath)})
	if err != nil {
		return nil, err
	}
	return activePortfolioOutput(program, result.Runtime, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session, "risk_action": result.Decision.Action, "exit_positions": result.Decision.ExitPositions, "next_check_at": result.Decision.NextCheckAt}), nil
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
	dayLots := portfolioDayClosePositions(ledger)
	if !found || len(dayLots) == 0 {
		// Local absence is not proof of external flatness. Preserve unknown
		// ownership and pending orders until the real account reconciles.
		ledger, err = runtime.Reconcile(ctx)
		if err != nil {
			return nil, err
		}
		dayLots = portfolioDayClosePositions(ledger)
		if len(dayLots) == 0 {
			return activePortfolioOutput(program, agentpaperexecution.PortfolioRuntimeResult{State: "day_lane_flat", Revision: ledger.Revision, DayLaneFlat: true, MultiDayHeld: len(ledger.State.Book().MultiDay) > 0, PendingOrder: ledger.Pending != nil, LiveEffect: "none"}, map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session, "close_reason": config.CloseReason}), nil
		}
	}
	closes, err := portfolioCloses(program, cycleID, session, dayLots)
	if err != nil {
		return nil, err
	}
	result, err := runtime.CloseDay(ctx, agentpaperexecution.PortfolioDayClose{Reason: config.CloseReason, Closes: closes})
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
		if dayLots := portfolioDayClosePositions(ledger); len(dayLots) > 0 {
			if closeInput.Closes, err = portfolioCloses(program, cycleID, session, dayLots); err != nil {
				return nil, err
			}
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

// portfolioDayClosePositions lists every day lot a close may have to retire:
// the held lots plus a pending day entry that could still fill while it is
// cancelled.
func portfolioDayClosePositions(ledger opsruntime.PortfolioLedger) []multidaypaper.Position {
	lots := append([]multidaypaper.Position{}, ledger.State.Book().Day...)
	if ledger.Pending != nil && ledger.Pending.PositionEffect == "Open" && ledger.Pending.Opening.Lane == multidaypaper.DayLane {
		opening := ledger.Pending.Opening
		lots = append(lots, multidaypaper.Position{PositionID: opening.PositionID, Lane: opening.Lane, StrategyID: opening.StrategyID, StrategyVersion: opening.StrategyVersion, ContractID: opening.ContractID, Side: opening.Side, Contracts: opening.Contracts, PlannedLossTWD: opening.PlannedLossTWD})
	}
	return lots
}

// portfolioCloses builds each lot's own close: its exact Risk request with the
// Context limits and its fixed order identity.
func portfolioCloses(program agentpaperexecution.PortfolioProgramContext, cycleID string, session multidaypaper.Session, lots []multidaypaper.Position) (map[string]agentpaperexecution.PortfolioLaneClose, error) {
	closes := make(map[string]agentpaperexecution.PortfolioLaneClose, len(lots))
	for _, held := range lots {
		strategy, ok := program.Strategy(held.StrategyID, held.StrategyVersion)
		if !ok {
			return nil, fmt.Errorf("held portfolio strategy is absent from the active program")
		}
		request, err := strategy.CloseRequest(held, session, program.Limits())
		if err != nil {
			return nil, err
		}
		clientOrderID, err := portfolioExitOrderID(program, cycleID, held, session)
		if err != nil {
			return nil, err
		}
		closes[held.PositionID] = agentpaperexecution.PortfolioLaneClose{ClientOrderID: clientOrderID, Risk: request}
	}
	return closes, nil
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
	return map[string]any{"status": "observed", "release_id": program.OperationalReleaseID, "program_sha256": program.SHA256(), "strategy_count": len(program.StrategyContexts), "revision": ledger.Revision, "day_lane_flat": len(book.Day) == 0, "day_lots": len(book.Day), "multi_day_held": len(book.MultiDay) > 0, "pending_order": ledger.Pending != nil, "ledger": ledger.State, "simulation": true, "live_effect": "none"}, nil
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

// portfolioEntryOrderID names the single-lot night entry and each multi-day
// strategy's entry by its program slot. Day-session day lots use their own
// slot identities elsewhere.
func portfolioEntryOrderID(program agentpaperexecution.PortfolioProgramContext, cycleID string, strategy agentpaperexecution.PortfolioRuntimeContext) (string, error) {
	if strategy.Lane != multidaypaper.MultiDayLane {
		return cycleID + "-entry", nil
	}
	slot, ok := program.Slot(strategy.StrategyID, strategy.StrategyVersion)
	if !ok {
		return "", fmt.Errorf("multi-day strategy is absent from the active program")
	}
	return agentpaperexecution.PortfolioMultiDayEntryID(cycleID, slot), nil
}

// multiDayExitIdentityUsed reports whether this multi-day strategy already
// sent an exit (or its recovery) in the cycle. A multi-day lot exits under its
// slot's identity for the cycle, so a new lot opened after that exit would
// share it and its stop or close could only end in recovery; the strategy
// waits for the next exchange date instead.
func multiDayExitIdentityUsed(known func(string) bool, program agentpaperexecution.PortfolioProgramContext, cycleID string, strategy agentpaperexecution.PortfolioRuntimeContext) bool {
	slot, ok := program.Slot(strategy.StrategyID, strategy.StrategyVersion)
	if !ok {
		return true
	}
	return known(agentpaperexecution.PortfolioMultiDayExitID(cycleID, slot)) || known(fmt.Sprintf("%s-recovery-exit-%d", cycleID, slot))
}

// portfolioExitOrderID names a lot's own exit. A day-session day lot exits
// under its strategy's program slot so several lots never share an identity.
func portfolioExitOrderID(program agentpaperexecution.PortfolioProgramContext, cycleID string, held multidaypaper.Position, session multidaypaper.Session) (string, error) {
	if held.Lane != multidaypaper.MultiDayLane && session == multidaypaper.NightSession {
		return cycleID + "-exit", nil
	}
	slot, ok := program.Slot(held.StrategyID, held.StrategyVersion)
	if !ok {
		return "", fmt.Errorf("held strategy is absent from the active program")
	}
	if held.Lane == multidaypaper.MultiDayLane {
		return agentpaperexecution.PortfolioMultiDayExitID(cycleID, slot), nil
	}
	return agentpaperexecution.PortfolioDayExitID(cycleID, slot), nil
}

func activePortfolioOutput(program agentpaperexecution.PortfolioProgramContext, result agentpaperexecution.PortfolioRuntimeResult, extra map[string]any) map[string]any {
	output := map[string]any{"status": result.State, "release_id": program.OperationalReleaseID, "program_sha256": program.SHA256(), "ledger_revision": result.Revision, "day_lane_flat": result.DayLaneFlat, "day_lots": result.DayLots, "multi_day_held": result.MultiDayHeld, "pending_order": result.PendingOrder, "trading_day_aged": result.TradingDayAged, "simulation": true, "live_effect": "none"}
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

// portfolioOffsetExitByOrder decides whether a stopped offset lot may leave by
// its own order (Owner decision 2026-10-29). That order adds an account
// contract, so it needs what new risk needs: the active program and an event
// chain verified now. Otherwise the pair closes together virtually.
func portfolioOffsetExitByOrder(ctx context.Context, program agentpaperexecution.PortfolioProgramContext, db string) bool {
	return !program.RiskReducingOnly() && opsruntime.RequireVerifiedEvidence(ctx, db) == nil
}
