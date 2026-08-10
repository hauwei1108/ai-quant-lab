package main

import (
	"bytes"
	"context"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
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

func TestApplyAndRollbackCLIRequireBoundCapabilityAndNeverDispatchSCM(t *testing.T) {
	staged, capabilityPath := stageApplyBundle(t)
	scm := &applySCM{}
	replacer := &applyReplacer{}
	store := &memoryApplyReceiptStore{}
	var output bytes.Buffer
	if code := runWithDependencies([]string{"apply", "--authorization", capabilityPath, "--staged", staged.BundlePath}, &output, scm, replacer, memoryAuthorizationWriter{}, store); code != 0 || replacer.replaceCalls != 1 || scm.runCalls != 0 {
		t.Fatalf("apply code=%d replaces=%d scmRuns=%d output=%s", code, replacer.replaceCalls, scm.runCalls, output.String())
	}
	if code := runWithDependencies([]string{"rollback", "--authorization", capabilityPath}, &output, scm, replacer, memoryAuthorizationWriter{}, store); code != 0 || replacer.rollbackCalls != 1 || scm.runCalls != 0 {
		t.Fatalf("rollback code=%d rollbacks=%d scmRuns=%d", code, replacer.rollbackCalls, scm.runCalls)
	}
}

func TestQASmokeCLIRequiresExplicitOutputAndWritesReceiptOnlyAfterBoundedLifecycle(t *testing.T) {
	staged, authorizationPath := stageApplyBundle(t)
	outputPath := filepath.Join(t.TempDir(), "windows-service-runtime-receipt.json")
	scm := &qaSmokeSCM{observations: []windowsscm.Registration{
		qaRegistration("Stopped", 0),
		qaRegistration("StartPending", 0),
		qaRegistration("Running", 712),
		qaRegistration("StopPending", 712),
		qaRegistration("Stopped", 0),
	}}
	clock := &qaSmokeClock{now: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)}
	arguments := []string{"qa-smoke", "--authorization", authorizationPath, "--bundle", staged.BundlePath, "--qa-plan-id", "qa-plan", "--handler-sha256", strings.Repeat("c", 64), "--host-id", "host", "--installation-fingerprint-sha256", strings.Repeat("d", 64), "--output", outputPath, "--timeout", "5s", "--poll-interval", "100ms"}
	handled, code := runQASmoke(arguments, &bytes.Buffer{}, scm, clock)
	if !handled || code != 0 || scm.startCalls != 1 || scm.stopCalls != 1 {
		t.Fatalf("handled=%v code=%d starts=%d stops=%d", handled, code, scm.startCalls, scm.stopCalls)
	}
	content, err := os.ReadFile(outputPath)
	if err != nil || !strings.Contains(string(content), `"process_id":712`) || !strings.Contains(string(content), `"qa_plan_id":"qa-plan"`) {
		t.Fatalf("receipt=%s err=%v", content, err)
	}
	withoutOutput := arguments[:13]
	if handled, code = runQASmoke(withoutOutput, &bytes.Buffer{}, scm, clock); !handled || code != 2 {
		t.Fatalf("missing output handled=%v code=%d", handled, code)
	}
}

func TestQASmokeCLIFailsClosedWithoutReceiptOnTimeoutUnexpectedStateOrIdentityDrift(t *testing.T) {
	for _, scenario := range []struct {
		name         string
		observations []windowsscm.Registration
		timeout      string
		stopErr      error
	}{
		{"timeout", []windowsscm.Registration{qaRegistration("Stopped", 0), qaRegistration("StartPending", 0), qaRegistration("StartPending", 0), qaRegistration("StartPending", 0)}, "250ms", nil},
		{"unexpected state", []windowsscm.Registration{qaRegistration("Stopped", 0), qaRegistration("Paused", 0)}, "5s", nil},
		{"identity drift", []windowsscm.Registration{qaRegistration("Stopped", 0), driftedQARegistration()}, "5s", nil},
		{"stop failure", []windowsscm.Registration{qaRegistration("Stopped", 0), qaRegistration("Running", 712)}, "5s", fmt.Errorf("SCM stop failed")},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			staged, authorizationPath := stageApplyBundle(t)
			outputPath := filepath.Join(t.TempDir(), "must-not-exist.json")
			scm := &qaSmokeSCM{observations: scenario.observations, stopErr: scenario.stopErr}
			clock := &qaSmokeClock{now: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)}
			arguments := []string{"qa-smoke", "--authorization", authorizationPath, "--bundle", staged.BundlePath, "--qa-plan-id", "qa-plan", "--handler-sha256", strings.Repeat("c", 64), "--host-id", "host", "--installation-fingerprint-sha256", strings.Repeat("d", 64), "--output", outputPath, "--timeout", scenario.timeout, "--poll-interval", "100ms"}
			handled, code := runQASmoke(arguments, &bytes.Buffer{}, scm, clock)
			if !handled || code == 0 || scm.startCalls != 1 {
				t.Fatalf("handled=%v code=%d starts=%d", handled, code, scm.startCalls)
			}
			if scenario.stopErr != nil && scm.stopCalls != 1 {
				t.Fatalf("stop failure stop calls=%d", scm.stopCalls)
			}
			if _, err := os.Stat(outputPath); !os.IsNotExist(err) {
				t.Fatalf("failure wrote receipt: %v", err)
			}
		})
	}
}

