package opsruntime

import (
	"context"
	"encoding/json"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func shadowRecordFixture(day, id string, net *float64) StrategyShadowRecord {
	entry, exit := 24000.0, 24010.0
	record := StrategyShadowRecord{SchemaVersion: 1, TradingDate: day, StrategyID: id, StrategyVersion: "0.1.0", Session: "day", CandidateEligible: true, Regime: StrategyShadowRegime{Status: "observed", Source: "regime_shadow_stored", SpecSHA256: testSHA256, Direction: "Sideway", Volatility: "Normal", EvidenceSHA256: testSHA256}, Signal: StrategyShadowSignal{Status: "observed", SignalID: "sig-01234567890123456789", ArtifactSHA256: testSHA256, Raw: "long", Effective: "long", DecisionReason: "rule"}, Fill: StrategyShadowFill{Status: "no_entry", Reason: "signal_not_triggered"}, SelectorEffect: "none", PaperEffect: "none", RiskEffect: "none", BrokerEffect: "none", LiveEffect: "none"}
	if net != nil {
		record.Fill = StrategyShadowFill{Status: "filled", FillProgram: "day_flat_fixed_stop_fill", Direction: "long", EntryPrice: &entry, ExitPrice: &exit, NetPNLTWD: net}
	}
	return record
}

func TestStrategyShadowBindsAcceptedDayRevisesOnChangeAndReplaysIdentical(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	decision, accepted := dailyAcceptedFixture(t, now)
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: decision.TradingDate, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "safe cash", InputSHA256: testSHA256}
	accepted.ProposalBytes, _ = json.Marshal(proposal)
	if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, accepted, now); err != nil {
		t.Fatal(err)
	}
	day := decision.TradingDate
	first := shadowRecordFixture(day, "bank", nil)
	first.Fill = StrategyShadowFill{Status: "not_observed", Reason: "session_evidence_unavailable", Direction: "long"}
	stored, replayed, err := store.RecordStrategyShadow(ctx, first, now)
	if err != nil || replayed || stored.Revision != 1 || stored.ReleaseID != "daily-release" {
		t.Fatalf("first record: %+v replayed=%v err=%v", stored, replayed, err)
	}
	if _, replayed, err = store.RecordStrategyShadow(ctx, first, now.Add(1)); err != nil || !replayed {
		t.Fatalf("identical recomputation was not a replay: replayed=%v err=%v", replayed, err)
	}
	net := -120.0
	completed := shadowRecordFixture(day, "bank", &net)
	stored, replayed, err = store.RecordStrategyShadow(ctx, completed, now.Add(2))
	if err != nil || replayed || stored.Revision != 2 {
		t.Fatalf("later evidence did not become revision 2: %+v replayed=%v err=%v", stored, replayed, err)
	}
	records, err := store.StrategyShadows(ctx, day)
	if err != nil || len(records) != 1 || records[0].Revision != 2 || records[0].Fill.Status != "filled" || *records[0].Fill.NetPNLTWD != net {
		t.Fatalf("latest shadow read: %+v err=%v", records, err)
	}
	for name, broken := range map[string]func(*StrategyShadowRecord){
		"wrong day":        func(r *StrategyShadowRecord) { r.TradingDate = "2026-09-11" },
		"paper effect":     func(r *StrategyShadowRecord) { r.PaperEffect = "entered" },
		"filled no price":  func(r *StrategyShadowRecord) { r.Fill = StrategyShadowFill{Status: "filled"} },
		"unknown fill":     func(r *StrategyShadowRecord) { r.Fill.Status = "executed" },
		"unobserved blank": func(r *StrategyShadowRecord) { r.Signal = StrategyShadowSignal{Status: "not_observed"} },
	} {
		record := shadowRecordFixture(day, "bank", &net)
		broken(&record)
		if _, _, err := store.RecordStrategyShadow(ctx, record, now); err == nil {
			t.Fatalf("%s was accepted", name)
		}
	}
	var count int
	if err = store.db.QueryRow(`SELECT count(*) FROM runtime_events WHERE event_type=?`, strategyShadowEvent).Scan(&count); err != nil || count != 2 {
		t.Fatalf("shadow event count=%d err=%v", count, err)
	}
	if _, err = store.db.Exec(`UPDATE releases SET state='frozen' WHERE release_id='daily-release'`); err != nil {
		t.Fatal(err)
	}
	net = -200
	superseded := shadowRecordFixture(day, "bank", &net)
	stored, replayed, err = store.RecordStrategyShadow(ctx, superseded, now.Add(3))
	if err != nil || replayed || stored.Revision != 3 || stored.ReleaseID != "daily-release" {
		t.Fatalf("frozen release blocked the finished day's shadow: %+v replayed=%v err=%v", stored, replayed, err)
	}
	if _, err = store.db.Exec(`UPDATE releases SET state='draft' WHERE release_id='daily-release'`); err != nil {
		t.Fatal(err)
	}
	if _, _, err = store.RecordStrategyShadow(ctx, shadowRecordFixture(day, "bank", nil), now.Add(4)); err == nil {
		t.Fatal("draft release accepted a shadow record")
	}
}

