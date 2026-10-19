package papercontrol

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
)

func TestRehearsalPublicEntryNeverConvertsUnknownOutputToSuccess(t *testing.T) {
	for _, raw := range []string{"", "PRIVATE_TRACE", `{}`, `{"status":"passed","live_effect":"none"}`, `{"status":"night_input_rehearsal_passed","orders_submitted":1,"canonical_decision_changed":false,"simulation":true,"live_effect":"none"}`} {
		f := newDecisionFixture(t)
		f.c.cfg.Runner = recoveryTestRunner(func(context.Context, Command) (CommandResult, error) { return CommandResult{Stdout: []byte(raw)}, nil })
		if _, err := f.c.Execute(context.Background(), []string{"rehearse", "night-input-2026-10-13"}); err == nil {
			t.Fatal("unknown rehearsal returned success", raw)
		}
	}
}

func TestRehearsalFailurePreservesStageWithoutPrivateOutput(t *testing.T) {
	f := newDecisionFixture(t)
	f.c.cfg.Runner = recoveryTestRunner(func(context.Context, Command) (CommandResult, error) {
		return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_TRACE"), Stdout: []byte(`{"status":"incomplete_or_failed","PRIVATE_ACCOUNT":"secret","groups":{"intraday_input":{"status":"failed","model_service":"not_observed","failure_stage":"capture.premarket_validate","error_code":"decision_context_mismatch","trace":"PRIVATE_MODEL"},"premarket_input":{"status":"passed","model_service":"observed"},"binding":{"status":"failed","error_code":"PRIVATE_SECRET"}}}`)}, nil
	})
	value, err := f.c.Execute(context.Background(), []string{"rehearse", "portfolio-validation-" + strings.Repeat("a", 64)})
	if err == nil {
		t.Fatal("failed batch passed")
	}
	public := PublicError(err, value)
	raw, _ := json.Marshal(public)
	if strings.Contains(string(raw), "PRIVATE_") || !strings.Contains(string(raw), "capture.premarket_validate") || !strings.Contains(string(raw), "decision_context_mismatch") {
		t.Fatal(string(raw))
	}
	if public.Code != "capability_failed" {
		t.Fatal(public.Code)
	}
}
