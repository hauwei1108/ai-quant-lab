package main

import (
	"bufio"
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// Exercise the selected-enter rehearsal export across a process boundary.
// Regime evaluation, Handoff, SQLite, Broker CLI and capture are production
// code; market/signal producer values and the SDK are synthetic.
func TestRehearsedPremarketEnterFeedsIntradayCapture(t *testing.T) {
	for _, side := range []agentpaperexecution.Side{agentpaperexecution.Buy, agentpaperexecution.Sell} {
		t.Run(string(side), func(t *testing.T) {
			f := newLifecycleFixture(t, side)
			f.acceptEntry(t, side)
			for _, relative := range []string{"rules/market-regime/tmf-daily-3.0.0.yaml", "rules/calendars/taifex-2026.json"} {
				raw, err := os.ReadFile(filepath.Join(f.source, relative))
				if err != nil {
					t.Fatal(err)
				}
				path := filepath.Join(f.root, relative)
				if err = os.MkdirAll(filepath.Dir(path), 0700); err != nil {
					t.Fatal(err)
				}
				// Git on Windows may check this hashed policy out with CRLF.
				if err = os.WriteFile(path, bytes.ReplaceAll(raw, []byte("\r\n"), []byte("\n")), 0600); err != nil {
					t.Fatal(err)
				}
			}
			calendar, err := tradingcalendar.Load(filepath.Join(f.root, "rules/calendars/taifex-2026.json"))
			if err != nil {
				t.Fatal(err)
			}
			prior, err := calendar.PreviousTradingDate(f.at)
			if err != nil {
				t.Fatal(err)
			}
			for command, data := range map[string]any{
				"summary":    map[string]any{"product": "TX", "requested_session": "day", "date": prior.Format(time.DateOnly), "session_complete": true, "sessions": map[string]any{"position": map[string]any{"close": 45000}}},
				"indicators": map[string]any{"product": "TX", "session": "day", "data_end": prior.Format(time.DateOnly), "latest_close": 45000, "indicators": map[string]any{"sma120": 45000, "return60": 0, "volatility20": .2, "volatility20_p30_252": .15, "volatility20_p70_252": .3}},
			} {
				writeCommandJSON(t, filepath.Join(f.root, "tools/market/bin", command+".json"), map[string]any{"schema_version": "1", "tool": "market", "command": command, "run_id": "fixture", "timestamp": f.at.Format(time.RFC3339), "status": "ok", "data": data, "evidence": []map[string]any{{"type": "fixture", "path": "fixture.json", "sha256": strings.Repeat("a", 64)}}, "warnings": []string{}, "error": nil})
			}
			if err = os.WriteFile(filepath.Join(f.root, "tools/market/bin/market.py"), []byte("import sys\nfrom pathlib import Path\nprint(Path(__file__).with_name(sys.argv[1]+'.json').read_text())\n"), 0600); err != nil {
				t.Fatal(err)
			}
			before, err := os.ReadFile(f.config.DBPath)
			if err != nil {
				t.Fatal(err)
			}
			state := filepath.Join(f.root, "accepted-rehearsal")
			result, err := rehearseActiveDailySelectionWithState(context.Background(), f.root, f.config.DBPath, f.config.SelectionContextPath, filepath.Join(f.root, "fixture/input.json"), filepath.Join(f.root, "fixture/proposal.json"), state, "")
			if err != nil {
				t.Fatal(err)
			}
			if result["proposal_action"] != "select" || result["decision_action"] != agentpaper.ActionEnter || result["active_regime_verified"] != true || result["strategy_eligibility_verified"] != true {
				t.Fatalf("rehearsal did not accept enter: %+v", result)
			}
			acceptedDB, decisionPath := filepath.Join(state, "runtime.sqlite3"), filepath.Join(state, "premarket.json")
			store, err := opsruntime.OpenReadOnly(context.Background(), acceptedDB)
			if err != nil {
				t.Fatal(err)
			}
			receipt, found, err := store.AcceptedDailyDecision(context.Background(), f.config.TradingDate, agentpaper.PhasePremarket)
			store.Close()
			if err != nil || !found {
				t.Fatalf("accepted decision missing: %v", err)
			}
			exported, err := os.ReadFile(decisionPath)
			if err != nil || !bytes.Equal(exported, receipt.DecisionBytes) {
				t.Fatalf("export differs from accepted receipt: %v", err)
			}
			decision, err := agentpaper.LoadDecision(decisionPath)
			direction := "long"
			if side == agentpaperexecution.Sell {
				direction = "short"
			}
			if err != nil || len(decision.Legs) != 1 || decision.Legs[0].Side != agentpaper.Side(side) || decision.Legs[0].Signal.RawSignal != direction || decision.Legs[0].Signal.EffectiveSignal != direction {
				t.Fatalf("export changed selected direction: %v", err)
			}
			exportedHash := sha256.Sum256(exported)
			f.clock(11, 0)
			socketRoot, err := os.MkdirTemp("", "ec-")
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = os.RemoveAll(socketRoot) })
			listener, err := net.Listen("unix", filepath.Join(socketRoot, "b.sock"))
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = listener.Close() })
			t.Setenv("AIQL_HOST_TOOL_SOCKET", listener.Addr().String())
			go func() {
				for {
					connection, e := listener.Accept()
					if e != nil {
						return
					}
					var request hosttool.Request
					e = json.NewDecoder(bufio.NewReader(connection)).Decode(&request)
					response := hosttool.Response{SchemaVersion: 1, ExitCode: 1}
					if e == nil && request.Tool == "broker" {
						result, runErr := f.Run(context.Background(), request.Tool, request.Arguments...)
						if runErr == nil {
							response.ExitCode, response.Stdout = result.ExitCode, string(result.Stdout)
						}
					}
					if e == nil && request.Tool == "market" {
						output := ""
						for i, arg := range request.Arguments {
							if arg == "--output" && i+1 < len(request.Arguments) {
								output = request.Arguments[i+1]
							}
						}
						relative, _ := filepath.Rel(filepath.Join(f.root, "workspace"), output)
						value := map[string]any{"schema_version": "1", "tool": "market", "command": "quote", "status": "ok", "data": map[string]any{"read_only": true, "account_queries": false, "order_effect": "none", "artifact": filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative), "observation": map[string]any{"contract": "TMFR1", "delivery_month": "202610", "observed_at": f.at.Format(time.RFC3339Nano), "open": 45000, "high": 45100, "low": 44900, "last": 45010, "fresh": true}}}
						encoded, _ := json.Marshal(value)
						_ = os.MkdirAll(filepath.Dir(output), 0700)
						_ = os.WriteFile(output, encoded, 0600)
						response.ExitCode, response.Stdout = 0, string(encoded)
					}
					_ = json.NewEncoder(connection).Encode(response)
					_ = connection.Close()
				}
			}()
			probePath := filepath.Join(f.root, "capture-child.json")
			writeCommandJSON(t, probePath, captureEnterProbe{Root: f.root, DB: acceptedDB, Context: f.config.SelectionContextPath, Decision: decisionPath, Image: f.config.RunningImageDigest, At: f.at})
			ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
			defer cancel()
			child := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestRehearsedCaptureChild$")
			for _, key := range []string{"PATH", "SystemRoot", "WINDIR", "TEMP", "TMP"} {
				if value := os.Getenv(key); value != "" {
					child.Env = append(child.Env, key+"="+value)
				}
			}
			child.Env = append(child.Env, "AIQL_CAPTURE_FIXTURE="+probePath, "AIQL_HOST_TOOL_SOCKET="+listener.Addr().String(), "AIQL_IMAGE_DIGEST="+f.config.RunningImageDigest, "PYTHONDONTWRITEBYTECODE=1", "PYTHONUTF8=1")
			if output, err := child.CombinedOutput(); err != nil {
				t.Fatalf("rehearsed %s -> new-process capture: %v %s", side, err, output)
			}
			snapshot, _, err := agentpaper.LoadInputSnapshot(filepath.Join(f.root, "intraday.json"))
			if err != nil {
				t.Fatal(err)
			}
			// Every strategy holds its own lot, so the intraday snapshot stays
			// bound to the daily Context and never names one strategy.
			if snapshot.Strategy.ID != "" || snapshot.Phase != agentpaper.PhaseIntraday || snapshot.PremarketDecisionSHA256 != hex.EncodeToString(exportedHash[:]) || f.submissions() != 0 {
				t.Fatal("paired capture named one strategy, lost its premarket binding or submitted an order")
			}
			after, err := os.ReadFile(f.config.DBPath)
			if err != nil || !bytes.Equal(before, after) {
				t.Fatal("rehearsal/capture changed source DB")
			}
			check, err := sql.Open("sqlite", acceptedDB)
			if err != nil {
				t.Fatal(err)
			}
			var authorities int
			err = check.QueryRow("SELECT (SELECT count(*) FROM releases)+(SELECT count(*) FROM cycles)+(SELECT count(*) FROM schedule_runs)").Scan(&authorities)
			check.Close()
			if err != nil || authorities != 0 {
				t.Fatalf("rehearsal copied execution authority: %d %v", authorities, err)
			}
		})
	}
}

type captureEnterProbe struct {
	Root, DB, Context, Decision, Image string
	At                                 time.Time
}

func TestRehearsedCaptureChild(t *testing.T) {
	path := os.Getenv("AIQL_CAPTURE_FIXTURE")
	if path == "" {
		return
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var p captureEnterProbe
	if json.Unmarshal(raw, &p) != nil {
		t.Fatal("invalid private capture fixture")
	}
	rel, err := filepath.Rel(os.TempDir(), p.Root)
	if err != nil || rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) || !strings.HasPrefix(p.Image, "sha256:") {
		t.Fatal("capture child requires private synthetic fixture")
	}
	runtimeNow = func() time.Time { return p.At }
	os.Exit(run([]string{"paper-day", "capture-input", "--environment", "paper", "--repository-root", p.Root, "--db", p.DB, "--operation-log-db", filepath.Join(p.Root, "capture-log.sqlite3"), "--task-context", p.Context, "--phase", "intraday", "--decision", p.Decision, "--market-bundle-sha256", strings.Repeat("b", 64), "--output", filepath.Join(p.Root, "intraday.json")}, os.Stdout, os.Stderr))
}
