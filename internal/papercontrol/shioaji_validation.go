package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

// ValidateShioaji proves, with the Owner's simulation account, that the exact
// local image can log in through the Host Broker gateway, read production
// market contracts read-only and resolve the TMF simulation instrument, with no
// order capability exposed. It is the Go owner of the aiql-validate-shioaji
// script the CloudFormation template used to write. The Broker is left as it
// was: serving the release it served before, or stopped when there was none.
// The tmpfs key copies stay: on this host they come from the Owner's files
// through refresh-secrets, not from a one-time fetch for the probe.
func ValidateShioaji(ctx context.Context, cfg Config, image string) (map[string]any, error) {
	return validateShioaji(ctx, cfg, image, true)
}

// shioajiValidationCommand is the Owner's `validate-shioaji <image>`. The probe
// swaps the Broker to the candidate and back, so on a Paper host trading must
// be paused and idle first (the assert-paused check); an empty host needs
// nothing. The control lock and the tick lock are held throughout.
func (c *Controller) shioajiValidationCommand(ctx context.Context, image string) (map[string]any, error) {
	if !recoveryImage.MatchString(image) {
		return nil, fail("paper_image_invalid")
	}
	control, err := c.recovery.lock(ctx, "control.lock")
	if err != nil {
		return nil, err
	}
	defer control()
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 10*time.Second)
	if err != nil {
		return nil, err
	}
	defer unlock()
	current, err := deploymentPointer(c.cfg, "paper")
	if err != nil {
		return nil, err
	}
	if current != "" {
		if _, err := c.validationPaused(ctx); err != nil {
			return nil, err
		}
	}
	return validateShioaji(ctx, c.cfg, image, true)
}

var (
	validationToken   = regexp.MustCompile(`^[A-Za-z0-9_]{1,64}$`)
	validationVersion = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)
)

const (
	validationBrokerContext = "task_id: cloud-release-shioaji-candidate-validation\nmode: production_read_only\nstatus: active\ntransaction_authority: false\nlive_effect: none\n"
	validationMarketContext = "status: active\nrealtime_market_data:\n  source: sinopac_shioaji\n  environment: production_market_data\n  read_only_login_approved: true\n  account_queries: false\n  trading: false\n  subscribe_trade: false\n"
	validationAgentContext  = "task_id: agent-paper-candidate-validation\nmode: simulation\nstatus: active\ntest_only: true\nproducts:\n  - TMF\ntrading: true\nexecution_authorization_ttl_minutes: 15\n"
)

func secretsRuntimeDirectory(cfg Config) string {
	if dir := cfg.Configuration["secrets_runtime_dir"]; dir != "" {
		return dir
	}
	return secretsRuntimeDir
}

// requireShioajiCopies fails closed unless both tmpfs copies of the Shioaji
// keys exist; nothing here reads them.
func requireShioajiCopies(cfg Config) error {
	for _, name := range []string{"SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY"} {
		info, err := os.Lstat(filepath.Join(secretsRuntimeDirectory(cfg), name))
		if err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
			return fail("secrets_unavailable")
		}
	}
	return nil
}

