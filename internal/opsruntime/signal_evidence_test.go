package opsruntime

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"testing"
)

func TestDailyCashSignalEvidenceSurvivesCanonicalRoundTrip(t *testing.T) {
	store, now := dailyStoreFixture(t)
	decision, value := dailyAcceptedFixture(t, now)
	artifact := []byte(`{"schema_version":"1","signal_id":"sig-01234567890123456789","strategy_id":"daily-a","strategy_version":"1.0.0","purpose":"paper","as_of":"2026-09-10","data_product":"TMF","raw_signal":"flat","effective_signal":"flat","signal_detail":{"as_of":"2026-09-10","raw_signal":"flat","decision_reason":"foreign_signal_not_confirmed"},"regime_gate":{"passed":true,"reason":"matched"},"portfolio_eligible":true,"portfolio_decision":false,"risk_approved":false,"execution_authorized":false,"lifecycle_effect":"none"}`)
	digest := sha256.Sum256(artifact)
	proposal := []byte(`{"daily_proposal_schema_version":1,"trading_date":"2026-09-10","phase":"premarket","action":"select","strategy_id":"daily-a","strategy_version":"1.0.0"}`)
	raw, _ := json.Marshal(map[string]any{"decision_bytes": value.DecisionBytes, "input_bytes": value.InputBytes, "proposal_bytes": proposal, "signal_evaluation": map[string]any{"status": "observed", "artifact_bytes": artifact, "artifact_sha256": hex.EncodeToString(digest[:])}})
	if err := json.Unmarshal(raw, &value); err != nil {
		t.Fatal(err)
	}
	if _, err := store.AcceptDailyDecision(context.Background(), "daily-release", decision, value, now); err != nil {
		t.Fatal(err)
	}
	read, found, err := store.AcceptedDailyDecision(context.Background(), decision.TradingDate, decision.Phase)
	if err != nil || !found {
		t.Fatalf("missing decision: %v", err)
	}
	encoded, _ := json.Marshal(read)
	var restored map[string]json.RawMessage
	_ = json.Unmarshal(encoded, &restored)
	if len(restored["signal_evaluation"]) == 0 {
		t.Fatal("cash lost its signal artifact and exact non-entry reason in the canonical journal")
	}
}
