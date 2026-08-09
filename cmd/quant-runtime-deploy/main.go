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
	if len(arguments) != 15 && len(arguments) != 16 {
		return runtimedeploy.StageRequest{}, false
	}
	if arguments[0] != "stage" || arguments[1] != "--version" || arguments[2] == "" || arguments[3] != "--root" || arguments[4] == "" || arguments[5] != "--binary" || arguments[6] == "" || arguments[7] != "--config" || arguments[8] == "" || arguments[9] != "--contract" || arguments[10] == "" || arguments[11] != "--calendar" || arguments[12] == "" || arguments[13] != "--registry" || arguments[14] == "" {
		return runtimedeploy.StageRequest{}, false
	}
	dryRun := len(arguments) == 16 && arguments[15] == "--dry-run"
	if len(arguments) == 16 && !dryRun {
		return runtimedeploy.StageRequest{}, false
	}
	return runtimedeploy.StageRequest{Version: arguments[2], StagingRoot: arguments[4], Files: []runtimedeploy.BundleFile{{Name: "bin/quant-runtime-service.exe", Source: arguments[6]}, {Name: "config/runtime.json", Source: arguments[8]}, {Name: "config/contract.yaml", Source: arguments[10]}, {Name: "config/calendar.json", Source: arguments[12]}, {Name: "config/REGISTRY.yaml", Source: arguments[14]}}, DryRun: dryRun}, true
}
