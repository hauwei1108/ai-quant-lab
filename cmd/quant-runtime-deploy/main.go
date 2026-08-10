// quant-runtime-deploy 只提供 Phase 3b 候選封裝與 SCM 唯讀驗證。
// 它沒有 install、start、automatic 或 ProgramData apply 命令。
package main

import (
	"encoding/json"
	"io"
	"os"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

func main() { os.Exit(run(os.Args[1:], os.Stdout)) }

func run(arguments []string, output io.Writer) int {
	return runWithSCM(arguments, output, windowsscm.NativeAdapter{})
}

func runWithSCM(arguments []string, output io.Writer, scm windowsscm.Adapter) int {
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
