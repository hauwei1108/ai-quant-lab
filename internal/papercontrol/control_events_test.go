package papercontrol

import (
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
	stderr := []byte("some SDK chatter\n{\"ignored\":true}\ndaily selection rejected: leg_execution_binding_missing (tmf-three-down-days-long): invalid decision: /srv/aiql/paper/workspace deadbeefdeadbeefdeadbeef\n")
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
	if strings.Contains(joined, "deadbeef") || strings.Contains(joined, "/") {
		t.Fatalf("hex or path leaked: %v", tokens)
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
}
