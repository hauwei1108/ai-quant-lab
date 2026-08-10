package runtimedeploytest

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceruntime"
)

func TestStagedBundleHasProgramDataLayoutAndSelfContainedValidPlan(t *testing.T) {
	_, file, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("caller path unavailable")
	}
	root := filepath.Clean(filepath.Join(filepath.Dir(file), "..", ".."))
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
			{Name: "config/runtime.json", Source: filepath.Join(root, "config", "runtime", "tmf-paper-service-deployment-3b.json")},
			{Name: "config/contract.yaml", Source: filepath.Join(root, "workspace", "automation", "contracts", "tmf-experimental-paper-2.13.3.yaml")},
			{Name: "config/calendar.json", Source: filepath.Join(root, "rules", "calendars", "taifex-2026.json")},
			{Name: "config/REGISTRY.yaml", Source: filepath.Join(root, "tools", "REGISTRY.yaml")},
		},
	})
	if err != nil || !result.Wrote {
		t.Fatalf("Stage() result=%#v err=%v", result, err)
	}
	candidate, err := serviceruntime.LoadCandidate(filepath.Join(result.BundlePath, "config", "runtime.json"))
	if err != nil {
		t.Fatal(err)
	}
	if candidate.PlanCount() < 200 || candidate.JobCount() != candidate.PlanCount()*21 {
		t.Fatalf("plans=%d jobs=%d", candidate.PlanCount(), candidate.JobCount())
	}
}
