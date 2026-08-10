package serviceruntime

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

var ErrWindowsServiceLifecycleUnproven = errors.New("windows service stopped lifecycle is unproven")
var ErrWindowsServiceQASmokeTimeout = errors.New("windows service QA smoke timed out")
var ErrWindowsServiceIdentityDrift = errors.New("windows service identity drift")

// HostIdentity 由外部 bounded inspector 提供。Service 不自行推測或產生 installation
// fingerprint，避免不同安裝實體共用同一張 QA receipt。
type HostIdentity struct {
	HostID                        string
	InstallationFingerprintSHA256 string
}

// WindowsServiceRuntimeReceiptInput 僅接受外部 inspector 已觀察的 before／after
// SCM registration；Run service 的程式內部不能自行宣稱 Stopped lifecycle。
type WindowsServiceRuntimeReceiptInput struct {
	CreatedAt           time.Time
	Binding             releaseauth.Binding
	QAPlanID            string
	AuthorizationSHA256 string
	HandlerSHA256       string
	Before              windowsscm.Registration
	After               windowsscm.Registration
	Host                HostIdentity
	ProcessID           int
}

// QASmokeSCM 與 QASmokeClock 是外部 bounded controller 的系統邊界。
// production SCM 直接呼叫 Windows API；測試以記憶體 adapter 驗證 lifecycle。
type QASmokeSCM interface {
	Inspect(string) (windowsscm.Registration, error)
	Start(string) error
	Stop(string) error
}
type QASmokeClock interface {
	Now() time.Time
	Wait(context.Context, time.Duration) error
}
type ExternalQASmokeReceiptController struct {
	scm          QASmokeSCM
	clock        QASmokeClock
	timeout      time.Duration
	pollInterval time.Duration
}

func NewExternalQASmokeReceiptController(scm QASmokeSCM, clock QASmokeClock, timeout, pollInterval time.Duration) (*ExternalQASmokeReceiptController, error) {
	if scm == nil || clock == nil || timeout <= 0 || pollInterval <= 0 || pollInterval > timeout {
		return nil, errors.New("external QA smoke dependencies and bounds are required")
	}
	return &ExternalQASmokeReceiptController{scm: scm, clock: clock, timeout: timeout, pollInterval: pollInterval}, nil
}

// Capture 先後讀取同一 Windows Service registration，且只有 runner 成功返回後才
// 組合 receipt。任何一個讀取或 smoke 失敗都不會產生可被 QA parser 接受的結果。
func (c *ExternalQASmokeReceiptController) Capture(ctx context.Context, input WindowsServiceRuntimeReceiptInput) (WindowsServiceRuntimeReceipt, error) {
	if c == nil || c.scm == nil || c.clock == nil {
		return WindowsServiceRuntimeReceipt{}, errors.New("external QA smoke controller is incomplete")
	}
	if err := validateReceiptMetadata(input); err != nil {
		return WindowsServiceRuntimeReceipt{}, err
	}
	before, err := c.scm.Inspect("AIQuantLabRuntime")
	if err != nil {
		return WindowsServiceRuntimeReceipt{}, err
	}
	if before.ProcessID != 0 {
		return WindowsServiceRuntimeReceipt{}, ErrWindowsServiceLifecycleUnproven
	}
	if _, err = observedStoppedService(before, before); err != nil {
		return WindowsServiceRuntimeReceipt{}, err
	}
	if err = c.scm.Start("AIQuantLabRuntime"); err != nil {
		return WindowsServiceRuntimeReceipt{}, err
	}
	deadline := c.clock.Now().Add(c.timeout)
	observedProcessID := 0
	seenProcess := false
	stopRequested := false
	for {
		if err = ctx.Err(); err != nil {
			return WindowsServiceRuntimeReceipt{}, err
		}
		if !c.clock.Now().Before(deadline) {
			return WindowsServiceRuntimeReceipt{}, ErrWindowsServiceQASmokeTimeout
		}
		current, inspectErr := c.scm.Inspect("AIQuantLabRuntime")
		if inspectErr != nil {
			return WindowsServiceRuntimeReceipt{}, inspectErr
		}
		if !sameServiceIdentity(before, current) {
			return WindowsServiceRuntimeReceipt{}, ErrWindowsServiceIdentityDrift
		}
		switch current.State {
		case "StartPending":
			if current.ProcessID < 0 || observedProcessID != 0 && current.ProcessID != 0 && observedProcessID != current.ProcessID {
				return WindowsServiceRuntimeReceipt{}, ErrWindowsServiceLifecycleUnproven
			}
			if current.ProcessID > 0 {
				seenProcess, observedProcessID = true, current.ProcessID
			}
		case "Running":
			if current.ProcessID <= 0 || observedProcessID != 0 && observedProcessID != current.ProcessID {
				return WindowsServiceRuntimeReceipt{}, ErrWindowsServiceLifecycleUnproven
			}
			seenProcess, observedProcessID = true, current.ProcessID
			if !stopRequested {
				if err = c.scm.Stop("AIQuantLabRuntime"); err != nil {
					return WindowsServiceRuntimeReceipt{}, err
				}
				stopRequested = true
			}
		case "StopPending":
			if !seenProcess || !stopRequested || current.ProcessID != 0 && current.ProcessID != observedProcessID {
				return WindowsServiceRuntimeReceipt{}, ErrWindowsServiceLifecycleUnproven
			}
		case "Stopped":
			if !seenProcess || !stopRequested || current.ProcessID != 0 {
				return WindowsServiceRuntimeReceipt{}, ErrWindowsServiceLifecycleUnproven
			}
			input.CreatedAt = c.clock.Now().UTC()
			input.Before, input.After, input.ProcessID = before, current, observedProcessID
			return ComposeWindowsServiceRuntimeReceipt(input)
		default:
			return WindowsServiceRuntimeReceipt{}, ErrWindowsServiceLifecycleUnproven
		}
		if err = c.clock.Wait(ctx, c.pollInterval); err != nil {
			return WindowsServiceRuntimeReceipt{}, err
		}
	}
}

