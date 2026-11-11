package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func TestControlEventsKeepOnlyTokensAndReadBackByDay(t *testing.T) {
	cfg := Config{StateDir: t.TempDir()}
	at := time.Date(2026, 11, 9, 8, 17, 11, 0, paperday.Taipei())
	details := map[string]any{
		"tool_exit_code":        1,
		"rejection_stage":       "leg_execution_binding_missing",
		"rejection_strategy_id": "tmf-three-down-days-long",
		"stderr_tokens":         []string{"daily", "selection", "rejected", "/srv/aiql/secret"},
		"free_text":             "open /srv/aiql/paper/secrets: permission denied",
		"session_token":         "abc",
		"elapsed_ms":            float64(1200),
		"ratio":                 1.5,
	}
	if !recordControlEvent(cfg, Event{Stage: "portfolio.runtime.accept-selection", Status: "failed", ErrorCode: "portfolio_runtime_failed", At: at, Details: details}) {
		t.Fatal("event was not recorded")
	}
	if recordControlEvent(cfg, Event{Stage: "Bad Stage", Status: "failed", At: at}) || recordControlEvent(cfg, Event{Stage: "ok", Status: "failed", ErrorCode: "Not Public", At: at}) || recordControlEvent(cfg, Event{Stage: "ok", Status: "failed"}) {
		t.Fatal("an invalid event was recorded")
	}
	raw, err := os.ReadFile(filepath.Join(cfg.StateDir, controlEventsDirectory, "2026-11-09.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	text := string(raw)
	for _, forbidden := range []string{"free_text", "permission denied", "/srv", "session_token", "ratio"} {
		if strings.Contains(text, forbidden) {
			t.Fatalf("private or free text reached the record: %s", text)
		}
	}
	page, err := readControlEvents(cfg, "2026-11-09", 0)
	if err != nil || page["event_count"] != 1 || page["next_offset"] != nil {
		t.Fatalf("page=%v err=%v", page, err)
	}
	var event recoveryObject
	if err := json.Unmarshal(page["events"].([]json.RawMessage)[0], &event); err != nil {
		t.Fatal(err)
	}
	got := recoveryMap(event["details"])
	if event["stage"] != "portfolio.runtime.accept-selection" || event["error_code"] != "portfolio_runtime_failed" || got["rejection_stage"] != "leg_execution_binding_missing" || got["rejection_strategy_id"] != "tmf-three-down-days-long" || got["tool_exit_code"] != float64(1) || got["elapsed_ms"] != float64(1200) {
		t.Fatalf("details: %v", event)
	}
	if tokens, _ := got["stderr_tokens"].([]any); len(tokens) != 3 {
		t.Fatalf("stderr tokens were not filtered: %v", got["stderr_tokens"])
	}
	// Another day is empty, not an error; a bad date or offset is refused.
	empty, err := readControlEvents(cfg, "2026-11-10", 0)
	if err != nil || empty["event_count"] != 0 {
		t.Fatalf("empty day: %v %v", empty, err)
	}
	if _, err := readControlEvents(cfg, "2026-13-01", 0); err == nil {
		t.Fatal("invalid date accepted")
	}
	if _, err := readControlEvents(cfg, "2026-11-09", 2); err == nil {
		t.Fatal("offset past the end accepted")
	}
}

func TestControlEventsPageWithinTheTimelineBound(t *testing.T) {
	cfg := Config{StateDir: t.TempDir()}
	at := time.Date(2026, 11, 9, 9, 0, 0, 0, paperday.Taipei())
	tokens := make([]string, controlEventsMaxTokens)
	for i := range tokens {
		tokens[i] = strings.Repeat("t", 60) + string(rune('a'+i))
	}
	for i := 0; i < 20; i++ {
		if !recordControlEvent(cfg, Event{Stage: "portfolio.runtime.poll-risk", Status: "failed", ErrorCode: "portfolio_runtime_failed", At: at.Add(time.Duration(i) * time.Minute), Details: map[string]any{"stderr_tokens": tokens}}) {
			t.Fatal("record failed")
		}
	}
	page, err := readControlEvents(cfg, "2026-11-09", 0)
	if err != nil || page["event_count"] != 20 || page["next_offset"] == nil {
		t.Fatalf("first page: count=%v next=%v err=%v", page["event_count"], page["next_offset"], err)
	}
	raw, _ := json.Marshal(page)
	if len(raw) > controlEventsPageBytes+512 {
		t.Fatalf("page too large: %d", len(raw))
	}
	seen := len(page["events"].([]json.RawMessage))
	for page["next_offset"] != nil {
		page, err = readControlEvents(cfg, "2026-11-09", page["next_offset"].(int))
		if err != nil {
			t.Fatal(err)
		}
		seen += len(page["events"].([]json.RawMessage))
	}
	if seen != 20 {
		t.Fatalf("pages lost events: %d", seen)
	}
	failures := controlFailuresToday(cfg, at)
	if len(failures) != controlEventsAlertLimit || recoveryString(failures[len(failures)-1], "occurred_at") < recoveryString(failures[0], "occurred_at") {
		t.Fatalf("alert failures: %d", len(failures))
	}
}

func TestStderrDiagnosticsNameTheRejectionWithoutTheText(t *testing.T) {
	stderr := []byte("some SDK chatter\n{\"ignored\":true}\ndaily selection rejected: leg_execution_binding_missing (tmf-three-down-days-long): invalid decision: /srv/aiql/paper/workspace deadbeefdeadbeefdeadbeef A123456789 owner@example.com token=abcDEF123xyz\n")
	details := stderrDiagnostics(stderr)
	if details["rejection_stage"] != "leg_execution_binding_missing" || details["rejection_strategy_id"] != "tmf-three-down-days-long" || details["stderr_lines"] != 3 {
		t.Fatalf("details: %v", details)
	}
	tokens := details["stderr_tokens"].([]string)
	joined := strings.Join(tokens, " ")
	for _, want := range []string{"daily", "selection", "rejected", "invalid", "decision", "ignored"} {
		if !strings.Contains(joined, want) {
			t.Fatalf("token %q missing: %v", want, tokens)
		}
	}
	for _, leak := range []string{"deadbeef", "/", "srv", "aiql", "workspace", "a123456789", "owner", "example", "token", "abcdef"} {
		if strings.Contains(joined, leak) {
			t.Fatalf("%q leaked: %v", leak, tokens)
		}
	}
	if stderrDiagnostics(nil) != nil || stderrDiagnostics([]byte(" \n")) != nil {
		t.Fatal("empty stderr produced details")
	}
	// Tokens are bounded and sanitize again on record.
	sanitized := sanitizeControlDetails(details)
	if len(sanitized["stderr_tokens"].([]string)) > controlEventsMaxTokens {
		t.Fatal("token bound not applied")
	}
}

func TestAlertSeverityAndCategory(t *testing.T) {
	for status, want := range map[string]string{"ready": "info", "runtime": "info", "safe": "info", "closed": "info", "attention": "attention", "failed": "failure", "fallback": "failure"} {
		if alertSeverity(status) != want {
			t.Fatalf("%s: %s", status, alertSeverity(status))
		}
	}
	broker := []recoveryObject{{"stage": "broker_snapshot_failed", "error_code": "broker_timeout", "details": recoveryObject{"failure_kind": "timeout"}}}
	program := []recoveryObject{{"stage": "portfolio.runtime.accept-selection", "error_code": "portfolio_runtime_failed", "details": recoveryObject{"rejection_stage": "proposal_invalid"}}}
	data := []recoveryObject{{"stage": "decision.capture", "error_code": "decision_capture_failed"}}
	if alertCategory("runtime", broker) != "none" || alertCategory("failed", broker) != "external" || alertCategory("fallback", program) != "program" || alertCategory("fallback", data) != "data" || alertCategory("fallback", nil) != "program" {
		t.Fatal("category mapping changed")
	}
	// External wins over data when both are present.
	if alertCategory("failed", append(data, broker...)) != "external" {
		t.Fatal("external should dominate")
	}
	// A runtime command that died on a Broker read (the 2026-11-10 18:54
	// poll-risk) is the Broker's outage even though the Host only saw exit 1.
	pollRisk := []recoveryObject{{"stage": "portfolio_runtime_failed", "error_code": "portfolio_runtime_failed", "details": recoveryObject{"tool_exit_code": 1, "stderr_tokens": []any{"portfolio", "poll-risk", "failed", "broker", "simulation-snapshot", "broker_timeout"}}}}
	if alertCategory("failed", pollRisk) != "external" {
		t.Fatal("a broker read failure inside a runtime command must be external")
	}
	ownCode := []recoveryObject{{"stage": "portfolio_runtime_failed", "error_code": "portfolio_runtime_failed", "details": recoveryObject{"tool_exit_code": 1, "stderr_tokens": []string{"portfolio", "poll-risk", "failed", "ledger", "invalid"}}}}
	if alertCategory("failed", ownCode) != "program" {
		t.Fatal("a runtime failure without a broker cause stays program")
	}
}

func TestControlEventsPageAlwaysAdvances(t *testing.T) {
	cfg := Config{StateDir: t.TempDir()}
	dir := filepath.Join(cfg.StateDir, controlEventsDirectory)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		t.Fatal(err)
	}
	// A hand-edited line larger than a page must not make next_offset repeat.
	huge := `{"stage":"x","status":"failed","occurred_at":"2026-11-09T09:00:00+08:00","details":{"pad":"` + strings.Repeat("p", controlEventsPageBytes) + `"}}`
	small := `{"stage":"y","status":"failed","occurred_at":"2026-11-09T09:01:00+08:00"}`
	if err := os.WriteFile(filepath.Join(dir, "2026-11-09.jsonl"), []byte(huge+"\n"+small+"\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	page, err := readControlEvents(cfg, "2026-11-09", 0)
	if err != nil || len(page["events"].([]json.RawMessage)) != 1 || page["next_offset"] != 1 {
		t.Fatalf("page=%v err=%v", page["next_offset"], err)
	}
	if failures := controlFailuresToday(cfg, time.Date(2026, 11, 9, 10, 0, 0, 0, paperday.Taipei())); len(failures) != 2 {
		t.Fatalf("failures: %d", len(failures))
	}
}

func TestTimelineControlRouteReadsHostEvents(t *testing.T) {
	f := newDecisionFixture(t)
	f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, c Command) (CommandResult, error) {
		t.Fatal("control view must not run a command", c.Args)
		return CommandResult{}, nil
	})
	at := time.Date(2026, 11, 9, 8, 17, 0, 0, paperday.Taipei())
	for i := 0; i < 2; i++ {
		if !recordControlEvent(f.c.cfg, Event{Stage: "paper-day.accept-selection", Status: "failed", ErrorCode: "selection_rejected", At: at.Add(time.Duration(i) * time.Second)}) {
			t.Fatal("record failed")
		}
	}
	value, err := f.c.Execute(context.Background(), []string{"timeline", "2026-11-09/control"})
	if err != nil || value.(recoveryObject)["event_count"] != 2 || value.(recoveryObject)["source"] != "host_control" {
		t.Fatalf("control view: %v %v", value, err)
	}
	value, err = f.c.Execute(context.Background(), []string{"timeline", "2026-11-09/control/1"})
	if err != nil || len(value.(recoveryObject)["events"].([]json.RawMessage)) != 1 || value.(recoveryObject)["page_offset"] != 1 {
		t.Fatalf("offset page: %v %v", value, err)
	}
	for _, bad := range []string{"2026-11-09/control/x", "2026-11-09/control/3", "2026-11-09/control/../x"} {
		if _, err := f.c.Execute(context.Background(), []string{"timeline", bad}); err == nil {
			t.Fatalf("%s accepted", bad)
		}
	}
}
