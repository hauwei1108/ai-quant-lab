package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

var replayIDPattern = regexp.MustCompile(`^agent-paper-replay-[0-9]{8}-[a-z0-9]{6,24}$`)

type ReplayEntryConfig struct {
	RepositoryRoot string
	WorkspaceRoot  string
	DecisionPath   string
	ReplayID       string
	OperationLog   operationlog.Recorder
	Now            func() time.Time
	newBroker      func(ShioajiBrokerConfig) (replayBroker, error)
}

type replayBroker interface {
	Broker
	Cleanup() error
}

type ReplayEntryResult struct {
	ReplayID               string `json:"replay_id"`
	OriginalCycleID        string `json:"original_cycle_id"`
	OriginalDecisionSHA256 string `json:"original_decision_sha256"`
	EntryAttempted         bool   `json:"entry_attempted"`
	ReplayOrderKnown       bool   `json:"replay_order_known"`
	FinalFlat              bool   `json:"final_flat"`
	Reconciled             bool   `json:"reconciled"`
	ReproducedFailure      bool   `json:"reproduced_failure"`
	FailureStage           string `json:"failure_stage,omitempty"`
	ErrorCode              string `json:"error_code,omitempty"`
	Simulation             bool   `json:"simulation"`
	LiveEffect             string `json:"live_effect"`
}

// ReplayAgentEntry exercises the production entry seam with an isolated
// Simulation cycle. It never writes the operational Paper SQLite and may only
// close an external position when the replay's own deterministic order ID is
// known to the Broker adapter.
func ReplayAgentEntry(ctx context.Context, config ReplayEntryConfig) (ReplayEntryResult, error) {
	result := ReplayEntryResult{ReplayID: config.ReplayID, Simulation: true, LiveEffect: "none"}
	if config.RepositoryRoot == "" || config.WorkspaceRoot == "" || config.DecisionPath == "" || !replayIDPattern.MatchString(config.ReplayID) {
		return result, ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	if config.OperationLog == nil {
		config.OperationLog = operationlog.Noop()
	}
	decision, err := agentpaper.LoadDecision(config.DecisionPath)
	if err != nil || agentpaper.ValidateDecision(config.RepositoryRoot, decision, decision.IssuedAt) != nil || decision.Phase != agentpaper.PhasePremarket || decision.Action != agentpaper.ActionEnter || !decision.Simulation || decision.LiveEffect != "none" {
		return result, fmt.Errorf("valid Simulation enter decision required for replay")
	}
	result.OriginalCycleID = decision.CycleID
	raw, err := os.ReadFile(config.DecisionPath)
	if err != nil {
		return result, err
	}
	digest := sha256.Sum256(raw)
	result.OriginalDecisionSHA256 = hex.EncodeToString(digest[:])
	replayDecision := decision
	replayDecision.CycleID = config.ReplayID

	newBroker := config.newBroker
	if newBroker == nil {
		newBroker = func(brokerConfig ShioajiBrokerConfig) (replayBroker, error) { return NewShioajiBroker(brokerConfig) }
	}
	broker, err := newBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: config.ReplayID, TaskID: "agent-paper-entry-replay", Now: config.Now})
	if err != nil {
		return result, err
	}
	defer broker.Cleanup()
	capture := operationlog.NewCaptureRecorder()
	operationRecorder := operationlog.Fanout(config.OperationLog, capture)
	journal := &replayJournal{recorder: operationRecorder, replayID: config.ReplayID, tradingDate: decision.TradingDate, now: config.Now}
	openingAt := time.Date(decision.IssuedAt.Year(), decision.IssuedAt.Month(), decision.IssuedAt.Day(), 8, 46, 0, 0, agentTaipei())
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: config.ReplayID, TaskID: "agent-paper-entry-replay", Broker: broker, Journal: journal, OpeningObservationAt: openingAt, TradingDate: decision.TradingDate, OperationMode: "replay", Replay: true, OperationLog: operationRecorder, Now: config.Now})
	if err != nil {
		return result, err
	}
	result.EntryAttempted = true
	fills, replayErr := executor.Open(ctx, replayDecision)
	if replayErr != nil {
		result.ReproducedFailure = true
		result.ErrorCode = operationErrorCode(replayErr)
		for _, event := range capture.Events() {
			if event.Status == "failed" {
				result.FailureStage, result.ErrorCode = event.Stage, event.ErrorCode
			}
		}
	}
	replayOrderID := config.ReplayID + "-entry"
	result.ReplayOrderKnown = broker.KnownOrder(replayOrderID)
	var cleanupErr error
	if result.ReplayOrderKnown {
		if replayErr == nil && fills > 0 {
			_, cleanupErr = executor.Close(context.WithoutCancel(ctx), "replay_cleanup")
		} else {
			if replayErr == nil {
				cleanupErr = executor.CancelPending(context.WithoutCancel(ctx), "replay_cleanup")
			} else {
				cleanupErr = executor.RecoverPendingForRiskReduction(context.WithoutCancel(ctx))
			}
			position, snapshotErr := broker.Snapshot(context.WithoutCancel(ctx), config.ReplayID)
			if snapshotErr != nil {
				cleanupErr = errors.Join(cleanupErr, snapshotErr)
			} else if position.Position != 0 {
				if adoptErr := executor.AdoptForRiskReducingClose(context.WithoutCancel(ctx), replayDecision); adoptErr != nil {
					cleanupErr = errors.Join(cleanupErr, adoptErr)
				} else if _, closeErr := executor.Close(context.WithoutCancel(ctx), "replay_cleanup"); closeErr != nil {
					cleanupErr = errors.Join(cleanupErr, closeErr)
				}
			}
		}
	}
	result.FinalFlat, err = executor.Reconcile(context.WithoutCancel(ctx))
	result.Reconciled = err == nil
	cleanupErr = errors.Join(cleanupErr, err)
	if !result.FinalFlat {
		cleanupErr = errors.Join(cleanupErr, ErrFinalPositionNotFlat)
	}
	return result, cleanupErr
}

type replayJournal struct {
	recorder    operationlog.Recorder
	replayID    string
	tradingDate string
	now         func() time.Time
}

func (j *replayJournal) Record(_ context.Context, state string, details map[string]any, at time.Time) error {
	if at.IsZero() {
		at = j.now()
	}
	j.recorder.Record(operationlog.Event{Mode: "replay", TradingDate: j.tradingDate, CycleID: j.replayID, Component: "evidence", Stage: "journal." + state, Status: "succeeded", OccurredAt: at, Replay: true, Details: details})
	return nil
}
