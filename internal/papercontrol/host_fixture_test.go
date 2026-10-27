package papercontrol

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"
)

// hostFixture fakes the Linux host the Go control plane drives: docker,
// systemd, the account tools and the files the Owner places. Every seam that
// needs root, /proc or a real unit is stubbed and recorded, so the tests pin
// the exact commands and files the Owner's host will see.
type hostFixture struct {
	// finishedAt overrides a container's docker FinishedAt (a restart and a
	// new stop change it); ids overrides its ID (a recreated container).
	finishedAt              map[string]string
	ids                     map[string]string
	t                       *testing.T
	root                    string
	cfg                     Config
	locks                   *recoveryTestLocks
	now                     time.Time
	calls                   []string
	installs                []string
	chowns                  []chownRecord
	image, other            string
	images                  map[string]string
	imageMissing            bool
	brokerActive, listening bool
	privileged              bool
	installFail, pipFails   bool
	deaf                    bool
	stops                   int
	probes                  map[string]CommandResult
	probeHook               func(stage string)
	containers              map[string]string
	health                  []string
	psNames                 string
	timersActive            bool
	accounts                map[string]bool
	brokerDir, socket       string
	secretsDir, runtimeDir  string
	systemd                 string
	runningImage            string
	restartHook             func(kind string)
	createFail              bool
	stopFails               bool
	commandHook             func(text string)
	exec                    func(c Command) (CommandResult, bool)
	runs                    func(c Command) (CommandResult, bool)
	diagnostics             []diagnosticRecord
	recorder                string
	started                 []Command
	processes               map[string]*hostTestProcess
	labels                  map[string][]string
	removedIDs              []string
	startFail               bool
	cwd                     string
	seedFails               bool
	servicesActive          bool
	lose                    func(text string) bool
	// The host actions: per-container images, the Dashboard service and its
	// image files, container logs, the journal, the Host Tool route and the
	// transient systemd service.
	containerImages    map[string]string
	dashboardActive    bool
	dashboardEnabled   bool
	dashboardStopFails bool
	dashboardImageBare bool
	logs, journal      string
	route              string
	systemdRun         func(c Command) (CommandResult, bool)
	healthHook         func(name string) string
}

// hostTestRunner is the fixture as the controller's Runner: it answers every
// command and starts the background processes the model proxy needs.
type hostTestRunner struct{ f *hostFixture }

func (r hostTestRunner) Run(ctx context.Context, c Command) (CommandResult, error) {
	return r.f.run(ctx, c)
}

func (r hostTestRunner) Start(ctx context.Context, c Command) (BackgroundProcess, error) {
	return r.f.start(ctx, c)
}

type hostTestProcess struct{ done chan struct{} }

func (p *hostTestProcess) Wait(ctx context.Context) error {
	select {
	case <-p.done:
	case <-ctx.Done():
	}
	return nil
}

// start records a background container run and marks its container running;
// the fixture's docker rm of that container ends the process.
func (f *hostFixture) start(ctx context.Context, c Command) (BackgroundProcess, error) {
	text := strings.Join(append([]string{c.Name}, c.Args...), " ")
	f.calls = append(f.calls, "START "+text)
	if f.startFail || ctx.Err() != nil {
		return nil, fail("control_command_unavailable")
	}
	// The real runner consumes the Input before it returns; the caller then
	// clears its own buffer, so the record keeps a copy.
	c.Input = append([]byte(nil), c.Input...)
	f.started = append(f.started, c)
	name := decisionArg(c.Args, "--name")
	f.containers[name] = "running"
	f.recordLabels(name, c.Args)
	process := &hostTestProcess{done: make(chan struct{})}
	if f.processes == nil {
		f.processes = map[string]*hostTestProcess{}
	}
	f.processes[name] = process
	return process, nil
}

// endProcess ends the background process of a removed container.
func (f *hostFixture) endProcess(name string) {
	if process, ok := f.processes[name]; ok {
		close(process.done)
		delete(f.processes, name)
	}
}

