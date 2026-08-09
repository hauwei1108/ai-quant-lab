// Package serviceruntime owns the stopped Phase 3b Windows Service candidate.
// It validates and freezes the complete annual Schedule Plan at process startup,
// but cannot execute a trigger until Phase 3c supplies an Operational QA gate.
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

func (c *Candidate) PlanCount() int { return len(c.plans) }
func (c *Candidate) JobCount() int  { return c.jobCount }

// Run intentionally fails closed. Phase 3c must replace this gate with a
// hash-bound Operational QA decision before any scheduled trigger can execute.
func (c *Candidate) Run(ctx context.Context) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	return ErrOperationalQAPending
}