func validateShioaji(ctx context.Context, cfg Config, image string, restore bool) (result map[string]any, err error) {
	if err := requireLocalImage(ctx, cfg, image, "runtime"); err != nil {
		return nil, err
	}
	if err := requireShioajiCopies(cfg); err != nil {
		return nil, err
	}
	paper := filepath.Join(cfg.Root, "paper")
	prior, err := deploymentPointer(cfg, "paper")
	if err != nil {
		return nil, err
	}
	validationDir := filepath.Join(paper, "runtime", "candidate-validation")
	marketArtifact := filepath.Join(paper, "workspace", "data", "market", "realtime", "cloud-release-shioaji-candidate-validation-contracts.json")
	agentContext := filepath.Join(paper, "workspace", "automation", "agent-paper-candidate-validation-context.yaml")
	socketDir := filepath.Dir(newHostBroker(cfg).socket)
	containers := []string{"aiql-shioaji-broker-validation", "aiql-shioaji-market-validation", "aiql-shioaji-simulation-validation"}
	defer func() {
		// The cleanup runs even when the request was cancelled or timed out: an
		// interrupted probe must not leave the candidate gateway in service.
		cleanupCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 3*time.Minute)
		defer cancel()
		// The stop is the last resort and keeps its own time, so a slow reinstall
		// cannot use up the budget it needs.
		stop := func() error {
			stopCtx, cancelStop := context.WithTimeout(context.WithoutCancel(ctx), time.Minute)
			defer cancelStop()
			_, stopErr := hostRun(stopCtx, cfg, "shioaji_validation_cleanup", 60*time.Second, "systemctl", "stop", hostBrokerUnit)
			return stopErr
		}
		for _, name := range containers {
			_, _ = hostRun(cleanupCtx, cfg, "shioaji_validation_cleanup", 30*time.Second, "docker", "rm", "-f", name)
		}
		_ = os.RemoveAll(validationDir)
		_ = os.Remove(marketArtifact)
		_ = os.Remove(agentContext)
		if err == nil && !restore {
			return
		}
		// The Broker goes back to the release it served before the probe; with
		// no prior release it stops, so no unvalidated SDK keeps a session.
		var restoreErr error
		if prior != "" && prior != image {
			if _, installErr := hostBrokerInstall(cleanupCtx, cfg, prior); installErr != nil {
				restoreErr = stop()
			}
		} else if prior == "" {
			restoreErr = stop()
		}
		// A Broker that neither returned to the prior release nor stopped is the
		// result the caller must act on, whatever the probe itself found: the
		// gateway may still serve the candidate next to the prior container.
		if restoreErr != nil {
			details := map[string]any{}
			var failure *Failure
			if errors.As(err, &failure) {
				for key, value := range failure.Details {
					details[key] = value
				}
			}
			err = &Failure{Code: "shioaji_validation_restore_failed", Details: details}
			result = nil
		}
	}()
	_ = os.RemoveAll(validationDir)
	// The container owns its workspace: no directory below paper is reached
	// through a symlink it could have planted.
	if err := os.MkdirAll(paper, 0o755); err != nil {
		return nil, fail("shioaji_validation_unavailable")
	}
	for _, dir := range []struct {
		path string
		mode os.FileMode
	}{{validationDir, 0o770}, {filepath.Dir(marketArtifact), 0o770}, {filepath.Dir(agentContext), 0o755}} {
		if err := ownedDirectory(paper, dir.path, dir.mode, runtimeImageUID, runtimeImageUID); err != nil {
			return nil, fail("shioaji_validation_unavailable")
		}
	}
	_ = os.Remove(marketArtifact)
	for name, content := range map[string]string{"broker-context.yaml": validationBrokerContext, "market-context.yaml": validationMarketContext} {
		if err := writeOwned(filepath.Join(validationDir, name), []byte(content), 0o440, runtimeImageUID, runtimeImageUID); err != nil {
			return nil, fail("shioaji_validation_unavailable")
		}
	}
	if err := writeOwned(agentContext, []byte(validationAgentContext), 0o640, runtimeImageUID, runtimeImageUID); err != nil {
		return nil, fail("shioaji_validation_unavailable")
	}
	if _, err := hostBrokerInstall(ctx, cfg, image); err != nil {
		return nil, err
	}
	common := []string{"run", "--rm", "--pull", "never", "--memory", "512m", "--cpus", "1", "--read-only", "--security-opt", "no-new-privileges:true", "--cap-drop", "ALL", "--env", "AIQL_ENVIRONMENT=operational-validation", "--mount", "type=bind,source=" + socketDir + ",target=/run/aiql-broker,readonly"}
	tmpfs := []string{"--tmpfs", "/tmp:rw,noexec,nosuid,size=32m", "--tmpfs", "/home/aiql:rw,noexec,nosuid,size=32m"}
	withDir := append(append([]string{}, common...), "--mount", "type=bind,source="+validationDir+",target=/var/lib/aiql/candidate-validation")
	broker, err := validationProbe(ctx, cfg, "broker", containers[0], append(append(withDir, tmpfs...), image, "quant-host-tool", "broker", "capabilities", "--context", "/var/lib/aiql/candidate-validation/broker-context.yaml", "--format", "json"))
	if err != nil {
		return nil, err
	}
	data := recoveryMap(broker["data"])
	version := recoveryString(data, "shioaji_version")
	accounts, okAccounts := recoveryInt(data["futures_account_count"])
	if broker["schema_version"] != "1" || broker["status"] != "ok" || data["fetch_contract"] != false || data["subscribe_trade"] != false || data["ca_activated"] != false || data["order_permission_exposed"] != false || !validationVersion.MatchString(version) || !okAccounts || accounts <= 0 {
		return nil, validationFailure("broker", "capabilities_invalid", "")
	}
	market, err := validationProbe(ctx, cfg, "market", containers[1], append(append(withDir, tmpfs...), image, "quant-host-tool", "market", "contracts", "--product", "TX", "--context", "/var/lib/aiql/candidate-validation/market-context.yaml", "--format", "json", "--output", "/opt/aiql/workspace/data/market/realtime/cloud-release-shioaji-candidate-validation-contracts.json"))
	if err != nil {
		return nil, err
	}
	data = recoveryMap(market["data"])
	contracts, okContracts := data["contracts"].([]any)
	if market["schema_version"] != "1" || market["status"] != "ok" || data["sdk_version"] != version || data["read_only"] != true || data["account_queries"] != false || data["order_effect"] != "none" || !okContracts || len(contracts) == 0 {
		return nil, validationFailure("market", "contracts_invalid", "")
	}
	simulation, err := validationProbe(ctx, cfg, "simulation", containers[2], append(append(append([]string{}, common...), tmpfs...), image, "quant-host-tool", "broker", "simulation-instrument", "--context", "/opt/aiql/workspace/automation/agent-paper-candidate-validation-context.yaml", "--contract", "TMFR1", "--format", "json"))
	if err != nil {
		return nil, err
	}
	data = recoveryMap(simulation["data"])
	if simulation["schema_version"] != "1" || simulation["status"] != "ok" || data["product"] != "TMF" || data["simulation"] != true || data["production_accessed"] != false || data["read_only"] != true || !validationPositive(recoveryMap(data["instrument"])["reference"]) {
		return nil, validationFailure("simulation", "instrument_invalid", "")
	}
	// The probes prove nothing unless the candidate's gateway served them: a
	// safety path may have reinstalled the current release meanwhile.
	gateway := newHostBroker(cfg)
	if target, err := os.Readlink(gateway.current); err != nil || target != filepath.Join(gateway.releases, strings.TrimPrefix(image, "sha256:")) || !gateway.active(ctx) {
		return nil, validationFailure("broker", "gateway_changed", "")
	}
	return map[string]any{"status": "shioaji_validated", "image": image, "shioaji_version": version, "futures_accounts": accounts, "contracts": len(contracts), "simulation_instrument": "TMFR1", "transaction_authority": false, "live_effect": "none"}, nil
}

