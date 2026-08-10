package main

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

func TestParseArgumentsRequiresExplicitManifestAndDatabase(t *testing.T) {
	manifest, database, ok := parseArguments([]string{"--manifest", "schedule.json", "--db", "runtime.db"})
	if !ok || manifest != "schedule.json" || database != "runtime.db" {
		t.Fatalf("manifest=%q database=%q ok=%v", manifest, database, ok)
	}
	if _, _, ok := parseArguments([]string{"--manifest", "schedule.json"}); ok {
		t.Fatal("partial arguments were accepted")
	}
}

func TestPhase3bCandidateRejectsBeforeCallingSCMDispatcher(t *testing.T) {
	scm := &fakeSCM{}
	if code := runServiceCandidate(fakeCandidate{}, scm); code != 1 || scm.runCalls != 0 {
		t.Fatalf("code=%d SCM runs=%d", code, scm.runCalls)
	}
}

type fakeCandidate struct{}

func (fakeCandidate) Run(context.Context) error { return nil }
func (fakeCandidate) StartAuthorized() bool     { return false }

type fakeSCM struct{ runCalls int }

func (s *fakeSCM) Run(string, *windowsscm.Controller) error {
	s.runCalls++
	return nil
}
func (*fakeSCM) Inspect(string) (windowsscm.Registration, error) {
	return windowsscm.Registration{}, nil
}

func TestParseServiceArgumentsRequiresExplicitConfig(t *testing.T) {
	config, ok := parseServiceArguments([]string{"--service", "--config", "runtime.json"})
	if !ok || config != "runtime.json" {
		t.Fatalf("config=%q ok=%v", config, ok)
	}
	for _, arguments := range [][]string{{"--service"}, {"--service", "--config", ""}, {"--config", "runtime.json", "--service"}} {
		if _, ok = parseServiceArguments(arguments); ok {
			t.Fatalf("accepted %#v", arguments)
		}
	}
}

func TestServiceRunsOnlyBoundedZeroTransactionPreCanaryQASmoke(t *testing.T) {
	_, file, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("caller path unavailable")
	}
	root := filepath.Clean(filepath.Join(filepath.Dir(file), "..", ".."))
	binary := filepath.Join(t.TempDir(), "quant-runtime-service.exe")
	if err := os.WriteFile(binary, []byte("candidate"), 0o600); err != nil {
		t.Fatal(err)
	}
	const planSHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	staged, err := runtimedeploy.Stage(runtimedeploy.StageRequest{Version: "go-agent-runtime-phase-3c", ReleaseID: "go-agent-runtime-phase-3c", PlanSHA256: planSHA, StagingRoot: filepath.Join(t.TempDir(), "staging"), Files: []runtimedeploy.BundleFile{{Name: "bin/quant-runtime-service.exe", Source: binary}, {Name: "config/runtime.json", Source: filepath.Join(root, "config", "runtime", "tmf-paper-service-deployment-3b.json")}, {Name: "config/contract.yaml", Source: filepath.Join(root, "workspace", "automation", "contracts", "tmf-experimental-paper-2.13.3.yaml")}, {Name: "config/calendar.json", Source: filepath.Join(root, "rules", "calendars", "taifex-2026.json")}, {Name: "config/REGISTRY.yaml", Source: filepath.Join(root, "tools", "REGISTRY.yaml")}}})
	if err != nil {
		t.Fatal(err)
	}
	binding, err := runtimedeploy.InspectBundle(staged.BundlePath)
	if err != nil {
		t.Fatal(err)
	}
	authorization := fmt.Sprintf(`{"operational_qa_decision_artifact_schema_version":1,"target":"pre_canary_qa_smoke","release_id":"go-agent-runtime-phase-3c","result":"passed","can_enter_canary":false,"offline_release_preflight":"passed","zero_transaction_only":true,"release_canary_state":"frozen","plan":{"sha256":"%s"},"bundle_manifest_sha256":"%s","config_sha256":"%s","capital_effect":"none","execution_authorization":false,"investment_decision":false,"live_effect":"none","paper_expansion_permitted":false,"risk_approval":false,"broker_authority_changed":false}`, binding.PlanSHA256, binding.BundleManifestSHA256, binding.ConfigSHA256)
	configPath := filepath.Join(staged.BundlePath, "config", "runtime.json")
	if err = os.WriteFile(filepath.Join(filepath.Dir(configPath), "pre-canary-qa-smoke.json"), []byte(authorization), 0o600); err != nil {
		t.Fatal(err)
	}
	scm := &startingSCM{}
	if code := runService(configPath, scm); code != 0 || scm.runCalls != 1 {
		t.Fatalf("code=%d calls=%d", code, scm.runCalls)
	}
	receipt, err := os.ReadFile(filepath.Join(filepath.Dir(configPath), "pre-canary-qa-smoke-receipt.json"))
	if err != nil || !strings.Contains(string(receipt), `"zero_transaction_only":true`) || !strings.Contains(string(receipt), `"schedule_triggers_started":false`) {
		t.Fatalf("receipt=%q err=%v", receipt, err)
	}
}

type startingSCM struct{ runCalls int }

func (s *startingSCM) Run(_ string, controller *windowsscm.Controller) error {
	s.runCalls++
	if err := controller.Start(context.Background()); err != nil {
		return err
	}
	return controller.Wait(context.Background())
}
func (*startingSCM) Inspect(string) (windowsscm.Registration, error) {
	return windowsscm.Registration{}, nil
}