func sameServiceIdentity(before, current windowsscm.Registration) bool {
	return before.Name == current.Name && before.ServiceType == current.ServiceType && before.CommandLine == current.CommandLine && before.Account == current.Account && before.StartType == current.StartType
}

type WindowsServiceRuntimeReceipt struct {
	SchemaVersion            int                          `json:"windows_service_runtime_receipt_schema_version"`
	CreatedAt                time.Time                    `json:"created_at"`
	ReleaseID                string                       `json:"release_id"`
	QAPlanID                 string                       `json:"qa_plan_id"`
	ScenarioID               string                       `json:"scenario_id"`
	AuthorizationSHA256      string                       `json:"authorization_sha256"`
	Service                  windowsServiceReceiptService `json:"service"`
	Host                     windowsServiceReceiptHost    `json:"host"`
	Bindings                 windowsServiceReceiptBinding `json:"bindings"`
	ZeroTransactionAuthority bool                         `json:"zero_transaction_authority"`
	ScheduleTriggersStarted  bool                         `json:"schedule_triggers_started"`
	InvestmentDecision       bool                         `json:"investment_decision"`
	RiskAccess               bool                         `json:"risk_access"`
	BrokerAccess             bool                         `json:"broker_access"`
	NewRisk                  bool                         `json:"new_risk"`
	LiveEffect               string                       `json:"live_effect"`
}

type windowsServiceReceiptService struct {
	Name        string `json:"name"`
	ServiceType string `json:"service_type"`
	Account     string `json:"account"`
	StartType   string `json:"start_type"`
	StateBefore string `json:"state_before"`
	StateAfter  string `json:"state_after"`
	BinaryPath  string `json:"binary_path"`
	ProcessID   int    `json:"process_id"`
}
type windowsServiceReceiptHost struct {
	HostID                        string `json:"host_id"`
	InstallationFingerprintSHA256 string `json:"installation_fingerprint_sha256"`
}
type windowsServiceReceiptBinding struct {
	PlanSHA256           string `json:"plan_sha256"`
	BundleManifestSHA256 string `json:"bundle_manifest_sha256"`
	RuntimeConfigSHA256  string `json:"runtime_config_sha256"`
	HandlerSHA256        string `json:"handler_sha256"`
}

// ComposeWindowsServiceRuntimeReceipt 是供外部 bounded controller／inspector 在
// Service 已結束後呼叫的唯一 stable receipt seam。它不控制 SCM，也不會啟動 Service。
func ComposeWindowsServiceRuntimeReceipt(input WindowsServiceRuntimeReceiptInput) (WindowsServiceRuntimeReceipt, error) {
	if err := validateReceiptMetadata(input); err != nil || input.CreatedAt.IsZero() || input.ProcessID <= 0 {
		return WindowsServiceRuntimeReceipt{}, errors.New("windows service runtime receipt input is incomplete")
	}
	binary, err := observedStoppedService(input.Before, input.After)
	if err != nil {
		return WindowsServiceRuntimeReceipt{}, err
	}
	return WindowsServiceRuntimeReceipt{
		SchemaVersion: 1, CreatedAt: input.CreatedAt.UTC(), ReleaseID: input.Binding.ReleaseID, QAPlanID: input.QAPlanID,
		ScenarioID: "formal-service-same-identity-runtime-smoke", AuthorizationSHA256: input.AuthorizationSHA256,
		Service:                  windowsServiceReceiptService{Name: "AIQuantLabRuntime", ServiceType: "WIN32_OWN_PROCESS", Account: `NT AUTHORITY\LocalService`, StartType: "Manual", StateBefore: "Stopped", StateAfter: "Stopped", BinaryPath: binary, ProcessID: input.ProcessID},
		Host:                     windowsServiceReceiptHost{HostID: input.Host.HostID, InstallationFingerprintSHA256: input.Host.InstallationFingerprintSHA256},
		Bindings:                 windowsServiceReceiptBinding{PlanSHA256: input.Binding.PlanSHA256, BundleManifestSHA256: input.Binding.BundleManifestSHA256, RuntimeConfigSHA256: input.Binding.ConfigSHA256, HandlerSHA256: input.HandlerSHA256},
		ZeroTransactionAuthority: true, ScheduleTriggersStarted: false, InvestmentDecision: false, RiskAccess: false, BrokerAccess: false, NewRisk: false, LiveEffect: "none",
	}, nil
}

