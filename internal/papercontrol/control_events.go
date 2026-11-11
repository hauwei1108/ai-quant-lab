package papercontrol

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// Host control events are the de-identified record of every step the Host
// controller saw fail: the stage, the public error code, the tool's exit code
// and fixed-token details such as the Runtime's rejection stage. They were
// previously only an Emit line in the service journal, which the Agent's host
// commands cannot read, so a failed 08:15 decision left `exit_code: 1` and
// nothing else (issue #260). One JSON Lines file per Taipei day under
// <StateDir>/control-events; `timeline <date>/control` reads it and `notify`
// quotes the day's failures. Nothing here holds trading locks or changes a
// result; a write failure is dropped, never retried into trading.
const (
	controlEventsDirectory    = "control-events"
	controlEventsMaxFileBytes = 1 << 20
	controlEventsPageBytes    = 12000
	controlEventsMaxTokens    = 24
	controlEventsAlertLimit   = 8
	controlEventsStderrLines  = 3
)

var (
	controlToken = regexp.MustCompile(`^[a-z][a-z0-9_.:-]{0,63}$`)
	// controlWord is a snake_case word inside free text: error codes, stage
	// names and reasons read this way; identifiers with digits, hex and
	// base64 do not. Whole whitespace fields that look like a path, an
	// address or an assignment are skipped before words are taken.
	controlWord      = regexp.MustCompile(`[a-z][a-z_]{2,63}`)
	controlHexOnly   = regexp.MustCompile(`^[a-f]{12,}$`)
	controlSkipField = regexp.MustCompile(`[/\\@=]`)
	// controlForbiddenKey mirrors operationlog's forbidden detail keys.
	controlForbiddenKey = regexp.MustCompile(`(?i)(secret|password|credential|access.?key|session.?token|claim.?token|account.?id|account.?number|email|envelope|raw.?prompt|raw.?response|broker.?external.?id)`)
	// selectionRejection is the Runtime's accept-selection stderr line since
	// #262: "daily selection rejected: <stage>[ (<strategy>)]: <error>".
	selectionRejection = regexp.MustCompile(`daily selection rejected: ([a-z][a-z0-9_]{0,63})(?: \(([a-z0-9][a-z0-9._:-]{0,127})\))?:`)
)

// sanitizeControlDetails keeps only token-valued, allowlisted-shaped details.
func sanitizeControlDetails(details map[string]any) map[string]any {
	out := map[string]any{}
	for key, value := range details {
		if !controlToken.MatchString(key) || controlForbiddenKey.MatchString(key) {
			continue
		}
		switch typed := value.(type) {
		case string:
			if controlToken.MatchString(typed) {
				out[key] = typed
			}
		case bool:
			out[key] = typed
		case int:
			out[key] = typed
		case int64:
			out[key] = typed
		case float64:
			if typed == float64(int64(typed)) {
				out[key] = int64(typed)
			}
		case []string:
			kept := []string{}
			for _, item := range typed {
				if controlToken.MatchString(item) && len(kept) < controlEventsMaxTokens {
					kept = append(kept, item)
				}
			}
			out[key] = kept
		case []any:
			kept := []string{}
			for _, item := range typed {
				if s, ok := item.(string); ok && controlToken.MatchString(s) && len(kept) < controlEventsMaxTokens {
					kept = append(kept, s)
				}
			}
			out[key] = kept
		}
	}
	if len(out) == 0 {
		return nil
	}
	return out
}

