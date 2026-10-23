package papercontrol

import "strings"

func validRehearsalResult(action string, v recoveryObject) bool {
	if v["live_effect"] != "none" {
		return false
	}
	switch action {
	case "rehearse-batch":
		if v["status"] != "passed" || v["scope"] != "same_runtime_validation" || v["transaction_authority"] != false || v["paper_changed"] != false || v["full_cycle_completed"] != false {
			return false
		}
		groups := recoveryMap(v["groups"])
		if len(groups) != 5 {
			return false
		}
		for _, key := range []string{"native", "broker_snapshot", "binding", "premarket_input", "intraday_input"} {
			if recoveryMap(groups[key])["status"] != "passed" {
				return false
			}
		}
		return true
	case "rehearse-night":
		n, ok := recoveryInt(v["orders_submitted"])
		return v["status"] == "night_input_rehearsal_passed" && ok && n == 0 && v["canonical_decision_changed"] == false && v["simulation"] == true
	case "rehearse-portfolio":
		return v["status"] == "prepared_no_submit" && v["broker_order_created"] == false && v["transaction_authority"] == false && v["simulation"] == true && recoveryFlat(v) == nil
	}
	return false
}

// Only the fixed public classifications cross the failed-capability boundary.
// A native test failure or model stderr must never become an operator payload.
func rehearsalGroups(groups recoveryObject) map[string]any {
	out := map[string]any{}
	stages := strings.Fields("setup model acceptance_runtime capture acceptance_configuration acceptance_database acceptance_market_roots acceptance_receipt acceptance_roster acceptance_setup cleanup market_archive market_roots market_sync regime_shadow worker capture.configuration capture.calendar capture.context capture.premarket_load capture.premarket_validate capture.premarket_select_context capture.broker_context capture.broker_snapshot capture.market_evidence capture.strategy_binding capture.intraday_quote capture.premarket_binding capture.validation capture.write")
	codes := strings.Fields("decision_context_mismatch decision_release_mismatch decision_strategy_mismatch decision_input_mismatch decision_signal_mismatch decision_gap_mismatch decision_gap_missing decision_stop_mismatch decision_stop_exceeds_limit strategy_definition_drift strategy_state_drift decision_hard_limits_invalid decision_stale_or_future intraday_input_binding_invalid intraday_quote_identity_invalid intraday_quote_stale_or_future intraday_quote_prices_invalid market_evidence_drift candidate_availability_invalid selector_regime_mismatch market_input_invalid premarket_binding_invalid invalid_decision sqlite_read_failed container_failed rehearsal_step_failed")
	reasons := strings.Fields("native_batch_failed read_only_snapshot_failed runtime_binding_changed input_setup_failed active_context_missing input_rehearsal_failed premarket_rehearsal_failed")
	for _, key := range []string{"native", "broker_snapshot", "binding", "premarket_input", "intraday_input"} {
		v := recoveryMap(groups[key])
		if len(v) == 0 {
			continue
		}
		row := map[string]any{"status": "UNKNOWN"}
		for field, allowed := range map[string][]string{"status": {"passed", "failed", "not_run", "UNKNOWN"}, "model_service": {"observed", "unavailable_fallback_used", "not_observed"}, "failure_stage": stages, "error_code": codes, "reason": reasons} {
			if value := recoveryString(v, field); recoveryHas(allowed, value) {
				row[field] = value
			}
		}
		out[key] = row
	}
	return out
}
