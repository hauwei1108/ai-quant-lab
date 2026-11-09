// Package papercontrol owns the Host-side Paper orchestration contract.
// Trading decisions and order authority remain in the existing Runtime.
package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
)

// publicCodePattern admits only module-owned snake_case classifications.
var publicCodePattern = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)

type Binding = papercontract.RuntimeBinding

// Command is an argument vector, never a caller-supplied shell program.
// Input may carry a bounded tool envelope. Runners must never log Input.
type Command struct {
	Name              string
	Args              []string
	Input             []byte
	Timeout           time.Duration
	ExtraFiles        []*os.File // nil inherits owned locks; explicit empty forbids inheritance.
	Env               []string
	AdmissionDeadline time.Time // checked again after container identity capture
}

type CommandResult struct {
	ExitCode int
	Stdout   []byte
	Stderr   []byte
}

type Runner interface {
	Run(context.Context, Command) (CommandResult, error)
}

type Unlock func() error

// Locker provides the same OS advisory locks to production and isolated tests.
// Network calls must not hold the independent safety lock.
type Locker interface {
	Lock(context.Context, string, time.Duration) (Unlock, error)
}

type Event struct {
	Stage     string         `json:"stage"`
	Status    string         `json:"status"`
	ErrorCode string         `json:"error_code,omitempty"`
	At        time.Time      `json:"occurred_at"`
	Details   map[string]any `json:"details,omitempty"`
}

type Config struct {
	Root          string
	StateDir      string
	Paper         string
	Runner        Runner
	Locks         Locker
	Now           func() time.Time
	Sleep         func(context.Context, time.Duration) error
	Emit          func(Event)
	ShareFile     func(string) error
	Configuration map[string]string
}

type Failure struct {
	Code    string         `json:"code"`
	Details map[string]any `json:"details,omitempty"`
}

func (f *Failure) Error() string { return f.Code }

// PublicDetails retains classified diagnostics and recovery outcomes only.
// Adapter stderr, account identifiers and arbitrary details never cross here.
func (f *Failure) PublicDetails() map[string]any {
	if f == nil {
		return nil
	}
	result := recoveryFailureDetails(recoveryObject(f.Details))
	if groups := rehearsalGroups(recoveryMap(f.Details["validation_groups"])); len(groups) > 0 {
		result["validation_groups"] = groups
	}
	for _, key := range []string{"original_restored", "recovery_required", "control_object_retained"} {
		if value, ok := f.Details[key].(bool); ok {
			result[key] = value
		}
	}
	// A failed release rehearsal names its stage, classification and the
	// Runtime's rejection stage and strategy: fixed tokens only (#260).
	for _, key := range []string{"rehearsal_stage", "rehearsal_code", "rejection_stage", "rejection_strategy_id"} {
		if value, ok := f.Details[key].(string); ok && controlToken.MatchString(value) {
			result[key] = value
		}
	}
	// A failed secrets refresh says which file is missing or invalid: names
	// and the three states only, never a value.
	if presence, ok := f.Details["secrets"].(map[string]any); ok {
		public := map[string]any{}
		for _, secret := range runtimeSecrets {
			if state, ok := presence[secret.name].(string); ok && recoveryHas([]string{"present", "missing", "invalid"}, state) {
				public[secret.name] = state
			}
		}
		if len(public) > 0 {
			result["secrets"] = public
		}
	}
	// A failed Shioaji validation names the probe stage, the Tool's fixed error
	// code and the bare exception class; never the Tool's output.
	if stage, ok := f.Details["validation_stage"].(string); ok && recoveryHas([]string{"broker", "market", "simulation"}, stage) {
		result["validation_stage"] = stage
		if code, ok := f.Details["validation_code"].(string); ok && publicCodePattern.MatchString(code) {
			result["validation_code"] = code
		}
		if value, ok := f.Details["exception_type"].(string); ok && validationToken.MatchString(value) {
			result["exception_type"] = value
		}
	}
	if value, ok := f.Details["snapshot_error_code"].(string); ok && publicCodePattern.MatchString(value) {
		result["snapshot_error_code"] = value
	}
	// A failed host Tool run keeps its exit code: the class of the failure,
	// never the Tool's text.
	if value, ok := recoveryInt(f.Details["exit_code"]); ok && value >= 0 && value <= 255 {
		result["exit_code"] = value
	}
	for _, key := range snapshotCountKeys {
		if value, ok := recoveryInt(f.Details[key]); ok && value >= 0 && value <= 10000 {
			result[key] = value
		}
	}
	if value, ok := f.Details["replay_id"].(string); ok && regexp.MustCompile(`^agent-paper-replay-[0-9]{8}-[a-z0-9]{6,24}$`).MatchString(value) {
		result["replay_id"] = value
	}
	if value, ok := f.Details["client_order_id"].(string); ok && regexp.MustCompile(`^agent-paper-replay-[0-9]{8}-[a-z0-9]{6,24}-(entry|exit)$`).MatchString(value) {
		result["client_order_id"] = value
	}
	return result
}

func fail(code string) error { return &Failure{Code: code} }

// RawObject is used only at existing CLI seams whose payloads are versioned by
// the Runtime. Domain decisions must decode their required fields explicitly.
type RawObject map[string]json.RawMessage
