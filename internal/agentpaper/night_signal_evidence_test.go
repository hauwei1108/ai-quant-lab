package agentpaper

import (
	"bytes"
	"encoding/json"
	"strings"
	"testing"
)

func nightEvidenceFixture(t *testing.T, reason string) ([]byte, NightSignalBinding) {
	t.Helper()
	value := map[string]any{"schema_version": "1", "tool": "backtest", "command": "signal", "status": "ok", "error": nil, "private_unknown": "PRIVATE_SECRET_SENTINEL", "data": map[string]any{"engine_id": "tx-day-price-shock-night-reversal", "strategy_id": "night", "strategy_version": "1", "data_product": "TMF", "portfolio_decision": false, "risk_approved": false, "execution_authorized": false, "lifecycle_effect": "none", "signal": map[string]any{"as_of": "2026-10-16", "raw_signal": "flat", "decision_reason": reason, "effective_session": "next_exchange_trading_date_night_session_1500_to_0500", "execution_contract_rule": "same_explicit_near_contract_if_still_near_and_expiry_safe", "future_execution_prices_read": false, "regime_direction_evidence": "Bull", "signal_contract_eligible": true, "ohlc_complete": true, "reference_ready": true, "shock_triggered": false, "true_range_filter_passed": true, "regime_applicable_evidence": true, "unknown_data": "PRIVATE_SECRET_SENTINEL"}}}
	signal := value["data"].(map[string]any)["signal"].(map[string]any)
	if reason == "signal_ohlc_incomplete_cash" {
		signal["ohlc_complete"] = false
	}
	if reason == "reference_warmup_cash" {
		signal["reference_ready"] = false
	}
	raw, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	return append(raw, '\n'), NightSignalBinding{StrategyID: "night", StrategyVersion: "1", SignalDate: "2026-10-16"}
}

func TestNightSignalEvidencePreservesBytesAndProjectsOnlyKnownFacts(t *testing.T) {
	for reason, category := range map[string]string{"shock_below_threshold_cash": "normal_cash", "signal_ohlc_incomplete_cash": "data_insufficient_cash", "reference_warmup_cash": "data_insufficient_cash", "PRIVATE_SECRET_SENTINEL": "unknown"} {
		t.Run(reason, func(t *testing.T) {
			raw, binding := nightEvidenceFixture(t, reason)
			value, err := NewNightSignalEvidence(raw, binding)
			if err != nil {
				t.Fatal(err)
			}
			if !bytes.Equal(value.EnvelopeBytes, raw) {
				t.Fatal("original envelope changed")
			}
			observation, err := value.Observation(binding)
			if err != nil || observation.Category != category {
				t.Fatalf("%+v %v", observation, err)
			}
			public, _ := json.Marshal(observation)
			if strings.Contains(string(public), "PRIVATE_SECRET_SENTINEL") || strings.Contains(string(public), "envelope_bytes") || observation.TransactionAuthority || observation.LiveEffect != "none" {
				t.Fatal("unsafe public projection", string(public))
			}
			raw[0] = ' '
			if value.EnvelopeBytes[0] != '{' {
				t.Fatal("evidence aliases producer buffer")
			}
		})
	}
}

func TestNightSignalEvidenceRejectsDriftAndAuthority(t *testing.T) {
	raw, binding := nightEvidenceFixture(t, "shock_below_threshold_cash")
	value, err := NewNightSignalEvidence(raw, binding)
	if err != nil {
		t.Fatal(err)
	}
	for name, mutate := range map[string]func(*NightSignalEvidence, *NightSignalBinding){
		"bytes":    func(v *NightSignalEvidence, _ *NightSignalBinding) { v.EnvelopeBytes = append(v.EnvelopeBytes, ' ') },
		"hash":     func(v *NightSignalEvidence, _ *NightSignalBinding) { v.EnvelopeSHA256 = strings.Repeat("a", 64) },
		"strategy": func(_ *NightSignalEvidence, b *NightSignalBinding) { b.StrategyID = "other" },
		"date":     func(_ *NightSignalEvidence, b *NightSignalBinding) { b.SignalDate = "2026-10-19" },
	} {
		t.Run(name, func(t *testing.T) {
			v, b := value, binding
			mutate(&v, &b)
			if v.Validate(b) == nil {
				t.Fatal("invalid binding accepted")
			}
		})
	}
	for name, modify := range map[string]func(map[string]any){
		"risk":              func(d map[string]any) { d["risk_approved"] = true },
		"missing_authority": func(d map[string]any) { delete(d, "execution_authorized") },
		"future":            func(d map[string]any) { d["signal"].(map[string]any)["future_execution_prices_read"] = true },
		"contradiction":     func(d map[string]any) { d["signal"].(map[string]any)["raw_signal"] = "long" },
	} {
		t.Run(name, func(t *testing.T) {
			var data map[string]any
			_ = json.Unmarshal(raw, &data)
			modify(data["data"].(map[string]any))
			changed, _ := json.Marshal(data)
			if _, err := NewNightSignalEvidence(changed, binding); err == nil {
				t.Fatal("invalid authority/action accepted")
			}
		})
	}
}

func TestNightSignalEvidenceDistinguishesUnknownRegimeAndReasonPrecedence(t *testing.T) {
	for name, tc := range map[string]struct {
		reason   string
		mutate   func(map[string]any)
		category string
		valid    bool
	}{
		"uncertain_regime": {"regime_cash", func(s map[string]any) {
			s["regime_direction_evidence"] = "uncertain"
			s["regime_applicable_evidence"] = false
		}, "data_insufficient_cash", true},
		"generic_cash":                {"cash", func(map[string]any) {}, "unknown", true},
		"cross_session_reason":        {"next_calendar_day_non_trading_cash", func(map[string]any) {}, "", false},
		"ohlc_before_shock":           {"shock_below_threshold_cash", func(s map[string]any) { s["ohlc_complete"] = false }, "", false},
		"reference_before_shock":      {"shock_below_threshold_cash", func(s map[string]any) { s["reference_ready"] = false }, "", false},
		"shock_before_range":          {"true_range_filter_cash", func(s map[string]any) { s["true_range_filter_passed"] = false }, "", false},
		"regime_reason_contradiction": {"regime_cash", func(map[string]any) {}, "", false},
		"legacy_missing_ohlc":         {"signal_ohlc_incomplete_cash", func(s map[string]any) { delete(s, "ohlc_complete") }, "data_insufficient_cash", true},
	} {
		t.Run(name, func(t *testing.T) {
			raw, binding := nightEvidenceFixture(t, tc.reason)
			var value map[string]any
			_ = json.Unmarshal(raw, &value)
			tc.mutate(value["data"].(map[string]any)["signal"].(map[string]any))
			raw, _ = json.Marshal(value)
			e, err := NewNightSignalEvidence(raw, binding)
			if (err == nil) != tc.valid {
				t.Fatalf("valid=%t err=%v", tc.valid, err)
			}
			if tc.valid {
				observed, err := e.Observation(binding)
				if err != nil || observed.Category != tc.category {
					t.Fatalf("%+v %v", observed, err)
				}
				if name == "uncertain_regime" && (observed.RegimeDirection != "uncertain" || observed.DecisionReason != "regime_cash") {
					t.Fatal("uncertain input lost")
				}
				if name == "generic_cash" && observed.DecisionReason != "unknown_reason" {
					t.Fatal("generic cash invented a cause")
				}
			}
		})
	}
}
