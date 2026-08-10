package serviceruntime

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceplan"
)

type Timer interface {
	C() <-chan time.Time
	Stop() bool
}
type Clock interface {
	Now() time.Time
	NewTimer(at time.Time) Timer
}
type TriggerExecutor interface {
	Execute(context.Context, serviceplan.Job, serviceplan.Occurrence) error
}
type QASmokeReceipt struct {
	SchemaVersion           int
	Kind                    string
	Binding                 releaseauth.Binding
	AuthorizationSHA256     string
	ZeroTransactionOnly     bool
	ScheduleTriggersStarted bool
}
type QASmokeReceiptSink interface{ Write(QASmokeReceipt) error }

type scheduledOccurrence struct {
	job        serviceplan.Job
	occurrence serviceplan.Occurrence
}
type FiniteScheduler struct {
	clock       Clock
	executor    TriggerExecutor
	occurrences []scheduledOccurrence
}

// NewFiniteScheduler 只接受啟動時凍結的年度 Plan；沒有資料來源、Broker 或策略
// 判斷。正式 executor 尚未提供時，Candidate 會在 Run 前 fail closed。
func NewFiniteScheduler(plans []serviceplan.Plan, clock Clock, executor TriggerExecutor) (*FiniteScheduler, error) {
	if clock == nil || executor == nil {
		return nil, errors.New("scheduler clock and trigger executor are required")
	}
	occurrences := make([]scheduledOccurrence, 0)
	for _, plan := range plans {
		for _, job := range plan.Jobs {
			if job.ScheduledAt.IsZero() || job.TradingDate != plan.TradingDate {
				return nil, errors.New("finite schedule plan is invalid")
			}
			for _, occurrence := range job.Occurrences() {
				occurrences = append(occurrences, scheduledOccurrence{job: job, occurrence: occurrence})
			}
		}
	}
	if len(occurrences) == 0 {
		return nil, errors.New("finite schedule has no trigger")
	}
	sort.SliceStable(occurrences, func(i, j int) bool {
		if occurrences[i].occurrence.At.Equal(occurrences[j].occurrence.At) {
			return occurrences[i].occurrence.ID < occurrences[j].occurrence.ID
		}
		return occurrences[i].occurrence.At.Before(occurrences[j].occurrence.At)
	})
	return &FiniteScheduler{clock: clock, executor: executor, occurrences: occurrences}, nil
}

func (s *FiniteScheduler) Run(ctx context.Context) error {
	if s == nil || s.clock == nil || s.executor == nil {
		return ErrProductionTriggerExecutorUnavailable
	}
	for _, item := range s.occurrences {
		if err := ctx.Err(); err != nil {
			return err
		}
		timer := s.clock.NewTimer(item.occurrence.At)
		if timer == nil {
			return errors.New("scheduler timer is required")
		}
		select {
		case <-ctx.Done():
			timer.Stop()
			return ctx.Err()
		case <-timer.C():
		}
		if err := s.executor.Execute(ctx, item.job, item.occurrence); err != nil {
			return fmt.Errorf("schedule trigger %s: %w", item.occurrence.ID, err)
		}
	}
	return nil
}
