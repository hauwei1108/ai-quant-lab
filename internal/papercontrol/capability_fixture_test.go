package papercontrol

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// capabilityHost is a Paper host with a healthy paused Paper, the daily
// Context, the diagnostics recorder and a controller that serves the Go
// capabilities itself.
func capabilityHost(t *testing.T) (*hostFixture, *Controller) {
	t.Helper()
	f := newHostFixture(t)
	f.pointer("paper", f.image)
	f.containers["aiql-operational"] = "running"
	f.containers["aiql-live"] = "created"
	f.brokerActive, f.listening = true, true
	f.recorder = filepath.Join(f.root, "usr/local/bin/market_input_diagnostics.py")
	f.cfg.Configuration["diagnostics_recorder"] = f.recorder
	if err := os.MkdirAll(filepath.Dir(f.recorder), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(f.recorder, []byte("#!/usr/bin/python3\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	for _, dir := range []string{"workspace/automation/runtime-control/rosters", "workspace/data/market", "exports", "runtime"} {
		if err := os.MkdirAll(filepath.Join(f.cfg.Root, "paper", dir), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	canonicalWAL(t, filepath.Join(f.paper(), "runtime", "runtime.sqlite3"))
	// The generated roster the daily Context binds by path and SHA.
	if err := os.WriteFile(filepath.Join(f.paper(), filepath.FromSlash(fixtureRosterPath)), fixtureRoster, 0o644); err != nil {
		t.Fatal(err)
	}
	f.writeContext(recoveryObject{"daily_context_schema_version": 1, "context_id": "paper-daily-selection", "mode": "paper", "status": "active", "operational_release_id": "fixture-release", "exact_image_digest": f.image})
	c, err := NewController(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	return f, c
}

func (f *hostFixture) paper() string { return filepath.Join(f.cfg.Root, "paper") }

const fixtureRosterPath = "workspace/automation/runtime-control/rosters/generated.json"

var fixtureRoster = []byte(`{"paper_roster_schema_version":1,"strategies":[]}`)

// writeContext installs the active daily (or legacy) Context; a daily Context
// without an explicit roster reference binds the fixture's generated roster.
func (f *hostFixture) writeContext(value recoveryObject) {
	f.t.Helper()
	if schema, ok := recoveryInt(value["daily_context_schema_version"]); ok && schema == 1 && value["roster_reference"] == nil {
		value["roster_reference"] = recoveryObject{"path": fixtureRosterPath, "sha256": recoveryHash(fixtureRoster)}
	}
	path := filepath.Join(f.paper(), "runtime", deploymentContexts[0])
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		f.t.Fatal(err)
	}
	if err := os.WriteFile(path, recoveryCanonical(value), 0o640); err != nil {
		f.t.Fatal(err)
	}
}

// hostPath maps a container path of the Paper container back to the fixture.
func (f *hostFixture) hostPath(container string) string {
	for _, mapping := range []struct{ container, host string }{{containerWorkspace + "/exports/", filepath.Join(f.paper(), "exports")}, {containerWorkspace + "/", filepath.Join(f.paper(), "workspace")}, {containerState + "/", filepath.Join(f.paper(), "runtime")}} {
		if strings.HasPrefix(container, mapping.container) {
			return filepath.Join(mapping.host, filepath.FromSlash(strings.TrimPrefix(container, mapping.container)))
		}
	}
	f.t.Fatal("container path outside the Paper mounts", container)
	return ""
}

// marketDir creates one frozen market root with a single indexed fact file.
func (f *hostFixture) marketDir(root string) string {
	f.t.Helper()
	path := filepath.Join(f.paper(), filepath.FromSlash(root))
	if err := os.MkdirAll(path, 0o755); err != nil {
		f.t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(path, "latest-index.json"), []byte(`{"rows":1}`), 0o644); err != nil {
		f.t.Fatal(err)
	}
	return path
}

func (f *hostFixture) diagnosticLines() []string {
	lines := []string{}
	for _, record := range f.diagnostics {
		lines = append(lines, strings.Join(record.args, " "))
	}
	return lines
}

func (f *hostFixture) diagnosticsContain(prefix string) bool {
	for _, line := range f.diagnosticLines() {
		if strings.HasPrefix(line, prefix) {
			return true
		}
	}
	return false
}

func (f *hostFixture) assertNoPrivateOutput(values ...string) {
	f.t.Helper()
	for _, value := range values {
		if strings.Contains(value, "PRIVATE") {
			f.t.Fatal("private tool output escaped", value)
		}
	}
	for _, call := range f.calls {
		if strings.Contains(call, "PRIVATE") {
			f.t.Fatal("private tool output reached a command line", call)
		}
	}
}

// execText joins a docker exec command the way the fixture records it.
func execText(c Command) string { return strings.Join(append([]string{c.Name}, c.Args...), " ") }
