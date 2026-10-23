package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// nightSignal is the backtest CLI's signal envelope for the fixture's date.
func nightSignal(regime, side string) recoveryObject {
	return recoveryObject{"status": "ok", "data": recoveryObject{"strategy_id": nightStrategyID, "strategy_version": nightStrategyVersion, "risk_approved": false, "execution_authorized": false, "signal": recoveryObject{"as_of": "2026-10-23", "regime_direction_evidence": regime, "regime_applicable_evidence": regime == "Bull", "raw_signal": side, "signal_near_contract": "202610", "execution_contract_rule": "same_explicit_near_contract_if_still_near_and_expiry_safe", "future_execution_prices_read": false}}}
}

func nightValidCache(historical bool) recoveryObject {
	return recoveryObject{"tool": "market", "command": "session-evidence", "status": "ok", "data": recoveryObject{"date": "2026-10-23", "product": "TMF", "session": "day", "source": "sinopac_shioaji", "source_environment": "production_market_data", "session_complete": true, "read_only": true, "account_queries": false, "subscribe_trade": false, "order_effect": "none", "historical_rehearsal": historical, "contracts": []any{recoveryObject{}, recoveryObject{}}}}
}

// nightFake answers the Tool and Runtime commands of the night producer the
// way the Paper container would, with SDK chatter before every envelope. The
// failure knob names the stage that fails.
type nightFake struct {
	f         *hostFixture
	signal    recoveryObject
	failure   string
	trace     []string
	refreshed bool
	gapped    bool
}

func (n *nightFake) install() {
	n.f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		n.trace = append(n.trace, text)
		chatter := func(value recoveryObject) CommandResult {
			return CommandResult{Stdout: append([]byte("SDK PRIVATE CONNECTION EVENT\n"), recoveryCanonical(value)...)}
		}
		errorEnvelope := func(exit int, code string) CommandResult {
			return CommandResult{ExitCode: exit, Stdout: recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": code, "message": "PRIVATE_SECRET"}}), Stderr: []byte("PRIVATE_STDERR")}
		}
		switch {
		case strings.Contains(text, " quant-host-tool broker simulation-instrument "):
			return chatter(recoveryObject{"status": "ok", "data": recoveryObject{"instrument": recoveryObject{"delivery_month": "202610"}}}), true
		case strings.Contains(text, " quant-host-tool market contracts "):
			if n.failure == "contracts" {
				return errorEnvelope(4, "contracts_unavailable"), true
			}
			next := recoveryObject{"code": "TMFK6", "delivery_month": "202611", "canonical_contract": "TMF202611"}
			if n.gapped {
				next = recoveryObject{"code": "TMFL6", "delivery_month": "202612", "canonical_contract": "TMF202612"}
			}
			return chatter(recoveryObject{"status": "ok", "data": recoveryObject{"source": "sinopac_shioaji", "source_environment": "production_market_data", "product": "TMF", "read_only": true, "account_queries": false, "order_effect": "none", "contracts": []any{recoveryObject{"code": "TMFJ6", "delivery_month": "202610", "canonical_contract": "TMF202610"}, next}}}), true
		case strings.Contains(text, " quant-host-tool market session-evidence "):
			switch n.failure {
			case "market":
				return errorEnvelope(4, "day_session_incomplete"), true
			case "market_zero_exit":
				return errorEnvelope(0, "day_session_incomplete"), true
			}
			if n.gapped {
				return errorEnvelope(4, "contract_pair_not_adjacent"), true
			}
			return chatter(recoveryObject{"status": "ok"}), true
		case strings.Contains(text, "/tools/backtest/bin/backtest.py signal "):
			if n.failure == "corrupt_cache" && !n.refreshed {
				n.refreshed = true
				return errorEnvelope(4, "operational_session_evidence_hash_mismatch"), true
			}
			if n.failure == "signal" {
				return errorEnvelope(4, "operational_session_evidence_invalid"), true
			}
			// The engine signs the signal for the requested date.
			var signal recoveryObject
			_ = json.Unmarshal(recoveryCanonical(n.signal), &signal)
			if data, ok := signal["data"].(map[string]any); ok {
				if inner, ok := data["signal"].(map[string]any); ok {
					inner["as_of"] = decisionArg(cmd.Args, "--as-of")
				}
			}
			return chatter(signal), true
		case strings.Contains(text, " /opt/venv/bin/python -B - "):
			if !strings.Contains(string(cmd.Input), "taifex-futures-market-calendar") || !strings.HasSuffix(text, " /opt/aiql/rules/calendars") {
				n.f.t.Fatal("exchange date resolver must use the versioned calendars", text)
			}
			return CommandResult{Stdout: []byte("2026-10-26\n")}, true
		case strings.Contains(text, " paper-portfolio ") || strings.Contains(text, " paper-day "):
			n.f.t.Fatal("night producer reached the Runtime", text)
		}
		return CommandResult{}, false
	}
}

