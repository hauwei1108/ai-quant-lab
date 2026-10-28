package opsruntime

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func suspensionFixture(day string) StrategySuspension {
	return StrategySuspension{StrategyID: "bank", StrategyVersion: "0.1.0", TradingDate: day, Rule: "max_drawdown", Reason: "max_drawdown_exceeded", ObservedValue: 1500, Threshold: 1400, BaselineValue: 700, PolicyPath: "rules/strategy-suspension-tmf-day-1.0.0.yaml", PolicySHA256: testSHA256, LedgerSHA256: testSHA256, LedgerDays: 4}
}

func TestStrategyLedgerPrefersActualOnEnteredDaysAndSkipsUnobserved(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	decision, accepted := dailyAcceptedFixture(t, now)
	if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, accepted, now); err != nil {
		t.Fatal(err)
	}
	day := decision.TradingDate
	shadow, actual := -120.0, -400.0
	selected := shadowRecordFixture(day, "bank", &shadow)
	selected.Selected, selected.Actual = true, &StrategyShadowActual{Action: string(agentpaper.ActionEnter), Side: "Buy", RealizedNetPNLTWD: &actual}
	if _, _, err := store.RecordStrategyShadow(ctx, selected, now); err != nil {
		t.Fatal(err)
	}
	// A selected cash day carries no realized result; the shadow fill counts.
	for i, value := range []float64{300, -50, -80} {
		later := now.AddDate(0, 0, i+1)
		laterDecision, laterAccepted := dailyAcceptedFixture(t, later)
		if _, err := store.AcceptDailyDecision(ctx, "daily-release", laterDecision, laterAccepted, later); err != nil {
			t.Fatal(err)
		}
		net := value
		record := shadowRecordFixture(laterDecision.TradingDate, "bank", &net)
		if i == 1 {
			record.Selected, record.Actual = true, &StrategyShadowActual{Action: string(agentpaper.ActionCash)}
		}
		if _, _, err := store.RecordStrategyShadow(ctx, record, later); err != nil {
			t.Fatal(err)
		}
		other := shadowRecordFixture(laterDecision.TradingDate, "sector", nil)
		if _, _, err := store.RecordStrategyShadow(ctx, other, later); err != nil {
			t.Fatal(err)
		}
	}
	through := now.AddDate(0, 0, 3).Format(time.DateOnly)
	ledger, err := store.StrategyLedger(ctx, "bank", "0.1.0", "", through)
	if err != nil {
		t.Fatal(err)
	}
	// -400 (actual), +300, -50, -80 → net -230, peak -100 after +300, drawdown 400+... peak is -100, trough -230 → 130; initial drawdown from 0 to -400 = 400.
	if ledger.Days != 4 || ledger.ActualDays != 1 || ledger.Entries[0].Source != "actual" || ledger.Entries[0].NetPNLTWD != -400 || ledger.NetPNLTWD != -230 || ledger.MaxDrawdownTWD != 400 || ledger.ConsecutiveLosses != 2 || ledger.LongestLosingStreak != 2 || !sha256Pattern.MatchString(ledger.LedgerSHA256) {
		t.Fatalf("ledger: %+v", ledger)
	}
	since, err := store.StrategyLedger(ctx, "bank", "0.1.0", day, through)
	if err != nil || since.Days != 3 || since.NetPNLTWD != 170 || since.MaxDrawdownTWD != 130 {
		t.Fatalf("ledger since exclusive: %+v err=%v", since, err)
	}
	if empty, err := store.StrategyLedger(ctx, "sector", "0.1.0", "", through); err != nil || empty.Days != 0 || empty.ConsecutiveLosses != 0 {
		t.Fatalf("unobserved days were invented: %+v err=%v", empty, err)
	}
	if _, err := store.StrategyLedger(ctx, "bank", "0.1.0", "", "2026-13-01"); err == nil {
		t.Fatal("invalid through date accepted")
	}
}

