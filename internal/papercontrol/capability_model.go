package papercontrol

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"time"
	"unicode"
)

// The isolated decision worker: one bounded container per attempt with the
// input snapshot and its output directory mounted, the frozen configuration
// and market roots read-only, no Broker socket and no network of its own. The
// model mode talks to the provider through an operation-scoped proxy
// container that receives the dedicated key on stdin only; the fallback mode
// has no network at all. The Go owner (runModelAs) removes both containers by
// their immutable IDs on every terminal; the worker additionally stops its own
// proxy on return so the background client cannot outlive the attempt.

// runDecisionModel is replaced by tests that stub the worker itself.
var runDecisionModel = (*Controller).runDecisionContainer

const (
	modelInputMount     = containerRepository + "/.paper-inputs/input.json"
	modelPremarketMount = containerRepository + "/.paper-inputs/premarket.json"
	modelContextMount   = containerRepository + "/.paper-inputs/trial-context.json"
	modelOutputMount    = containerRepository + "/.codex-output"
	modelProxyPort      = "8080"
)

// openAIKey reads the Owner's root-only key file. A missing, linked, empty or
// malformed file makes the model mode unavailable and the caller falls back;
// the value travels to the proxy on stdin and is never placed in an argument,
// an environment or a result.
func openAIKey(cfg Config) ([]byte, error) {
	dir := cfg.Configuration["SECRETS_DIR"]
	if dir == "" {
		dir = secretsDefaultDir
	}
	path := filepath.Join(dir, "OPENAI_API_KEY")
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() == 0 || info.Size() > secretMaximumBytes {
		return nil, fail("model_key_unavailable")
	}
	raw, err := readBounded(path, secretMaximumBytes)
	if err != nil {
		return nil, fail("model_key_unavailable")
	}
	// The file bytes are cleared once the handed-over copy exists; the caller
	// clears that copy after the proxy has read it.
	defer func() {
		for i := range raw {
			raw[i] = 0
		}
	}()
	value := bytes.Trim(raw, "\r\n")
	if len(value) == 0 || bytes.IndexFunc(value, unicode.IsSpace) >= 0 {
		return nil, fail("model_key_invalid")
	}
	key := make([]byte, 0, len(value)+1)
	key = append(key, value...)
	return append(key, '\n'), nil
}

// rosterMount binds the exact generated roster the daily Context names, after
// proving its bytes; a drifted or missing roster stops the worker.
func (c *Controller) rosterMount(contextHost string) ([]string, error) {
	raw, err := readBounded(contextHost, 1024*1024)
	if err != nil {
		return nil, fail("paper_roster_context_invalid")
	}
	value, err := recoveryJSON(raw)
	if err != nil {
		return nil, fail("paper_roster_context_invalid")
	}
	if schema, ok := recoveryInt(value["daily_context_schema_version"]); !ok || schema != 1 {
		return nil, nil
	}
	reference := recoveryMap(value["roster_reference"])
	path, sha := recoveryString(reference, "path"), recoveryString(reference, "sha256")
	if !rosterPath.MatchString(path) || !recoverySHA.MatchString(sha) {
		return nil, fail("paper_roster_reference_invalid")
	}
	host := filepath.Join(c.paperRoot(), filepath.FromSlash(path))
	info, err := os.Lstat(host)
	if err != nil || !info.Mode().IsRegular() {
		return nil, fail("paper_roster_unavailable")
	}
	rosterRaw, err := readBounded(host, 4*1024*1024)
	if err != nil || recoveryHash(rosterRaw) != sha {
		return nil, fail("paper_roster_drifted")
	}
	return []string{"--mount", "type=bind,source=" + host + ",target=" + containerRepository + "/" + path + ",readonly"}, nil
}

// configurationMountArguments are the frozen strategy configuration of the
// running Paper, the same files the Paper container reads, read-only.
func (c *Controller) configurationMountArguments() ([]string, error) {
	d, err := NewDeployment(c.cfg)
	if err != nil {
		return nil, err
	}
	mounts, err := d.paperConfigurationMounts()
	if err != nil {
		return nil, err
	}
	args := []string{}
	for _, mount := range mounts {
		args = append(args, "--mount", "type=bind,src="+mount.Source+",dst="+mount.Target+",readonly")
	}
	return args, nil
}