func (f *hostFixture) recordLabels(name string, args []string) {
	if f.labels == nil {
		f.labels = map[string][]string{}
	}
	for i, arg := range args {
		if arg == "--label" && i+1 < len(args) {
			f.labels[name] = append(f.labels[name], args[i+1])
		}
	}
}

// containerID is the fixture's immutable identity for a named container.
func containerID(name string) string {
	hash := sha256.Sum256([]byte(name))
	return hex.EncodeToString(hash[:])
}

// diagnosticRecord is one call of the passive diagnostics recorder: its
// arguments and the payload it received on stdin.
type diagnosticRecord struct {
	args    []string
	payload string
}

func newHostFixture(t *testing.T) *hostFixture {
	t.Helper()
	root := t.TempDir()
	f := &hostFixture{t: t, root: root, locks: &recoveryTestLocks{held: map[string]int{}}, now: time.Date(2026, 10, 23, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*3600)), image: recoveryTestImage, other: "sha256:" + strings.Repeat("c", 64), privileged: true, containers: map[string]string{}, accounts: map[string]bool{}, containerImages: map[string]string{}}
	f.images = map[string]string{f.image: "runtime", f.other: "runtime"}
	f.brokerDir = filepath.Join(root, "opt/aiql/host-broker")
	f.socket = filepath.Join(root, "run/aiql-broker/broker.sock")
	f.secretsDir = filepath.Join(root, "etc/aiql/secrets")
	f.runtimeDir = filepath.Join(root, "run/aiql-secrets")
	f.systemd = filepath.Join(root, "etc/systemd/system")
	f.cfg = Config{Root: filepath.Join(root, "srv/aiql"), StateDir: filepath.Join(root, "var/lib/aiql-host"), Paper: "aiql-operational", Locks: f.locks, Runner: hostTestRunner{f}, Now: func() time.Time { return f.now }, Sleep: func(context.Context, time.Duration) error { return nil }, ShareFile: func(string) error { return nil }, Configuration: map[string]string{"INVOCATION_ID": strings.Repeat("a", 32), "systemd_dir": f.systemd, "runtime_state_dir": filepath.Join(root, "var/lib/aiql"), "host_broker_dir": f.brokerDir, "broker_socket": f.socket, "secrets_runtime_dir": f.runtimeDir, "SECRETS_DIR": f.secretsDir, "broker_home": filepath.Join(root, "var/lib/aiql-broker")}}
	for _, dir := range []string{f.secretsDir, f.runtimeDir, f.systemd, filepath.Join(f.cfg.Root, "deployments")} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			t.Fatal(err)
		}
	}
	f.probes = map[string]CommandResult{
		// The Tool prints SDK chatter before its one envelope; the broker probe keeps it.
		"broker":     {Stdout: append([]byte("Response Code: 0 | Event Code: 0 | Info: host '203.66.91.161:80' connected\n"), recoveryCanonical(recoveryObject{"schema_version": "1", "tool": "broker", "command": "capabilities", "status": "ok", "data": recoveryObject{"shioaji_version": "1.7.7", "futures_account_count": 1, "fetch_contract": false, "subscribe_trade": false, "ca_activated": false, "order_permission_exposed": false}})...)},
		"market":     recoveryTestObject(recoveryObject{"schema_version": "1", "tool": "market", "command": "contracts", "status": "ok", "data": recoveryObject{"sdk_version": "1.7.7", "read_only": true, "account_queries": false, "order_effect": "none", "contracts": []any{recoveryObject{"code": "TXF"}}}}),
		"simulation": recoveryTestObject(recoveryObject{"schema_version": "1", "tool": "broker", "command": "simulation-instrument", "status": "ok", "data": recoveryObject{"product": "TMF", "simulation": true, "production_accessed": false, "read_only": true, "instrument": recoveryObject{"code": "TMFR1", "reference": 23000.5}}}),
	}
	previousListening, previousInstall, previousChown, previousFchown, previousSleep, previousPrivileged, previousSecretsChown, previousLookup := hostBrokerListening, hostBrokerInstall, hostChown, hostFchown, hostSleep, hostPrivileged, secretsChown, secretsLookup
	hostBrokerListening = func(string) bool { return f.listening }
	hostBrokerInstall = func(ctx context.Context, cfg Config, image string) (map[string]any, error) {
		f.installs = append(f.installs, image)
		if f.installFail {
			return nil, fail("host_broker_install_failed")
		}
		release := filepath.Join(f.brokerDir, "releases", strings.TrimPrefix(image, "sha256:"))
		if err := os.MkdirAll(release, 0o755); err != nil {
			f.t.Fatal(err)
		}
		_ = os.Remove(filepath.Join(f.brokerDir, "current"))
		if err := os.Symlink(release, filepath.Join(f.brokerDir, "current")); err != nil {
			f.t.Fatal(err)
		}
		f.brokerActive, f.listening = true, true
		return map[string]any{"status": "host_broker_installed", "image": image}, nil
	}
	hostChown = func(path string, uid, gid int) error {
		f.chowns = append(f.chowns, chownRecord{path: path, uid: uid, gid: gid})
		return nil
	}
	hostFchown = func(file *os.File, uid, gid int) error {
		f.chowns = append(f.chowns, chownRecord{path: file.Name(), uid: uid, gid: gid})
		return nil
	}
	// The owner a path would have on the host: the last chown the fixture
	// recorded for it (the fixture never changes real ownership).
	previousOwner := hostOwner
	hostOwner = func(path string) (int, int, bool) {
		for i := len(f.chowns) - 1; i >= 0; i-- {
			if filepath.Clean(f.chowns[i].path) == filepath.Clean(path) {
				return f.chowns[i].uid, f.chowns[i].gid, true
			}
		}
		return 0, 0, false
	}
	t.Cleanup(func() { hostOwner = previousOwner })
	hostSleep = func(ctx context.Context, _ time.Duration) error { return ctx.Err() }
	hostPrivileged = func() bool { return f.privileged }
	secretsChown = func(string, int, int) error { return nil }
	secretsLookup = func(name string) (int, int, error) {
		if name != "aiql-broker" {
			return 0, 0, errors.New("unknown account")
		}
		return 10002, 10002, nil
	}
	t.Cleanup(func() {
		hostBrokerListening, hostBrokerInstall, hostChown, hostFchown, hostSleep, hostPrivileged, secretsChown, secretsLookup = previousListening, previousInstall, previousChown, previousFchown, previousSleep, previousPrivileged, previousSecretsChown, previousLookup
	})
	return f
}

