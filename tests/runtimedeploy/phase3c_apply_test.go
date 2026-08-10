package runtimedeploytest

import (
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

const phase3cPlanSHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

func TestProgramDataApplyRequiresSameCapabilityCompleteBundleAndStoppedManualSCM(t *testing.T) {
	staged := stagePhase3cBundle(t)
	binding, err := runtimedeploy.InspectBundle(staged.BundlePath)
	if err != nil {
		t.Fatal(err)
	}
	capability := phase3cQASmokeCapability(t, binding)
	replacer := &recordingReplacer{}
	writer := &recordingAuthorizationWriter{}
	request := runtimedeploy.ProgramDataRequest{TargetPath: `C:\ProgramData\AIQuantLab`, StagedBundlePath: staged.BundlePath, ServiceName: "AIQuantLabRuntime"}

	if _, err := runtimedeploy.ApplyProgramData(request, releaseauth.PreCanaryQASmokeCapability{}, phase3cSCM{state: "Stopped"}, replacer, writer); err == nil || replacer.replaceCalls != 0 {
		t.Fatalf("missing capability err=%v replaceCalls=%d", err, replacer.replaceCalls)
	}
	if _, err := runtimedeploy.ApplyProgramData(request, capability, phase3cSCM{state: "Running"}, replacer, writer); err == nil || replacer.replaceCalls != 0 {
		t.Fatalf("running service err=%v replaceCalls=%d", err, replacer.replaceCalls)
	}
	receipt, err := runtimedeploy.ApplyProgramData(request, capability, phase3cSCM{state: "Stopped"}, replacer, writer)
	if err != nil || receipt.BackupPath() == "" || replacer.replaceCalls != 1 || writer.storeCalls != 1 {
		t.Fatalf("backup=%q err=%v replaceCalls=%d storeCalls=%d", receipt.BackupPath(), err, replacer.replaceCalls, writer.storeCalls)
	}
	if err = runtimedeploy.RollbackProgramData(request, receipt, capability, phase3cSCM{state: "Stopped"}, replacer); err != nil || replacer.rollbackCalls != 1 {
		t.Fatalf("rollback err=%v rollbackCalls=%d", err, replacer.rollbackCalls)
	}
}

func stagePhase3cBundle(t *testing.T) runtimedeploy.StageResult {
	t.Helper()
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
		Version:     "go-agent-runtime-phase-3c",
		ReleaseID:   "go-agent-runtime-phase-3c",
		PlanSHA256:  phase3cPlanSHA,
		StagingRoot: filepath.Join(t.TempDir(), "staging"),
		Files: []runtimedeploy.BundleFile{
			{Name: "bin/quant-runtime-service.exe", Source: binary},
			{Name: "config/runtime.json", Source: filepath.Join(root, "config", "runtime", "tmf-paper-service-deployment-3b.json")},
			{Name: "config/contract.yaml", Source: filepath.Join(root, "workspace", "automation", "contracts", "tmf-experimental-paper-2.13.3.yaml")},
			{Name: "config/calendar.json", Source: filepath.Join(root, "rules", "calendars", "taifex-2026.json")},
			{Name: "config/REGISTRY.yaml", Source: filepath.Join(root, "tools", "REGISTRY.yaml")},
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	return result
}

func phase3cQASmokeCapability(t *testing.T, binding releaseauth.Binding) releaseauth.PreCanaryQASmokeCapability {
	t.Helper()
	path := filepath.Join(t.TempDir(), "canary-entry.json")
	content := fmt.Sprintf(`{"operational_qa_decision_artifact_schema_version":1,"target":"pre_canary_qa_smoke","release_id":"go-agent-runtime-phase-3c","result":"passed","can_enter_canary":false,"offline_release_preflight":"passed","zero_transaction_only":true,"release_canary_state":"frozen","plan":{"sha256":"%s"},"bundle_manifest_sha256":"%s","config_sha256":"%s","capital_effect":"none","execution_authorization":false,"investment_decision":false,"live_effect":"none","paper_expansion_permitted":false,"risk_approval":false,"broker_authority_changed":false}`, phase3cPlanSHA, binding.BundleManifestSHA256, binding.ConfigSHA256)
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
	capability, err := releaseauth.LoadPreCanaryQASmoke(path, binding)
	if err != nil {
		t.Fatal(err)
	}
	return capability
}

type phase3cSCM struct{ state string }

func (s phase3cSCM) Run(string, *windowsscm.Controller) error { return nil }
func (s phase3cSCM) Inspect(name string) (windowsscm.Registration, error) {
	return windowsscm.Registration{Name: name, ServiceType: "WIN32_OWN_PROCESS", CommandLine: `C:\ProgramData\AIQuantLab\bin\quant-runtime-service.exe --service --config C:\ProgramData\AIQuantLab\config\runtime.json`, Account: `NT AUTHORITY\LocalService`, StartType: "Manual", State: s.state}, nil
}

type recordingReplacer struct {
	replaceCalls  int
	rollbackCalls int
}
type recordingAuthorizationWriter struct{ storeCalls int }

func (w *recordingAuthorizationWriter) Store(string, []byte) error { w.storeCalls++; return nil }

func (r *recordingReplacer) Replace(string, string) (string, error) {
	r.replaceCalls++
	return "rollback-token", nil
}
func (r *recordingReplacer) Rollback(string, string) error {
	r.rollbackCalls++
	return nil
}
