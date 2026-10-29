//go:build linux

package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

// The separate Host QA binary runs the production Go CLI with private Config.
// This Runtime QA binary never imports Host control. Generated systemd services,
// OnFailure, timers, FileLocker, Runtime CLI, SQLite and Dashboard are real.
// Docker transport, SDK, clock and SNS are synthetic; CloudWatch is not run.
func TestHostSafetyServiceAlertAndNextDayJoined(t *testing.T) {
	if os.Getenv("AIQL_PRIVATE_SYSTEMD_TEST") != "1" {
		t.Skip("requires explicit private-systemd test environment")
	}
	if os.Geteuid() != 0 {
		t.Fatal("private systemd fixture requires root")
	}
	source := os.Getenv("AIQL_VALIDATION_REPOSITORY_ROOT")
	if source == "" {
		source, _ = filepath.Abs("../..")
	}
	hostBinary := os.Getenv("AIQL_PRIVATE_HOST_TEST_BINARY")
	if hostBinary == "" {
		goTool, e := exec.LookPath("go")
		if e != nil {
			t.Skip("Host-specific QA requires separate Host test binary or Go compiler; Runtime image has neither")
		}
		hostBinary = filepath.Join(t.TempDir(), "host-control.test")
		ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
		defer cancel()
		c := exec.CommandContext(ctx, goTool, "test", "-c", "-o", hostBinary, "./cmd/quant-paper-control")
		c.Dir = source
		if output, e := c.CombinedOutput(); e != nil {
			t.Fatalf("build Host test binary: %v %s", e, output)
		}
	}
	base, e := os.MkdirTemp("/run", "aiql-private-qa-")
	if e != nil {
		t.Fatal(e)
	}
	// The fixture remains visible under the production PrivateTmp=true.
	t.Cleanup(func() { _ = os.RemoveAll(base) })
	t.Setenv("TMPDIR", base)
	copyBinary := func(path, name string) string {
		t.Helper()
		raw, e := os.ReadFile(path)
		if e != nil {
			t.Fatal(e)
		}
		target := filepath.Join(base, name)
		if e = os.WriteFile(target, raw, 0755); e != nil {
			t.Fatal(e)
		}
		return target
	}
	hostBinary = copyBinary(hostBinary, "host-control.test")
	runtimeBinary := copyBinary(os.Args[0], "runtime.test")
	// Generated services keep the production ProtectHome=true, and CI checks the
	// repository out below /home. The whole joined chain therefore reads only
	// the source subset copied below the /run fixture base.
	source = copyPrivateUnitSource(t, source, base)
	t.Setenv("AIQL_VALIDATION_REPOSITORY_ROOT", source)
	for _, scenario := range []string{"active", "owner_paused", "unknown"} {
		t.Run(scenario, func(t *testing.T) {
			image := "sha256:" + strings.Repeat("d", 64)
			f := newLifecycleFixture(t, agentpaperexecution.Buy, image)
			for _, path := range []string{f.source, f.python} {
				if protectHomeHidden(path) {
					t.Fatalf("generated ProtectHome=true services cannot read %s", path)
				}
			}
			daily, _, _ := f.dailyInputFixture(t)
			raw, e := os.ReadFile(daily)
			if e != nil {
				t.Fatal(e)
			}
			var dailyValue map[string]any
			_ = json.Unmarshal(raw, &dailyValue)
			dailyValue["expires_at"] = f.at.Add(72 * time.Hour).Format(time.RFC3339Nano)
			selection := filepath.Join(f.root, "runtime/agent-paper-runtime-context.json")
			_ = os.MkdirAll(filepath.Dir(selection), 0700)
			writeCommandJSON(t, selection, dailyValue)
			f.config.SelectionContextPath = selection
			program := filepath.Join(f.root, "workspace/automation/runtime-control/contexts/portfolio-rehearsal-batch-portfolio-program.json")
			raw, e = os.ReadFile(f.config.ProgramContextPath)
			if e != nil {
				t.Fatal(e)
			}
			if e = os.WriteFile(program, raw, 0600); e != nil {
				t.Fatal(e)
			}
			f.config.ProgramContextPath = program
			f.clock(8, 47)
			f.cli(t, "open", 0)
			f.clock(13, 44)
			f.config.CloseReason = "safety_flatten"
			if scenario == "unknown" {
				f.update(map[string]any{"net": 2})
			}
			hostRoot, stateDir := filepath.Join(f.root, "host-root"), filepath.Join(f.root, "host-state")
			_ = os.MkdirAll(filepath.Join(hostRoot, "deployments"), 0700)
			_ = os.MkdirAll(stateDir, 0700)
			if e = os.Symlink(f.root, filepath.Join(hostRoot, "paper")); e != nil {
				t.Fatal(e)
			}
			_ = os.WriteFile(filepath.Join(hostRoot, "deployments/paper.current"), []byte(image), 0600)
			prefix := fmt.Sprintf("aiql-private-qa-%d-%s", os.Getpid(), scenario)
			primary, safety, timer := prefix+"-tick.service", prefix+"-safety.service", prefix+"-tick.timer"
			clockPath, receipts := filepath.Join(f.root, "clock"), filepath.Join(f.root, "sns-receipts")
			setClock := func(day string, hour, minute int) {
				f.config.TradingDate = day
				f.clock(hour, minute)
				_ = os.WriteFile(clockPath, []byte(f.at.Format(time.RFC3339Nano)), 0600)
			}
			setClock("2026-10-13", 13, 44)
			_ = f.cliCommand(t, "close-day")
			probe, e := os.ReadFile(filepath.Join(f.root, "cli-close-day.json"))
			if e != nil {
				t.Fatal(e)
			}
			configPath := filepath.Join(f.root, "host.json")
			writeCommandJSON(t, configPath, map[string]any{"Root": f.root, "Source": source, "Python": f.python, "State": f.statePath, "Program": program, "Selection": selection, "Image": image, "HostRoot": hostRoot, "StateDir": stateDir, "RuntimeBinary": runtimeBinary, "Clock": clockPath, "Prefix": prefix, "Receipts": receipts, "RuntimeProbe": json.RawMessage(probe), "Units": map[string]string{"aiql-portfolio-paper-tick.service": primary, "aiql-portfolio-paper-failure-safety.service": safety, "aiql-portfolio-paper-tick.timer": timer}})
			hostCommand := func(args ...string) *exec.Cmd {
				c := exec.Command(hostBinary, append([]string{"-test.run=^TestHostLifecycleChild$", "--"}, args...)...)
				c.Env = []string{"PATH=" + os.Getenv("PATH"), "TMPDIR=" + base, "AIQL_PRIVATE_SYSTEMD_TEST=1", "AIQL_PRIVATE_HOST_CONFIG=" + configPath}
				return c
			}
			hostCall := func(args ...string) {
				t.Helper()
				out, e := hostCommand(args...).CombinedOutput()
				if e != nil {
					t.Fatalf("Host CLI %v: %v %s", args, e, out)
				}
			}
			rendered, e := hostCommand("render-units").CombinedOutput()
			if e != nil {
				t.Fatalf("render units: %v %s", e, rendered)
			}
			var definitions map[string]struct {
				Content []byte
				Remove  bool
			}
			if json.Unmarshal(rendered, &definitions) != nil {
				t.Fatal("invalid rendered units")
			}
			var units []string
			ctl := func(args ...string) (string, error) {
				ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
				defer cancel()
				c := exec.CommandContext(ctx, "systemctl", args...)
				out, e := c.CombinedOutput()
				return strings.TrimSpace(string(out)), e
			}
			mustCtl := func(args ...string) string {
				t.Helper()
				out, e := ctl(args...)
				if e != nil {
					t.Fatalf("systemctl %v: %v %s", args, e, out)
				}
				return out
			}
			t.Cleanup(func() {
				out, _ := ctl("list-units", "--all", "--plain", "--no-legend", prefix+"*")
				for _, line := range strings.Split(out, "\n") {
					fields := strings.Fields(line)
					if len(fields) > 0 && strings.HasPrefix(fields[0], prefix) {
						_, _ = ctl("stop", fields[0])
						_, _ = ctl("reset-failed", fields[0])
					}
				}
				for _, name := range units {
					_, _ = ctl("disable", "--now", name)
					_, _ = ctl("stop", name)
					_, _ = ctl("reset-failed", name)
					_ = os.Remove(filepath.Join("/run/systemd/system", name))
				}
				_, _ = ctl("daemon-reload")
			})
			for canonical, actual := range map[string]string{"aiql-portfolio-paper-tick.service": primary, "aiql-portfolio-paper-failure-safety.service": safety, "aiql-portfolio-paper-tick.timer": timer} {
				body := string(definitions[canonical].Content)
				if body == "" {
					t.Fatal("missing generated unit", canonical)
				}
				if strings.HasSuffix(canonical, ".service") && !strings.Contains(body, "\nProtectHome=true\n") {
					t.Fatal("generated unit lost production ProtectHome=true", canonical)
				}
				var lines []string
				for _, line := range strings.Split(body, "\n") {
					if strings.HasPrefix(line, "After=") || strings.HasPrefix(line, "Wants=") {
						continue
					}
					if strings.HasPrefix(line, "OnCalendar=") {
						line = "OnActiveSec=25s"
					}
					line = strings.ReplaceAll(line, "aiql-portfolio-paper-failure-safety.service", safety)
					line = strings.ReplaceAll(line, "aiql-portfolio-paper-tick.service", primary)
					if strings.HasPrefix(line, "ExecStart=/usr/local/bin/aiql-agent-paper ") || strings.HasPrefix(line, "ExecStopPost=/usr/local/bin/aiql-agent-paper ") {
						key, value, _ := strings.Cut(line, "=")
						action := strings.TrimPrefix(value, "/usr/local/bin/aiql-agent-paper ")
						line = key + "=/usr/bin/env TMPDIR=" + base + " AIQL_PRIVATE_SYSTEMD_TEST=1 AIQL_PRIVATE_HOST_CONFIG=" + configPath + " " + hostBinary + " -test.run=^TestHostLifecycleChild$ -- " + action
					}
					lines = append(lines, line)
				}
				if e = os.WriteFile(filepath.Join("/run/systemd/system", actual), []byte(strings.Join(lines, "\n")), 0644); e != nil {
					t.Fatal(e)
				}
				units = append(units, actual)
			}
			mustCtl("daemon-reload")
			if scenario != "owner_paused" {
				mustCtl("enable", "--now", timer)
			}
			trigger := safety
			if scenario == "unknown" {
				trigger = primary
			}
			_, startErr := ctl("start", trigger)
			if scenario == "unknown" {
				if mustCtl("show", primary, "--property=Result", "--value") != "exit-code" || mustCtl("show", primary, "--property=ExecMainStatus", "--value") != "1" {
					t.Fatal("primary Go CLI did not fail")
				}
				deadline := time.Now().Add(35 * time.Second)
				for time.Now().Before(deadline) {
					v := mustCtl("show", safety, "--property=ExecMainExitTimestampMonotonic", "--value")
					if v != "" && v != "0" {
						break
					}
					time.Sleep(100 * time.Millisecond)
				}
			}
			result, status := mustCtl("show", safety, "--property=Result", "--value"), mustCtl("show", safety, "--property=ExecMainStatus", "--value")
			wantResult, wantStatus := "success", "0"
			if scenario == "unknown" {
				wantResult, wantStatus = "exit-code", "1"
			}
			if result != wantResult || status != wantStatus || (startErr != nil) != (scenario == "unknown") {
				log, _ := exec.Command("journalctl", "-u", safety, "-n", "25", "--no-pager").CombinedOutput()
				t.Fatalf("service %s/%s start=%v journal=%s", result, status, startErr, log)
			}
			// The collector must observe terminal systemd state after ExecStopPost,
			// not report a successful return from the main Go function as success.
			invocation := mustCtl("show", safety, "--property=InvocationID", "--value")
			if invocation == "" {
				// After a successful collector exits, systemd may legitimately GC
				// an unreferenced paused unit. Its real journal retains the identity.
				journal, readErr := exec.Command("journalctl", "-u", safety, "-o", "json", "--no-pager", "-n", "40").Output()
				if readErr != nil {
					t.Fatal(readErr)
				}
				for _, line := range strings.Split(string(journal), "\n") {
					var event map[string]any
					if json.Unmarshal([]byte(line), &event) == nil {
						if id, ok := event["_SYSTEMD_INVOCATION_ID"].(string); ok && len(id) == 32 {
							if invocation != "" && invocation != id {
								t.Fatal("private service changed invocation")
							}
							invocation = id
						}
					}
				}
			}
			// The collector's observation of that invocation is its own output,
			// which systemd keeps in the journal of the transient result unit.
			collector := prefix + "-aiql-paper-result-" + invocation + ".service"
			observed := func() bool {
				raw, _ := exec.Command("journalctl", "--no-pager", "-o", "cat", "-u", collector).Output()
				for _, line := range strings.Split(string(raw), "\n") {
					var event map[string]any
					if json.Unmarshal([]byte(line), &event) != nil {
						continue
					}
					if event["status"] == "observed" && event["invocation_id"] == invocation && event["unit"] == "aiql-portfolio-paper-failure-safety.service" && fmt.Sprint(event["exit_code"]) == wantStatus && event["service_success"] == (wantStatus == "0") && event["live_effect"] == "none" {
						return true
					}
				}
				return false
			}
			captureDeadline := time.Now().Add(15 * time.Second)
			found := false
			for !found && time.Now().Before(captureDeadline) {
				if found = invocation != "" && observed(); !found {
					time.Sleep(100 * time.Millisecond)
				}
			}
			if !found {
				logs, _ := exec.Command("journalctl", "--no-pager", "-n", "60", "-u", prefix+"*").CombinedOutput()
				t.Fatalf("collector observation of %s (exit %s) missing from %s: journal=%s", invocation, wantStatus, collector, logs)
			}
			active := mustCtl("show", timer, "--property=ActiveState", "--value")
			enabled, _ := ctl("is-enabled", timer)
			if scenario == "active" {
				if active != "active" || enabled != "enabled" {
					t.Fatalf("authorized timer changed %s %s", active, enabled)
				}
			} else if active != "inactive" || enabled == "enabled" {
				t.Fatal("paused timer enabled", active, enabled)
			}
			gate := filepath.Join(stateDir, "RECOVERY_REQUIRES_RECONCILIATION")
			if scenario == "unknown" {
				if _, e = os.Stat(gate); e != nil {
					t.Fatal("missing Gate")
				}
				deadline := time.Now().Add(35 * time.Second)
				for time.Now().Before(deadline) {
					raw, _ = os.ReadFile(receipts)
					if strings.Count(string(raw), "\n") == 2 {
						break
					}
					time.Sleep(100 * time.Millisecond)
				}
				if strings.Count(string(raw), "\n") != 2 || !strings.Contains(string(raw), `"component":"session"`) || !strings.Contains(string(raw), `"component":"eod"`) {
					t.Fatalf("notification receipts %s", raw)
				}
				hostCall("notify", "eod", "failed")
				after, _ := os.ReadFile(receipts)
				if string(raw) != string(after) {
					t.Fatal("duplicate notification delivered")
				}
				f.assertDashboardFault(t, "close-day", false)
				if f.submissions() != 1 || len(f.ledger(t).State.Book().Day) == 0 {
					t.Fatal("failure lost exposure")
				}
				return
			}
			if _, e = os.Stat(gate); !os.IsNotExist(e) {
				t.Fatal("safe result retained Gate")
			}
			setClock("2026-10-13", 13, 45)
			hostCall("portfolio-tick")
			if f.submissions() != 2 || f.ledger(t).State.LastCountedTradingDate != "2026-10-13" {
				t.Fatal("Go finalize did not finish original day")
			}
			if scenario == "active" {
				previous := mustCtl("show", primary, "--property=ExecMainExitTimestampMonotonic", "--value")
				setClock("2026-10-14", 8, 47)
				deadline := time.Now().Add(40 * time.Second)
				for time.Now().Before(deadline) {
					v := mustCtl("show", primary, "--property=ExecMainExitTimestampMonotonic", "--value")
					if v != "" && v != "0" && v != previous {
						break
					}
					time.Sleep(100 * time.Millisecond)
				}
				if mustCtl("show", primary, "--property=Result", "--value") != "success" {
					log, _ := exec.Command("journalctl", "-u", primary, "-n", "30", "--no-pager").CombinedOutput()
					t.Fatalf("next-day Go tick failed %s", log)
				}
				if f.submissions() != 2 || len(f.ledger(t).State.Book().Day) > 0 {
					t.Fatal("missing decision invented next-day exposure")
				}
				setClock("2026-10-14", 13, 45)
				hostCall("portfolio-tick")
				if f.ledger(t).State.LastCountedTradingDate != "2026-10-14" {
					t.Fatal("next-day cash EOD missing")
				}
			}
		})
	}
}

