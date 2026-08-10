package main

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

func TestStageDryRunProducesReceiptWithoutWriting(t *testing.T) {
	dir := t.TempDir()
	binary := filepath.Join(dir, "service.exe")
	config := filepath.Join(dir, "runtime.json")
	contract := filepath.Join(dir, "contract.yaml")
	calendar := filepath.Join(dir, "calendar.json")
	registry := filepath.Join(dir, "REGISTRY.yaml")
	if err := os.WriteFile(binary, []byte("binary"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(config, []byte("config"), 0o600); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{contract, calendar, registry} {
		if err := os.WriteFile(path, []byte(path), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	var output bytes.Buffer
	code := run([]string{"stage", "--version", "phase-3b", "--release", "phase-3b", "--plan-sha256", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "--root", filepath.Join(dir, "staging"), "--binary", binary, "--config", config, "--contract", contract, "--calendar", calendar, "--registry", registry, "--dry-run"}, &output)
	if code != 0 || output.Len() == 0 {
		t.Fatalf("code=%d output=%q", code, output.String())
	}
	if _, err := os.Stat(filepath.Join(dir, "staging", "phase-3b")); !os.IsNotExist(err) {
		t.Fatal("dry-run wrote staging bundle")
	}
}

func TestVerifyUsesReplaceableReadOnlySCMSeam(t *testing.T) {
	var output bytes.Buffer
	code := runWithSCM([]string{"verify", "--service", "AIQuantLabRuntime"}, &output, fakeInspector{})
	if code != 0 || output.Len() == 0 {
		t.Fatalf("code=%d output=%q", code, output.String())
	}
}

type fakeInspector struct{}

func (fakeInspector) Run(string, *windowsscm.Controller) error { return nil }
func (fakeInspector) Inspect(name string) (windowsscm.Registration, error) {
	return windowsscm.Registration{Name: name, ServiceType: "WIN32_OWN_PROCESS", CommandLine: `C:\ProgramData\AIQuantLab\bin\quant-runtime-service.exe --service --config C:\ProgramData\AIQuantLab\config\runtime.json`, Account: `NT AUTHORITY\LocalService`, StartType: "Manual", State: "Stopped"}, nil
}

func TestStageParserRejectsApplyOrStartSurface(t *testing.T) {
	for _, arguments := range [][]string{{"apply"}, {"start"}, {"stage", "--version", "v"}} {
		if _, ok := parseStage(arguments); ok {
			t.Fatalf("accepted %#v", arguments)
		}
	}
}