// stderrDiagnostics classifies a failed tool's stderr into fixed tokens: the
// Runtime's selection rejection stage and strategy when present, and the
// snake_case words of the last few lines. The text itself never leaves.
func stderrDiagnostics(stderr []byte) map[string]any {
	lines := []string{}
	for _, line := range bytes.Split(bytes.TrimSpace(stderr), []byte("\n")) {
		if trimmed := strings.TrimSpace(string(line)); trimmed != "" {
			lines = append(lines, trimmed)
		}
	}
	if len(lines) == 0 {
		return nil
	}
	details := map[string]any{"stderr_lines": len(lines)}
	if len(lines) > controlEventsStderrLines {
		lines = lines[len(lines)-controlEventsStderrLines:]
	}
	tokens, seen := []string{}, map[string]bool{}
	for _, line := range lines {
		if m := selectionRejection.FindStringSubmatch(line); m != nil {
			details["rejection_stage"] = m[1]
			if m[2] != "" {
				details["rejection_strategy_id"] = m[2]
			}
		}
		for _, field := range strings.Fields(strings.ToLower(line)) {
			if controlSkipField.MatchString(field) {
				continue
			}
			for _, word := range controlWord.FindAllString(field, -1) {
				if controlHexOnly.MatchString(word) || seen[word] || len(tokens) >= controlEventsMaxTokens {
					continue
				}
				seen[word] = true
				tokens = append(tokens, word)
			}
		}
	}
	details["stderr_tokens"] = tokens
	return details
}

func controlEventsFile(cfg Config, day string) string {
	return filepath.Join(cfg.StateDir, controlEventsDirectory, day+".jsonl")
}

// recordControlEvent appends one sanitized event to the day's file. It reports
// whether the record was written; the caller never acts on the answer.
func recordControlEvent(cfg Config, event Event) bool {
	if cfg.StateDir == "" || !controlToken.MatchString(event.Stage) || !controlToken.MatchString(event.Status) || event.ErrorCode != "" && !publicCodePattern.MatchString(event.ErrorCode) {
		return false
	}
	at := event.At
	if at.IsZero() {
		return false
	}
	at = at.In(paperday.Taipei())
	record := map[string]any{"stage": event.Stage, "status": event.Status, "occurred_at": at.Format(time.RFC3339Nano)}
	if event.ErrorCode != "" {
		record["error_code"] = event.ErrorCode
	}
	if details := sanitizeControlDetails(event.Details); details != nil {
		record["details"] = details
	}
	raw, err := json.Marshal(record)
	if err != nil {
		return false
	}
	dir := filepath.Join(cfg.StateDir, controlEventsDirectory)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return false
	}
	path := controlEventsFile(cfg, at.Format(time.DateOnly))
	if info, err := os.Lstat(path); err == nil && (!info.Mode().IsRegular() || info.Size() > controlEventsMaxFileBytes) {
		return false
	}
	file, err := os.OpenFile(path, os.O_WRONLY|os.O_APPEND|os.O_CREATE, 0o600)
	if err != nil {
		return false
	}
	defer file.Close()
	_, err = file.Write(append(raw, '\n'))
	return err == nil
}

// readControlEvents returns the day's events, oldest first, from offset, in a
// page bounded like the Runtime timeline. A missing file is an empty day.
func readControlEvents(cfg Config, day string, offset int) (recoveryObject, error) {
	if parsed, err := time.Parse(time.DateOnly, day); cfg.StateDir == "" || err != nil || parsed.Format(time.DateOnly) != day || offset < 0 {
		return nil, fail("timeline_arguments_invalid")
	}
	out := recoveryObject{"trading_date": day, "source": "host_control", "status": "observed", "event_count": 0, "events": []json.RawMessage{}, "page_offset": offset, "next_offset": nil, "transaction_authority": false, "live_effect": "none"}
	path := controlEventsFile(cfg, day)
	if _, err := os.Lstat(path); os.IsNotExist(err) {
		return out, nil
	}
	raw, err := readBounded(path, controlEventsMaxFileBytes+1)
	if err != nil {
		return nil, fail("control_events_unreadable")
	}
	lines := [][]byte{}
	for _, line := range bytes.Split(bytes.TrimSpace(raw), []byte("\n")) {
		if len(bytes.TrimSpace(line)) > 0 && json.Valid(line) {
			lines = append(lines, line)
		}
	}
	out["event_count"] = len(lines)
	if offset > len(lines) {
		return nil, fail("timeline_arguments_invalid")
	}
	page, size := []json.RawMessage{}, 0
	for index := offset; index < len(lines); index++ {
		// A page always carries at least one event so paging cannot stall.
		if len(page) > 0 && size+len(lines[index])+1 > controlEventsPageBytes {
			out["next_offset"] = index
			break
		}
		page = append(page, json.RawMessage(lines[index]))
		size += len(lines[index]) + 1
	}
	out["events"] = page
	return out, nil
}

