package serviceruntimetest

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceplan"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceruntime"
)

const runtimePlanSHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

func TestPreCanaryQASmokeRunsOnceWithZeroTransactionReceipt(t *testing.T) {
	staged := stageRuntimeBundle(t)
	capability := runtimeQASmokeCapability(t, staged.ManifestSHA256, configHash(t, staged.BundlePath))
	candidate, err := serviceruntime.LoadPreCanaryQASmokeCandidate(filepath.Join(staged.BundlePath, "config", "runtime.json"), capability)
	if err != nil || !candidate.StartAuthorized() {
		t.Fatalf("candidate err=%v authorized=%v", err, candidate != nil && candidate.StartAuthorized())
	}
	sink := &receiptSink{written: make(chan serviceruntime.QASmokeReceipt, 1)}
	candidate = candidate.WithQASmokeReceiptSink(sink)
	executor := &recordingExecutor{}
	candidate, err = candidate.WithFiniteScheduler(immediateClock{}, executor)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	completed := make(chan error, 1)
	go func() { completed <- candidate.Run(ctx) }()
	receipt := <-sink.written
	if !receipt.ZeroTransactionOnly || receipt.ScheduleTriggersStarted || receipt.Kind != "pre_canary_qa_smoke" {
		t.Fatalf("receipt=%#v", receipt)
	}
	select {
	case err = <-completed:
		t.Fatalf("QA smoke ended before SCM cancellation: %v", err)
	default:
	}
	if err = candidate.Run(context.Background()); !errors.Is(err, serviceruntime.ErrQASmokeAlreadyCompleted) {
		t.Fatalf("second QA smoke error=%v", err)
	}
	cancel()
	if err = <-completed; !errors.Is(err, context.Canceled) {
		t.Fatalf("QA smoke cancellation error=%v", err)
	}
	if len(executor.ids) != 0 {
		t.Fatalf("zero-transaction QA smoke started schedule triggers: %v", executor.ids)
	}
}

func TestCanaryCandidateWithoutProductionTriggerHandlerFailsClosed(t *testing.T) {
	staged := stageRuntimeBundle(t)
	capability := runtimeCanaryCapability(t, staged.ManifestSHA256, configHash(t, staged.BundlePath))
	candidate, err := serviceruntime.LoadCanaryCandidate(filepath.Join(staged.BundlePath, "config", "runtime.json"), capability)
	if err != nil || !candidate.StartAuthorized() {
		t.Fatalf("candidate err=%v authorized=%v", err, candidate != nil && candidate.StartAuthorized())
	}
	if err = candidate.Run(context.Background()); !errors.Is(err, serviceruntime.ErrProductionTriggerExecutorUnavailable) {
		t.Fatalf("Run() error=%v", err)
	}
}

func TestFiniteSchedulerUsesInjectedClockForDayNightAndCrossMidnightAndStopsOnFault(t *testing.T) {
	taipei := time.FixedZone("Asia/Taipei", 8*60*60)
	plans := []serviceplan.Plan{{TradingDate: "2026-08-10", Jobs: []serviceplan.Job{
		{ScheduleID: "day-open-state-gate", Session: "day", ScheduledAt: time.Date(2026, 8, 10, 8, 45, 0, 0, taipei), TradingDate: "2026-08-10", TriggerKind: "primary"},
		{ScheduleID: "night-entry-state-gate", Session: "night", ScheduledAt: time.Date(2026, 8, 10, 15, 0, 0, 0, taipei), TradingDate: "2026-08-10", TriggerKind: "primary"},
		{ScheduleID: "night-force-flat-primary", Session: "night", ScheduledAt: time.Date(2026, 8, 11, 4, 50, 0, 0, taipei), TradingDate: "2026-08-10", TriggerKind: "primary", CrossMidnight: true},
	}}}
	executor := &recordingExecutor{}
	scheduler, err := serviceruntime.NewFiniteScheduler(plans, immediateClock{}, executor)
	if err != nil {
		t.Fatal(err)
	}
	if err = scheduler.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got, want := executor.ids, []string{"day-open-state-gate", "night-entry-state-gate", "night-force-flat-primary"}; fmt.Sprint(got) != fmt.Sprint(want) || !executor.crossMidnight[2] {
		t.Fatalf("ids=%v crossMidnight=%v", got, executor.crossMidnight)
	}
	faulty, err := serviceruntime.NewFiniteScheduler(plans, immediateClock{}, failingExecutor{})
	if err != nil {
		t.Fatal(err)
	}
	if err = faulty.Run(context.Background()); err == nil {
		t.Fatal("trigger executor fault was accepted")
	}
}

