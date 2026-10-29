package papercontrol

import (
	"context"
	"strings"
	"testing"
	"time"
)

func retirementActiveEvidence() recoveryObject {
	return recoveryObject{"status": "passed", "execution_scope": "isolated_active_selection_and_acceptance", "selector_version": "2.0.0", "regime_spec_version": "3.0.0", "proposal_action": "cash", "decision_action": "cash", "active_regime_verified": false, "strategy_eligibility_verified": false, "cash_path_verified": true, "proposal_sha256": strings.Repeat("c", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}
}

func TestDeploymentRetirementActiveEvidenceCountsAndCashAreStrict(t *testing.T) {
	v := retirementActiveEvidence()
	v["available_candidate_count"], v["data_unavailable_candidate_count"], v["failed_market_root_count"] = 3, 1, 1
	v["private"] = "PRIVATE_ACCOUNT"
	out, err := deploymentActiveEvidence(recoveryCanonical(recoveryObject{"active_selector_rehearsal": v}))
	if err != nil || out["available_candidate_count"] != int64(3) || out["data_unavailable_candidate_count"] != int64(1) || strings.Contains(string(recoveryCanonical(out)), "PRIVATE") {
		t.Fatal(out, err)
	}
	for _, change := range []recoveryObject{{"failed_market_root_count": true}, {"failed_market_root_count": 33}, {"failed_market_root_count": "PRIVATE"}, {"cash_path_verified": false}, {"orders_submitted": 1}, {"active_regime_verified": true}, {"strategy_eligibility_verified": true}, {"proposal_sha256": "PRIVATE"}} {
		v := retirementActiveEvidence()
		for k, value := range change {
			v[k] = value
		}
		if _, err = deploymentActiveEvidence(recoveryCanonical(recoveryObject{"active_selector_rehearsal": v})); err == nil {
			t.Fatal("invalid active evidence accepted", change)
		}
	}
	v = retirementActiveEvidence()
	v["proposal_action"], v["decision_action"], v["cash_path_verified"], v["active_regime_verified"], v["strategy_eligibility_verified"] = "select", "enter", false, true, true
	if _, err = deploymentActiveEvidence(recoveryCanonical(recoveryObject{"active_selector_rehearsal": v})); err != nil {
		t.Fatal(err)
	}
	v["strategy_eligibility_verified"] = false
	if _, err = deploymentActiveEvidence(recoveryCanonical(recoveryObject{"active_selector_rehearsal": v})); err == nil {
		t.Fatal("ineligible selection accepted")
	}
}

func TestDeploymentRetirementOffsessionAndNightEvidenceStayReadOnly(t *testing.T) {
	v := recoveryObject{"status": "passed", "execution_scope": "isolated_selection_and_acceptance", "trading_date": "2026-09-23", "replay_anchor": "2026-09-24", "replay_age_days": 1, "selector_version": "2.0.0", "regime_binding_version": "3.0.0", "historical_regime_binding_verified": true, "canonical_shadow_reused": false, "strategy_eligibility_verified": true, "decision_action": "cash", "proposal_sha256": strings.Repeat("c", 64), "broker_access": false, "orders_submitted": 0, "canonical_decision_changed": false, "transaction_authority": false, "simulation": true, "live_effect": "none", "private": "PRIVATE_ACCOUNT"}
	read := func() (recoveryObject, error) {
		return deploymentOffsessionEvidence(recoveryCanonical(v))
	}
	out, err := read()
	if err != nil || out["status"] != "offsession_selector_replay_recorded" || out["replay_date"] != "2026-09-23" || strings.Contains(string(recoveryCanonical(out)), "PRIVATE") {
		t.Fatal(out, err)
	}
	v["replay_age_days"] = 2
	if _, err = read(); err == nil {
		t.Fatal("inconsistent historical age accepted")
	}
	v["replay_age_days"] = 1
	v["status"], v["reason"] = "not_observed", "historical_control_incompatible"
	for _, key := range []string{"selector_version", "regime_binding_version", "decision_action", "strategy_eligibility_verified", "historical_regime_binding_verified", "canonical_shadow_reused"} {
		delete(v, key)
	}
	out, err = read()
	if err != nil || out["status"] != "offsession_selector_replay_not_observed" {
		t.Fatal(out, err)
	}
	night := recoveryObject{"status": "night_input_rehearsal_passed", "evidence_mode": "historical-rehearsal", "image_digest": recoveryTestImage, "trading_date": "2026-09-29", "signal_date": "2026-09-24", "strategy_id": "tmf-day-price-shock-night-reversal", "strategy_version": "0.2.0", "signal": "flat", "regime_direction": "Sideway", "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none", "private": "PRIVATE_ACCOUNT"}
	for _, mode := range []string{"historical-rehearsal", "current"} {
		night["evidence_mode"] = mode
		out, err = deploymentNightEvidence(recoveryCanonical(night))
		if err != nil || out["status"] != "night_input_rehearsal_recorded" || strings.Contains(string(recoveryCanonical(out)), "PRIVATE") {
			t.Fatal(out, err)
		}
	}
	night["orders_submitted"] = 1
	if _, err = deploymentNightEvidence(recoveryCanonical(night)); err == nil {
		t.Fatal("night rehearsal submitted orders")
	}
}

func TestDeploymentRetirementObservedRegimeMustMatchItsEvidence(t *testing.T) {
	v := recoveryObject{"regime_shadow_observation_schema_version": 1, "status": "observed", "trading_date": "2026-09-23", "source_product": "TX", "source_as_of": "2026-09-22", "spec_id": "tmf-daily-tx-source-two-dimensional", "spec_version": "3.0.0", "spec_sha256": "9a5ae5cde8196a96228cc333ea5e4003de253c5680ca178faab3a73220ecc301", "direction": "Bull", "volatility": "Normal", "evidence_sha256": strings.Repeat("a", 64), "active_regime_observed": true, "active_direction": "Bull", "active_volatility": "High", "direction_match": true, "volatility_match": false, "selector_effect": "none", "paper_effect": "none", "live_effect": "none", "private": "PRIVATE_ACCOUNT"}
	envelope := recoveryObject{"status": "observed", "transaction_authority": false, "live_effect": "none", "observation": v}
	read := func() (recoveryObject, error) {
		return deploymentRegimeEvidence(recoveryCanonical(recoveryObject{"regime_shadow_rehearsal": envelope}))
	}
	out, err := read()
	if err != nil || strings.Contains(string(recoveryCanonical(out)), "PRIVATE") {
		t.Fatal(out, err)
	}
	v["direction_match"] = false
	if _, err = read(); err == nil {
		t.Fatal("contradictory observed regime accepted")
	}
	if _, err = deploymentRegimeEvidence([]byte("worker succeeded without evidence")); err == nil {
		t.Fatal("exit-zero text was accepted as regime evidence")
	}
	if _, err = deploymentRegimeEvidence(recoveryCanonical(recoveryObject{"active_selector_rehearsal": recoveryObject{"status": "passed"}})); err == nil {
		t.Fatal("a result without the regime observation was accepted")
	}
}

func TestTimelineReportRetirementUsesCanonicalReadOnlyRuntime(t *testing.T) {
	f := newDecisionFixture(t)
	calls := 0
	f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, c Command) (CommandResult, error) {
		calls++
		if c.Name != "docker" || decisionCommand(c.Args, "paper-day") != "trade-report" || decisionArg(c.Args, "--environment") != "paper" || decisionArg(c.Args, "--repository-root") != "/opt/aiql" || decisionArg(c.Args, "--db") != "/var/lib/aiql/runtime.sqlite3" || decisionArg(c.Args, "--task-context") != "/var/lib/aiql/agent-paper-runtime-context.json" || decisionArg(c.Args, "--trading-date") != "2026-10-13" || c.Timeout <= 0 || c.Timeout > 170*time.Second {
			t.Fatal("report escaped canonical bounded read", c.Args, c.Timeout)
		}
		return recoveryTestObject(recoveryObject{"status": "observed", "saved_to_sqlite": true, "live_effect": "none"}), nil
	})
	_, err := f.c.Execute(context.Background(), []string{"timeline", "2026-10-13/report"})
	if err != nil || calls != 1 {
		t.Fatal(err, calls)
	}
}
