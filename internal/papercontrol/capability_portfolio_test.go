package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func portfolioRequest(mutate func(recoveryObject)) string {
	request := recoveryObject{"control_schema_version": 1, "purpose": "portfolio_rehearsal", "context_path": "workspace/context/research-tmf-2026.json", "context_sha256": strings.Repeat("f", 64), "portfolio_signal": recoveryObject{"strategy_id": "probe", "signal": "flat"}}
	if mutate != nil {
		mutate(request)
	}
	return base64.RawURLEncoding.EncodeToString(recoveryCanonical(request))
}

func portfolioReceipt() recoveryObject {
	return recoveryObject{"status": "prepared_no_submit", "broker_order_created": false, "transaction_authority": false, "pending_order": false, "day_lane_flat": true, "multi_day_held": false, "simulation": true, "live_effect": "none"}
}

func TestPortfolioRehearsalPreparesWithoutSubmittingAndRemovesItsOwnFiles(t *testing.T) {
	f, c := capabilityHost(t)
	var trace []string
	seenSignal, seenDatabase := "", ""
	receipt := portfolioReceipt()
	f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		trace = append(trace, text)
		switch {
		case strings.Contains(text, " sha256sum /opt/aiql/workspace/context/research-tmf-2026.json"):
			return CommandResult{Stdout: []byte(strings.Repeat("f", 64) + "  /opt/aiql/workspace/context/research-tmf-2026.json\n")}, true
		case strings.Contains(text, " paper-portfolio rehearse-open "):
			seenSignal = f.hostPath(decisionArg(cmd.Args, "--portfolio-signal"))
			seenDatabase = f.hostPath(decisionArg(cmd.Args, "--db"))
			info, err := os.Stat(seenSignal)
			if err != nil || info.Mode().Perm() != 0o440 || !strings.Contains(string(mustRead(f.t, seenSignal)), `"strategy_id":"probe"`) {
				f.t.Fatalf("signal not published read-only before the rehearsal: %v %v", info, err)
			}
			for _, suffix := range []string{"", "-wal", "-shm"} {
				if err := os.WriteFile(seenDatabase+suffix, []byte("private"), 0o600); err != nil {
					f.t.Fatal(err)
				}
			}
			return recoveryTestObject(receipt), true
		}
		return CommandResult{}, false
	}
	value, err := c.portfolioRehearsal(context.Background(), portfolioRequest(nil))
	if err != nil || value["status"] != "prepared_no_submit" || !validRehearsalResult("rehearse-portfolio", value) {
		t.Fatalf("value=%v err=%v", value, err)
	}
	open := ""
	for _, call := range trace {
		if strings.Contains(call, "rehearse-open") {
			open = call
		}
	}
	if !strings.HasPrefix(open, "docker exec aiql-operational /opt/aiql/bin/entrypoint quant-cloud-runtime paper-portfolio rehearse-open --environment development --initialize-if-missing --repository-root /opt/aiql --task-context /opt/aiql/workspace/context/research-tmf-2026.json --db /var/lib/aiql/rehearsals/portfolio-") || !strings.Contains(open, " --portfolio-signal /opt/aiql/workspace/automation/portfolio-rehearsal-signal-") {
		t.Fatalf("rehearse-open: %s", open)
	}
	if !strings.HasPrefix(filepath.Base(seenSignal), "portfolio-rehearsal-signal-") || !strings.HasPrefix(filepath.Base(seenDatabase), "portfolio-") {
		t.Fatalf("one-time names: %s %s", seenSignal, seenDatabase)
	}
	for _, path := range []string{seenSignal, seenDatabase, seenDatabase + "-wal", seenDatabase + "-shm"} {
		if _, err := os.Lstat(path); !os.IsNotExist(err) {
			t.Fatal("rehearsal file left behind", path)
		}
	}
	owned := false
	for _, record := range f.chowns {
		if record.path != "" && strings.HasPrefix(filepath.Base(record.path), ".portfolio-rehearsal-signal-") && record.uid == runtimeImageUID {
			owned = true
		}
	}
	if !owned {
		t.Fatalf("signal not owned by the Runtime user: %v", f.chowns)
	}
	// The context binding and the health proof come before the rehearsal.
	if !(f.index("docker exec aiql-operational sha256sum ") < f.index("docker inspect --format {{.State.Status}}|") && f.index("docker inspect --format {{.State.Status}}|") < f.index("docker exec aiql-operational /opt/aiql/bin/entrypoint quant-cloud-runtime paper-portfolio rehearse-open")) {
		t.Fatalf("order: %v", f.calls)
	}
}

