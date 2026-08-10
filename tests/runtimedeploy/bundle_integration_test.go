package runtimedeploytest

import (
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceruntime"
	"github.com/hauwei1108/ai-quant-lab/tests/testsupport"
)

func TestStagedBundleHasProgramDataLayoutAndSelfContainedValidPlan(t *testing.T) {
	fixture := testsupport.WriteRuntimeBundle(t, t.TempDir())
	binary := filepath.Join(t.TempDir(), "quant-runtime-service.exe")
	if err := os.WriteFile(binary, []byte("candidate-binary"), 0o600); err != nil {
		t.Fatal(err)
	}
	result, err := runtimedeploy.Stage(runtimedeploy.StageRequest{
		Version:     "phase-3b-integration",
		ReleaseID:   "phase-3b-integration",
		PlanSHA256:  "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		StagingRoot: filepath.Join(t.TempDir(), "staging"),
		Files: []runtimedeploy.BundleFile{
			{Name: "bin/quant-runtime-service.exe", Source: binary},
			{Name: "config/runtime.json", Source: fixture.Config},
			{Name: "config/contract.yaml", Source: fixture.Contract},
			{Name: "config/calendar.json", Source: fixture.Calendar},
			{Name: "config/REGISTRY.yaml", Source: fixture.Registry},
		},
	})
	if err != nil || !result.Wrote {
		t.Fatalf("Stage() result=%#v err=%v", result, err)
	}
	candidate, err := serviceruntime.LoadCandidate(filepath.Join(result.BundlePath, "config", "runtime.json"))
	if err != nil {
		t.Fatal(err)
	}
	if candidate.PlanCount() != 1 || candidate.JobCount() != candidate.PlanCount()*21 {
		t.Fatalf("plans=%d jobs=%d", candidate.PlanCount(), candidate.JobCount())
	}
}