// controlFailuresToday returns the newest failed events of the Taipei day for
// an alert, oldest first, at most controlEventsAlertLimit.
func controlFailuresToday(cfg Config, now time.Time) []recoveryObject {
	page, err := readControlEvents(cfg, now.In(paperday.Taipei()).Format(time.DateOnly), 0)
	if err != nil {
		return nil
	}
	events := []recoveryObject{}
	for _, raw := range page["events"].([]json.RawMessage) {
		var event recoveryObject
		if json.Unmarshal(raw, &event) == nil && event["status"] == "failed" {
			events = append(events, event)
		}
	}
	// Later pages hold the newest events; follow them within the file bound.
	for page["next_offset"] != nil {
		next, _ := page["next_offset"].(int)
		page, err = readControlEvents(cfg, now.In(paperday.Taipei()).Format(time.DateOnly), next)
		if err != nil {
			break
		}
		for _, raw := range page["events"].([]json.RawMessage) {
			var event recoveryObject
			if json.Unmarshal(raw, &event) == nil && event["status"] == "failed" {
				events = append(events, event)
			}
		}
	}
	if len(events) > controlEventsAlertLimit {
		events = events[len(events)-controlEventsAlertLimit:]
	}
	sort.SliceStable(events, func(i, j int) bool {
		return recoveryString(events[i], "occurred_at") < recoveryString(events[j], "occurred_at")
	})
	return events
}

// alertSeverity says how an Owner should read an alert status: info for a
// normal decision or safe close, attention for an observation to review, and
// failure for anything that fell back or failed. The "runtime" status is a
// decision accepted in runtime mode, not an error; it was read as one.
func alertSeverity(status string) string {
	switch status {
	case "ready", "runtime", "safe", "closed":
		return "info"
	case "attention":
		return "attention"
	default:
		return "failure"
	}
}

// alertCategory separates what the Owner can do something about: "external"
// for a Broker or data-provider failure, "data" for missing or unusable
// market input, "program" for our own code, "none" for an info alert.
func alertCategory(status string, failures []recoveryObject) string {
	if alertSeverity(status) == "info" {
		return "none"
	}
	external := map[string]bool{"timeout": true, "connection": true, "maintenance": true, "provider": true}
	category := "program"
	for _, event := range failures {
		code := recoveryString(event, "error_code")
		details := recoveryMap(event["details"])
		if external[recoveryString(details, "failure_kind")] || recoveryHas(recoveryBrokerCodes, code) || strings.HasPrefix(code, "broker_") || strings.HasPrefix(recoveryString(event, "stage"), "broker") || brokerTokens(details["stderr_tokens"]) {
			return "external"
		}
		if recoveryHas([]string{"input_unavailable", "market_data_unavailable", "decision_input_unavailable", "decision_capture_failed"}, code) || strings.HasPrefix(code, "night_input") || strings.HasPrefix(code, "market_") {
			category = "data"
		}
	}
	if status == "fallback" && len(failures) == 0 {
		return "program"
	}
	return category
}

// brokerTokens reports whether a runtime failure's sanitized stderr names a
// Broker read failure: a poll-risk that died on a Shioaji timeout is the
// Broker's outage, not our code, whatever exit code it left.
func brokerTokens(value any) bool {
	tokens, _ := value.([]string)
	if tokens == nil {
		if raw, ok := value.([]any); ok {
			for _, item := range raw {
				if s, ok := item.(string); ok {
					tokens = append(tokens, s)
				}
			}
		}
	}
	for _, token := range tokens {
		if recoveryHas(recoveryBrokerCodes, token) || strings.HasPrefix(token, "broker_") || token == "shioajitimeouterror" {
			return true
		}
	}
	return false
}