func (n *nightFake) count(fragment string) int {
	count := 0
	for _, call := range n.trace {
		if strings.Contains(call, fragment) {
			count++
		}
	}
	return count
}

func newNightFake(t *testing.T, regime, side string) (*nightFake, *Controller) {
	t.Helper()
	f, c := capabilityHost(t)
	n := &nightFake{f: f, signal: nightSignal(regime, side)}
	n.install()
	return n, c
}

func TestNightSignalIsFlatForEveryRegimeAndUsesTheHostMarketGateway(t *testing.T) {
	for _, regime := range []string{"Bull", "Sideway", "Bear", "uncertain"} {
		n, c := newNightFake(t, regime, "flat")
		recoveryMap(recoveryMap(n.signal["data"])["signal"])["signal_near_contract"] = nil
		raw, failure := c.collectNightSignal(context.Background(), "2026-10-23", "2026-10-26", "current", "current")
		if failure != nil {
			t.Fatalf("%s: %v", regime, failure.err)
		}
		var value recoveryObject
		if DecodeLastObject(raw, &value) != nil || recoveryString(recoveryMap(recoveryMap(value["data"])["signal"]), "raw_signal") != "flat" || strings.Contains(string(raw), "PRIVATE") {
			t.Fatalf("%s: %s", regime, raw)
		}
		joined := strings.Join(n.trace, "\n")
		if !strings.Contains(joined, " quant-host-tool market session-evidence --product TMF --near-contract TMFJ6 --next-contract TMFK6 --date 2026-10-23 --context /opt/aiql/workspace/automation/agent-paper-market-context.json --output /opt/aiql/workspace/data/market/session-evidence/tmf-2026-10-23-fixture-release.json") || strings.Contains(joined, "market.py session-evidence") || strings.Contains(joined, "--allow-historical-rehearsal") {
			t.Fatalf("%s: %v", regime, n.trace)
		}
		if len(n.f.diagnostics) != 0 {
			t.Fatalf("%s recorded a stage on success: %v", regime, n.f.diagnosticLines())
		}
		n.f.assertNoPrivateOutput(string(raw))
	}
}

