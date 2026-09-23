package agentpaperexecution

import (
	"context"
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
	at := time.Date(2026, 9, 23, 13, 43, 0, 0, taipei())
	contract := "TMF202610"
	day := portfolioHeldPosition("day-position", multidaypaper.DayLane, "day-strategy", contract, 4_000, at.Add(-4*time.Hour), 1)
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", contract, 6_000, at.AddDate(0, 0, -3), 20)
	multi.Risk.HoldingTradingDays = 3
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{day, multi}, AccountHighWaterTWD: 250_000}}}
	broker := &portfolioBrokerFixture{
		snapshots: []AccountSnapshot{
			portfolioSnapshot(at, 250_000, map[string]int{contract: 2}),
			portfolioSnapshot(at, 249_920, map[string]int{contract: 1}),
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
		ClientOrderID: "portfolio-cycle-exit", Risk: portfolioCloseRequest(t, day.Risk),
	})
	if err != nil || result.State != "session_closed" || !result.DayLaneFlat || !result.MultiDayHeld || result.PendingOrder || !result.TradingDayAged {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	book := store.ledger.State.Book()
	if book.Day != nil || book.MultiDay == nil || book.MultiDay.PositionID != "multi-position" || book.MultiDay.HoldingTradingDays != 4 || store.ledger.Revision != 11 {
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
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 4, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{multi}, AccountHighWaterTWD: 250_000}}}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(closedAt, 250_000, map[string]int{"TMF202610": 1})}}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "portfolio-cycle", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return closedAt }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	result, err := runtime.EndSession(context.Background(), PortfolioSessionClose{Session: multidaypaper.NightSession, TradingDate: "2026-09-21", ClosedAt: closedAt, Calendar: &calendar})
	if err != nil || result.State != "session_closed" || !result.DayLaneFlat || !result.MultiDayHeld || result.TradingDayAged || store.ledger.State.Book().MultiDay.HoldingTradingDays != 3 || store.ledger.Revision != 5 {
		t.Fatalf("night close=%+v ledger=%+v err=%v", result, store.ledger, err)
	}
	invalid := closedAt.Add(-time.Minute)
	if _, err = runtime.EndSession(context.Background(), PortfolioSessionClose{Session: multidaypaper.NightSession, TradingDate: "2026-09-21", ClosedAt: invalid, Calendar: &calendar}); err == nil {
		t.Fatal("night session closed before the historical 04:50 primary boundary")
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
		Risk:      paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Evidence: evidence, MaximumPlannedLossTWD: float64(held.PlannedLossTWD), Order: paperrisk.TMFOrder{ContractID: held.ContractID, Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideSell, PositionEffect: paperrisk.PositionEffectClose, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800}},
		CloseLane: held.Lane,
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
