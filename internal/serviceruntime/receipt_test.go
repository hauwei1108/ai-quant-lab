package serviceruntime

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

func TestComposeWindowsServiceRuntimeReceiptUsesOnlyExternallyObservedStoppedLifecycle(t *testing.T) {
	before := receiptRegistration("Stopped", 0)
	after := receiptRegistration("Stopped", 0)
	receipt, err := ComposeWindowsServiceRuntimeReceipt(WindowsServiceRuntimeReceiptInput{
		CreatedAt:           time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC),
		Binding:             receiptBinding(),
		QAPlanID:            "go-paper-runtime-rc-20260810-1-service-operational-qa",
		AuthorizationSHA256: strings.Repeat("b", 64),
		HandlerSHA256:       strings.Repeat("c", 64),
		Before:              before,
		After:               after,
		Host:                HostIdentity{HostID: "test-host", InstallationFingerprintSHA256: strings.Repeat("d", 64)},
		ProcessID:           712,
	})
	if err != nil {
		t.Fatal(err)
	}
	encoded, err := json.Marshal(receipt)
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{
		`"windows_service_runtime_receipt_schema_version":1`,
		`"scenario_id":"formal-service-same-identity-runtime-smoke"`,
		`"state_before":"Stopped"`, `"state_after":"Stopped"`,
		`"zero_transaction_authority":true`, `"schedule_triggers_started":false`,
		`"investment_decision":false`, `"risk_access":false`, `"broker_access":false`, `"new_risk":false`, `"live_effect":"none"`,
	} {
		if !strings.Contains(string(encoded), want) {
			t.Fatalf("receipt missing %s: %s", want, encoded)
		}
	}
}

func TestComposeWindowsServiceRuntimeReceiptRejectsNonPositiveObservedProcessID(t *testing.T) {
	for _, processID := range []int{0, -1} {
		_, err := ComposeWindowsServiceRuntimeReceipt(WindowsServiceRuntimeReceiptInput{
			CreatedAt: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC), Binding: receiptBinding(), QAPlanID: "qa-plan", AuthorizationSHA256: strings.Repeat("b", 64), HandlerSHA256: strings.Repeat("c", 64),
			Before: receiptRegistration("Stopped", 0), After: receiptRegistration("Stopped", 0), Host: HostIdentity{HostID: "host", InstallationFingerprintSHA256: strings.Repeat("d", 64)}, ProcessID: processID,
		})
		if err == nil {
			t.Fatalf("process id %d was accepted", processID)
		}
	}
}

func TestWriteWindowsServiceRuntimeReceiptRequiresExplicitNonExistingAbsolutePath(t *testing.T) {
	receipt, err := ComposeWindowsServiceRuntimeReceipt(WindowsServiceRuntimeReceiptInput{
		CreatedAt: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC), Binding: receiptBinding(), QAPlanID: "qa-plan", AuthorizationSHA256: strings.Repeat("b", 64), HandlerSHA256: strings.Repeat("c", 64),
		Before: receiptRegistration("Stopped", 0), After: receiptRegistration("Stopped", 0), Host: HostIdentity{HostID: "host", InstallationFingerprintSHA256: strings.Repeat("d", 64)}, ProcessID: 712,
	})
	if err != nil {
		t.Fatal(err)
	}
	output := filepath.Join(t.TempDir(), "service-runtime-receipt.json")
	if err = WriteWindowsServiceRuntimeReceipt(output, receipt); err != nil {
		t.Fatal(err)
	}
	if content, readErr := os.ReadFile(output); readErr != nil || !strings.Contains(string(content), `"process_id":712`) {
		t.Fatalf("content=%s err=%v", content, readErr)
	}
	if err = WriteWindowsServiceRuntimeReceipt(output, receipt); err == nil {
		t.Fatal("existing receipt was overwritten")
	}
	if err = WriteWindowsServiceRuntimeReceipt("relative.json", receipt); err == nil {
		t.Fatal("relative output path was accepted")
	}
}

func TestComposeWindowsServiceRuntimeReceiptRejectsUnprovenServiceLifecycle(t *testing.T) {
	_, err := ComposeWindowsServiceRuntimeReceipt(WindowsServiceRuntimeReceiptInput{
		CreatedAt: time.Now().UTC(), Binding: receiptBinding(), QAPlanID: "qa-plan", AuthorizationSHA256: strings.Repeat("b", 64), HandlerSHA256: strings.Repeat("c", 64),
		Before: receiptRegistration("Stopped", 12), After: receiptRegistration("Running", 12), Host: HostIdentity{HostID: "host", InstallationFingerprintSHA256: strings.Repeat("d", 64)}, ProcessID: 12,
	})
	if err == nil {
		t.Fatal("running lifecycle was accepted")
	}
}

