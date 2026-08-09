// Package runtimetask 將 Host 啟動時載入的一份 Manifest 轉成有限、
// 由離線 Timer 驅動的執行；它不輪詢，也不建立循環規則。
package runtimetask

import (
	"context"
	"fmt"
	"os"
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeexecutor"
	"github.com/hauwei1108/ai-quant-lab/internal/schedulemanifest"
	"github.com/hauwei1108/ai-quant-lab/internal/scheduler"
)

type Clock interface{ Now() time.Time }
type Timer interface {
	Wait(context.Context, time.Time) error
}

type Config struct {
	ManifestPath, DBPath, RepositoryRoot string
	Clock                                Clock
	Timer                                Timer
	Executor                             scheduler.Executor
}

type Task struct{ config Config }

// New 建立單一有限任務。Manifest 只會在 Runtime Host 啟動 Run 時讀取一次。
func New(config Config) (*Task, error) {
	if strings.TrimSpace(config.ManifestPath) == "" || strings.TrimSpace(config.DBPath) == "" || strings.TrimSpace(config.RepositoryRoot) == "" {
		return nil, fmt.Errorf("runtime task requires manifest, database, and repository root")
	}
	if config.Clock == nil {
		config.Clock = wallClock{}
	}
	if config.Timer == nil {
		config.Timer = stdTimer{}
	}
	if config.Executor == nil {
		executor, err := runtimeexecutor.New(runtimeexecutor.ProductionRunner{}, config.RepositoryRoot)
		if err != nil {
			return nil, err
		}
		config.Executor = executor
	}
	return &Task{config: config}, nil
}

func (t *Task) Run(ctx context.Context) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	content, err := os.ReadFile(t.config.ManifestPath)
	if err != nil {
		return fmt.Errorf("read schedule manifest: %w", err)
	}
	manifest, err := schedulemanifest.Decode(content)
	if err != nil {
		return fmt.Errorf("decode schedule manifest: %w", err)
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: t.config.DBPath})
	if err != nil {
		return err
	}
	defer store.Close()
	recovery, err := store.Recover(ctx)
	if err != nil {
		return fmt.Errorf("recover ops runtime: %w", err)
	}
	if !recovery.IntegrityVerified {
		return fmt.Errorf("ops runtime event chain is invalid")
	}
	now := t.config.Clock.Now()
	cycle, err := store.OpenCycle(ctx, opsruntime.CycleInput{ReleaseID: manifest.ReleaseID, TradingDate: manifest.TradingDate, At: now})
	if err != nil {
		return fmt.Errorf("open offline cycle: %w", err)
	}
	jobs := make([]scheduler.Job, 0, len(manifest.Jobs))
	for _, item := range manifest.Jobs {
		status, err := store.ScheduleStatus(ctx, opsruntime.ScheduleStatusInput{CycleID: cycle.CycleID, ScheduleID: item.ScheduleID, At: now})
		if err != nil {
			return fmt.Errorf("read schedule status: %w", err)
		}
		switch status.State {
		case "terminal":
			continue
		case "active", "expired":
			return fmt.Errorf("restart refused: schedule %s is %s", item.ScheduleID, status.State)
		case "missing":
			jobs = append(jobs, scheduler.Job{CycleID: cycle.CycleID, ScheduleID: item.ScheduleID, Session: item.Session, ScheduledAt: item.ScheduledAt, Lease: item.Lease, InputPath: item.InputPath, EvidencePath: item.EvidencePath})
		default:
			return fmt.Errorf("restart refused: schedule %s state is invalid", item.ScheduleID)
		}
	}
	sort.SliceStable(jobs, func(i, j int) bool { return jobs[i].ScheduledAt.Before(jobs[j].ScheduledAt) })
	runner, err := scheduler.New(store, t.config.Clock, t.config.Executor)
	if err != nil {
		return err
	}
	for _, job := range jobs {
		if err := t.config.Timer.Wait(ctx, job.ScheduledAt); err != nil {
			return err
		}
		result, err := runner.Run(ctx, []scheduler.Job{job})
		if err != nil {
			return fmt.Errorf("run schedule %s: %w", job.ScheduleID, err)
		}
		if result.Duplicate != 0 {
			status, statusErr := store.ScheduleStatus(ctx, opsruntime.ScheduleStatusInput{CycleID: cycle.CycleID, ScheduleID: job.ScheduleID, At: t.config.Clock.Now()})
			if statusErr != nil {
				return fmt.Errorf("read duplicate schedule status: %w", statusErr)
			}
			if status.State != "terminal" {
				return fmt.Errorf("restart refused: duplicate schedule %s is %s", job.ScheduleID, status.State)
			}
		}
	}
	return nil
}

type wallClock struct{}

func (wallClock) Now() time.Time { return time.Now() }

type stdTimer struct{}

func (stdTimer) Wait(ctx context.Context, at time.Time) error {
	delay := time.Until(at)
	if delay <= 0 {
		return nil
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