func TestStrategySuspensionIsRecordedOnceResumedByOwnerAndReadBack(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	decision, accepted := dailyAcceptedFixture(t, now)
	if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, accepted, now); err != nil {
		t.Fatal(err)
	}
	day := decision.TradingDate
	if _, _, err := store.RecordStrategySuspension(ctx, suspensionFixture("2026-09-11"), now); err == nil {
		t.Fatal("suspension without an accepted decision was recorded")
	}
	stored, replayed, err := store.RecordStrategySuspension(ctx, suspensionFixture(day), now)
	if err != nil || replayed || stored.Revision != 1 || stored.Status != StrategySuspended || stored.ReleaseID != "daily-release" || stored.SelectorEffect != "roster_ineligible" || stored.PaperEffect != "none" {
		t.Fatalf("first suspension: %+v replayed=%v err=%v", stored, replayed, err)
	}
	again := suspensionFixture(day)
	again.ObservedValue = 9999
	if second, replayed, err := store.RecordStrategySuspension(ctx, again, now.Add(time.Hour)); err != nil || !replayed || second.ObservedValue != 1500 {
		t.Fatalf("active suspension was duplicated: %+v replayed=%v err=%v", second, replayed, err)
	}
	if active, found, err := store.ActiveStrategySuspension(ctx, "bank", "0.1.0"); err != nil || !found || active.Revision != 1 {
		t.Fatalf("active suspension lookup: %+v %v %v", active, found, err)
	}
	if _, found, err := store.ActiveStrategySuspension(ctx, "sector", "0.1.0"); err != nil || found {
		t.Fatalf("unrelated strategy reported suspended: %v %v", found, err)
	}
	if _, err := store.ResumeStrategySuspension(ctx, "bank", "0.1.0", "2026-09-09", now); err == nil {
		t.Fatal("resume before the suspension day was accepted")
	}
	if _, err := store.ResumeStrategySuspension(ctx, "sector", "0.1.0", day, now); err == nil {
		t.Fatal("resume of a strategy that is not suspended was accepted")
	}
	resumed, err := store.ResumeStrategySuspension(ctx, "bank", "0.1.0", "2026-09-14", now.Add(2*time.Hour))
	if err != nil || resumed.Status != StrategyResumed || resumed.Revision != 2 || resumed.ResumedBy != "owner" || resumed.LedgerSince != "2026-09-14" || resumed.SelectorEffect != "none" {
		t.Fatalf("resume: %+v err=%v", resumed, err)
	}
	if _, found, err := store.ActiveStrategySuspension(ctx, "bank", "0.1.0"); err != nil || found {
		t.Fatalf("resumed strategy still active: %v %v", found, err)
	}
	if _, err = store.ResumeStrategySuspension(ctx, "bank", "0.1.0", "2026-09-14", now); err == nil {
		t.Fatal("double resume accepted")
	}
	third, replayed, err := store.RecordStrategySuspension(ctx, suspensionFixture(day), now.Add(3*time.Hour))
	if err != nil || replayed || third.Revision != 3 {
		t.Fatalf("re-suspension after resume: %+v replayed=%v err=%v", third, replayed, err)
	}
	all, err := store.StrategySuspensions(ctx)
	if err != nil || len(all) != 1 || all[0].Revision != 3 || all[0].Status != StrategySuspended {
		t.Fatalf("suspension list: %+v err=%v", all, err)
	}
	for name, broken := range map[string]func(*StrategySuspension){
		"below threshold": func(v *StrategySuspension) { v.ObservedValue = 1 },
		"unknown rule":    func(v *StrategySuspension) { v.Rule = "sharpe" },
		"no ledger":       func(v *StrategySuspension) { v.LedgerDays = 0 },
		"bad policy sha":  func(v *StrategySuspension) { v.PolicySHA256 = "abc" },
	} {
		value := suspensionFixture(day)
		value.StrategyID = "lending"
		broken(&value)
		if _, _, err := store.RecordStrategySuspension(ctx, value, now); err == nil {
			t.Fatalf("%s was accepted", name)
		}
	}
	var count int
	if err = store.db.QueryRow(`SELECT count(*) FROM runtime_events WHERE event_type=?`, strategySuspensionEvent).Scan(&count); err != nil || count != 3 {
		t.Fatalf("suspension event count=%d err=%v", count, err)
	}
	var raw string
	if err = store.db.QueryRow(`SELECT payload_json FROM runtime_events WHERE event_type=? ORDER BY event_sequence LIMIT 1`, strategySuspensionEvent).Scan(&raw); err != nil || !strings.Contains(raw, `"paper_effect":"none"`) || !json.Valid([]byte(raw)) {
		t.Fatalf("stored payload: %s err=%v", raw, err)
	}
}

func TestAutoSuspendedStrategyFailsEligibilityUntilResumed(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	decision, accepted := dailyAcceptedFixture(t, now)
	if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, accepted, now); err != nil {
		t.Fatal(err)
	}
	profile := agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: "bank", Version: "0.1.0", Stage: "provisional_paper"}}
	before := store.VerifyDailyStrategyEligibility(ctx, t.TempDir(), profile, "2026-09-11")
	if !errors.Is(before, ErrPaperObservationRequired) {
		t.Fatalf("baseline eligibility: %v", before)
	}
	if _, _, err := store.RecordStrategySuspension(ctx, suspensionFixture(decision.TradingDate), now); err != nil {
		t.Fatal(err)
	}
	if err := store.VerifyDailyStrategyEligibility(ctx, t.TempDir(), profile, "2026-09-11"); !errors.Is(err, ErrStrategySuspended) {
		t.Fatalf("suspended strategy passed eligibility: %v", err)
	}
	if _, err := store.ResumeStrategySuspension(ctx, "bank", "0.1.0", "2026-09-11", now); err != nil {
		t.Fatal(err)
	}
	if err := store.VerifyDailyStrategyEligibility(ctx, t.TempDir(), profile, "2026-09-12"); !errors.Is(err, ErrPaperObservationRequired) {
		t.Fatalf("resumed strategy still blocked: %v", err)
	}
}
