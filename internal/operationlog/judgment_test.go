package operationlog

import (
	"strings"
	"testing"
	"time"
)

func TestStrategyJudgmentEventCarriesOnlyFixedTokens(t *testing.T) {
	at := time.Date(2026, 11, 10, 8, 16, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	base := StrategyJudgment{TradingDate: "2026-11-10", StrategyID: "tmf-three-down-days-long", StrategyVersion: "0.1.0", Lane: "day", Phase: "entry", Source: "host_work", RawSignal: "long", EffectiveSignal: "long", Entered: true, Reason: "entry_filled", SignalID: "sig-abc", ArtifactSHA256: strings.Repeat("a", 64)}
	event, err := base.Event(at)
	if err != nil || event.Stage != StrategyJudgmentStage || event.Status != "succeeded" || event.CycleID != "agent-paper-20261110" || event.Component != "decision" || event.EventID == "" {
		t.Fatalf("event=%+v err=%v", event, err)
	}
	if event.Details["entered"] != true || event.Details["reason"] != "entry_filled" || event.Details["artifact_sha256"] != strings.Repeat("a", 64) || event.Details["lane"] != "day" || event.Details["phase"] != "entry" {
		t.Fatalf("details=%v", event.Details)
	}
	flat := base
	flat.RawSignal, flat.EffectiveSignal, flat.Entered, flat.Reason, flat.SignalID, flat.ArtifactSHA256 = "", "", false, "not_evaluated", "", ""
	flat.Source, flat.FallbackReason, flat.CycleID, flat.Phase = "fallback", "selection_rejected", "custom-cycle", "premarket"
	event, err = flat.Event(at)
	if err != nil || event.CycleID != "custom-cycle" || event.Details["fallback_reason"] != "selection_rejected" {
		t.Fatalf("fallback event=%+v err=%v", event, err)
	}
	for _, key := range []string{"raw_signal", "effective_signal", "signal_id", "artifact_sha256"} {
		if _, present := event.Details[key]; present {
			t.Fatalf("%s must be absent when unknown", key)
		}
	}
	for name, mutate := range map[string]func(*StrategyJudgment){
		"date":         func(j *StrategyJudgment) { j.TradingDate = "2026-13-10" },
		"strategy":     func(j *StrategyJudgment) { j.StrategyID = "Has Space" },
		"lane":         func(j *StrategyJudgment) { j.Lane = "night" },
		"phase":        func(j *StrategyJudgment) { j.Phase = "intraday" },
		"source":       func(j *StrategyJudgment) { j.Source = "chat" },
		"signal":       func(j *StrategyJudgment) { j.RawSignal = "buy" },
		"reason":       func(j *StrategyJudgment) { j.Reason = "PRIVATE reason" },
		"sha":          func(j *StrategyJudgment) { j.ArtifactSHA256 = "abc" },
		"entered":      func(j *StrategyJudgment) { j.EffectiveSignal = "flat" },
		"signal_id":    func(j *StrategyJudgment) { j.SignalID = "/tmp/x" },
		"fallback":     func(j *StrategyJudgment) { j.FallbackReason = "why not" },
		"empty_reason": func(j *StrategyJudgment) { j.Reason = "" },
	} {
		bad := base
		mutate(&bad)
		if _, err := bad.Event(at); err == nil {
			t.Fatalf("%s accepted", name)
		}
	}
}
