// quant-runtime-service 同時保留離線 Manifest Host，並提供 Phase 3b
// Windows SCM candidate mode。candidate mode 在 Phase 3c QA 前必定 fail closed。
package main

import (
	"context"
	"errors"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"

	"github.com/hauwei1108/ai-quant-lab/internal/operationalalert"
	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimehost"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimetask"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

func main() { os.Exit(run(os.Args[1:])) }

func run(arguments []string) int {
	if request, ok := parseGmailOAuthBootstrapArguments(arguments); ok {
		return runGmailOAuthBootstrap(request)
	}
	if configPath, ok := parseServiceArguments(arguments); ok {
		return runService(configPath, windowsscm.NativeAdapter{})
	}
	manifestPath, dbPath, ok := parseArguments(arguments)
	if !ok {
		return 2
	}
	root, err := os.Getwd()
	if err != nil {
		return 1
	}
	task, err := runtimetask.New(runtimetask.Config{ManifestPath: manifestPath, DBPath: dbPath, RepositoryRoot: root})
	if err != nil {
		return 1
	}
	host, err := runtimehost.New(task)
	if err != nil {
		return 1
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err = host.Start(ctx); err != nil {
		return 1
	}
	if err = host.Wait(ctx); err == nil {
		return 0
	}
	if errors.Is(err, context.Canceled) {
		_ = host.Stop(context.Background())
		return 0
	}
	return 1
}

type gmailOAuthBootstrapArguments struct {
	clientID     string
	artifactPath string
}

func parseGmailOAuthBootstrapArguments(arguments []string) (gmailOAuthBootstrapArguments, bool) {
	if len(arguments) != 5 || arguments[0] != "--gmail-oauth-bootstrap" || arguments[1] != "--client-id" || arguments[2] == "" || arguments[3] != "--request-artifact" || arguments[4] == "" || !filepath.IsAbs(arguments[4]) {
		return gmailOAuthBootstrapArguments{}, false
	}
	return gmailOAuthBootstrapArguments{clientID: arguments[2], artifactPath: arguments[4]}, true
}

func runGmailOAuthBootstrap(request gmailOAuthBootstrapArguments) int {
	ctx, cancel := context.WithTimeout(context.Background(), operationalalert.GmailBootstrapTimeout)
	defer cancel()
	if err := operationalalert.BootstrapGmail(ctx, operationalalert.GmailBootstrapRequest{ClientID: request.clientID, RequestArtifactPath: request.artifactPath}); err != nil {
		return 1
	}
	return 0
}

func runService(configPath string, scm windowsscm.Adapter) int {
	bundlePath := filepath.Dir(filepath.Dir(configPath))
	binding, err := runtimedeploy.InspectBundle(bundlePath)
	if err != nil {
		return 1
	}
	authorizationPath := filepath.Join(filepath.Dir(configPath), "pre-canary-qa-smoke.json")
	capability, err := releaseauth.LoadPreCanaryQASmoke(authorizationPath, binding)
	if err != nil {
		return 1
	}
	candidate, err := serviceruntime.LoadPreCanaryQASmokeCandidate(configPath, capability)
	if err != nil {
		return 1
	}
	// 正式 receipt 只能由外部 bounded SCM inspector 組合；service 本身沒有可驗證的
	// before／after Stopped lifecycle，故不在這裡寫入可被 QA parser 接受的 JSON。
	candidate = candidate.WithQASmokeReceiptSink(serviceruntime.NewExternalReceiptComposerSink())
	return runServiceCandidate(candidate, scm)
}

type serviceCandidate interface {
	windowsscm.Runtime
	StartAuthorized() bool
}

func runServiceCandidate(candidate serviceCandidate, scm windowsscm.Adapter) int {
	if candidate == nil || scm == nil || !candidate.StartAuthorized() {
		return 1
	}
	controller, err := windowsscm.NewController(candidate)
	if err != nil {
		return 1
	}
	if err = scm.Run("AIQuantLabRuntime", controller); err != nil {
		return 1
	}
	return 0
}

func parseServiceArguments(arguments []string) (string, bool) {
	if len(arguments) != 3 || arguments[0] != "--service" || arguments[1] != "--config" || arguments[2] == "" {
		return "", false
	}
	return arguments[2], true
}

func parseArguments(arguments []string) (manifestPath, dbPath string, ok bool) {
	if len(arguments) != 4 || arguments[0] != "--manifest" || arguments[1] == "" || arguments[2] != "--db" || arguments[3] == "" {
		return "", "", false
	}
	return arguments[1], arguments[3], true
}