// privateUnitSourceSubset is the checkout content the joined chain reads: the
// canonical Plans for render-units, the calendar and Paper Broker policies in
// rules/, the ops migrations the Runtime CLI finds from its working directory,
// and the Python Broker CLI with its synthetic SDK fixture.
var privateUnitSourceSubset = []string{"workspace/automation/definitions", "rules", "tools/ops/migrations", "tools/broker", "tools/common"}

// copyPrivateUnitSource copies privateUnitSourceSubset into base/source, a path
// that production ProtectHome=true and PrivateTmp=true leave visible.
func copyPrivateUnitSource(t *testing.T, source, base string) string {
	t.Helper()
	target := filepath.Join(base, "source")
	for _, relative := range privateUnitSourceSubset {
		err := filepath.WalkDir(filepath.Join(source, filepath.FromSlash(relative)), func(path string, entry fs.DirEntry, walkErr error) error {
			if walkErr != nil {
				return walkErr
			}
			if entry.IsDir() && entry.Name() == "__pycache__" {
				return filepath.SkipDir
			}
			rel, err := filepath.Rel(source, path)
			if err != nil {
				return err
			}
			destination := filepath.Join(target, rel)
			if entry.IsDir() {
				return os.MkdirAll(destination, 0o750)
			}
			if !entry.Type().IsRegular() {
				return fmt.Errorf("unexpected non-regular source file %s", path)
			}
			raw, err := os.ReadFile(path)
			if err != nil {
				return err
			}
			return os.WriteFile(destination, raw, 0o640)
		})
		if err != nil {
			t.Fatalf("copy private unit source %s: %v", relative, err)
		}
	}
	return target
}

// protectHomeHidden reports whether production ProtectHome=true makes path
// unreadable inside the generated services.
func protectHomeHidden(path string) bool {
	if resolved, err := filepath.EvalSymlinks(path); err == nil {
		path = resolved
	}
	for _, hidden := range []string{"/home", "/root", "/run/user"} {
		if path == hidden || strings.HasPrefix(path, hidden+"/") {
			return true
		}
	}
	return false
}