func mustRead(t *testing.T, path string) []byte {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return raw
}

func TestPortfolioRehearsalRefusesABadEnvelopeContextDriftOrAnUnsafeReceipt(t *testing.T) {
	f, c := capabilityHost(t)
	receipt := portfolioReceipt()
	contextSHA := strings.Repeat("f", 64)
	opened := 0
	f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		switch {
		case strings.Contains(text, " sha256sum "):
			return CommandResult{Stdout: []byte(contextSHA + "  context\n")}, true
		case strings.Contains(text, " rehearse-open "):
			opened++
			return recoveryTestObject(receipt), true
		}
		return CommandResult{}, false
	}
	for name, encoded := range map[string]string{
		"padding":       portfolioRequest(nil) + "=",
		"purpose":       portfolioRequest(func(r recoveryObject) { r["purpose"] = "portfolio_open" }),
		"extra_key":     portfolioRequest(func(r recoveryObject) { r["authorize"] = true }),
		"missing_key":   portfolioRequest(func(r recoveryObject) { delete(r, "context_sha256") }),
		"context_path":  portfolioRequest(func(r recoveryObject) { r["context_path"] = "workspace/context/../secrets.json" }),
		"signal_scalar": portfolioRequest(func(r recoveryObject) { r["portfolio_signal"] = "long" }),
		"schema":        portfolioRequest(func(r recoveryObject) { r["control_schema_version"] = 2 }),
		"not_json":      base64.RawURLEncoding.EncodeToString([]byte("PRIVATE")),
	} {
		if _, err := c.portfolioRehearsal(context.Background(), encoded); err == nil || PublicError(err, nil).Code != "portfolio_rehearsal_request_invalid" {
			t.Fatalf("%s accepted: %v", name, err)
		}
	}
	if opened != 0 {
		t.Fatal("an invalid request reached the Runtime")
	}
	// A Context whose bytes differ from the request's binding is refused.
	contextSHA = strings.Repeat("e", 64)
	if _, err := c.portfolioRehearsal(context.Background(), portfolioRequest(nil)); err == nil || PublicError(err, nil).Code != "portfolio_rehearsal_context_sha_mismatch" || opened != 0 {
		t.Fatalf("err=%v", err)
	}
	contextSHA = strings.Repeat("f", 64)
	// A Runtime receipt that reports an order, authority or a held lane fails.
	for key, value := range map[string]any{"broker_order_created": true, "transaction_authority": true, "pending_order": true, "day_lane_flat": false, "multi_day_held": true, "status": "submitted", "live_effect": "paper"} {
		receipt = portfolioReceipt()
		receipt[key] = value
		if _, err := c.portfolioRehearsal(context.Background(), portfolioRequest(nil)); err == nil || PublicError(err, nil).Code != "portfolio_rehearsal_result_invalid" {
			t.Fatalf("%s=%v accepted: %v", key, value, err)
		}
	}
	if matches, _ := filepath.Glob(filepath.Join(f.paper(), "workspace", "automation", "portfolio-rehearsal-signal-*")); len(matches) != 0 {
		t.Fatal("signals left behind", matches)
	}
	// A Paper container on another image than the pointer is refused before the rehearsal.
	receipt = portfolioReceipt()
	f.runningImage = f.other
	before := opened
	if _, err := c.portfolioRehearsal(context.Background(), portfolioRequest(nil)); err == nil || PublicError(err, nil).Code != "portfolio_rehearsal_paper_image_mismatch" || opened != before {
		t.Fatalf("err=%v", err)
	}
}