func (f *hostFixture) secret(name, value string) {
	f.t.Helper()
	writeRootOnlyFile(f.t, filepath.Join(f.secretsDir, name), value)
}

// writeRootOnlyFile writes a root-only (0400) file like the Owner's; the previous
// file is replaced, since an unprivileged test process cannot rewrite 0400.
func writeRootOnlyFile(t *testing.T, path, value string) {
	t.Helper()
	_ = os.Remove(path)
	if err := os.WriteFile(path, []byte(value), 0o400); err != nil {
		t.Fatal(err)
	}
}

// copy places a tmpfs copy as refresh-secrets would, without running it.
func (f *hostFixture) copy(name, value string) {
	f.t.Helper()
	writeRootOnlyFile(f.t, filepath.Join(f.runtimeDir, name), value)
}

func (f *hostFixture) pointer(environment, image string) {
	f.t.Helper()
	if err := os.WriteFile(filepath.Join(f.cfg.Root, "deployments", environment+".current"), []byte(image+"\n"), 0o644); err != nil {
		f.t.Fatal(err)
	}
}

func (f *hostFixture) unit() {
	f.t.Helper()
	if err := os.WriteFile(filepath.Join(f.systemd, hostBrokerUnit), []byte("[Unit]\nDescription=fixture\n"), 0o644); err != nil {
		f.t.Fatal(err)
	}
}

func (f *hostFixture) find(prefix string) string {
	for _, call := range f.calls {
		if strings.HasPrefix(call, prefix) {
			return call
		}
	}
	return ""
}

