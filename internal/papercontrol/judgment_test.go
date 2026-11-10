package papercontrol

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

// judgmentOf finds the recorded judgment of one strategy, or fails.
func judgmentOf(t *testing.T, recorded []map[string]string, strategyID string) map[string]string {
	t.Helper()
	for _, item := range recorded {
		if item["strategy-id"] == strategyID {
			return item
		}
	}
	t.Fatalf("no judgment for %s in %v", strategyID, recorded)
	return nil
}

// After the month-end tick every strategy that had its entry minute has
// exactly one judgment in the Runtime's Operation Log: E1 entered, T1 and B1
// stayed flat with their own cash reason, and the day lane's accepted leg has
// its entry row. All are written after the last work, never before an open.
func TestMultiDayWorksRecordOneJudgmentPerStrategy(t *testing.T) {
	p := newMonthEndFixture(t)
	var order []string
	inner := p.f.override
	p.f.override = func(command Command) (CommandResult, bool) {
		if action := decisionCommand(command.Args, "paper-portfolio"); action == "open" || action == "open-daily" {
			order = append(order, action)
		}
		if decisionCommand(command.Args, "paper-day") == "record-judgment" {
			order = append(order, "record")
		}
		return inner(command)
	}
	if _, err := p.tick(); err != nil {
		t.Fatal(err)
	}
	if len(p.f.judgments) != 4 || strings.Join(order, ",") != "open,open-daily,record,record,record,record" {
		t.Fatalf("judgments=%v order=%v", p.f.judgments, order)
	}
	day := judgmentOf(t, p.f.judgments, "day")
	if day["entered"] != "true" || day["reason"] != "entry_filled" || day["raw-signal"] != "long" || day["lane"] != "day" || day["strategy-version"] != "0.1.0" {
		t.Fatalf("day leg judgment=%v", day)
	}
	e1 := judgmentOf(t, p.f.judgments, "tmf-turn-of-month-long")
	if e1["entered"] != "true" || e1["reason"] != "entry_filled" || e1["raw-signal"] != "long" || e1["effective-signal"] != "long" || e1["lane"] != "multi_day" || e1["trading-date"] != "2026-11-30" || e1["strategy-version"] != "0.1.0" || e1["operation-log-db"] != "/var/lib/aiql/operation-log.sqlite3" || e1["environment"] != "paper" {
		t.Fatalf("E1 judgment=%v", e1)
	}
	for _, id := range []string{"tmf-channel-breakout-long", "tmf-basis-deviation-long"} {
		j := judgmentOf(t, p.f.judgments, id)
		if j["entered"] != "false" || j["lane"] != "multi_day" || !publicCodePattern.MatchString(j["reason"]) || j["reason"] == "entry_filled" {
			t.Fatalf("%s judgment=%v", id, j)
		}
	}
}

func TestMultiDayCashAndUnknownTerminalsAreRecordedAsSuch(t *testing.T) {
	p := newMonthEndFixture(t)
	p.answer = map[string]any{"status": "cash", "reason": "expiry_too_close", "strategy_id": "tmf-turn-of-month-long", "strategy_version": "0.1.0", "trading_date": "2026-11-30", "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	if _, err := p.tick(); err != nil {
		t.Fatal(err)
	}
	e1 := judgmentOf(t, p.f.judgments, "tmf-turn-of-month-long")
	if e1["entered"] != "false" || e1["reason"] != "expiry_too_close" || e1["raw-signal"] != "" {
		t.Fatalf("cash judgment=%v", e1)
	}
	// A tick that ends in an unknown order terminal never execs into the
	// container again (the failure flatten starts next): the judgment is kept
	// as a Host control event instead, still never read as an entry.
	p = newMonthEndFixture(t)
	p.openFailure = true
	if _, err := p.tick(); err == nil {
		t.Fatal("unknown terminal must fail the tick")
	}
	if len(p.f.judgments) != 0 {
		t.Fatalf("failed tick recorded through the container: %v", p.f.judgments)
	}
	kept := judgmentControlEvents(t, p.c.cfg, p.f.now)
	if len(kept) != 1 || kept[0]["strategy_id"] != "tmf-turn-of-month-long" || kept[0]["reason"] != "entry_terminal_unknown" || kept[0]["entered"] != false || kept[0]["cause"] != "tick_failed" || kept[0]["raw_signal"] != "long" {
		t.Fatalf("control judgments=%v", kept)
	}
	// A readiness failure leaves a row with an unknown version, not no row.
	p = newMonthEndFixture(t)
	p.signalFailure = true
	if _, err := p.tick(); err != nil {
		t.Fatal(err)
	}
	e1 = judgmentOf(t, p.f.judgments, "tmf-turn-of-month-long")
	if e1["strategy-version"] != judgmentVersionUnset || e1["reason"] != "portfolio_runtime_failed" || e1["entered"] != "false" {
		t.Fatalf("ready-failure judgment=%v", e1)
	}
}

// judgmentControlEvents returns the details of the day's unrecorded-judgment
// control events.
func judgmentControlEvents(t *testing.T, cfg Config, now time.Time) []map[string]any {
	t.Helper()
	out := []map[string]any{}
	for _, failure := range controlFailuresToday(cfg, now) {
		if failure["stage"] == judgmentControlStage && failure["error_code"] == judgmentUnrecorded {
			out = append(out, recoveryMap(failure["details"]))
		}
	}
	return out
}

