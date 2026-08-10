package runtimedeploytest

import (
	"errors"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
)

func TestDryRunStagesNothing(t *testing.T) {
	dir := t.TempDir()
	binary := write(t, dir, "quant-runtime-service.exe", "binary")
	config := write(t, dir, "runtime.json", "config")
	contract := write(t, dir, "contract.yaml", "contract")
	calendar := write(t, dir, "calendar.json", "calendar")
	registry := write(t, dir, "REGISTRY.yaml", "registry")
	result, err := runtimedeploy.Stage(runtimedeploy.StageRequest{Version: "candidate-1", ReleaseID: "candidate-1", PlanSHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", StagingRoot: filepath.Join(dir, "staging"), Files: []runtimedeploy.BundleFile{{Name: "bin/quant-runtime-service.exe", Source: binary}, {Name: "config/runtime.json", Source: config}, {Name: "config/contract.yaml", Source: contract}, {Name: "config/calendar.json", Source: calendar}, {Name: "config/REGISTRY.yaml", Source: registry}}, DryRun: true})
	if err != nil {
		t.Fatal(err)
	}
	if result.Wrote || result.ManifestSHA256 == "" {
		t.Fatalf("result=%#v", result)
	}
	if _, err = os.Stat(result.BundlePath); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("dry run wrote bundle")
	}
}

func TestAtomicReplaceRollbackAndProgramDataApplyFailClosed(t *testing.T) {
	dir := t.TempDir()
	target := filepath.Join(dir, "current")
	staged := filepath.Join(dir, "staged")
	if err := os.MkdirAll(target, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(staged, 0o700); err != nil {
		t.Fatal(err)
	}
	write(t, target, "marker.txt", "old")
	write(t, staged, "marker.txt", "new")
	rollback, err := runtimedeploy.ReplaceAtomically(target, staged)
	if err != nil {
		t.Fatal(err)
	}
	if got := read(t, filepath.Join(target, "marker.txt")); got != "new" {
		t.Fatalf("target=%q", got)
	}
	if err = runtimedeploy.Rollback(target, rollback); err != nil {
		t.Fatal(err)
	}
	if got := read(t, filepath.Join(target, "marker.txt")); got != "old" {
		t.Fatalf("rollback=%q", got)
	}
	if _, err = runtimedeploy.ReplaceAtomically(`C:\ProgramData\AIQuantLab`, staged); !errors.Is(err, runtimedeploy.ErrPreflightAuthorizationRequired) {
		t.Fatalf("ProgramData err=%v", err)
	}
}

func TestRegistrationRequiresExactManualStoppedLocalServiceAndNeverStarts(t *testing.T) {
	valid := runtimedeploy.ServiceRegistration{Name: "AIQuantLabRuntime", ServiceType: "WIN32_OWN_PROCESS", CommandLine: `C:\ProgramData\AIQuantLab\bin\quant-runtime-service.exe --service --config C:\ProgramData\AIQuantLab\config\runtime.json`, Account: `NT AUTHORITY\LocalService`, StartType: "Manual", State: "Stopped"}
	if err := runtimedeploy.VerifyRegistration(valid); err != nil {
		t.Fatal(err)
	}
	valid.State = "Running"
	if err := runtimedeploy.VerifyRegistration(valid); err == nil {
		t.Fatal("running registration accepted")
	}
}

func write(t *testing.T, dir, name, content string) string {
	t.Helper()
	path := filepath.Join(dir, name)
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}
func read(t *testing.T, path string) string {
	t.Helper()
	content, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return string(content)
}