func TestNightSignalRejectsIneligibleEntriesAndADeliveryThatDoesNotMatchTheNear(t *testing.T) {
	for name, mutate := range map[string]func(n *nightFake){
		"sideway_long":   func(n *nightFake) { n.signal = nightSignal("Sideway", "long") },
		"bear_short":     func(n *nightFake) { n.signal = nightSignal("Bear", "short") },
		"empty":          func(n *nightFake) { n.signal = recoveryObject{"status": "ok"} },
		"unknown_side":   func(n *nightFake) { n.signal = nightSignal("Bull", "unknown") },
		"private_regime": func(n *nightFake) { n.signal = nightSignal("PRIVATE_SECRET", "flat") },
		"near_drifted": func(n *nightFake) {
			n.signal = nightSignal("Bull", "long")
			recoveryMap(recoveryMap(n.signal["data"])["signal"])["signal_near_contract"] = "202611"
		},
		"wrong_strategy":  func(n *nightFake) { n.signal["data"].(recoveryObject)["strategy_version"] = "0.1.0" },
		"authority_given": func(n *nightFake) { n.signal["data"].(recoveryObject)["execution_authorized"] = true },
	} {
		n, c := newNightFake(t, "Bull", "long")
		mutate(n)
		n.install()
		raw, failure := c.collectNightSignal(context.Background(), "2026-10-23", "2026-10-26", "current", "current")
		if failure == nil || raw != nil || failure.stage != "night_validation" {
			t.Fatalf("%s accepted: %v", name, failure)
		}
		var envelope struct {
			Error struct{ Stage, Code string } `json:"error"`
		}
		if json.Unmarshal(failure.envelope(), &envelope) != nil || envelope.Error.Stage != "night_validation" || envelope.Error.Code != "tool_failed" {
			t.Fatalf("%s envelope: %s", name, failure.envelope())
		}
		if !n.f.diagnosticsContain("stage night_validation failed 2026-10-26  current") || n.count("paper-portfolio open") != 0 {
			t.Fatalf("%s diagnostics=%v trace=%v", name, n.f.diagnosticLines(), n.trace)
		}
		n.f.assertNoPrivateOutput(failure.err.Error())
	}
}

func TestNightSignalCacheIsRefetchedReusedOrRefreshedOnce(t *testing.T) {
	evidence := func(n *nightFake) string {
		return filepath.Join(n.f.paper(), "workspace", "data", "market", "session-evidence", "tmf-2026-10-23-fixture-release.json")
	}
	// A failed, empty or mismatched cache is refetched before the signal.
	for _, cache := range []recoveryObject{{"status": "error", "error": recoveryObject{"code": "internal_error"}}, {}, {"status": "ok", "data": recoveryObject{"date": "2026-10-22"}}} {
		n, c := newNightFake(t, "Bull", "flat")
		path := evidence(n)
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, recoveryCanonical(cache), 0o644); err != nil {
			t.Fatal(err)
		}
		if _, failure := c.collectNightSignal(context.Background(), "2026-10-23", "2026-10-26", "current", "current"); failure != nil || n.count("market session-evidence") != 1 {
			t.Fatalf("cache=%v failure=%v trace=%v", cache, failure, n.trace)
		}
	}
	// A completed current cache is reused; a replay cache cannot enter a
	// current entry, while a replay may consume either.
	for _, tc := range []struct {
		historical bool
		mode       string
		fetches    int
	}{{false, "current", 0}, {true, "current", 1}, {true, "historical-rehearsal", 0}, {false, "historical-rehearsal", 0}} {
		n, c := newNightFake(t, "Bull", "flat")
		path := evidence(n)
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, recoveryCanonical(nightValidCache(tc.historical)), 0o644); err != nil {
			t.Fatal(err)
		}
		if _, failure := c.collectNightSignal(context.Background(), "2026-10-23", "2026-10-26", tc.mode, "historical-rehearsal"); failure != nil || n.count("market session-evidence") != tc.fetches {
			t.Fatalf("%v: failure=%v trace=%v", tc, failure, n.trace)
		}
		if tc.fetches == 1 && tc.mode == "current" && n.count("--allow-historical-rehearsal") != 0 {
			t.Fatal("current entry asked for a historical rehearsal")
		}
	}
	// A cache whose header is valid but whose body the signal engine rejects
	// gets exactly one refresh.
	n, c := newNightFake(t, "Bull", "flat")
	n.failure = "corrupt_cache"
	path := evidence(n)
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, recoveryCanonical(nightValidCache(false)), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, failure := c.collectNightSignal(context.Background(), "2026-10-23", "2026-10-26", "current", "current"); failure != nil || n.count("market session-evidence") != 1 || n.count("backtest.py signal") != 2 {
		t.Fatalf("failure=%v trace=%v", failure, n.trace)
	}
	if _, err := os.Lstat(path); err == nil {
		t.Fatal("rejected cache was kept")
	}
	// A planted symlink is never removed or followed.
	n, c = newNightFake(t, "Bull", "flat")
	path = evidence(n)
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(n.f.root, "elsewhere.json"), path); err != nil {
		t.Fatal(err)
	}
	if _, failure := c.collectNightSignal(context.Background(), "2026-10-23", "2026-10-26", "current", "current"); failure == nil || n.count("market session-evidence") != 0 {
		t.Fatalf("symlinked cache: failure=%v trace=%v", failure, n.trace)
	}
	if _, err := os.Lstat(path); err != nil {
		t.Fatal("planted symlink removed")
	}
}

