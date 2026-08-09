// Package scheduler runs a finite, injected set of offline jobs.  It has no
// timer, service registration, Automation, Paper, Live, Risk, or Broker access.
package scheduler

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

type Clock interface{ Now() time.Time }
type Executor interface {
	Execute(context.Context, Execution) error
}
type LifecycleStore interface {
	Claim(context.Context, opsruntime.ClaimInput) (opsruntime.Claim, error)
	Terminal(context.Context, opsruntime.TerminalInput) (bool, error)
}

type Job struct {
	CycleID, ScheduleID, Session string
	ScheduledAt                  time.Time
	Lease                        time.Duration
}

type Execution struct {
	Job   Job
	Token string
}

type Result struct{ Executed, NotDue, Duplicate, Expired int }

type Scheduler struct {
	store    LifecycleStore
	clock    Clock
	executor Executor
}

func New(store LifecycleStore, clock Clock, executor Executor) (*Scheduler, error) {
	if store == nil || clock == nil || executor == nil {
		return nil, fmt.Errorf("scheduler requires store, clock, and executor")
	}
	return &Scheduler{store: store, clock: clock, executor: executor}, nil
}

// Run handles only the supplied offline jobs.  The caller controls repetition;
// this method neither starts a timer nor installs a formal schedule.
func (s *Scheduler) Run(ctx context.Context, jobs []Job) (Result, error) {
	var result Result
	for _, job := range jobs {
		if err := ctx.Err(); err != nil {
			return result, err
		}
		if !knownSession(job.Session) || strings.TrimSpace(job.CycleID) == "" || strings.TrimSpace(job.ScheduleID) == "" || job.ScheduledAt.IsZero() || job.Lease <= 0 {
			return result, fmt.Errorf("invalid offline schedule job")
		}
		now := s.clock.Now()
		if job.ScheduledAt.After(now) {
			result.NotDue++
			continue
		}
		claim, err := s.store.Claim(ctx, opsruntime.ClaimInput{CycleID: job.CycleID, ScheduleID: job.ScheduleID, Claimant: "offline-scheduler", Attempt: 1, ScheduledAt: job.ScheduledAt, At: now, Lease: job.Lease})
		if errors.Is(err, opsruntime.ErrConflict) {
			result.Duplicate++
			continue
		}
		if err != nil {
			return result, err
		}
		if err = s.executor.Execute(ctx, Execution{Job: job, Token: claim.Token}); err != nil {
			return result, err
		}
		_, err = s.store.Terminal(ctx, opsruntime.TerminalInput{CycleID: job.CycleID, ScheduleID: job.ScheduleID, Attempt: 1, Token: claim.Token, Outcome: "offline_complete", TransactionState: "transaction_safe", GovernanceState: "development", At: s.clock.Now()})
		if errors.Is(err, opsruntime.ErrExpired) {
			result.Expired++
			return result, err
		}
		if err != nil {
			return result, err
		}
		result.Executed++
	}
	return result, nil
}

func knownSession(value string) bool {
	return value == "day" || value == "night" || value == "cross_midnight"
}