func (f *hostFixture) findLast(prefix string) string {
	for i := len(f.calls) - 1; i >= 0; i-- {
		if strings.HasPrefix(f.calls[i], prefix) {
			return f.calls[i]
		}
	}
	return ""
}

func (f *hostFixture) index(prefix string) int {
	for i, call := range f.calls {
		if strings.HasPrefix(call, prefix) {
			return i
		}
	}
	return -1
}

func (f *hostFixture) indexLast(prefix string) int {
	for i := len(f.calls) - 1; i >= 0; i-- {
		if strings.HasPrefix(f.calls[i], prefix) {
			return i
		}
	}
	return -1
}

func (f *hostFixture) count(prefix string) int {
	n := 0
	for _, call := range f.calls {
		if strings.HasPrefix(call, prefix) {
			n++
		}
	}
	return n
}

func (f *hostFixture) run(ctx context.Context, c Command) (CommandResult, error) {
	text := strings.Join(append([]string{c.Name}, c.Args...), " ")
	f.calls = append(f.calls, text)
	if f.commandHook != nil {
		f.commandHook(text)
	}
	// Like the real runner, a command under a finished context does not run.
	if ctx.Err() != nil {
		return CommandResult{ExitCode: 1}, fail("control_command_timeout")
	}
	// A command the runner gave up on: no result, its work possibly still running.
	if f.lose != nil && f.lose(text) {
		return CommandResult{ExitCode: 1}, fail("control_command_timeout")
	}
	out := func(s string) (CommandResult, error) { return CommandResult{Stdout: []byte(s)}, nil }
	failed := func(code int) (CommandResult, error) {
		return CommandResult{ExitCode: code, Stderr: []byte("PRIVATE_HOST_TRACE")}, nil
	}
	switch c.Name {
	case "docker":
		last := c.Args[len(c.Args)-1]
		switch {
		case c.Args[0] == "version":
			return out("27.3.1")
		case c.Args[0] == "image" && c.Args[1] == "inspect":
			label, known := f.images[last]
			if f.imageMissing || !known {
				return failed(1)
			}
			if decisionArg(c.Args, "--format") != "" {
				return out(label + "\n")
			}
			return out("[]")
		case c.Args[0] == "ps":
			// A name filter is a regular expression over "/<name>" and answers
			// only the containers it matches.
			if filter := strings.TrimPrefix(decisionArg(c.Args, "--filter"), "name="); filter != "" && (f.psNames == "" || !regexp.MustCompile(filter).MatchString("/"+f.psNames)) {
				return out("")
			}
			return out(f.psNames)
		case c.Args[0] == "run" && !strings.HasPrefix(decisionArg(c.Args, "--name"), "aiql-shioaji-"):
			if name := decisionArg(c.Args, "--name"); name != "" {
				f.recordLabels(name, c.Args)
			}
			if f.runs != nil {
				if result, ok := f.runs(c); ok {
					return result, nil
				}
			}
			f.t.Fatal("unexpected container run", text)
		case c.Args[0] == "run":
			stage := strings.TrimSuffix(strings.TrimPrefix(decisionArg(c.Args, "--name"), "aiql-shioaji-"), "-validation")
			if f.probeHook != nil {
				f.probeHook(stage)
			}
			result, known := f.probes[stage]
			if !known {
				f.t.Fatal("unexpected probe", text)
			}
			return result, nil
		case c.Args[0] == "exec":
			if f.exec != nil {
				if result, ok := f.exec(c); ok {
					return result, nil
				}
			}
			return out("")
		case c.Args[0] == "rm":
			if recoverySHA.MatchString(last) {
				f.removedIDs = append(f.removedIDs, last)
				for name := range f.containers {
					if containerID(name) == last {
						delete(f.containers, name)
						f.endProcess(name)
					}
				}
			} else {
				delete(f.containers, last)
				f.endProcess(last)
			}
			return out("")
		case c.Args[0] == "stop":
			if f.containers[last] != "" {
				f.containers[last] = "exited"
			}
			return out("")
		case c.Args[0] == "logs":
			return out(f.logs)
		case c.Args[0] == "restart":
			f.containers[last] = "running"
			if f.restartHook != nil {
				f.restartHook("docker")
			}
			return out("")
		case c.Args[0] == "start":
			// Like docker, a container that does not exist cannot be started.
			if f.containers[last] == "" {
				return failed(1)
			}
			f.containers[last] = "running"
			return out("")
		case c.Args[0] == "create":
			name := decisionArg(c.Args, "--name")
			if f.createFail && name == f.cfg.Paper {
				return failed(125)
			}
			for _, arg := range c.Args {
				if recoveryImage.MatchString(arg) {
					f.containerImages[name] = arg
					break
				}
			}
			if !strings.HasPrefix(name, "aiql-seed-") && !strings.HasPrefix(name, "aiql-host-broker-extract-") && !strings.HasPrefix(name, "aiql-dashboard-release-") {
				f.containers[name] = "created"
			}
			return out("0123456789abcdef")
		case c.Args[0] == "cp":
			return f.copyFromImage(c.Args[1], c.Args[2])
		case c.Args[0] == "inspect" && decisionArg(c.Args, "--type") == "container":
			// The model owner's projection of a container it may remove.
			name := strings.TrimPrefix(last, "/")
			for candidate := range f.containers {
				if candidate == name || containerID(candidate) == name {
					labels := map[string]string{}
					for _, label := range f.labels[candidate] {
						key, value, _ := strings.Cut(label, "=")
						labels[key] = value
					}
					return recoveryTestObject(modelContainer{ID: containerID(candidate), Name: "/" + candidate, Labels: labels}), nil
				}
			}
			return CommandResult{ExitCode: 1, Stderr: []byte("Error: No such object: " + last)}, nil
		case c.Args[0] == "inspect":
			format := decisionArg(c.Args, "--format")
			switch {
			case format == "{{.State.Running}}":
				return out(strconv.FormatBool(f.containers[last] == "running"))
			case format == "{{.Image}}":
				if f.runningImage != "" {
					return out(f.runningImage)
				}
				if image := f.containerImages[last]; image != "" {
					return out(image)
				}
				current, _ := deploymentPointer(f.cfg, "paper")
				return out(current)
			case strings.Contains(format, "{{.Image}}"):
				current, _ := deploymentPointer(f.cfg, "paper")
				return out("running|healthy|" + current)
			case strings.Contains(format, "health="):
				// The status row: an absent container is an error, a stopped one
				// has no health.
				state := f.containers[last]
				if state == "" {
					return failed(1)
				}
				health := "stopped"
				if state == "running" {
					health = "healthy"
					if f.healthHook != nil {
						_, health, _ = strings.Cut(f.healthHook(last), " ")
					}
				}
				return out(state + " health=" + health)
			case format == "{{.Id}} {{.State.FinishedAt}}" || format == "{{.Id}} {{.State.Status}} {{.State.FinishedAt}}":
				state := f.containers[last]
				if state == "" {
					return CommandResult{ExitCode: 1, Stderr: []byte("Error: No such object: " + last)}, nil
				}
				finished := f.finishedAt[last]
				if finished == "" {
					finished = "0001-01-01T00:00:00Z"
					if state == "exited" {
						finished = "2026-10-23T01:00:00.5Z"
					}
				}
				id := containerID(last)
				if f.ids[last] != "" {
					id = f.ids[last]
				}
				if format == "{{.Id}} {{.State.FinishedAt}}" {
					return out(id + " " + finished)
				}
				return out(id + " " + state + " " + finished)
			case format == "{{.State.StartedAt}}":
				// A created container never started; any other one did.
				switch state := f.containers[last]; state {
				case "":
					return CommandResult{ExitCode: 1, Stderr: []byte("Error: No such object: " + last)}, nil
				case "created":
					return out("0001-01-01T00:00:00Z")
				default:
					return out("2026-10-20T08:00:00.123456789Z")
				}
			case strings.Contains(format, "{{if .State.Health}}"):
				if f.healthHook != nil {
					return out(f.healthHook(last))
				}
				if len(f.health) > 0 {
					state := f.health[0]
					f.health = f.health[1:]
					return out(state)
				}
				return out("running healthy")
			default:
				// Like docker: a container the fixture never created or
				// registered is no such object.
				if state := f.containers[last]; state != "" {
					return out(state)
				}
				return CommandResult{ExitCode: 1, Stderr: []byte("Error: No such object: " + last)}, nil
			}
		}
	case "systemctl":
		unit := last(c.Args)
		switch c.Args[0] {
		case "--version":
			return out("systemd 255")
		case "is-active":
			active := f.brokerActive
			if unit == dashboardUnit {
				active = f.dashboardActive
			}
			if active {
				return out("active")
			}
			return CommandResult{ExitCode: 3, Stdout: []byte("inactive")}, nil
		case "is-enabled":
			if unit == dashboardUnit && f.dashboardEnabled {
				return out("enabled")
			}
			return CommandResult{ExitCode: 1, Stdout: []byte("disabled")}, nil
		case "daemon-reload":
			return out("")
		case "enable", "disable":
			if unit == dashboardUnit {
				f.dashboardEnabled = c.Args[0] == "enable"
			}
			return out("")
		case "restart":
			if unit == dashboardUnit {
				// The unit's runner starts the Dashboard container from the
				// dashboard pointer.
				f.dashboardActive = true
				f.containers[dashboardContainer] = "running"
				if raw, err := os.ReadFile(filepath.Join(f.cfg.Root, "deployments", "dashboard.current")); err == nil {
					f.containerImages[dashboardContainer] = strings.TrimSpace(string(raw))
				}
				return out("")
			}
			f.brokerActive = true
			f.listening = !f.deaf
			if f.restartHook != nil {
				f.restartHook("systemctl")
			}
			return out("")
		case "stop":
			if unit == dashboardUnit {
				if f.dashboardStopFails {
					return failed(1)
				}
				f.dashboardActive = false
				delete(f.containers, dashboardContainer)
				return out("")
			}
			if f.stopFails {
				return failed(1)
			}
			f.stops++
			f.brokerActive, f.listening = false, false
			return out("")
		case "show":
			if recoveryHas(c.Args, "--property=MainPID") && recoveryHas(c.Args, "--value") {
				return out("987")
			}
			if recoveryHas(c.Args, "--property=ActiveState") && recoveryHas(c.Args, "--value") {
				if c.Args[1] == dashboardUnit && f.dashboardActive {
					return out("active")
				}
				return out("inactive")
			}
			blocks := []string{}
			for _, unit := range c.Args[1 : len(c.Args)-1] {
				state, file := "inactive", "disabled"
				if strings.HasSuffix(unit, ".timer") && f.timersActive || strings.HasSuffix(unit, ".service") && f.servicesActive || unit == dashboardUnit && f.dashboardActive {
					state, file = "active", "enabled"
				}
				blocks = append(blocks, "Id="+unit+"\nLoadState=loaded\nUnitFileState="+file+"\nActiveState="+state+"\nJob=0\nInvocationID=\nResult=success\nExecMainStatus=0\nActiveEnterTimestamp=\nInactiveEnterTimestamp=")
			}
			return out(strings.Join(blocks, "\n\n"))
		}
	case "journalctl":
		return out(f.journal)
	case "systemd-run":
		if f.systemdRun != nil {
			if result, ok := f.systemdRun(c); ok {
				return result, nil
			}
		}
		f.t.Fatal("unexpected transient service", text)
	case "readlink":
		if strings.HasPrefix(last(c.Args), "/proc/") {
			return out(f.cwd)
		}
		current, _ := deploymentPointer(f.cfg, "paper")
		return out(filepath.Join(f.brokerDir, "releases", strings.TrimPrefix(current, "sha256:")))
	case "python3":
		if f.recorder != "" && len(c.Args) > 2 && c.Args[0] == "-B" && c.Args[1] == f.recorder {
			if len(c.ExtraFiles) != 0 || !strings.Contains(strings.Join(c.Env, " "), "AIQL_PAPER_CONTAINER="+f.cfg.Paper) {
				f.t.Fatal("recorder call must not inherit locks and names the Paper container", text)
			}
			f.diagnostics = append(f.diagnostics, diagnosticRecord{args: append([]string{}, c.Args[2:]...), payload: string(c.Input)})
			return out("")
		}
		// The bundle's Host Tool worker routes a request.
		if len(c.Args) == 4 && c.Args[0] == "-B" && strings.HasSuffix(c.Args[1], "historical_market.py") && c.Args[2] == "--route" {
			if f.route == "" {
				return failed(2)
			}
			return out(f.route + "\n")
		}
		// The bundle's data-only market seeder answers like paper_candidate.py.
		if len(c.Args) > 3 && c.Args[0] == "-B" && strings.HasSuffix(c.Args[1], "paper_candidate.py") && c.Args[2] == "--seed-market" {
			if f.seedFails {
				return failed(1)
			}
			return out(`{"seeded_datasets":0,"seeded_bytes":0,"orders_submitted":0,"live_effect":"none"}`)
		}
		if len(c.Args) == 4 && c.Args[1] == "-m" && c.Args[2] == "venv" {
			if c.Args[0] != "-I" {
				f.t.Fatal("the Host Broker venv must be built in isolated mode", text)
			}
			if err := os.MkdirAll(filepath.Join(c.Args[3], "bin"), 0o755); err != nil {
				f.t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(c.Args[3], "bin", "pip"), []byte("#!/bin/sh\n"), 0o755); err != nil {
				f.t.Fatal(err)
			}
		}
		return out("")
	case "chown", "chgrp", "chmod":
		return out("")
	case "groupadd":
		f.accounts[last(c.Args)] = true
		return out("")
	case "useradd":
		f.accounts["user:"+last(c.Args)] = true
		return out("")
	case "getent":
		if f.accounts[c.Args[1]] {
			return out(c.Args[1] + ":x:10001:")
		}
		return CommandResult{ExitCode: 2}, nil
	case "id":
		if f.accounts["user:"+c.Args[0]] {
			return out("uid=10002(aiql-broker)")
		}
		return CommandResult{ExitCode: 1}, nil
	}
	if strings.HasSuffix(c.Name, "/venv/bin/pip") {
		if f.pipFails {
			return failed(1)
		}
		return out("")
	}
	f.t.Fatal("unexpected host command", text)
	return CommandResult{}, nil
}

