package paperday

import (
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func portfolioObservationPair() (time.Time, opsruntime.PortfolioSessionEvidence, *PortfolioHostObservation) {
	now := time.Date(2026, 10, 13, 13, 46, 0, 0, Taipei())
	e := opsruntime.PortfolioSessionEvidence{TradingDate: "2026-10-13", Session: "day", ReleaseID: "release", ProgramSHA256: "program", ObservedAt: now, OpenAt: now.Add(-5 * time.Hour), CloseAt: now.Add(-time.Minute), IntegrityVerified: true, LedgerObserved: true, LedgerRevision: 5, SessionLaneFlat: true, SelectionAction: "enter", EntryFillCount: 1, ExitFillCount: 1, MatchedRoundTrip: true, SessionClosed: true, Unknowns: []string{}, LiveEffect: "none"}
	h := &PortfolioHostObservation{CapturedAt: now, ReleaseID: e.ReleaseID, ProgramSHA256: e.ProgramSHA256, RequiredTimers: []string{"tick.timer"}, Timers: map[string]bool{"tick.timer": true}, RequiredServices: []string{"tick.service"}, Services: map[string]PortfolioServiceObservation{"tick.service": {ActiveState: "inactive", Result: "success", InvocationID: "one", TradingDate: e.TradingDate, Session: e.Session, ObservedAt: now, StartedAt: now.Add(-time.Minute), FinishedAt: now.Add(-time.Second)}}, PositionVerified: true, OrdersVerified: true, PositionObservedAt: now, LiveStopped: true}
	return now, e, h
}

func TestPortfolioObservationRequiresOuterServiceAndAccount(t *testing.T) {
	for name, modify := range map[string]func(*opsruntime.PortfolioSessionEvidence, *PortfolioHostObservation){
		"valid": func(*opsruntime.PortfolioSessionEvidence, *PortfolioHostObservation) {},
		"service_failure": func(_ *opsruntime.PortfolioSessionEvidence, h *PortfolioHostObservation) {
			s := h.Services["tick.service"]
			s.Result = "exit-code"
			s.ExitStatus = 1
			h.Services["tick.service"] = s
		},
		"stale_host": func(_ *opsruntime.PortfolioSessionEvidence, h *PortfolioHostObservation) {
			h.CapturedAt = h.CapturedAt.Add(-2 * time.Minute)
		},
		"old_invocation": func(_ *opsruntime.PortfolioSessionEvidence, h *PortfolioHostObservation) {
			s := h.Services["tick.service"]
			s.TradingDate = "2026-10-12"
			h.Services["tick.service"] = s
		},
		"no_invocation": func(_ *opsruntime.PortfolioSessionEvidence, h *PortfolioHostObservation) {
			s := h.Services["tick.service"]
			s.InvocationID = ""
			h.Services["tick.service"] = s
		},
		"position": func(_ *opsruntime.PortfolioSessionEvidence, h *PortfolioHostObservation) { h.PositionContracts = 1 },
		"orders":   func(_ *opsruntime.PortfolioSessionEvidence, h *PortfolioHostObservation) { h.UnknownOrders = 1 },
		"pending":  func(e *opsruntime.PortfolioSessionEvidence, _ *PortfolioHostObservation) { e.PendingOrder = true },
		"gate":     func(_ *opsruntime.PortfolioSessionEvidence, h *PortfolioHostObservation) { h.RecoveryGate = true },
		"live":     func(_ *opsruntime.PortfolioSessionEvidence, h *PortfolioHostObservation) { h.LiveStopped = false },
	} {
		t.Run(name, func(t *testing.T) {
			now, e, h := portfolioObservationPair()
			modify(&e, h)
			result := ObservePortfolioSession(now, e, h)
			if result.FullCycleCompleted != (name == "valid") {
				t.Fatalf("%+v", result)
			}
			if result.TransactionAuthority || result.LiveEffect != "none" {
				t.Fatal("observation granted authority")
			}
		})
	}
}

func TestPortfolioObservationCashNeverClaimsRoundTripAndKeepsPause(t *testing.T) {
	now, e, h := portfolioObservationPair()
	e.SelectionAction = "cash"
	e.EntryFillCount = 0
	e.ExitFillCount = 0
	e.MatchedRoundTrip = false
	e.CashCategory = "data_insufficient_cash"
	h.Timers["tick.timer"] = false
	r := ObservePortfolioSession(now, e, h)
	if r.FullCycleCompleted || r.Outcome != "safe_cash" || r.ScheduleState != "paused" || r.Evidence.CashCategory != "data_insufficient_cash" {
		t.Fatalf("%+v", r)
	}
	if h.Timers["tick.timer"] {
		t.Fatal("observer enabled schedule")
	}
	e.Unknowns = []string{"night_reason"}
	r = ObservePortfolioSession(now, e, h)
	if r.Outcome != "unknown" {
		t.Fatal("unknown reason hidden")
	}
}

func TestPortfolioObservationRiskRejectionRetainsEnterAndRequiresSafeTerminal(t *testing.T) {
	for _, scenario := range []string{"rejected", "safe", "unknown", "later_rejection_after_fill"} {
		t.Run(scenario, func(t *testing.T) {
			now, e, host := portfolioObservationPair()
			e.Risk = &opsruntime.PortfolioRiskObservation{Status: "rejected", ReasonCode: "daily_new_risk_blocked", State: "new_risk_blocked", ObservedAt: now.Add(-time.Hour)}
			if scenario != "later_rejection_after_fill" {
				e.EntryFillCount, e.ExitFillCount, e.MatchedRoundTrip = 0, 0, false
			}
			if scenario == "rejected" {
				e.SessionClosed = false
			}
			if scenario == "unknown" {
				e.Risk = nil
			}
			result := ObservePortfolioSession(now, e, host)
			want := map[string]string{"rejected": "risk_rejected", "safe": "safe_risk_rejected", "unknown": "unknown", "later_rejection_after_fill": "completed"}[scenario]
			if result.Outcome != want || result.Evidence.SelectionAction != "enter" || result.FullCycleCompleted != (scenario == "later_rejection_after_fill") {
				t.Fatal("Risk denial was reclassified or hidden", result)
			}
		})
	}
}

func TestPortfolioObservationComparesBrokerGrossContractsForBothSides(t *testing.T) {
	for _, side := range []string{"long", "short", "flat", "offsetting_lanes"} {
		t.Run(side, func(t *testing.T) {
			now, e, h := portfolioObservationPair()
			e.SelectionSide = side
			if side != "flat" {
				e.PortfolioGrossContracts = 1
				e.SessionLaneFlat = false
				e.SessionClosed = false
				e.ExitFillCount = 0
				e.MatchedRoundTrip = false
			}
			if side == "offsetting_lanes" {
				e.PortfolioGrossContracts = 2
				e.MultiDayHeld = true
			}
			h.PositionContracts = e.PortfolioGrossContracts
			observed := ObservePortfolioSession(now, e, h)
			if !observed.AccountReconciled {
				t.Fatal("gross Broker position mismatches owned ledger", observed)
			}
			if side != "flat" && observed.FullCycleCompleted {
				t.Fatal("held exposure became complete")
			}
			h.PositionContracts++
			if ObservePortfolioSession(now, e, h).AccountReconciled {
				t.Fatal("actual gross exposure drift ignored")
			}
		})
	}
}
