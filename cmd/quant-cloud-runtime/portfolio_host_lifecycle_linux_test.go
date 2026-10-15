//go:build linux

package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

// Explicitly opted-in CI/WSL test: only unique private systemd units are touched.
// The Host safety/notification functions and service wrapper are unmodified
// except private paths. CLI, SQLite, systemd exit status and timers are real;
// the SDK, clock and SNS delivery boundary are synthetic. CloudWatch is not run.
func TestHostSafetyServiceAlertAndNextDayJoined(t *testing.T) {
	if os.Getenv("AIQL_PRIVATE_SYSTEMD_TEST") != "1" {
		t.Skip("requires explicit private-systemd test environment")
	}
	if os.Geteuid() != 0 {
		t.Fatal("private systemd fixture requires root")
	}
	for _, scenario := range []string{"active", "owner_paused", "unknown"} {
		t.Run(scenario, func(t *testing.T) {
			f := newLifecycleFixture(t, agentpaperexecution.Buy)
			f.cli(t, "open", 0)
			f.clock(13, 44)
			f.config.CloseReason = "safety_flatten"
			if scenario == "unknown" {
				f.update(map[string]any{"net": 2})
			}
			quote := func(s string) string { return "'" + strings.ReplaceAll(s, "'", "'\"'\"'") + "'" }
			write := func(path, body string) {
				t.Helper()
				if err := os.WriteFile(path, []byte(body), 0700); err != nil {
					t.Fatal(err)
				}
			}
			cliScript := func(action string) string {
				c := f.cliCommand(t, action)
				parts := []string{"/usr/bin/env", "-i"}
				for _, v := range c.Env {
					parts = append(parts, quote(v))
				}
				for _, v := range c.Args {
					parts = append(parts, quote(v))
				}
				return strings.Join(parts, " ")
			}
			closeCommand, reconcileCommand := cliScript("close-day"), cliScript("reconcile")
			notificationCommand := cliScript("notification")
			notificationPath := filepath.Join(f.root, "cli-notification.json")
			raw, _ := os.ReadFile(notificationPath)
			var n portfolioCLIProbe
			_ = json.Unmarshal(raw, &n)
			for _, component := range []string{"session", "eod"} {
				for _, op := range []string{"check", "mark"} {
					n.NotificationOperation = op
					n.NotificationComponent = component
					n.NotificationStatus = "failed"
					writeCommandJSON(t, filepath.Join(f.root, "notification-"+component+"-"+op+".json"), n)
				}
			}
			dynamicPath := filepath.Join(f.root, "notification-${component}-${operation}.json")
			notificationCommand = strings.ReplaceAll(notificationCommand, "'AIQL_LIFECYCLE_CLI_CONFIG="+notificationPath+"'", "\"AIQL_LIFECYCLE_CLI_CONFIG="+dynamicPath+"\"")

			sourceBytes, err := os.ReadFile(filepath.Join(f.source, "deploy/host/aiql-agent-paper"))
			if err != nil {
				t.Fatal(err)
			}
			source := string(sourceBytes)
			function := func(name string) string {
				start := strings.Index(source, name+"() {\n")
				if start < 0 {
					t.Fatal(name)
				}
				end := strings.Index(source[start:], "\n}\n")
				if end < 0 {
					t.Fatal(name)
				}
				return source[start : start+end+3]
			}
			prefix := fmt.Sprintf("aiql-private-qa-%d-%s", os.Getpid(), scenario)
			var units, timers []string
			ctl := func(args ...string) (string, error) {
				ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
				defer cancel()
				c := exec.CommandContext(ctx, "systemctl", args...)
				c.Env = []string{"PATH=/usr/sbin:/usr/bin:/sbin:/bin"}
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
			unit := func(name, body string) {
				units = append(units, name)
				write(filepath.Join("/run/systemd/system", name), body)
			}
			t.Cleanup(func() {
				for _, name := range units {
					_, _ = ctl("disable", "--now", name)
					_, _ = ctl("stop", name)
					_, _ = ctl("reset-failed", name)
					_ = os.Remove(filepath.Join("/run/systemd/system", name))
				}
				_, _ = ctl("daemon-reload")
			})
			nextScript := filepath.Join(f.root, "next-day")
			current := f.config
			f.config.TradingDate = "2026-10-14"
			f.config.CloseReason = "session_end"
			f.clock(8, 47)
			f.config.SignalPath = filepath.Join(f.root, "next-signal.json")
			writeCommandJSON(t, f.config.SignalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: "fixture", StrategyVersion: "1.0.0", TradingDate: f.config.TradingDate, ContractID: "TMF202610", Side: agentpaperexecution.Buy, ObservedAt: f.at.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
			write(nextScript, "#!/bin/bash\nset -euo pipefail\n"+cliScript("open")+"\n")
			f.config = current
			f.clock(13, 44)
			for i := 0; i < 3; i++ {
				name := fmt.Sprintf("%s-%d", prefix, i)
				timers = append(timers, name+".timer")
				command := "/usr/bin/true"
				delay := "1h"
				if i == 0 {
					command = nextScript
					delay = "25s"
				}
				unit(name+".service", "[Service]\nType=oneshot\nExecStart="+command+"\n")
				unit(name+".timer", "[Timer]\nOnActiveSec="+delay+"\nAccuracySec=1ms\nUnit="+name+".service\n[Install]\nWantedBy=timers.target\n")
			}
			shim := filepath.Join(f.root, "host")
			gate, receipt := filepath.Join(f.root, "recovery-gate"), filepath.Join(f.root, "sns-receipts")
			notify := strings.ReplaceAll(function("notify_agent_paper"), "/var/lib/aiql-host/agent-paper-notification.lock", filepath.Join(f.root, "notification.lock"))
			body := "#!/bin/bash\nset -euo pipefail\nRECOVERY_GATE=" + quote(gate) + "\nPORTFOLIO_PAPER_TIMER_UNITS=(" + strings.Join(timers, " ") + ")\nPAPER_CONTAINER=private\nREGION=private\nALERT_TOPIC=private\n"
			body += "date() { case \"$1\" in +%H:%M) echo 13:44;; +%F) echo 2026-10-13;; *) return 2;; esac; }\nportfolio_exchange_date() { test \"$1\" = day; echo 2026-10-13; }\n"
			body += "portfolio_runtime_call() { test \"$2\" = day && test \"$3\" = 2026-10-13 || return 2; case \"$1\" in close-day) " + closeCommand + ";; reconcile) " + reconcileCommand + ";; *) return 2;; esac; }\n"
			body += "docker() { local operation='' previous='' item; for item in \"$@\"; do if test \"$previous\" = --notification-operation; then operation=\"$item\"; fi; previous=\"$item\"; done; case \"$operation\" in check|mark) " + notificationCommand + ";; *) return 2;; esac; }\n"
			body += "aws() { test \"$1 $2\" = 'sns publish'; echo \"$8\" >>" + quote(receipt) + "; }\n"
			body += function("portfolio_failure_safety") + "\n" + notify + "\n" + function("agent_paper_alert") + "\ncase \"$1\" in portfolio-safety) portfolio_failure_safety;; portfolio-tick) " + closeCommand + ";; alert) agent_paper_alert \"$2\";; *) exit 2;; esac\n"
			write(shim, body)
			marker := "cat >/usr/local/bin/aiql-agent-paper-service <<'AGENT_PAPER_SERVICE'\n"
			wrapper := strings.Split(strings.Split(source, marker)[1], "\nAGENT_PAPER_SERVICE")[0]
			config := filepath.Join(f.root, "service.config")
			write(config, "REGION=private\nLOG_GROUP=private\n")
			wrapper = strings.ReplaceAll(wrapper, "/etc/aiql/agent-paper.env", config)
			wrapper = strings.ReplaceAll(wrapper, "/usr/local/bin/aiql-agent-paper-log-uploader", filepath.Join(f.root, "absent-uploader"))
			wrapper = strings.ReplaceAll(wrapper, "/usr/local/bin/aiql-agent-paper", shim)
			wrapper = strings.Replace(wrapper, "\"$@\" >/dev/null 2>&1", "\"$@\" >"+quote(filepath.Join(f.root, "service-output"))+" 2>&1", 1)
			wrapperPath := filepath.Join(f.root, "service-wrapper")
			write(wrapperPath, wrapper)
			safety := prefix + "-safety.service"
			primary := prefix + "-primary.service"
			sourceUnit := func(name string) string {
				marker := "cat >/etc/systemd/system/" + name + " <<'UNIT'\n"
				parts := strings.SplitN(source, marker, 2)
				if len(parts) != 2 {
					t.Fatal("missing production unit " + name)
				}
				body := strings.SplitN(parts[1], "\nUNIT", 2)[0]
				var lines []string
				for _, line := range strings.Split(body, "\n") {
					if strings.HasPrefix(line, "ExecStartPre=") || strings.HasPrefix(line, "After=") || strings.HasPrefix(line, "Wants=") {
						continue
					}
					line = strings.ReplaceAll(line, "/usr/local/bin/aiql-agent-paper-service", wrapperPath)
					line = strings.ReplaceAll(line, "aiql-portfolio-paper-failure-safety.service", safety)
					lines = append(lines, line)
				}
				return strings.Join(lines, "\n") + "\n"
			}
			unit(safety, sourceUnit("aiql-portfolio-paper-failure-safety.service"))
			unit(primary, sourceUnit("aiql-portfolio-paper-tick.service"))

			mustCtl("daemon-reload")
			if scenario != "owner_paused" {
				for _, timer := range timers {
					mustCtl("enable", "--now", timer)
				}
			}
			trigger := safety
			if scenario == "unknown" {
				trigger = primary
			}
			_, startErr := ctl("start", trigger)
			if scenario == "unknown" {
				if mustCtl("show", primary, "--property=Result", "--value") != "exit-code" || mustCtl("show", primary, "--property=ExecMainStatus", "--value") != "1" {
					t.Fatal("primary CLI did not fail")
				}
				deadline := time.Now().Add(30 * time.Second)
				for time.Now().Before(deadline) {
					v := mustCtl("show", safety, "--property=ExecMainExitTimestampMonotonic", "--value")
					if v != "" && v != "0" {
						break
					}
					time.Sleep(100 * time.Millisecond)
				}
			}
			result := mustCtl("show", safety, "--property=Result", "--value")
			status := mustCtl("show", safety, "--property=ExecMainStatus", "--value")
			wantResult, wantStatus := "success", "0"
			if scenario == "unknown" {
				wantResult, wantStatus = "exit-code", "1"
			}
			if result != wantResult || status != wantStatus || (startErr != nil) != (scenario == "unknown") {
				detail, _ := os.ReadFile(filepath.Join(f.root, "service-output"))
				t.Fatalf("real service result=%s exit=%s start=%v output=%s", result, status, startErr, detail)
			}
			for _, timer := range timers {
				active := mustCtl("show", timer, "--property=ActiveState", "--value")
				enabled, _ := ctl("is-enabled", timer)
				if scenario == "active" {
					if active != "active" || enabled != "enabled" {
						t.Fatalf("active timer changed: %s %s", active, enabled)
					}
				} else if active != "inactive" || enabled == "enabled" {
					t.Fatalf("paused timer active: %s %s", active, enabled)
				}
			}
			if scenario == "unknown" {
				if _, err := os.Stat(gate); err != nil {
					t.Fatal("missing safety gate")
				}
				raw, e := os.ReadFile(receipt)
				if e != nil || strings.Count(string(raw), "\n") != 2 || !strings.Contains(string(raw), "component=session status=failed") || !strings.Contains(string(raw), "component=eod status=failed") {
					t.Fatalf("notification receipt %q %v", raw, e)
				}
				c := exec.Command(shim, "alert", "eod")
				if out, e := c.CombinedOutput(); e != nil {
					t.Fatalf("repeat alert: %v %s", e, out)
				}
				raw, _ = os.ReadFile(receipt)
				if strings.Count(string(raw), "\n") != 2 {
					t.Fatal("notification was delivered twice")
				}
				f.assertDashboardFault(t, "close-day", false)
				if f.submissions() != 1 || f.ledger(t).State.Book().Day == nil {
					t.Fatal("failure lost exposure")
				}
				return
			}
			if _, err := os.Stat(gate); !os.IsNotExist(err) {
				t.Fatal("success created recovery gate")
			}
			f.clock(13, 45)
			f.cli(t, "close-session", 0)
			if f.submissions() != 2 || f.ledger(t).State.LastCountedTradingDate != f.config.TradingDate {
				t.Fatal("service safety did not finalize original day")
			}
			if scenario == "active" {
				deadline := time.Now().Add(40 * time.Second)
				for time.Now().Before(deadline) {
					// systemd is the only trigger for this next-day CLI process.
					completed := mustCtl("show", prefix+"-0.service", "--property=ExecMainExitTimestampMonotonic", "--value")
					if completed != "0" && completed != "" {
						break
					}
					time.Sleep(200 * time.Millisecond)
				}
				if mustCtl("show", prefix+"-0.service", "--property=Result", "--value") != "success" || f.submissions() != 3 || f.ledger(t).State.Book().Day == nil {
					t.Fatal("surviving timer did not run next-day entry")
				}
				f.config.TradingDate = "2026-10-14"
				f.clock(13, 44)
				f.cli(t, "close-day", 0)
				f.clock(13, 45)
				f.cli(t, "close-session", 0)
				if f.submissions() != 4 || f.ledger(t).State.LastCountedTradingDate != "2026-10-14" {
					t.Fatal("next-day cycle did not finish")
				}
			}
		})
	}
}
