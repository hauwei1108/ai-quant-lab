package agentpaperexecution

import (
	"context"
	"fmt"
	"time"
)

type PaperPositionObservation struct {
	Verified  bool      `json:"verified"`
	Contracts int       `json:"contracts"`
	AsOf      time.Time `json:"as_of"`
}

type positionObservationBrokerFactory func(ShioajiBrokerConfig) (*ShioajiBroker, error)

// ObserveAgentPaperProfitLoss uses a private, risk-reducing context so a report
// cannot replace the session's context. No order or reconciliation is issued.
func ObserveAgentPaperProfitLoss(ctx context.Context, repositoryRoot, workspaceRoot, taskID, tradingDate string, now func() time.Time) (map[string]any, error) {
	return observeAgentPaperProfitLoss(ctx, repositoryRoot, workspaceRoot, taskID, tradingDate, now, NewShioajiBroker)
}

func observeAgentPaperProfitLoss(ctx context.Context, repositoryRoot, workspaceRoot, taskID, tradingDate string, now func() time.Time, newBroker positionObservationBrokerFactory) (map[string]any, error) {
	if now == nil {
		now = time.Now
	}
	date, err := time.Parse(time.DateOnly, tradingDate)
	if err != nil {
		return nil, ErrInvalidRequest
	}
	broker, err := newBroker(ShioajiBrokerConfig{RepositoryRoot: repositoryRoot, WorkspaceRoot: workspaceRoot, CycleID: "agent-paper-" + date.Format("20060102"), TaskID: taskID, Now: now, RiskReducingOnly: true})
	if err != nil {
		return nil, err
	}
	defer broker.Cleanup()
	result, err := broker.run(ctx, "simulation-profit-loss", "--context", broker.contextPath, "--trading-date", tradingDate, "--format", "json")
	if err != nil {
		return nil, err
	}
	if result.Data["trading_date"] != tradingDate || result.Data["simulation"] != true || result.Data["production_accessed"] != false || result.Data["read_only"] != true {
		return nil, ErrBrokerStateUnknown
	}
	return result.Data, nil
}

// ObserveAgentPaperPosition is read-only. It uses the existing simulation-only
// Broker Gateway and never submits, cancels, or reconciles an order.
func ObserveAgentPaperPosition(ctx context.Context, repositoryRoot, workspaceRoot, taskID string, now func() time.Time) (PaperPositionObservation, error) {
	return observeAgentPaperPosition(ctx, repositoryRoot, workspaceRoot, taskID, now, NewShioajiBroker)
}

func observeAgentPaperPosition(ctx context.Context, repositoryRoot, workspaceRoot, taskID string, now func() time.Time, newBroker positionObservationBrokerFactory) (PaperPositionObservation, error) {
	if repositoryRoot == "" || workspaceRoot == "" || taskID == "" {
		return PaperPositionObservation{}, ErrInvalidRequest
	}
	if now == nil {
		now = time.Now
	}
	at := now().In(agentTaipei())
	cycleID := "agent-paper-" + at.Format("20060102")
	broker, err := newBroker(ShioajiBrokerConfig{RepositoryRoot: repositoryRoot, WorkspaceRoot: workspaceRoot, CycleID: cycleID, TaskID: taskID, Now: now})
	if err != nil {
		return PaperPositionObservation{}, err
	}
	snapshot, err := broker.Snapshot(ctx, cycleID)
	if err != nil || !validSnapshot(snapshot, now().In(agentTaipei())) || snapshot.Position < -1 || snapshot.Position > 1 {
		return PaperPositionObservation{}, fmt.Errorf("%w: Paper position observation", ErrBrokerStateUnknown)
	}
	return PaperPositionObservation{Verified: true, Contracts: snapshot.Position, AsOf: snapshot.AsOf}, nil
}
