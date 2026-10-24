package dashboard

import (
	"encoding/json"
	"errors"
	"io"
	"regexp"
	"strconv"
	"strings"
)

// Operation Log details reach the browser only through this allowlist. It is
// the Host log uploader's sanitize_details (deploy/host/agent_paper_log_uploader.py)
// without the free-text rationale: the same keys with the same value checks,
// including the rule that failure_kind, elapsed_ms and provider_code count
// only beside a valid Broker snapshot failure_stage/exception_type pair. The
// operationlog writer's forbidden key pattern removes anything left that
// could name a secret, token, account or address; a value the writer already
// redacted ("[REDACTED]") marks the row redacted and is never sent; nested
// objects and unknown keys are dropped and counted. The case table in
// testdata/log-allowlist-cases.json is shared with the uploader's own test
// (tests/cloud/test_dashboard_log_allowlist.py).

var (
	logTokenPattern         = regexp.MustCompile(`^[a-z0-9][a-z0-9._:-]{0,127}$`)
	logSHA256Pattern        = regexp.MustCompile(`^[a-f0-9]{64}$`)
	logContractPattern      = regexp.MustCompile(`^[A-Z0-9]{1,16}$`)
	logDeliveryMonthPattern = regexp.MustCompile(`^[0-9]{6}$`)
	logTimestampPattern     = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}T`)
	// operationlog.newID: 16 random bytes in hex; the night diagnostic's batch id. Like a
	// SHA-256 digest, random hex names no account, so the 12-digit AWS guard does not apply.
	logEventIDPattern           = regexp.MustCompile(`^[0-9a-f]{32}$`)
	logDiagnosticEventIDPattern = regexp.MustCompile(`^agent-paper-stage-[0-9a-f]{32}$`)
	// awsIdentifier is an AWS resource name (an arn: prefix) or an AWS
	// account id (twelve consecutive digits) anywhere in a value.
	awsIdentifier = regexp.MustCompile(`(?i)^arn:|[0-9]{12}`)
	// logForbiddenKey is operationlog's forbiddenDetailKey.
	logForbiddenKey = regexp.MustCompile(`(?i)(secret|password|credential|access.?key|session.?token|claim.?token|account.?id|account.?number|email|envelope|raw.?prompt|raw.?response|broker.?external.?id)`)
)

// logRedacted is the operationlog writer's redaction marker.
const logRedacted = "[REDACTED]"

var (
	logSnapshotStages     = setOf("context", "session_login", "account", "orders_refresh", "orders_read", "orders_normalize", "margin", "positions_read", "positions_normalize", "snapshot_build", "artifact_write")
	logSnapshotExceptions = setOf("CliError", "TimeoutError", "ConnectTimeout", "ReadTimeout", "ConnectionError", "PermissionError", "FileNotFoundError", "OSError", "ValueError", "TypeError", "KeyError", "IndexError", "AttributeError", "RuntimeError", "APIError", "OtherError", "ShioajiTimeoutError", "AuthError", "TokenError", "CaError", "CaExpiredError", "CaPasswordError", "AccountNotSignError", "AccountNotProvideError", "SystemMaintenance", "ServerError", "ValidationError", "BadRequestError", "ShioajiValueError", "ShioajiTypeError")
	logFailureKinds       = setOf("timeout", "connection", "authentication", "permission", "maintenance", "provider", "invalid_data", "local_io", "unknown")
	logProviderCodes      = map[int64]bool{400: true, 401: true, 403: true, 408: true, 422: true, 429: true, 500: true, 502: true, 503: true, 504: true}
)

func setOf(values ...string) map[string]bool {
	result := make(map[string]bool, len(values))
	for _, value := range values {
		result[value] = true
	}
	return result
}

// allowlistDetails returns the allowlisted details of a decoded object, how
// many of its keys were dropped, and whether the writer had redacted any.
func allowlistDetails(details map[string]any) (map[string]any, int, bool) {
	safe := map[string]any{}
	add := func(key string, accept func(any) bool) {
		if value, found := details[key]; found && accept(value) {
			safe[key] = value
		}
	}
	add("exit_code", func(value any) bool { return logInteger(value, 0, 255) })
	stage, stageOK := details["failure_stage"].(string)
	exception, exceptionOK := details["exception_type"].(string)
	if stageOK && logSnapshotStages[stage] && exceptionOK && logSnapshotExceptions[exception] {
		safe["failure_stage"], safe["exception_type"] = stage, exception
		add("failure_kind", func(value any) bool { text, ok := value.(string); return ok && logFailureKinds[text] })
		add("elapsed_ms", func(value any) bool { return logInteger(value, 0, 150000) })
		add("provider_code", func(value any) bool {
			number, ok := logIntegerValue(value)
			return ok && logProviderCodes[number]
		})
	}
	add("read_attempt", func(value any) bool { return logInteger(value, 1, 2) })
	for _, key := range []string{"input_tokens", "output_tokens", "cached_input_tokens", "market_file_count", "market_root_count"} {
		add(key, func(value any) bool { return logInteger(value, 0, 1_000_000_000) })
	}
	add("phase", func(value any) bool { return value == "premarket" || value == "intraday" })
	for _, key := range []string{"action", "strategy_id", "strategy_version", "model", "prompt_version", "reason", "reason_code", "client_order_id", "state", "order_state", "submission_result"} {
		add(key, logToken)
	}
	add("side", func(value any) bool { return value == "Buy" || value == "Sell" || value == "Flat" })
	for _, key := range []string{"prompt_sha256", "decision_sha256", "input_sha256", "context_sha256", "task_context_sha256", "assessment_sha256", "request_sha256", "last_event_sha256"} {
		add(key, func(value any) bool { text, ok := value.(string); return ok && logSHA256Pattern.MatchString(text) })
	}
	add("contract", func(value any) bool { text, ok := value.(string); return ok && logContractPattern.MatchString(text) })
	add("delivery_month", func(value any) bool {
		text, ok := value.(string)
		return ok && logDeliveryMonthPattern.MatchString(text)
	})
	for _, key := range []string{"observed_at", "evaluated_at"} {
		add(key, func(value any) bool {
			text, ok := value.(string)
			return ok && len(text) <= 64 && logTimestampPattern.MatchString(text)
		})
	}
	add("position", func(value any) bool { return logInteger(value, -100, 100) })
	add("maximum_contracts", func(value any) bool { return logInteger(value, 0, 100) })
	add("maximum_planned_loss_twd", func(value any) bool { return logNumber(value, 0, 1_000_000_000) })
	add("quantity", func(value any) bool { return logInteger(value, 0, 100) })
	add("position_effect", func(value any) bool { return value == "Open" || value == "Close" })
	add("price_type", func(value any) bool { return value == "LMT" || value == "MKT" })
	add("threshold_twd", func(value any) bool { return logNumber(value, 0, 1_000_000_000) })
	for _, key := range []string{"verified", "filled", "external_verified", "loss_exceeded", "was_open", "flattened", "reconciled"} {
		add(key, func(value any) bool { _, ok := value.(bool); return ok })
	}
	for key := range safe {
		if logForbiddenKey.MatchString(key) {
			delete(safe, key)
		}
	}
	redacted := containsRedaction(map[string]any(details))
	for key, value := range safe {
		// A SHA-256 digest is hex, so a run of digits in it names no account.
		if text, ok := value.(string); ok && (text == logRedacted || !strings.HasSuffix(key, "_sha256") && namesAWSResource(text)) {
			delete(safe, key)
		}
		if number, ok := value.(json.Number); ok {
			safe[key] = logNumberValue(number)
		}
	}
	return safe, len(details) - len(safe), redacted
}

// decodeLogDetails decodes details JSON keeping integers apart from other
// numbers, as Python's json does. Anything after the first value is invalid.
func decodeLogDetails(raw string) (any, error) {
	decoder := json.NewDecoder(strings.NewReader(raw))
	decoder.UseNumber()
	var value any
	if err := decoder.Decode(&value); err != nil {
		return nil, err
	}
	var extra any
	if err := decoder.Decode(&extra); !errors.Is(err, io.EOF) {
		return nil, errors.New("trailing data after the details value")
	}
	return value, nil
}

// containsRedaction reports a "[REDACTED]" value anywhere in a decoded value.
func containsRedaction(value any) bool {
	switch typed := value.(type) {
	case string:
		return typed == logRedacted
	case map[string]any:
		for _, nested := range typed {
			if containsRedaction(nested) {
				return true
			}
		}
	case []any:
		for _, nested := range typed {
			if containsRedaction(nested) {
				return true
			}
		}
	}
	return false
}

func logToken(value any) bool {
	text, ok := value.(string)
	return ok && logIdentifier(text)
}

// namesAWSResource reports a value that names an AWS resource (an arn:
// prefix) or carries an AWS account id (twelve consecutive digits). No
// identifier, code or token the Dashboard sends may carry one, whatever
// pattern it otherwise matches: such a value is null, or dropped from the
// details.
func namesAWSResource(value string) bool {
	return awsIdentifier.MatchString(value)
}

// logIdentifier is a lower-case token (codes, states, stages, cycle, event
// and component ids) that names no AWS resource or account.
func logIdentifier(value string) bool {
	return logTokenPattern.MatchString(value) && !namesAWSResource(value)
}

// logEventID is an Operation Log event id: a random hex id (logEventIDPattern,
// logDiagnosticEventIDPattern) or a logIdentifier.
func logEventID(value string) bool {
	return logEventIDPattern.MatchString(value) || logDiagnosticEventIDPattern.MatchString(value) || logIdentifier(value)
}

// releaseIdentifier is a release, alert or schedule id that names no AWS
// resource or account.
func releaseIdentifier(value string) bool {
	return observedReleaseID.MatchString(value) && !namesAWSResource(value)
}

// logIntegerValue is a JSON integer (no fraction or exponent), like Python's
// type(value) is int.
func logIntegerValue(value any) (int64, bool) {
	number, ok := value.(json.Number)
	if !ok || strings.ContainsAny(string(number), ".eE") {
		return 0, false
	}
	parsed, err := strconv.ParseInt(string(number), 10, 64)
	return parsed, err == nil
}

func logInteger(value any, minimum, maximum int64) bool {
	number, ok := logIntegerValue(value)
	return ok && minimum <= number && number <= maximum
}

func logNumber(value any, minimum, maximum float64) bool {
	number, ok := value.(json.Number)
	if !ok {
		return false
	}
	parsed, err := number.Float64()
	return err == nil && minimum <= parsed && parsed <= maximum
}

// logNumberValue is a kept number as the response encodes it.
func logNumberValue(number json.Number) any {
	if integer, ok := logIntegerValue(number); ok {
		return integer
	}
	parsed, _ := number.Float64()
	return parsed
}
