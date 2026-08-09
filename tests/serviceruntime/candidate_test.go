package serviceruntimetest

import (
	"context"
	"errors"
	"os"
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
	bundleConfig := filepath.Join(t.TempDir(), "config")
	if err := os.MkdirAll(bundleConfig, 0o700); err != nil {
		t.Fatal(err)
	}
	copyFile(t, filepath.Join(root, "config", "runtime", "tmf-paper-service-deployment-3b.json"), filepath.Join(bundleConfig, "runtime.json"))
	copyFile(t, filepath.Join(root, "workspace", "automation", "contracts", "tmf-experimental-paper-2.13.3.yaml"), filepath.Join(bundleConfig, "contract.yaml"))
	copyFile(t, filepath.Join(root, "rules", "calendars", "taifex-2026.json"), filepath.Join(bundleConfig, "calendar.json"))
	copyFile(t, filepath.Join(root, "tools", "REGISTRY.yaml"), filepath.Join(bundleConfig, "REGISTRY.yaml"))
	candidate, err := serviceruntime.LoadCandidate(filepath.Join(bundleConfig, "runtime.json"))
	if err != nil {
		t.Fatal(err)
	}
	if candidate.PlanCount() < 200 || candidate.JobCount() != candidate.PlanCount()*21 {
		t.Fatalf("plans=%d jobs=%d", candidate.PlanCount(), candidate.JobCount())
	}
	if err = candidate.Run(context.Background()); !errors.Is(err, serviceruntime.ErrOperationalQAPending) {
		t.Fatalf("Run() error=%v", err)
	}
	if candidate.StartAuthorized() {
		t.Fatal("Phase 3b candidate authorized SCM start")
	}
}

func copyFile(t *testing.T, source, target string) {
	t.Helper()
	content, err := os.ReadFile(source)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(target, content, 0o600); err != nil {
		t.Fatal(err)
	}
}
