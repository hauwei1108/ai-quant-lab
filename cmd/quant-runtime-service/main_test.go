package main

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
	"github.com/hauwei1108/ai-quant-lab/tests/testsupport"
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

func TestParseGmailOAuthBootstrapArgumentsRequiresPublicClientIDAndExplicitArtifact(t *testing.T) {
	request, ok := parseGmailOAuthBootstrapArguments([]string{"--gmail-oauth-bootstrap", "--client-id", "desktop-client", "--request-artifact", `C:\ProgramData\AI Quant Lab\gmail-oauth-request.json`})
	if !ok || request.clientID != "desktop-client" || request.artifactPath != `C:\ProgramData\AI Quant Lab\gmail-oauth-request.json` {
		t.Fatalf("request=%+v ok=%v", request, ok)
	}
	for _, arguments := range [][]string{
		{"--gmail-oauth-bootstrap"},
		{"--gmail-oauth-bootstrap", "--client-id", "desktop-client"},
		{"--gmail-oauth-bootstrap", "--client-id", "", "--request-artifact", `C:\request.json`},
		{"--gmail-oauth-bootstrap", "--client-id", "desktop-client", "--request-artifact", "relative.json"},
	} {
		if _, ok := parseGmailOAuthBootstrapArguments(arguments); ok {
			t.Fatalf("accepted %#v", arguments)
		}
	}
}

func TestServiceRunsOnlyBoundedZeroTransactionPreCanaryQASmoke(t *testing.T) {
	fixture := testsupport.WriteRuntimeBundle(t, t.TempDir())
	binary := filepath.Join(t.TempDir(), "quant-runtime-service.exe")
	if err := os.WriteFile(binary, []byte("candidate"), 0o600); err != nil {
		t.Fatal(err)
	}
	const planSHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	staged, err := runtimedeploy.Stage(runtimedeploy.StageRequest{Version: "go-agent-runtime-phase-3c", ReleaseID: "go-agent-runtime-phase-3c", PlanSHA256: planSHA, StagingRoot: filepath.Join(t.TempDir(), "staging"), Files: []runtimedeploy.BundleFile{{Name: "bin/quant-runtime-service.exe", Source: binary}, {Name: "config/runtime.json", Source: fixture.Config}, {Name: "config/contract.yaml", Source: fixture.Contract}, {Name: "config/calendar.json", Source: fixture.Calendar}, {Name: "config/REGISTRY.yaml", Source: fixture.Registry}}})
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
	if _, err := os.Stat(filepath.Join(filepath.Dir(configPath), "pre-canary-qa-smoke-receipt.json")); !os.IsNotExist(err) {
		t.Fatalf("service wrote unproven lifecycle receipt: %v", err)
	}
}

type startingSCM struct{ runCalls int }

func (s *startingSCM) Run(_ string, controller *windowsscm.Controller) error {
	s.runCalls++
	if err := controller.Start(context.Background()); err != nil {
		return err
	}
	controller.Handle(windowsscm.ControlStop)
	_ = controller.Wait(context.Background())
	return nil
}
func (*startingSCM) Inspect(string) (windowsscm.Registration, error) {
	return windowsscm.Registration{}, nil
}
