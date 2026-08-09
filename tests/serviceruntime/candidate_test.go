package serviceruntimetest

import (
	"context"
	"errors"
	"path/filepath"
	"runtime"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/serviceruntime"
)

func TestCandidateLoadsFiniteAnnualPlanAndFailsClosedBeforeOperationalQA(t *testing.T) {
	_, file, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("caller path unavailable")
	}
	root := filepath.Clean(filepath.Join(filepath.Dir(file), "..", ".."))
	candidate, err := serviceruntime.LoadCandidate(filepath.Join(root, "config", "runtime", "tmf-paper-service-candidate-3b.json"))
	if err != nil {
		t.Fatal(err)
	}
	if candidate.PlanCount() < 200 || candidate.JobCount() != candidate.PlanCount()*21 {
		t.Fatalf("plans=%d jobs=%d", candidate.PlanCount(), candidate.JobCount())
	}
	if err = candidate.Run(context.Background()); !errors.Is(err, serviceruntime.ErrOperationalQAPending) {
		t.Fatalf("Run() error=%v", err)
	}
}
