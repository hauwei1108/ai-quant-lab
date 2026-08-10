package serviceruntimetest

import (
	"context"
	"errors"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/serviceruntime"
	"github.com/hauwei1108/ai-quant-lab/tests/testsupport"
)

func TestCandidateLoadsFiniteAnnualPlanAndFailsClosedBeforeOperationalQA(t *testing.T) {
	fixture := testsupport.WriteRuntimeBundle(t, t.TempDir())
	candidate, err := serviceruntime.LoadCandidate(fixture.Config)
	if err != nil {
		t.Fatal(err)
	}
	if candidate.PlanCount() != 1 || candidate.JobCount() != candidate.PlanCount()*21 {
		t.Fatalf("plans=%d jobs=%d", candidate.PlanCount(), candidate.JobCount())
	}
	if err = candidate.Run(context.Background()); !errors.Is(err, serviceruntime.ErrOperationalQAPending) {
		t.Fatalf("Run() error=%v", err)
	}
	if candidate.StartAuthorized() {
		t.Fatal("Phase 3b candidate authorized SCM start")
	}
}