// marketMountArguments binds every available frozen root read-only. The daily
// Context explicitly permits incomplete data and cash, so a root the Host
// could not provide becomes an empty read-only directory for it; any other
// Context stops instead of starting a worker on an incomplete picture.
func (c *Controller) marketMountArguments(roots marketRoots, daily bool) ([]string, error) {
	args := []string{}
	for _, root := range roots.roots {
		host := filepath.Join(c.paperRoot(), filepath.FromSlash(root))
		info, err := os.Lstat(host)
		present := err == nil && info.IsDir()
		available := recoveryHas(roots.available, root)
		switch {
		case available && present:
			args = append(args, "--mount", "type=bind,src="+host+",dst="+containerRepository+"/"+root+",readonly")
		case daily:
			args = append(args, "--tmpfs", containerRepository+"/"+root+":ro,noexec,nosuid,nodev,size=1m")
		default:
			return nil, fail("paper_decision_market_mount_invalid")
		}
	}
	return args, nil
}

// runDecisionContainer runs one bounded decision attempt. Its only product is
// the proposal file in the output directory; stdout and stderr are returned
// to the owner, which discards them.
func (c *Controller) runDecisionContainer(ctx context.Context, timeout time.Duration, operation, invocation string, args []string) (CommandResult, error) {
	if len(args) < 6 || len(args) > 7 || !controlInvocation(operation) || !controlInvocation(invocation) {
		return CommandResult{ExitCode: 1}, fail("model_process_configuration_invalid")
	}
	phase, mode, inputHost, outputRoot, premarketHost, contextHost := args[0], args[1], args[2], args[3], args[4], args[5]
	image, err := deploymentPointer(c.cfg, "paper")
	if err != nil || image == "" {
		return CommandResult{ExitCode: 1}, fail("paper_image_unavailable")
	}
	roots, err := c.readMarketRoots(ctx, contextHost, inputHost, "")
	if err != nil {
		return CommandResult{ExitCode: 1}, err
	}
	daily := contextIsDaily(contextHost)
	name := modelContainerName("decision", operation)
	proxy := modelContainerName("proxy", operation)
	if err := ownedDirectory(filepath.Dir(outputRoot), outputRoot, 0o700, runtimeImageUID, runtimeImageUID); err != nil {
		return CommandResult{ExitCode: 1}, fail("model_output_unavailable")
	}
	for _, stale := range []string{"paper-decision.json", "codex-result.json"} {
		if err := os.Remove(filepath.Join(outputRoot, stale)); err != nil && !os.IsNotExist(err) {
			return CommandResult{ExitCode: 1}, fail("model_output_unavailable")
		}
	}
	labels := []string{"--label", "aiql.paper.operation=" + operation, "--label", "aiql.paper.invocation=" + invocation}
	run := append([]string{"run", "--rm", "--pull", "never", "--name", name}, labels...)
	run = append(run, "--label", "aiql.paper.component=decision", "--user", "10001:10001", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--pids-limit", "256",
		"--env", "AIQL_IMAGE_DIGEST="+image,
		"--mount", "type=bind,src="+inputHost+",dst="+modelInputMount+",readonly",
		"--mount", "type=bind,src="+outputRoot+",dst="+modelOutputMount,
		"--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=128m",
		"--tmpfs", "/home/aiql:rw,noexec,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=32m",
		"--log-driver", "journald", "--log-opt", "tag=aiql-paper-decision-"+phase)
	configuration, err := c.configurationMountArguments()
	if err != nil {
		return CommandResult{ExitCode: 1}, err
	}
	run = append(run, configuration...)
	if info, err := os.Lstat(filepath.Join(c.cfg.Root, "paper-selector")); err == nil && info.IsDir() {
		run = append(run, "--mount", "type=bind,source="+filepath.Join(c.cfg.Root, "paper-selector")+",target="+containerRepository+"/.paper-selector,readonly")
	}
	market, err := c.marketMountArguments(roots, daily)
	if err != nil {
		return CommandResult{ExitCode: 1, Stdout: recoveryCanonical(recoveryObject{"tool": "ops", "error": recoveryObject{"code": "paper_decision_market_mount_invalid"}})}, err
	}
	run = append(run, market...)
	if phase == "intraday" {
		run = append(run, "--mount", "type=bind,src="+premarketHost+",dst="+modelPremarketMount+",readonly")
	}
	roster, err := c.rosterMount(contextHost)
	if err != nil {
		return CommandResult{ExitCode: 1}, err
	}
	run = append(run, roster...)
	if info, err := os.Lstat(contextHost); err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
		return CommandResult{ExitCode: 1}, fail("model_context_unavailable")
	}
	run = append(run, "--mount", "type=bind,src="+contextHost+",dst="+modelContextMount+",readonly")
	if mode == "codex" {
		starter, ok := c.cfg.Runner.(BackgroundRunner)
		if !ok {
			return CommandResult{ExitCode: 1}, fail("model_proxy_unavailable")
		}
		key, err := openAIKey(c.cfg)
		if err != nil {
			return CommandResult{ExitCode: 1}, err
		}
		proxyArgs := append([]string{"run", "--rm", "--pull", "never", "--interactive", "--name", proxy}, labels...)
		proxyArgs = append(proxyArgs, "--label", "aiql.paper.component=proxy", "--user", "10001:10001", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--pids-limit", "64", "--read-only", "--network", "bridge",
			"--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m", "--log-driver", "journald", "--log-opt", "tag=aiql-paper-openai-proxy-"+phase, image, "codex-responses-api-proxy", "--port", modelProxyPort)
		process, err := starter.Start(ctx, Command{Name: "docker", Args: proxyArgs, Input: key, Timeout: timeout + time.Minute, ExtraFiles: []*os.File{}})
		for i := range key {
			key[i] = 0
		}
		if err != nil {
			return CommandResult{ExitCode: 1}, fail("model_proxy_unavailable")
		}
		defer func() {
			stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 30*time.Second)
			defer cancel()
			_, _ = hostRun(stopCtx, c.cfg, "model_proxy_stop_failed", 20*time.Second, "docker", "rm", "-f", proxy)
			_ = process.Wait(stopCtx)
		}()
		running := false
		for attempt := 0; attempt < 20 && !running; attempt++ {
			state, err := hostRun(ctx, c.cfg, "model_proxy_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.State.Running}}", proxy)
			running = err == nil && string(state) == "true"
			if !running {
				if err := hostSleep(ctx, time.Second); err != nil {
					break
				}
			}
		}
		if !running {
			return CommandResult{ExitCode: 1}, fail("model_proxy_unavailable")
		}
		if err := hostSleep(ctx, time.Second); err != nil {
			return CommandResult{ExitCode: 1}, fail("model_process_interrupted")
		}
		run = append(run, "--network", "container:"+proxy, "--env", "CODEX_PROXY_PORT="+modelProxyPort)
	} else {
		run = append(run, "--network", "none")
	}
	run = append(run, image, "quant-cloud-runtime", "paper-day", "propose", "--repository-root", containerRepository, "--input-snapshot", modelInputMount, "--output", modelOutputMount+"/paper-decision.json", "--phase", phase, "--proposal-mode", mode)
	if phase == "intraday" {
		run = append(run, "--decision", modelPremarketMount)
	}
	run = append(run, "--task-context", modelContextMount)
	if mode == "fallback" && len(args) == 7 {
		run = append(run, "--fallback-reason", args[6])
	}
	result, err := c.runContainerCommand(ctx, Command{Name: "docker", Args: run, Timeout: timeout, ExtraFiles: []*os.File{}})
	if err != nil {
		return result, fail("model_process_interrupted")
	}
	return result, nil
}
