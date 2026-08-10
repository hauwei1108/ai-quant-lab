// quant-runtime-deploy 只提供 Phase 3b 候選封裝與 SCM 唯讀驗證。
// 它沒有 install、start、automatic 或 ProgramData apply 命令。
package main

import (
	"context"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

func main() { os.Exit(run(os.Args[1:], os.Stdout)) }

func run(arguments []string, output io.Writer) int {
	if handled, code := runQASmoke(arguments, output, windowsscm.NativeAdapter{}, systemQASmokeClock{}); handled {
		return code
	}
	return runWithDependencies(arguments, output, windowsscm.NativeAdapter{}, nil, nil, programDataReceiptStore{})
}

func runWithSCM(arguments []string, output io.Writer, scm windowsscm.Adapter) int {
	if len(arguments) > 0 && arguments[0] == "qa-smoke" {
		qaSCM, ok := scm.(windowsscm.QAAdapter)
		if !ok {
			return 1
		}
		_, code := runQASmoke(arguments, output, qaSCM, systemQASmokeClock{})
		return code
	}
	return runWithDependencies(arguments, output, scm, nil, nil, programDataReceiptStore{})
}

type qaSmokeRequest struct {
	AuthorizationPath, BundlePath, QAPlanID, HandlerSHA256, HostID string
	InstallationFingerprintSHA256, OutputPath                      string
	Timeout, PollInterval                                          time.Duration
}

func runQASmoke(arguments []string, output io.Writer, scm serviceruntime.QASmokeSCM, clock serviceruntime.QASmokeClock) (bool, int) {
	if len(arguments) == 0 || arguments[0] != "qa-smoke" {
		return false, 0
	}
	request, ok := parseQASmoke(arguments)
	if !ok || scm == nil || clock == nil {
		return true, 2
	}
	if err := serviceruntime.ValidateWindowsServiceRuntimeReceiptOutputPath(request.OutputPath); err != nil {
		return true, 1
	}
	binding, err := runtimedeploy.InspectBundle(request.BundlePath)
	if err != nil {
		return true, 1
	}
	capability, err := releaseauth.LoadPreCanaryQASmoke(request.AuthorizationPath, binding)
	if err != nil {
		return true, 1
	}
	controller, err := serviceruntime.NewExternalQASmokeReceiptController(scm, clock, request.Timeout, request.PollInterval)
	if err != nil {
		return true, 1
	}
	receipt, err := controller.Capture(context.Background(), serviceruntime.WindowsServiceRuntimeReceiptInput{Binding: binding, QAPlanID: request.QAPlanID, AuthorizationSHA256: capability.DocumentSHA256(), HandlerSHA256: request.HandlerSHA256, Host: serviceruntime.HostIdentity{HostID: request.HostID, InstallationFingerprintSHA256: request.InstallationFingerprintSHA256}})
	if err != nil {
		return true, 1
	}
	if err = serviceruntime.WriteWindowsServiceRuntimeReceipt(request.OutputPath, receipt); err != nil {
		return true, 1
	}
	if json.NewEncoder(output).Encode(struct {
		OutputPath string `json:"output_path"`
	}{OutputPath: request.OutputPath}) != nil {
		return true, 1
	}
	return true, 0
}

type systemQASmokeClock struct{}

func (systemQASmokeClock) Now() time.Time { return time.Now() }
func (systemQASmokeClock) Wait(ctx context.Context, delay time.Duration) error {
	timer := time.NewTimer(delay)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-timer.C:
		return nil
	}
}

type applyReceiptStore interface {
	Store(runtimedeploy.ApplyReceipt) error
	Load() (runtimedeploy.ApplyReceipt, error)
}
type programDataReceiptStore struct{}

func (programDataReceiptStore) Store(receipt runtimedeploy.ApplyReceipt) error {
	return runtimedeploy.StoreApplyReceipt(filepath.Join(`C:\ProgramData\AIQuantLab`, "config", "pre-canary-qa-apply-receipt.json"), receipt)
}
func (programDataReceiptStore) Load() (runtimedeploy.ApplyReceipt, error) {
	return runtimedeploy.LoadApplyReceipt(filepath.Join(`C:\ProgramData\AIQuantLab`, "config", "pre-canary-qa-apply-receipt.json"))
}