func TestStrategyShadowSummaryAccumulatesPerStrategyWithoutInventingMissingDays(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	nets := map[string][]*float64{"2026-09-10": {ptr(300), nil}, "2026-09-11": {ptr(-500), nil}, "2026-09-14": {ptr(-200), ptr(100)}}
	for _, day := range []string{"2026-09-10", "2026-09-11", "2026-09-14"} {
		decision, accepted := dailyAcceptedFixture(t, now)
		decision.TradingDate, decision.CycleID = day, "agent-paper-"+day[:4]+day[5:7]+day[8:10]
		proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "safe cash", InputSHA256: testSHA256}
		accepted.ProposalBytes, _ = json.Marshal(proposal)
		accepted.DecisionBytes, _ = json.Marshal(decision)
		input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: day, Phase: agentpaper.PhasePremarket, OperationalReleaseID: "daily-release"}
		accepted.InputBytes, _ = json.Marshal(input)
		if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, accepted, now); err != nil {
			t.Fatal(day, err)
		}
		for index, id := range []string{"bank", "sector"} {
			record := shadowRecordFixture(day, id, nets[day][index])
			if id == "sector" && day == "2026-09-11" {
				record.Signal = StrategyShadowSignal{Status: "not_observed", Reason: "evaluation_failed"}
				record.Fill = StrategyShadowFill{Status: "not_observed", Reason: "signal_unavailable"}
			}
			if _, _, err := store.RecordStrategyShadow(ctx, record, now); err != nil {
				t.Fatal(day, id, err)
			}
		}
	}
	summary, err := store.StrategyShadowSummary(ctx, "2026-09-14")
	if err != nil || len(summary) != 2 {
		t.Fatalf("summary: %+v err=%v", summary, err)
	}
	bank, sector := summary[0], summary[1]
	if bank.StrategyID != "bank" || bank.RecordedDays != 3 || bank.FilledDays != 3 || bank.WinningDays != 1 || bank.NetPNLTWD != -400 || bank.MaxDrawdownTWD != 700 || bank.ConsecutiveLosses != 2 || bank.WinRate == nil || *bank.WinRate < 0.33 || *bank.WinRate > 0.34 {
		t.Fatalf("bank summary: %+v", bank)
	}
	if sector.StrategyID != "sector" || sector.RecordedDays != 3 || sector.FilledDays != 1 || sector.NoEntryDays != 1 || sector.UnobservedDays != 1 || sector.NetPNLTWD != 100 || sector.MaxDrawdownTWD != 0 {
		t.Fatalf("sector summary: %+v", sector)
	}
	earlier, err := store.StrategyShadowSummary(ctx, "2026-09-11")
	if err != nil || earlier[0].RecordedDays != 2 || earlier[0].NetPNLTWD != -200 {
		t.Fatalf("summary through an earlier day leaked later days: %+v err=%v", earlier, err)
	}
}

func ptr(value float64) *float64 { return &value }