func stageRuntimeBundle(t *testing.T) runtimedeploy.StageResult {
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
	result, err := runtimedeploy.Stage(runtimedeploy.StageRequest{Version: "go-agent-runtime-phase-3c", ReleaseID: "go-agent-runtime-phase-3c", PlanSHA256: runtimePlanSHA, StagingRoot: filepath.Join(t.TempDir(), "staging"), Files: []runtimedeploy.BundleFile{{Name: "bin/quant-runtime-service.exe", Source: binary}, {Name: "config/runtime.json", Source: filepath.Join(root, "config", "runtime", "tmf-paper-service-deployment-3b.json")}, {Name: "config/contract.yaml", Source: filepath.Join(root, "workspace", "automation", "contracts", "tmf-experimental-paper-2.13.3.yaml")}, {Name: "config/calendar.json", Source: filepath.Join(root, "rules", "calendars", "taifex-2026.json")}, {Name: "config/REGISTRY.yaml", Source: filepath.Join(root, "tools", "REGISTRY.yaml")}}})
	if err != nil {
		t.Fatal(err)
	}
	return result
}

func runtimeQASmokeCapability(t *testing.T, bundle, config string) releaseauth.PreCanaryQASmokeCapability {
	t.Helper()
	return loadRuntimeCapability(t, "pre_canary_qa_smoke", bundle, config)
}
func runtimeCanaryCapability(t *testing.T, bundle, config string) releaseauth.CanaryCapability {
	t.Helper()
	return loadRuntimeCanaryCapability(t, bundle, config)
}
func loadRuntimeCapability(t *testing.T, target, bundle, config string) releaseauth.PreCanaryQASmokeCapability {
	t.Helper()
	path := writeRuntimeAuthorization(t, target, bundle, config)
	capability, err := releaseauth.LoadPreCanaryQASmoke(path, releaseauth.Binding{ReleaseID: "go-agent-runtime-phase-3c", PlanSHA256: runtimePlanSHA, BundleManifestSHA256: bundle, ConfigSHA256: config})
	if err != nil {
		t.Fatal(err)
	}
	return capability
}
func loadRuntimeCanaryCapability(t *testing.T, bundle, config string) releaseauth.CanaryCapability {
	t.Helper()
	path := writeRuntimeAuthorization(t, "canary_entry", bundle, config)
	capability, err := releaseauth.LoadCanaryEntry(path, releaseauth.Binding{ReleaseID: "go-agent-runtime-phase-3c", PlanSHA256: runtimePlanSHA, BundleManifestSHA256: bundle, ConfigSHA256: config})
	if err != nil {
		t.Fatal(err)
	}
	return capability
}
func writeRuntimeAuthorization(t *testing.T, target, bundle, config string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "authorization.json")
	canEnterCanary := target == "canary_entry"
	releaseState := "frozen"
	if canEnterCanary {
		releaseState = "canary"
	}
	content := fmt.Sprintf(`{"operational_qa_decision_artifact_schema_version":1,"target":"%s","release_id":"go-agent-runtime-phase-3c","result":"passed","can_enter_canary":%t,"offline_release_preflight":"passed","zero_transaction_only":true,"release_canary_state":"%s","plan":{"sha256":"%s"},"bundle_manifest_sha256":"%s","config_sha256":"%s","capital_effect":"none","execution_authorization":false,"investment_decision":false,"live_effect":"none","paper_expansion_permitted":false,"risk_approval":false,"broker_authority_changed":false}`, target, canEnterCanary, releaseState, runtimePlanSHA, bundle, config)
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}
func configHash(t *testing.T, bundle string) string {
	t.Helper()
	binding, err := runtimedeploy.InspectBundle(bundle)
	if err != nil {
		t.Fatal(err)
	}
	return binding.ConfigSHA256
}

type receiptSink struct {
	receipts []serviceruntime.QASmokeReceipt
	written  chan serviceruntime.QASmokeReceipt
}

func (s *receiptSink) Write(receipt serviceruntime.QASmokeReceipt) error {
	s.receipts = append(s.receipts, receipt)
	if s.written != nil {
		s.written <- receipt
	}
	return nil
}

type immediateClock struct{}

func (immediateClock) Now() time.Time {
	return time.Date(2026, 8, 10, 0, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
}

func (immediateClock) NewTimer(at time.Time) serviceruntime.Timer { return immediateTimer{at: at} }

type immediateTimer struct{ at time.Time }

func (t immediateTimer) C() <-chan time.Time {
	channel := make(chan time.Time, 1)
	channel <- t.at
	return channel
}
func (immediateTimer) Stop() bool { return true }

type recordingExecutor struct {
	ids           []string
	crossMidnight []bool
}

func (e *recordingExecutor) Execute(_ context.Context, job serviceplan.Job, _ serviceplan.Occurrence) error {
	e.ids = append(e.ids, job.ScheduleID)
	e.crossMidnight = append(e.crossMidnight, job.CrossMidnight)
	return nil
}

type failingExecutor struct{}

func (failingExecutor) Execute(context.Context, serviceplan.Job, serviceplan.Occurrence) error {
	return errors.New("fault")
}
