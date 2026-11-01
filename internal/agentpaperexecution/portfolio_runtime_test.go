package agentpaperexecution

import (
	"context"
	"errors"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func TestPortfolioRuntimeDayClosePreservesAndAgesMultiDayLane(t *testing.T) {
	at := time.Date(2026, 9, 23, 13, 45, 0, 0, taipei())
	calendar := loadAgentCalendar(t)
	contract := "TMF202610"
	day := portfolioHeldPosition("day-position", multidaypaper.DayLane, "day-strategy", contract, 4_000, at.Add(-4*time.Hour), 1)
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", contract, 6_000, at.AddDate(0, 0, -3), 20)
	multi.Risk.HoldingTradingDays = 3
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{day, multi}, AccountHighWaterTWD: 370_000}}}
	broker := &portfolioBrokerFixture{
		snapshots: []AccountSnapshot{
			portfolioSnapshot(at, 370_000, map[string]int{contract: 2}),
			portfolioSnapshot(at, 369_920, map[string]int{contract: 1}),
		},
		status: filledPortfolioOrder("portfolio-cycle-exit", at, 45_100),
	}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "portfolio-cycle", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, err := NewPortfolioRuntime(caller)
	if err != nil {
		t.Fatal(err)
	}
	result, err := runtime.EndSession(context.Background(), PortfolioSessionClose{
		Session: multidaypaper.DaySession, TradingDate: "2026-09-23", ClosedAt: time.Date(2026, 9, 23, 13, 45, 0, 0, taipei()),
		Closes: map[string]PortfolioLaneClose{day.Risk.PositionID: {ClientOrderID: "portfolio-cycle-exit", Risk: portfolioCloseRequest(t, day.Risk)}}, Calendar: &calendar,
	})
	if err != nil || result.State != "session_closed" || !result.DayLaneFlat || !result.MultiDayHeld || result.PendingOrder || !result.TradingDayAged {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	book := store.ledger.State.Book()
	if len(book.Day) > 0 || len(book.MultiDay) == 0 || book.MultiDay[0].PositionID != "multi-position" || book.MultiDay[0].HoldingTradingDays != 4 || store.ledger.Revision != 11 {
		t.Fatalf("day close changed the wrong lane: ledger=%+v", store.ledger)
	}
}

func TestPortfolioRuntimeNightCloseUsesExchangeDateAndDoesNotAgeMultiDayLane(t *testing.T) {
	calendar := loadAgentCalendar(t)
	exchangeDate := time.Date(2026, 9, 21, 0, 0, 0, 0, taipei())
	window, err := calendar.Window(exchangeDate, "night")
	if err != nil {
		t.Fatal(err)
	}
	closedAt := time.Date(window.CloseAt.Year(), window.CloseAt.Month(), window.CloseAt.Day(), 4, 50, 0, 0, taipei())
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", "TMF202610", 6_000, closedAt.AddDate(0, 0, -3), 20)
	multi.Risk.HoldingTradingDays = 3
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 4, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{multi}, AccountHighWaterTWD: 370_000}}}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(closedAt, 370_000, map[string]int{"TMF202610": 1})}}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "portfolio-cycle", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return closedAt }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	result, err := runtime.EndSession(context.Background(), PortfolioSessionClose{Session: multidaypaper.NightSession, TradingDate: "2026-09-21", ClosedAt: closedAt, Calendar: &calendar})
	if err != nil || result.State != "session_closed" || !result.DayLaneFlat || !result.MultiDayHeld || result.TradingDayAged || store.ledger.State.Book().MultiDay[0].HoldingTradingDays != 3 || store.ledger.Revision != 5 {
		t.Fatalf("night close=%+v ledger=%+v err=%v", result, store.ledger, err)
	}
	invalid := closedAt.Add(-time.Minute)
	if _, err = runtime.EndSession(context.Background(), PortfolioSessionClose{Session: multidaypaper.NightSession, TradingDate: "2026-09-21", ClosedAt: invalid, Calendar: &calendar}); err == nil {
		t.Fatal("night session closed before the historical 04:50 primary boundary")
	}
}