func (r WindowsServiceRuntimeReceipt) MarshalJSON() ([]byte, error) {
	type stable WindowsServiceRuntimeReceipt
	if r.SchemaVersion != 1 || r.ScenarioID != "formal-service-same-identity-runtime-smoke" || !r.ZeroTransactionAuthority || r.ScheduleTriggersStarted || r.InvestmentDecision || r.RiskAccess || r.BrokerAccess || r.NewRisk || r.LiveEffect != "none" {
		return nil, errors.New("windows service runtime receipt is invalid")
	}
	return json.Marshal(stable(r))
}

// WriteWindowsServiceRuntimeReceipt 只接受 caller 明確提供的絕對新檔案路徑。
// O_EXCL 防止覆寫既有 evidence；任何 encode/write/sync 失敗都移除不完整檔案。
func WriteWindowsServiceRuntimeReceipt(path string, receipt WindowsServiceRuntimeReceipt) (err error) {
	if err = ValidateWindowsServiceRuntimeReceiptOutputPath(path); err != nil {
		return err
	}
	content, err := json.Marshal(receipt)
	if err != nil {
		return err
	}
	file, err := os.OpenFile(filepath.Clean(path), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	complete := false
	defer func() {
		if closeErr := file.Close(); err == nil && closeErr != nil {
			err = closeErr
		}
		if !complete || err != nil {
			_ = os.Remove(filepath.Clean(path))
		}
	}()
	if _, err = file.Write(append(content, '\n')); err != nil {
		return err
	}
	if err = file.Sync(); err != nil {
		return err
	}
	complete = true
	return nil
}

func ValidateWindowsServiceRuntimeReceiptOutputPath(path string) error {
	if !filepath.IsAbs(path) || strings.TrimSpace(path) != path || strings.ContainsRune(path, '\x00') {
		return errors.New("windows service runtime receipt output path must be explicit and absolute")
	}
	if _, err := os.Stat(filepath.Clean(path)); err == nil {
		return errors.New("windows service runtime receipt output already exists")
	} else if !errors.Is(err, os.ErrNotExist) {
		return err
	}
	parent := filepath.Dir(filepath.Clean(path))
	if info, err := os.Stat(parent); err != nil || !info.IsDir() {
		return errors.New("windows service runtime receipt output directory is unavailable")
	}
	return nil
}

func validateReceiptMetadata(input WindowsServiceRuntimeReceiptInput) error {
	if !validReceiptBinding(input.Binding) || !requiredReceipt(input.QAPlanID) || !validReceiptSHA(input.AuthorizationSHA256) || !validReceiptSHA(input.HandlerSHA256) || !requiredReceipt(input.Host.HostID) || !validReceiptSHA(input.Host.InstallationFingerprintSHA256) {
		return errors.New("windows service runtime receipt binding is incomplete")
	}
	return nil
}

func observedStoppedService(before, after windowsscm.Registration) (string, error) {
	if before.Name != "AIQuantLabRuntime" || after.Name != before.Name || before.ServiceType != "WIN32_OWN_PROCESS" || after.ServiceType != before.ServiceType || before.Account != `NT AUTHORITY\LocalService` || after.Account != before.Account || before.StartType != "Manual" || after.StartType != before.StartType || before.State != "Stopped" || after.State != "Stopped" || before.ProcessID != 0 || after.ProcessID != 0 || before.CommandLine == "" || after.CommandLine != before.CommandLine {
		return "", ErrWindowsServiceLifecycleUnproven
	}
	parts := strings.Fields(before.CommandLine)
	if len(parts) < 1 || parts[0] != `C:\ProgramData\AIQuantLab\bin\quant-runtime-service.exe` {
		return "", fmt.Errorf("%w: binary path is invalid", ErrWindowsServiceLifecycleUnproven)
	}
	return parts[0], nil
}

func validReceiptBinding(value releaseauth.Binding) bool {
	return requiredReceipt(value.ReleaseID) && validReceiptSHA(value.PlanSHA256) && validReceiptSHA(value.BundleManifestSHA256) && validReceiptSHA(value.ConfigSHA256)
}
func requiredReceipt(value string) bool { return value != "" && strings.TrimSpace(value) == value }
func validReceiptSHA(value string) bool {
	if len(value) != 64 {
		return false
	}
	for _, r := range value {
		if !(r >= '0' && r <= '9' || r >= 'a' && r <= 'f') {
			return false
		}
	}
	return true
}