func last(args []string) string { return args[len(args)-1] }

// copyFromImage materializes what `docker cp` would copy out of the image.
func (f *hostFixture) copyFromImage(source, target string) (CommandResult, error) {
	f.t.Helper()
	write := func(relative, content string) {
		path := filepath.Join(strings.TrimSuffix(target, "/"), relative)
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			f.t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(content), 0o644); err != nil {
			f.t.Fatal(err)
		}
	}
	switch {
	case strings.Contains(source, ":/opt/aiql/host-control/"):
		// The Dashboard image carries its runner and unit; a bare image has none.
		if f.dashboardImageBare {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_HOST_TRACE")}, nil
		}
		content := "#!/bin/bash\nnew-runner\n"
		if strings.HasSuffix(source, dashboardUnit) {
			content = "[Unit]\nDescription=new-unit\n"
		}
		if err := os.WriteFile(target, []byte(content), 0o644); err != nil {
			f.t.Fatal(err)
		}
	case strings.HasSuffix(source, ":/opt/aiql/host-broker/."):
		write("gateway.py", "#!/usr/bin/python3\n")
		write("requirements.txt", "shioaji==1.7.7\n")
		write("wheelhouse/shioaji-1.7.7-cp37-abi3-manylinux_2_17_x86_64.whl", "wheel")
	case strings.HasSuffix(source, ":/opt/aiql/workspace/automation/."):
		write("selector/paper-selector-2.0.0.json", `{"paper_selector_schema_version":1,"version":"2.0.0"}`+"\n")
	default:
		if err := os.MkdirAll(strings.TrimSuffix(target, "/"), 0o755); err != nil {
			f.t.Fatal(err)
		}
	}
	return CommandResult{}, nil
}