func TestPortfolioRuntimeLateDayCloseKeepsMarketBoundaryAndRealEventTime(t *testing.T) {
	calendar := loadAgentCalendar(t)
	at := time.Date(2026, 9, 23, 14, 10, 0, 0, taipei())
	marketClose := time.Date(2026, 9, 23, 13, 45, 0, 0, taipei())
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", "TMF202610", 6_000, at.AddDate(0, 0, -3), 20)
	multi.Risk.HoldingTradingDays = 3
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 4, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{multi}, AccountHighWaterTWD: 370_000}}}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{
		portfolioSnapshot(at, 370_000, map[string]int{"TMF202610": 1}),
		portfolioSnapshot(at, 370_000, map[string]int{"TMF202610": 1}),
	}}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "portfolio-cycle", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	input := PortfolioSessionClose{Session: multidaypaper.DaySession, TradingDate: "2026-09-23", ClosedAt: at, Calendar: &calendar}
	for attempt := 0; attempt < 2; attempt++ {
		result, err := runtime.EndSession(context.Background(), input)
		if err != nil || result.State != "session_closed" || !result.MultiDayHeld || store.ledger.State.Book().MultiDay[0].HoldingTradingDays != 4 || result.TradingDayAged != (attempt == 0) {
			t.Fatalf("late/repeated close: %+v %v", result, err)
		}
		if !store.lastUpdate.SessionClosedAt.Equal(marketClose) || !store.lastUpdate.At.Equal(at) {
			t.Fatalf("market boundary and actual event time were conflated: %+v", store.lastUpdate)
		}
	}
	for _, invalid := range []time.Time{marketClose.Add(-time.Second), at.Add(time.Hour), at.AddDate(0, 0, 1)} {
		input.ClosedAt = invalid
		if _, err := runtime.EndSession(context.Background(), input); err == nil {
			t.Fatal("accepted premature, future, or next-session completion")
		}
	}
}

func TestPortfolioRuntimeProtectivePollClosesOnlyTriggeredLane(t *testing.T) {
	at := time.Date(2026, 9, 23, 10, 0, 0, 0, taipei())
	contract := "TMF202610"
	day := portfolioHeldPosition("day-position", multidaypaper.DayLane, "day-strategy", contract, 4_000, at.Add(-time.Hour), 1)
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", contract, 6_000, at.AddDate(0, 0, -3), 20)
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{day, multi}, AccountHighWaterTWD: 370_000}}}
	triggered := portfolioSnapshot(at, 365_920, map[string]int{contract: 2})
	triggered.MarkByContract[contract] = 44_600
	afterClose := portfolioSnapshot(at, 365_920, map[string]int{contract: 1})
	afterClose.MarkByContract[contract] = 44_600
	broker := &portfolioBrokerFixture{
		snapshots: []AccountSnapshot{
			triggered,
			triggered,
			afterClose,
		},
		status: filledPortfolioOrder("agent-paper-20260923-day-exit-1", at, 44_600),
	}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20260923", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	result, err := runtime.PollRisk(context.Background(), PortfolioRiskPoll{
		Session: multidaypaper.DaySession, TradingDate: "2026-09-23", Calendar: &calendar,
		CloseByPosition: map[string]PortfolioLaneClose{
			day.Risk.PositionID: {ClientOrderID: "agent-paper-20260923-day-exit-1", Risk: portfolioCloseRequest(t, day.Risk)},
		},
	})
	if err != nil || result.Decision.Action != "exit_required" || len(result.Decision.ExitPositions) != 1 || result.Decision.ExitPositions[0] != day.Risk.PositionID || !result.Runtime.DayLaneFlat || !result.Runtime.MultiDayHeld {
		t.Fatalf("poll=%+v err=%v", result, err)
	}
	book := store.ledger.State.Book()
	if len(book.Day) > 0 || len(book.MultiDay) == 0 || book.MultiDay[0].PositionID != "multi-position" || store.ledger.Revision != 11 {
		t.Fatalf("protective stop changed the wrong lane: %+v", store.ledger)
	}
}

func TestPortfolioRuntimePollAcceptsSnapshotCapturedAfterBrokerDelay(t *testing.T) {
	now := time.Date(2026, 9, 23, 10, 0, 0, 0, taipei())
	contract := "TMF202610"
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", contract, 6_000, now.AddDate(0, 0, -3), 20)
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{multi}, AccountHighWaterTWD: 370_000}}}
	broker := &portfolioBrokerFixture{}
	broker.onSnapshot = func() { now = now.Add(time.Second) }
	broker.snapshots = []AccountSnapshot{portfolioSnapshot(now.Add(time.Second), 370_000, map[string]int{contract: 1})}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20260923", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	result, err := runtime.PollRisk(context.Background(), PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-09-23", Calendar: &calendar})
	if err != nil || result.Decision.Action != "hold" || result.Runtime.State != "hold" || !result.Runtime.MultiDayHeld {
		t.Fatalf("delayed poll=%+v err=%v", result, err)
	}
}