func TestNightSignalFailuresAreBoundedStagesWithoutToolOutput(t *testing.T) {
	for _, failure := range []string{"contracts", "gapped", "market", "market_zero_exit", "signal"} {
		n, c := newNightFake(t, "Bull", "long")
		n.failure = failure
		n.gapped = failure == "gapped"
		raw, result := c.collectNightSignal(context.Background(), "2026-10-23", "2026-10-26", "current", "current")
		if result == nil || raw != nil {
			t.Fatalf("%s produced a signal", failure)
		}
		stage := map[string]string{"contracts": "night_contracts", "gapped": "night_session_evidence", "market": "night_session_evidence", "market_zero_exit": "night_session_evidence", "signal": "night_signal"}[failure]
		if result.stage != stage {
			t.Fatalf("%s: stage=%s", failure, result.stage)
		}
		lines := n.f.diagnosticLines()
		if len(lines) != 1 || !strings.HasPrefix(lines[0], "stage "+stage+" failed 2026-10-26 ") || !strings.HasSuffix(lines[0], " current") {
			t.Fatalf("%s diagnostics=%v", failure, lines)
		}
		if failure == "market_zero_exit" && !strings.HasSuffix(lines[0], " failed 2026-10-26 1 current") {
			t.Fatalf("an error envelope with exit zero is still a failure: %v", lines)
		}
		if !strings.Contains(n.f.diagnostics[0].payload, `"code":`) {
			t.Fatalf("%s payload=%q", failure, n.f.diagnostics[0].payload)
		}
		if n.count("paper-portfolio") != 0 {
			t.Fatalf("%s reached the Runtime: %v", failure, n.trace)
		}
		if matches, _ := filepath.Glob(filepath.Join(n.f.paper(), "workspace", "data", "market", "session-evidence", "*")); len(matches) != 0 {
			t.Fatalf("%s left evidence: %v", failure, matches)
		}
		n.f.assertNoPrivateOutput(result.err.Error(), string(result.envelope()))
	}
}

