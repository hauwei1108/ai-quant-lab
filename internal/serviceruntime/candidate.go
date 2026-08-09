// Package serviceruntime 擁有維持 Stopped 的 Phase 3b Windows Service 候選。
// 它在程序啟動時驗證並凍結完整年度 Schedule Plan；Phase 3c 提供
// Operational QA Gate 前，不能執行任何 trigger。
package serviceruntime

import (
	"context"
	"errors"
	"fmt"

	"github.com/hauwei1108/ai-quant-lab/internal/serviceplan"
)

var ErrOperationalQAPending = errors.New("Phase 3c Operational QA 尚未通過")

type Candidate struct {
	plans    []serviceplan.Plan
	jobCount int
}

func LoadCandidate(configPath string) (*Candidate, error) {
	loaded, err := serviceplan.Load(configPath)
	if err != nil {
		return nil, fmt.Errorf("載入 Windows Service Schedule Plan：%w", err)
	}
	plans, err := loaded.ExpandRange()
	if err != nil {
		return nil, fmt.Errorf("展開 Windows Service Schedule Plan：%w", err)
	}
	if len(plans) == 0 {
		return nil, errors.New("Windows Service Schedule Plan 沒有交易日")
	}
	jobs := 0
	for _, plan := range plans {
		jobs += len(plan.Jobs)
	}
	return &Candidate{plans: plans, jobCount: jobs}, nil
}

func (c *Candidate) PlanCount() int        { return len(c.plans) }
func (c *Candidate) JobCount() int         { return c.jobCount }
func (c *Candidate) StartAuthorized() bool { return false }

// Run 固定 fail closed。Phase 3c 必須以 hash-bound Operational QA Decision
// 取代此 Gate，任何 Schedule trigger 才能開始執行。
func (c *Candidate) Run(ctx context.Context) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	return ErrOperationalQAPending
}