func TestExternalBoundedControllerStopsOnceAfterRunningPIDThenComposesReceipt(t *testing.T) {
	scm := &boundedSCM{observations: []windowsscm.Registration{
		receiptRegistration("Stopped", 0),
		receiptRegistration("StartPending", 0),
		receiptRegistration("Running", 712),
		receiptRegistration("StopPending", 712),
		receiptRegistration("Stopped", 0),
	}}
	clock := &boundedClock{now: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)}
	controller, err := NewExternalQASmokeReceiptController(scm, clock, 5*time.Second, 100*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	receipt, err := controller.Capture(context.Background(), WindowsServiceRuntimeReceiptInput{CreatedAt: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC), Binding: receiptBinding(), QAPlanID: "qa-plan", AuthorizationSHA256: strings.Repeat("b", 64), HandlerSHA256: strings.Repeat("c", 64), Host: HostIdentity{HostID: "host", InstallationFingerprintSHA256: strings.Repeat("d", 64)}})
	if err != nil || receipt.Service.ProcessID != 712 || receipt.Service.StateBefore != "Stopped" || receipt.Service.StateAfter != "Stopped" || scm.startCalls != 1 || scm.stopCalls != 1 {
		t.Fatalf("receipt=%#v err=%v", receipt, err)
	}
}

func TestExternalBoundedControllerFailsClosedWhenStopFails(t *testing.T) {
	scm := &boundedSCM{observations: []windowsscm.Registration{
		receiptRegistration("Stopped", 0),
		receiptRegistration("Running", 713),
	}, stopErr: errors.New("SCM stop failed")}
	clock := &boundedClock{now: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)}
	controller, err := NewExternalQASmokeReceiptController(scm, clock, time.Second, 10*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = controller.Capture(context.Background(), WindowsServiceRuntimeReceiptInput{Binding: receiptBinding(), QAPlanID: "qa-plan", AuthorizationSHA256: strings.Repeat("b", 64), HandlerSHA256: strings.Repeat("c", 64), Host: HostIdentity{HostID: "host", InstallationFingerprintSHA256: strings.Repeat("d", 64)}}); err == nil || scm.stopCalls != 1 {
		t.Fatalf("err=%v stops=%d", err, scm.stopCalls)
	}
}

func TestExternalBoundedControllerFailsClosedWithoutObservedRunningPID(t *testing.T) {
	scm := &boundedSCM{observations: []windowsscm.Registration{
		receiptRegistration("Stopped", 0),
		receiptRegistration("StartPending", 0),
		receiptRegistration("Stopped", 0),
	}}
	clock := &boundedClock{now: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)}
	controller, err := NewExternalQASmokeReceiptController(scm, clock, time.Second, 10*time.Millisecond)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = controller.Capture(context.Background(), WindowsServiceRuntimeReceiptInput{Binding: receiptBinding(), QAPlanID: "qa-plan", AuthorizationSHA256: strings.Repeat("b", 64), HandlerSHA256: strings.Repeat("c", 64), Host: HostIdentity{HostID: "host", InstallationFingerprintSHA256: strings.Repeat("d", 64)}}); !errors.Is(err, ErrWindowsServiceLifecycleUnproven) || scm.stopCalls != 0 {
		t.Fatalf("err=%v stops=%d", err, scm.stopCalls)
	}
}

func receiptBinding() releaseauth.Binding {
	return releaseauth.Binding{ReleaseID: "go-paper-runtime-rc-20260810-1", PlanSHA256: strings.Repeat("a", 64), BundleManifestSHA256: strings.Repeat("e", 64), ConfigSHA256: strings.Repeat("f", 64)}
}

func receiptRegistration(state string, processID int) windowsscm.Registration {
	return windowsscm.Registration{Name: "AIQuantLabRuntime", ServiceType: "WIN32_OWN_PROCESS", CommandLine: `C:\ProgramData\AIQuantLab\bin\quant-runtime-service.exe --service --config C:\ProgramData\AIQuantLab\config\runtime.json`, Account: `NT AUTHORITY\LocalService`, StartType: "Manual", State: state, ProcessID: processID}
}

type boundedSCM struct {
	observations []windowsscm.Registration
	inspectCalls int
	startCalls   int
	stopCalls    int
	stopErr      error
}

func (s *boundedSCM) Inspect(string) (windowsscm.Registration, error) {
	if s.inspectCalls >= len(s.observations) {
		return windowsscm.Registration{}, errors.New("unexpected inspection")
	}
	value := s.observations[s.inspectCalls]
	s.inspectCalls++
	return value, nil
}
func (s *boundedSCM) Start(string) error { s.startCalls++; return nil }
func (s *boundedSCM) Stop(string) error {
	s.stopCalls++
	return s.stopErr
}

type boundedClock struct{ now time.Time }

func (c *boundedClock) Now() time.Time { return c.now }
func (c *boundedClock) Wait(_ context.Context, delay time.Duration) error {
	c.now = c.now.Add(delay)
	return nil
}