func TestNightInputRehearsalNeverOpensAndMarksEveryStageAsReplay(t *testing.T) {
	for _, side := range []string{"flat", "long", "short"} {
		n, c := newNightFake(t, "Bull", side)
		value, err := c.nightInputRehearsal(context.Background(), "2026-10-23")
		if err != nil || value["status"] != "night_input_rehearsal_passed" || value["image_digest"] != n.f.image || value["trading_date"] != "2026-10-26" || value["signal_date"] != "2026-10-23" || value["evidence_mode"] != "current" || value["signal"] != side || value["orders_submitted"] != 0 || value["canonical_decision_changed"] != false {
			t.Fatalf("%s: value=%v err=%v", side, value, err)
		}
		if !validRehearsalResult("rehearse-night", value) {
			t.Fatalf("%s: result not accepted by the public entry", side)
		}
		joined := strings.Join(n.trace, "\n")
		if strings.Contains(joined, "reconcile") || strings.Contains(joined, "paper-portfolio open") || strings.Contains(strings.ToLower(joined), "authorization") || strings.Contains(joined, "--allow-historical-rehearsal") {
			t.Fatalf("%s: %v", side, n.trace)
		}
		// The pause proof comes before any Tool and the success is a replay.
		if !(n.f.index("systemctl show") < n.f.index("docker exec aiql-operational /opt/aiql/bin/entrypoint quant-host-tool")) {
			t.Fatalf("%s: order %v", side, n.f.calls)
		}
		if lines := n.f.diagnosticLines(); len(lines) != 1 || lines[0] != "stage night_input_rehearsal succeeded 2026-10-26  historical-rehearsal" {
			t.Fatalf("%s diagnostics=%v", side, lines)
		}
	}
	// A prior signal date is an explicit historical rehearsal; its data
	// failure is recorded as a replay, never as a current incident.
	n, c := newNightFake(t, "Bull", "flat")
	value, err := c.nightInputRehearsal(context.Background(), "2026-10-22")
	if err != nil || value["evidence_mode"] != "historical-rehearsal" || n.count("--allow-historical-rehearsal") != 1 {
		t.Fatalf("value=%v err=%v trace=%v", value, err, n.trace)
	}
	n, c = newNightFake(t, "Bull", "long")
	n.failure = "market"
	if _, err := c.nightInputRehearsal(context.Background(), "2026-10-23"); err == nil || PublicError(err, nil).Code != "night_input_rehearsal_failed" {
		t.Fatalf("err=%v", err)
	}
	if lines := n.f.diagnosticLines(); len(lines) != 1 || !strings.HasSuffix(lines[0], " historical-rehearsal") || !strings.HasPrefix(lines[0], "stage night_session_evidence failed ") || n.count("--allow-historical-rehearsal") != 0 {
		t.Fatalf("diagnostics=%v trace=%v", lines, n.trace)
	}
	// An invalid date, an active Paper and a running tick are refused before any Tool.
	n, c = newNightFake(t, "Bull", "flat")
	if _, err := c.nightInputRehearsal(context.Background(), "today"); err == nil || len(n.trace) != 0 {
		t.Fatalf("err=%v trace=%v", err, n.trace)
	}
	n.f.timersActive = true
	if _, err := c.nightInputRehearsal(context.Background(), "2026-10-23"); err == nil || len(n.trace) != 0 {
		t.Fatalf("active Paper: err=%v trace=%v", err, n.trace)
	}
	n.f.timersActive = false
	n.f.cfg.Locks = &busyLocks{recoveryTestLocks: n.f.locks, busy: map[string]bool{"portfolio-runtime.lock": true}}
	busy, err := NewController(n.f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := busy.nightInputRehearsal(context.Background(), "2026-10-23"); err == nil || PublicError(err, nil).Code != "night_rehearsal_tick_busy" || len(n.trace) != 0 {
		t.Fatalf("tick in progress: err=%v trace=%v", err, n.trace)
	}
}

func TestNightCapabilityEntryKeepsTheStageEnvelopeForTheNightWork(t *testing.T) {
	n, c := newNightFake(t, "Bull", "long")
	n.failure = "signal"
	result, err := c.capability(context.Background(), "night-signal", 8*60e9, "2026-10-23", "2026-10-26")
	if err == nil || result.ExitCode != 1 {
		t.Fatalf("result=%v err=%v", result, err)
	}
	var detail struct {
		Error struct{ Stage, Code string } `json:"error"`
	}
	if DecodeLastObject(result.Stdout, &detail) != nil || detail.Error.Stage != "night_signal" || detail.Error.Code != "tool_failed" {
		t.Fatalf("stdout=%s", result.Stdout)
	}
	n, c = newNightFake(t, "Bull", "flat")
	result, err = c.capability(context.Background(), "night-signal", 8*60e9, "2026-10-23", "2026-10-26")
	if err != nil || result.ExitCode != 0 || !strings.Contains(string(lastObject(result.Stdout)), `"raw_signal":"flat"`) {
		t.Fatalf("result=%s err=%v", result.Stdout, err)
	}
	if _, err := c.capability(context.Background(), "night-signal", 8*60e9, "2026-10-23"); err == nil || PublicError(err, nil).Code != "capability_arguments_invalid" {
		t.Fatalf("argument count: %v", err)
	}
}
