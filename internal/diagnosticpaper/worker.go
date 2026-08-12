package diagnosticpaper

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

type WorkerConfig struct {
	RepositoryRoot string
	WorkspaceRoot  string
	DBPath         string
	Now            func() time.Time
}

type Worker struct{ config WorkerConfig }

func NewWorker(config WorkerConfig) (*Worker, error) {
	if config.RepositoryRoot == "" || config.WorkspaceRoot == "" || config.DBPath == "" {
		return nil, ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	return &Worker{config: config}, nil
}

func (w *Worker) RunPending(ctx context.Context) (bool, error) {
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: w.config.DBPath})
	if err != nil {
		return false, err
	}
	defer store.Close()
	work, err := store.PendingDiagnosticPaper(ctx)
	if errors.Is(err, opsruntime.ErrNoPendingDiagnosticPaper) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	submission, err := DecodeSubmission(work.RequestJSON)
	if err != nil {
		return true, err
	}
	resumeState := work.State
	if resumeState == StateFailedClosed {
		if value, ok := work.Details["resume_state"].(string); ok {
			resumeState = value
		} else {
			return true, ErrBrokerStateUnknown
		}
	}
	request, err := submission.Request(resumeState)
	if err != nil {
		return true, err
	}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: w.config.RepositoryRoot, WorkspaceRoot: w.config.WorkspaceRoot, CycleID: request.CycleID, TaskID: request.TaskID, Now: w.config.Now})
	if err != nil {
		return true, err
	}
	journal := &opsJournal{store: store, cycleID: request.CycleID, now: w.config.Now, resumeState: resumeState}
	cycle, err := New(broker, journal, wallClock{now: w.config.Now})
	if err != nil {
		return true, err
	}
	_, err = cycle.Run(ctx, request)
	if err != nil {
		return true, err
	}
	if err = broker.Cleanup(); err != nil {
		return true, fmt.Errorf("diagnostic paper completed safely but temporary artifact cleanup failed: %w", err)
	}
	return true, nil
}

type opsJournal struct {
	store       *opsruntime.Store
	cycleID     string
	now         func() time.Time
	resumeState string
}

func (j *opsJournal) Record(ctx context.Context, state string, details map[string]any, at time.Time) error {
	if state == StateFailedClosed {
		copy := make(map[string]any, len(details)+1)
		for key, value := range details {
			copy[key] = value
		}
		copy["resume_state"] = j.resumeState
		details = copy
	} else {
		j.resumeState = state
	}
	mapped, ok := map[string]string{
		StateSubmitted:       opsruntime.DiagnosticPaperSubmitted,
		StateRiskApproved:    opsruntime.DiagnosticPaperRiskApproved,
		StateEntrySubmitted:  opsruntime.DiagnosticPaperEntrySubmitted,
		StateEntryReconciled: opsruntime.DiagnosticPaperEntryReconciled,
		StateExitSubmitted:   opsruntime.DiagnosticPaperExitSubmitted,
		StateExitReconciled:  opsruntime.DiagnosticPaperExitReconciled,
		StateCompleted:       opsruntime.DiagnosticPaperCompleted,
		StateFailedClosed:    opsruntime.DiagnosticPaperFailedClosed,
	}[state]
	if !ok {
		return fmt.Errorf("unknown diagnostic paper state")
	}
	return j.store.RecordDiagnosticPaperState(ctx, opsruntime.DiagnosticPaperStateChange{CycleID: j.cycleID, State: mapped, Details: details, At: at})
}

type wallClock struct{ now func() time.Time }

func (c wallClock) Now() time.Time { return c.now().In(time.FixedZone("Asia/Taipei", 8*60*60)) }
func (c wallClock) Wait(ctx context.Context, until time.Time) error {
	delay := time.Until(until)
	if delay <= 0 {
		return ctx.Err()
	}
	timer := time.NewTimer(delay)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return nil
	}
}