// validationProbe runs one bounded read-only Tool container and returns its one
// JSON envelope. A non-zero exit or a missing envelope is a classified failure
// that carries only the Tool's fixed error code and exception type.
func validationProbe(ctx context.Context, cfg Config, stage, name string, args []string) (recoveryObject, error) {
	result, err := cfg.Runner.Run(ctx, Command{Name: "docker", Args: append([]string{args[0], "--name", name}, args[1:]...), Timeout: 180 * time.Second, ExtraFiles: []*os.File{}})
	if err != nil {
		return nil, validationFailure(stage, "probe_unavailable", "")
	}
	envelope := validationEnvelope(result.Stdout)
	if result.ExitCode != 0 {
		errorValue := recoveryMap(envelope["error"])
		return nil, validationFailure(stage, recoveryString(errorValue, "code"), recoveryString(recoveryMap(errorValue["details"]), "exception_type"))
	}
	if envelope == nil {
		return nil, validationFailure(stage, "invalid_output", "")
	}
	return envelope, nil
}

func validationEnvelope(raw []byte) recoveryObject {
	lines := bytes.Split(raw, []byte("\n"))
	for index, line := range lines {
		if bytes.HasPrefix(bytes.TrimSpace(line), []byte("{")) {
			value, err := recoveryJSON(bytes.TrimSpace(bytes.Join(lines[index:], []byte("\n"))))
			if err != nil {
				return nil
			}
			return value
		}
	}
	return nil
}

// validationPositive accepts the instrument reference price only as a number
// above zero, whatever numeric form the decoder produced.
func validationPositive(value any) bool {
	switch n := value.(type) {
	case json.Number:
		f, err := n.Float64()
		return err == nil && f > 0
	case float64:
		return n > 0
	case int:
		return n > 0
	case int64:
		return n > 0
	}
	return false
}

func validationFailure(stage, code, exceptionType string) error {
	if !validationToken.MatchString(code) {
		code = "invalid_output"
	}
	details := map[string]any{"validation_stage": stage, "validation_code": strings.ToLower(code)}
	if validationToken.MatchString(exceptionType) {
		details["exception_type"] = exceptionType
	}
	return &Failure{Code: "shioaji_validation_failed", Details: details}
}