// runWithDependencies 的 SCM／replace／authorization writer／receipt store 均是外部
// 系統邊界；production CLI 不含 start surface，測試亦不需碰 ProgramData。
func runWithDependencies(arguments []string, output io.Writer, scm windowsscm.Adapter, replacer runtimedeploy.BundleReplacer, writer runtimedeploy.QASmokeAuthorizationWriter, receipts applyReceiptStore) int {
	if len(arguments) == 3 && arguments[0] == "verify" && arguments[1] == "--service" && arguments[2] != "" {
		registration, err := scm.Inspect(arguments[2])
		if err != nil {
			return 1
		}
		candidate := runtimedeploy.ServiceRegistration{Name: registration.Name, ServiceType: registration.ServiceType, CommandLine: registration.CommandLine, Account: registration.Account, StartType: registration.StartType, State: registration.State}
		if err = runtimedeploy.VerifyRegistration(candidate); err != nil {
			return 1
		}
		if json.NewEncoder(output).Encode(candidate) != nil {
			return 1
		}
		return 0
	}
	if authorizationPath, stagedPath, ok := parseApply(arguments); ok {
		binding, err := runtimedeploy.InspectBundle(stagedPath)
		if err != nil {
			return 1
		}
		capability, err := releaseauth.LoadPreCanaryQASmoke(authorizationPath, binding)
		if err != nil {
			return 1
		}
		receipt, err := runtimedeploy.ApplyProgramData(runtimedeploy.ProgramDataRequest{TargetPath: `C:\ProgramData\AIQuantLab`, StagedBundlePath: stagedPath, ServiceName: "AIQuantLabRuntime"}, capability, scm, replacer, writer)
		if err != nil || receipts == nil {
			return 1
		}
		if err = receipts.Store(receipt); err != nil {
			return 1
		}
		if json.NewEncoder(output).Encode(struct {
			BackupPath string `json:"backup_path"`
		}{BackupPath: receipt.BackupPath()}) != nil {
			return 1
		}
		return 0
	}
	if authorizationPath, ok := parseRollback(arguments); ok {
		if receipts == nil {
			return 1
		}
		receipt, err := receipts.Load()
		if err != nil {
			return 1
		}
		capability, err := releaseauth.LoadPreCanaryQASmoke(authorizationPath, receiptBinding(receipt))
		if err != nil {
			return 1
		}
		if err = runtimedeploy.RollbackProgramData(runtimedeploy.ProgramDataRequest{TargetPath: `C:\ProgramData\AIQuantLab`, ServiceName: "AIQuantLabRuntime"}, receipt, capability, scm, replacer); err != nil {
			return 1
		}
		return 0
	}
	request, ok := parseStage(arguments)
	if !ok {
		return 2
	}
	result, err := runtimedeploy.Stage(request)
	if err != nil {
		return 1
	}
	if json.NewEncoder(output).Encode(result) != nil {
		return 1
	}
	return 0
}

func receiptBinding(receipt runtimedeploy.ApplyReceipt) releaseauth.Binding { return receipt.Binding() }

func parseStage(arguments []string) (runtimedeploy.StageRequest, bool) {
	if len(arguments) != 19 && len(arguments) != 20 {
		return runtimedeploy.StageRequest{}, false
	}
	if arguments[0] != "stage" || arguments[1] != "--version" || arguments[2] == "" || arguments[3] != "--release" || arguments[4] == "" || arguments[5] != "--plan-sha256" || arguments[6] == "" || arguments[7] != "--root" || arguments[8] == "" || arguments[9] != "--binary" || arguments[10] == "" || arguments[11] != "--config" || arguments[12] == "" || arguments[13] != "--contract" || arguments[14] == "" || arguments[15] != "--calendar" || arguments[16] == "" || arguments[17] != "--registry" || arguments[18] == "" {
		return runtimedeploy.StageRequest{}, false
	}
	dryRun := len(arguments) == 20 && arguments[19] == "--dry-run"
	if len(arguments) == 20 && !dryRun {
		return runtimedeploy.StageRequest{}, false
	}
	return runtimedeploy.StageRequest{Version: arguments[2], ReleaseID: arguments[4], PlanSHA256: arguments[6], StagingRoot: arguments[8], Files: []runtimedeploy.BundleFile{{Name: "bin/quant-runtime-service.exe", Source: arguments[10]}, {Name: "config/runtime.json", Source: arguments[12]}, {Name: "config/contract.yaml", Source: arguments[14]}, {Name: "config/calendar.json", Source: arguments[16]}, {Name: "config/REGISTRY.yaml", Source: arguments[18]}}, DryRun: dryRun}, true
}

func parseApply(arguments []string) (authorizationPath, stagedPath string, ok bool) {
	if len(arguments) != 5 || arguments[0] != "apply" || arguments[1] != "--authorization" || arguments[2] == "" || arguments[3] != "--staged" || arguments[4] == "" {
		return "", "", false
	}
	return arguments[2], arguments[4], true
}
func parseRollback(arguments []string) (authorizationPath string, ok bool) {
	if len(arguments) != 3 || arguments[0] != "rollback" || arguments[1] != "--authorization" || arguments[2] == "" {
		return "", false
	}
	return arguments[2], true
}

func parseQASmoke(arguments []string) (qaSmokeRequest, bool) {
	if len(arguments) != 19 || arguments[0] != "qa-smoke" || arguments[1] != "--authorization" || arguments[2] == "" || arguments[3] != "--bundle" || arguments[4] == "" || arguments[5] != "--qa-plan-id" || arguments[6] == "" || arguments[7] != "--handler-sha256" || arguments[8] == "" || arguments[9] != "--host-id" || arguments[10] == "" || arguments[11] != "--installation-fingerprint-sha256" || arguments[12] == "" || arguments[13] != "--output" || arguments[14] == "" || arguments[15] != "--timeout" || arguments[16] == "" || arguments[17] != "--poll-interval" || arguments[18] == "" {
		return qaSmokeRequest{}, false
	}
	timeout, timeoutErr := time.ParseDuration(arguments[16])
	poll, pollErr := time.ParseDuration(arguments[18])
	if timeoutErr != nil || pollErr != nil || timeout <= 0 || poll <= 0 || poll > timeout || strings.TrimSpace(arguments[14]) != arguments[14] {
		return qaSmokeRequest{}, false
	}
	return qaSmokeRequest{AuthorizationPath: arguments[2], BundlePath: arguments[4], QAPlanID: arguments[6], HandlerSHA256: arguments[8], HostID: arguments[10], InstallationFingerprintSHA256: arguments[12], OutputPath: arguments[14], Timeout: timeout, PollInterval: poll}, true
}
