package papercontrol

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

// dashboardTokenPattern bounds the Dashboard health strings the status repeats.
var dashboardTokenPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}$`)

// hostStatus is the host half of status, the Go owner of the retired bash
// status rows: the control bundle, the Host Broker release, the three
// containers, the units outside the trading set, the Dashboard (service,
// health endpoint, files, classified journal and schema probe) and the
// diagnostics recorder. It only reads; a row whose source does not answer says
// so for itself and never fails the status.
var hostStatusUnits = []string{"aiql-daily-review.timer", "aiql-daily-review.service", dashboardUnit, "aiql-watchdog.timer", "aiql-watchdog.service", bootSecretsUnit, hostBrokerUnit}

// dashboardSchemaProbe is the read-only SQLite probe the retired host ran in
// the Paper container: table presence, journal mode and the WAL sidecars.
const dashboardSchemaProbe = `import os,sqlite3,sys; path=sys.argv[1]; c=sqlite3.connect("file:"+path+"?mode=ro",uri=True); names={row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type=\"table\"")}; required=("runtime_events","cycles","schedule_runs","alerts"); journal=c.execute("PRAGMA journal_mode").fetchone()[0]; print(" ".join(name+"="+str(int(name in names)) for name in required)+" journal_mode="+str(journal)+" wal="+str(int(os.path.exists(path+"-wal")))+" shm="+str(int(os.path.exists(path+"-shm"))))`

func (c *Controller) hostStatus(ctx context.Context) map[string]any {
	broker := newHostBroker(c.cfg)
	host := map[string]any{"control": c.controlIdentity(), "host_broker": map[string]any{"active": broker.active(ctx), "release": brokerRelease(broker)}}
	containers := map[string]any{}
	liveRunning, liveUnknown := false, false
	for _, environment := range []string{"paper", "live", "development"} {
		name, _ := containerName(c.cfg, environment)
		row, err := hostRun(ctx, c.cfg, "paper_container_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.State.Status}} health={{if .State.Running}}{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}{{else}}stopped{{end}}", name)
		if err != nil {
			// Only a container docker says it does not have is absent; a
			// docker that does not answer leaves the state unknown.
			state := "absent"
			if present, presentErr := containerPresent(ctx, c.cfg, name); presentErr != nil || present {
				state = "unknown"
				liveUnknown = liveUnknown || environment == "live"
			}
			containers[environment] = map[string]any{"container": name, "state": state}
			continue
		}
		state, health, _ := strings.Cut(string(row), " health=")
		containers[environment] = map[string]any{"container": name, "state": state, "health": health}
		// Any Live state that can hold a process (running, paused, restarting,
		// removing) is not a stopped skeleton.
		if environment == "live" && !recoveryHas([]string{"created", "exited", "dead"}, state) {
			liveRunning = true
		}
	}
	host["containers"] = containers
	host["live_skeleton_stopped"] = !liveRunning && !liveUnknown
	// absent, honoured (heal and the watchdog leave this stopped Paper alone),
	// gated (the record matches, but a Recovery Gate stands, so the watchdog
	// alerts), stale (the record names an earlier container or stop) or unknown.
	ownerStop := ownerStopState(ctx, c.cfg)
	if ownerStop == "honoured" && recoveryExists(c.recovery.gate) {
		ownerStop = "gated"
	}
	host["paper_stopped_by_owner"] = ownerStop
	host["units"] = hostUnits(ctx, c.cfg, hostStatusUnits)
	host["dashboard"] = c.dashboardStatus(ctx)
	recorder := map[string]any{"present": false}
	if raw, err := readBounded(c.recorderPath(), 1024*1024); err == nil {
		recorder = map[string]any{"present": true, "sha256": recoveryHash(raw)}
	}
	host["diagnostics_recorder"] = recorder
	return host
}

// controlIdentity is the installed control bundle's identity and the hash of
// the executable answering, for the Owner to match against the build record.
func (c *Controller) controlIdentity() map[string]any {
	identity := map[string]any{"bundle_sha256": c.cfg.Configuration["CONTROL_BUNDLE_SHA256"], "binary_sha256": "unknown"}
	if path, err := os.Executable(); err == nil {
		if file, err := os.Open(path); err == nil {
			hash := sha256.New()
			if _, err := io.Copy(hash, file); err == nil {
				identity["binary_sha256"] = hex.EncodeToString(hash.Sum(nil))
			}
			_ = file.Close()
		}
	}
	return identity
}

// brokerRelease is the image whose Host Broker release `current` points at.
func brokerRelease(broker hostBroker) string {
	target, err := os.Readlink(broker.current)
	if err != nil {
		return "absent"
	}
	if hex := filepath.Base(target); recoverySHA.MatchString(hex) {
		return "sha256:" + hex
	}
	return "unknown"
}

// hostUnits reads the state of units outside the trading set in one systemctl
// call; a unit systemd does not know answers not-found like systemctl does,
// and a failed query marks every unit unknown.
func hostUnits(ctx context.Context, cfg Config, names []string) map[string]any {
	units := map[string]any{}
	args := append([]string{"show"}, names...)
	args = append(args, "--property=Id,LoadState,UnitFileState,ActiveState,Result,ExecMainStatus,ActiveEnterTimestamp,InactiveEnterTimestamp")
	result, err := cfg.Runner.Run(ctx, Command{Name: "systemctl", Args: args, Timeout: 10 * time.Second, ExtraFiles: []*os.File{}})
	if err == nil && (result.ExitCode == 0 || result.ExitCode == 4) {
		for _, block := range strings.Split(strings.ReplaceAll(string(result.Stdout), "\r\n", "\n"), "\n\n") {
			id := ""
			fields := map[string]any{}
			for _, line := range strings.Split(block, "\n") {
				key, value, ok := strings.Cut(line, "=")
				switch {
				case !ok:
				case key == "Id":
					id = value
				default:
					fields[key] = value
				}
			}
			if recoveryHas(names, id) {
				units[id] = fields
			}
		}
	}
	for _, name := range names {
		if units[name] == nil {
			units[name] = map[string]any{"LoadState": "unknown"}
		}
	}
	return units
}

// dashboardStatus is what the retired status printed about the Dashboard: the
// health endpoint's answer, the installed files with the free space beside
// them, the journal's classified reason when the service is not healthy and
// the schema probe of the Paper database it reads.
func (c *Controller) dashboardStatus(ctx context.Context) map[string]any {
	paths := dashboardPaths(c.cfg)
	url := dashboardURL(c.cfg)
	answer, healthy := dashboardHealth(ctx, url, 5*time.Second)
	health := map[string]any{"endpoint": url, "reachable": answer != nil, "healthy": healthy}
	// The endpoint's strings are passed through as bounded tokens only.
	for _, key := range []string{"status", "mode", "configuration", "data_source"} {
		if value, ok := answer[key].(string); ok && dashboardTokenPattern.MatchString(value) {
			health[key] = value
		}
	}
	if value, ok := answer["read_only"].(bool); ok {
		health["read_only"] = value
	}
	files := map[string]any{"runner": filePresence(paths.runner), "unit": filePresence(paths.unit), "root_avail_kib": "unknown", "data_avail_kib": "unknown"}
	if kib, ok := availableKiB(filepath.Dir(paths.runner)); ok {
		files["root_avail_kib"] = kib
	}
	if kib, ok := availableKiB(c.cfg.Root); ok {
		files["data_avail_kib"] = kib
	}
	reason := "none"
	if !(healthy && unitActive(ctx, c.cfg, dashboardUnit)) {
		reason = "unknown"
		if raw, err := hostRun(ctx, c.cfg, "dashboard_journal_unavailable", 10*time.Second, "journalctl", "-u", dashboardUnit, "-n", "20", "--no-pager", "-o", "cat"); err == nil {
			reason = dashboardJournalReason(string(raw))
		}
	}
	return map[string]any{"health": health, "files": files, "journal_reason": reason, "database": c.dashboardDatabase(ctx)}
}

func filePresence(path string) string {
	if info, err := os.Lstat(path); err == nil && info.Mode().IsRegular() && info.Size() > 0 {
		return "present"
	}
	return "absent"
}

// dashboardJournalReason classifies the Dashboard service's last journal lines
// into the fixed reasons the Owner's runbook knows; the last matching line
// wins, as it did in the retired host.
func dashboardJournalReason(journal string) string {
	reason := "none"
	for _, line := range strings.Split(journal, "\n") {
		for _, item := range []struct{ needle, reason string }{
			{"dashboard authentication configuration is invalid", "oauth_config_invalid"},
			{"dashboard data source is unavailable", "database_unavailable"},
			{"dashboard server stopped", "server_stopped"},
			{"Cannot connect to the Docker daemon", "docker_unavailable"},
			{"docker: error", "docker_unavailable"},
			{"permission denied", "permission_denied"},
			{"Permission denied", "permission_denied"},
			{"No such file or directory", "path_missing"},
			{"no such file or directory", "path_missing"},
		} {
			if strings.Contains(line, item.needle) {
				reason = item.reason
			}
		}
	}
	return reason
}

// dashboardDatabase probes the Paper database's schema through the running
// Paper container, read-only; without a running container it is unavailable.
func (c *Controller) dashboardDatabase(ctx context.Context) any {
	raw, err := hostRun(ctx, c.cfg, "dashboard_database_unavailable", 15*time.Second, "docker", "exec", c.cfg.Paper, "/opt/venv/bin/python", "-c", dashboardSchemaProbe, containerState+"/runtime.sqlite3")
	if err != nil || len(raw) == 0 {
		return "unavailable"
	}
	schema := map[string]any{}
	for _, token := range strings.Fields(string(raw)) {
		if key, value, ok := strings.Cut(token, "="); ok {
			schema[key] = value
		}
	}
	if len(schema) == 0 {
		return "unavailable"
	}
	return schema
}