func stageApplyBundle(t *testing.T) (runtimedeploy.StageResult, string) {
	t.Helper()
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
	staged, err := runtimedeploy.Stage(runtimedeploy.StageRequest{Version: "go-phase-3c-apply", ReleaseID: "go-phase-3c-apply", PlanSHA256: planSHA, StagingRoot: filepath.Join(t.TempDir(), "staging"), Files: []runtimedeploy.BundleFile{{Name: "bin/quant-runtime-service.exe", Source: binary}, {Name: "config/runtime.json", Source: filepath.Join(root, "config", "runtime", "tmf-paper-service-deployment-3b.json")}, {Name: "config/contract.yaml", Source: filepath.Join(root, "workspace", "automation", "contracts", "tmf-experimental-paper-2.13.3.yaml")}, {Name: "config/calendar.json", Source: filepath.Join(root, "rules", "calendars", "taifex-2026.json")}, {Name: "config/REGISTRY.yaml", Source: filepath.Join(root, "tools", "REGISTRY.yaml")}}})
	if err != nil {
		t.Fatal(err)
	}
	binding, err := runtimedeploy.InspectBundle(staged.BundlePath)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "pre-canary.json")
	content := fmt.Sprintf(`{"operational_qa_decision_artifact_schema_version":1,"target":"pre_canary_qa_smoke","release_id":"%s","result":"passed","can_enter_canary":false,"offline_release_preflight":"passed","zero_transaction_only":true,"release_canary_state":"frozen","plan":{"sha256":"%s"},"bundle_manifest_sha256":"%s","config_sha256":"%s","capital_effect":"none","execution_authorization":false,"investment_decision":false,"live_effect":"none","paper_expansion_permitted":false,"risk_approval":false,"broker_authority_changed":false}`, binding.ReleaseID, binding.PlanSHA256, binding.BundleManifestSHA256, binding.ConfigSHA256)
	if err = os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
	return staged, path
}

type applySCM struct{ runCalls int }

func (s *applySCM) Run(string, *windowsscm.Controller) error { s.runCalls++; return nil }
func (*applySCM) Inspect(name string) (windowsscm.Registration, error) {
	return fakeInspector{}.Inspect(name)
}

type applyReplacer struct{ replaceCalls, rollbackCalls int }

func (r *applyReplacer) Replace(string, string) (string, error) {
	r.replaceCalls++
	return "C:\\ProgramData\\AIQuantLab.rollback", nil
}
func (r *applyReplacer) Rollback(string, string) error { r.rollbackCalls++; return nil }

type memoryApplyReceiptStore struct{ value runtimedeploy.ApplyReceipt }

func (s *memoryApplyReceiptStore) Store(value runtimedeploy.ApplyReceipt) error {
	s.value = value
	return nil
}
func (s *memoryApplyReceiptStore) Load() (runtimedeploy.ApplyReceipt, error) { return s.value, nil }

type memoryAuthorizationWriter struct{}

func (memoryAuthorizationWriter) Store(string, []byte) error { return nil }

var _ = releaseauth.Binding{}

type qaSmokeSCM struct {
	observations []windowsscm.Registration
	inspectCalls int
	startCalls   int
	stopCalls    int
	stopErr      error
}

func (s *qaSmokeSCM) Inspect(string) (windowsscm.Registration, error) {
	if s.inspectCalls >= len(s.observations) {
		return windowsscm.Registration{}, fmt.Errorf("unexpected inspect")
	}
	value := s.observations[s.inspectCalls]
	s.inspectCalls++
	return value, nil
}
func (s *qaSmokeSCM) Start(string) error { s.startCalls++; return nil }
func (s *qaSmokeSCM) Stop(string) error  { s.stopCalls++; return s.stopErr }

type qaSmokeClock struct{ now time.Time }

func (c *qaSmokeClock) Now() time.Time { return c.now }
func (c *qaSmokeClock) Wait(_ context.Context, delay time.Duration) error {
	c.now = c.now.Add(delay)
	return nil
}
func qaRegistration(state string, processID int) windowsscm.Registration {
	return windowsscm.Registration{Name: "AIQuantLabRuntime", ServiceType: "WIN32_OWN_PROCESS", CommandLine: `C:\ProgramData\AIQuantLab\bin\quant-runtime-service.exe --service --config C:\ProgramData\AIQuantLab\config\runtime.json`, Account: `NT AUTHORITY\LocalService`, StartType: "Manual", State: state, ProcessID: processID}
}
func driftedQARegistration() windowsscm.Registration {
	value := qaRegistration("Running", 712)
	value.Account = `NT AUTHORITY\LocalSystem`
	return value
}
