// Package scheduler 執行一組有限且注入的離線 Job；它沒有 Timer、Service 註冊、
// Automation、Paper、Live、Risk 或 Broker 存取權。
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
	// Execute 回傳要持久化的 Terminal Record；失敗時仍須回傳有效的 failed result，
	// 讓已 Claim 的 Job 可以被稽核並安全關閉。
	Execute(context.Context, Execution) (TerminalResult, error)
}
type LifecycleStore interface {
	Claim(context.Context, opsruntime.ClaimInput) (opsruntime.Claim, error)
	Terminal(context.Context, opsruntime.TerminalInput) (bool, error)
}

type Job struct {
	CycleID, ScheduleID, Session string
	ScheduledAt                  time.Time
	Lease                        time.Duration
	InputPath, EvidencePath      string
}

type Execution struct {
	Job   Job
	Token string
}

// TerminalResult 是由 Runtime 擁有的終態事實；Scheduler 只負責 Claim 與持久化，
// 不推論策略或交易結果。
type TerminalResult struct {
	Outcome, TransactionState, GovernanceState string
	ArtifactPath, ArtifactSHA256               string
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

// Run 只處理呼叫者提供的離線 Job；是否重複由呼叫者控制，
// 此方法不啟動 Timer，也不安裝正式排程。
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
		terminal, executeErr := s.executor.Execute(ctx, Execution{Job: job, Token: claim.Token})
		if err = validTerminalResult(terminal); err != nil {
			return result, err
		}
		_, err = s.store.Terminal(ctx, opsruntime.TerminalInput{CycleID: job.CycleID, ScheduleID: job.ScheduleID, Attempt: 1, Token: claim.Token, Outcome: terminal.Outcome, TransactionState: terminal.TransactionState, GovernanceState: terminal.GovernanceState, ArtifactPath: terminal.ArtifactPath, ArtifactSHA256: terminal.ArtifactSHA256, At: s.clock.Now()})
		if errors.Is(err, opsruntime.ErrExpired) {
			result.Expired++
			return result, err
		}
		if err != nil {
			return result, err
		}
		result.Executed++
		if executeErr != nil {
			return result, executeErr
		}
	}
	return result, nil
}

func validTerminalResult(value TerminalResult) error {
	if strings.TrimSpace(value.Outcome) == "" || strings.TrimSpace(value.TransactionState) == "" || strings.TrimSpace(value.GovernanceState) == "" {
		return fmt.Errorf("executor terminal result is incomplete")
	}
	if (value.ArtifactPath == "") != (value.ArtifactSHA256 == "") {
		return fmt.Errorf("executor terminal artifact is incomplete")
	}
	return nil
}

func knownSession(value string) bool {
	return value == "day" || value == "night" || value == "cross_midnight"
}