// A failed recording is a control event, never a changed step, and the
// Runtime's stderr never leaves.
func TestJudgmentRecordingFailureNeverChangesTheStep(t *testing.T) {
	p := newMonthEndFixture(t)
	inner := p.f.override
	p.f.override = func(command Command) (CommandResult, bool) {
		if decisionCommand(command.Args, "paper-day") == "record-judgment" {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		return inner(command)
	}
	out, err := p.tick()
	if err != nil || len(out.Steps) != 4 || out.Steps[0].Status != "filled" || out.Steps[3].Status != "opened" {
		t.Fatalf("out=%+v err=%v", out, err)
	}
	kept := judgmentControlEvents(t, p.c.cfg, p.f.now)
	if len(kept) != 4 || kept[0]["cause"] != "record_failed" {
		t.Fatalf("control judgments=%v", kept)
	}
}

func TestOpeningWeaknessRecordsItsJudgment(t *testing.T) {
	p := newOpeningFixture(t)
	if _, err := p.tick(); err != nil {
		t.Fatal(err)
	}
	d1 := judgmentOf(t, p.f.judgments, openingWeaknessStrategyID)
	if len(p.f.judgments) != 1 || d1["entered"] != "true" || d1["reason"] != "entry_filled" || d1["raw-signal"] != "short" || d1["effective-signal"] != "short" || d1["lane"] != "day" || d1["trading-date"] != "2026-11-27" {
		t.Fatalf("D1 judgment=%v", p.f.judgments)
	}
	p = newOpeningFixture(t)
	p.signal["raw_signal"], p.signal["decision_reason"] = "flat", "opening_not_weak"
	if _, err := p.tick(); err != nil {
		t.Fatal(err)
	}
	d1 = judgmentOf(t, p.f.judgments, openingWeaknessStrategyID)
	if len(p.f.judgments) != 1 || d1["entered"] != "false" || d1["reason"] != "opening_not_weak" || d1["raw-signal"] != "flat" {
		t.Fatalf("D1 flat judgment=%v", p.f.judgments)
	}
}

func TestJudgmentForOpenNeverReadsAnUnknownTerminalAsAnEntry(t *testing.T) {
	if reason, entered := judgmentForOpen(nil, fail("portfolio_runtime_failed")); reason != "entry_terminal_unknown" || entered {
		t.Fatal(reason, entered)
	}
	if reason, entered := judgmentForOpen(recoveryObject{"status": "opened"}, nil); reason != "entry_opened" || !entered {
		t.Fatal(reason, entered)
	}
	if reason, entered := judgmentForOpen(recoveryObject{"status": "submitted"}, nil); reason != "entry_submitted" || !entered {
		t.Fatal(reason, entered)
	}
	legs := legJudgments("2026-11-10", recoveryObject{"legs": []any{
		map[string]any{"strategy_id": "a", "strategy_version": "0.1.0", "side": "long", "state": "filled"},
		map[string]any{"strategy_id": "b", "strategy_version": "0.1.0", "side": "short", "state": "rejected", "risk_reason_code": "portfolio_day_lane_full", "risk_state": "normal"},
		map[string]any{"strategy_id": "c", "strategy_version": "0.1.0", "side": "long", "state": "PRIVATE text"},
	}}, nil)
	if len(legs) != 3 || !legs[0].entered || legs[0].reason != "entry_filled" || legs[1].entered || legs[1].reason != "portfolio_day_lane_full" || legs[1].rawSignal != "short" || legs[2].reason != "entry_result_invalid" || legs[2].entered {
		t.Fatalf("legs=%+v", legs)
	}
	if legs := legJudgments("2026-11-10", recoveryObject{"legs": []any{map[string]any{"strategy_id": "a", "state": "filled"}}}, fail("x")); len(legs) != 0 {
		t.Fatal("an unknown open-daily terminal must not yield leg judgments")
	}
	if reason, entered := judgmentForOpen(recoveryObject{"status": "rejected", "risk_allowed": false, "risk_reason_code": "portfolio_day_lane_full", "risk_state": "normal"}, nil); reason != "portfolio_day_lane_full" || entered {
		t.Fatal(reason, entered)
	}
	if reason, entered := judgmentForOpen(recoveryObject{"status": "PRIVATE text"}, nil); reason != "entry_result_invalid" || entered {
		t.Fatal(reason, entered)
	}
}

// The judgments view is the Runtime timeline filtered to the judgment stage,
// paged on its own, never the main page.
func TestTimelineJudgmentsRouteFiltersTheRuntimeTimeline(t *testing.T) {
	f := newDecisionFixture(t)
	var seen [][]string
	f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, c Command) (CommandResult, error) {
		seen = append(seen, c.Args)
		return CommandResult{Stdout: []byte(`{"status":"observed","event_count":0,"events":[],"next_offset":null}`)}, nil
	})
	for argument, offset := range map[string]string{"2026-11-10/judgments": "0", "2026-11-10/judgments/7": "7"} {
		seen = nil
		if _, err := f.c.Execute(context.Background(), []string{"timeline", argument}); err != nil {
			t.Fatalf("%s: %v", argument, err)
		}
		if len(seen) != 1 || decisionCommand(seen[0], "paper-day") != "timeline" || decisionArg(seen[0], "--stage") != operationlog.StrategyJudgmentStage || decisionArg(seen[0], "--page-offset") != offset || decisionArg(seen[0], "--trading-date") != "2026-11-10" {
			t.Fatalf("%s ran %v", argument, seen)
		}
	}
	seen = nil
	if _, err := f.c.Execute(context.Background(), []string{"timeline", "2026-11-10"}); err != nil || decisionArg(seen[0], "--stage") != "" {
		t.Fatalf("main page must stay unfiltered: %v %v", seen, err)
	}
	for _, bad := range []string{"2026-11-10/judgments/x", "2026-11-10/judgment", "2026-11-10/judgments/../x"} {
		if _, err := f.c.Execute(context.Background(), []string{"timeline", bad}); err == nil {
			t.Fatalf("%s accepted", bad)
		}
	}
}
