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

// ObserveAgentPaperPosition is read-only. It uses the existing simulation-only
// Broker Gateway and never submits, cancels, or reconciles an order.
func ObserveAgentPaperPosition(ctx context.Context, repositoryRoot, workspaceRoot, taskID string, now func() time.Time) (PaperPositionObservation, error) {
	if repositoryRoot == "" || workspaceRoot == "" || taskID == "" {
		return PaperPositionObservation{}, ErrInvalidRequest
	}
	if now == nil {
		now = time.Now
	}
	at := now().In(agentTaipei())
	cycleID := "agent-paper-status-" + at.Format("20060102T150405")
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: repositoryRoot, WorkspaceRoot: workspaceRoot, CycleID: cycleID, TaskID: taskID, Now: now})
	if err != nil {
		return PaperPositionObservation{}, err
	}
	defer broker.Cleanup()
	snapshot, err := broker.Snapshot(ctx, cycleID)
	if err != nil || !validSnapshot(snapshot, now().In(agentTaipei())) || snapshot.Position < -1 || snapshot.Position > 1 {
		return PaperPositionObservation{}, fmt.Errorf("%w: Paper position observation", ErrBrokerStateUnknown)
	}
	return PaperPositionObservation{Verified: true, Contracts: snapshot.Position, AsOf: snapshot.AsOf}, nil
}