func TestNightSafetyScheduleUsesExchangeWindowAndBlocksLateNewRisk(t *testing.T) {
	calendar := loadAgentCalendar(t)
	schedule, err := ResolveNightSafetySchedule(calendar, "2026-09-21")
	if err != nil {
		t.Fatal(err)
	}
	if schedule.PrecheckAt.Hour() != 4 || schedule.PrecheckAt.Minute() != 45 || schedule.PrimaryFlattenAt.Minute() != 50 || schedule.RetryAt.Minute() != 52 || schedule.IndependentAt.Minute() != 55 || schedule.ZeroExposureAt.Hour() != 5 || schedule.ZeroExposureAt.Minute() != 0 {
		t.Fatalf("night schedule=%+v", schedule)
	}
	broker := &portfolioBrokerFixture{}
	store := &portfolioStoreFixture{}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20260921", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return schedule.PrecheckAt }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	request := portfolioOpenRequest(t, "TMF202610")
	request.Risk.Order.Session = paperrisk.TMFTradingSessionNight
	if _, err = runtime.Open(context.Background(), PortfolioOpenCommand{ClientOrderID: "agent-paper-20260921-day-entry-1", TradingDate: "2026-09-21", Calendar: &calendar, Risk: request}); !errors.Is(err, ErrRiskRejected) {
		t.Fatalf("04:45 accepted new night risk: %v", err)
	}
}

func TestPortfolioRuntimeRehearsalStopsBeforeBrokerOrderAndCleansIntent(t *testing.T) {
	at := time.Date(2026, 9, 23, 14, 10, 0, 0, taipei())
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{
		portfolioSnapshot(at, 370_000, map[string]int{}),
		portfolioSnapshot(at, 370_000, map[string]int{}),
	}}
	store := &portfolioStoreFixture{}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20260923", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	result, err := runtime.RehearseOpen(context.Background(), PortfolioOpenCommand{
		ClientOrderID: "agent-paper-20260923-day-entry-1", TradingDate: "2026-09-23", Calendar: &calendar, Risk: portfolioOpenRequest(t, "TMF202610"),
	})
	if err != nil || result.State != "prepared_no_submit" || result.PendingOrder || !result.DayLaneFlat || result.MultiDayHeld || broker.submitted || broker.prepared != (PreparedOrder{}) || store.ledger.Revision != 5 {
		t.Fatalf("rehearsal=%+v broker=%+v ledger=%+v err=%v", result, broker, store.ledger, err)
	}
}

func portfolioHeldPosition(id string, lane multidaypaper.Lane, strategy, contract string, planned int64, openedAt time.Time, maximumDays int) multidaypaper.FilledPosition {
	return multidaypaper.FilledPosition{
		Risk:        multidaypaper.Position{PositionID: id, Lane: lane, StrategyID: strategy, StrategyVersion: "1", ContractID: contract, Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: planned, OpenedAt: openedAt, MaximumHoldingDays: maximumDays, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7},
		OwnerTaskID: strategy + "-task", EntryCycleID: id + "-cycle", EntryOrderID: id + "-entry", FillEvidenceSHA: strings.Repeat("b", 64), RuleSHA: strings.Repeat("c", 64), EntryPricePoints: 45_000, StopPricePoints: 45_000 - float64(planned-80)/10, CostsTWD: 80,
	}
}

func portfolioCloseRequest(t *testing.T, held multidaypaper.Position) paperrisk.TMFPortfolioRequest {
	t.Helper()
	evidence, err := paperrisk.NewEvidenceIdentity("agent_assessment", "sqlite://paper/close", strings.Repeat("d", 64))
	if err != nil {
		t.Fatal(err)
	}
	identity := paperrisk.TMFProposalIdentity{TaskID: paperrisk.TMFTaskID(held.StrategyID + "-task"), Mode: "simulation", Product: "TMF", StrategyID: paperrisk.TMFStrategyID(held.StrategyID), StrategyVersion: paperrisk.TMFStrategyVersion(held.StrategyVersion), StrategyStatus: "experimental_paper"}
	return paperrisk.TMFPortfolioRequest{
		Risk:            paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Evidence: evidence, MaximumPlannedLossTWD: float64(held.PlannedLossTWD), Order: paperrisk.TMFOrder{ContractID: held.ContractID, Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideSell, PositionEffect: paperrisk.PositionEffectClose, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800}},
		ClosePositionID: held.PositionID,
	}
}

func loadAgentCalendar(t *testing.T) tradingcalendar.Calendar {
	t.Helper()
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(root, "rules", "calendars", "taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	return calendar
}
