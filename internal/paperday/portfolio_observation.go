package paperday

import (
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

type PortfolioServiceObservation struct {
	ActiveState  string    `json:"active_state"`
	Result       string    `json:"result"`
	ExitStatus   int       `json:"exit_status"`
	InvocationID string    `json:"invocation_id"`
	TradingDate  string    `json:"trading_date"`
	Session      string    `json:"session"`
	ObservedAt   time.Time `json:"observed_at"`
	StartedAt    time.Time `json:"started_at"`
	FinishedAt   time.Time `json:"finished_at"`
}

// PortfolioHostObservation is supplied by the existing Host read-only control
// path. Required unit names come from the bound plan, never inferred from rows.
type PortfolioHostObservation struct {
	CapturedAt         time.Time                              `json:"captured_at"`
	ReleaseID          string                                 `json:"release_id"`
	ProgramSHA256      string                                 `json:"program_sha256"`
	RequiredTimers     []string                               `json:"required_timers"`
	Timers             map[string]bool                        `json:"timers"`
	RequiredServices   []string                               `json:"required_services"`
	Services           map[string]PortfolioServiceObservation `json:"services"`
	PositionVerified   bool                                   `json:"position_verified"`
	PositionContracts  int                                    `json:"position_contracts"`
	OrdersVerified     bool                                   `json:"orders_verified"`
	ActiveOrders       int                                    `json:"active_orders"`
	UnknownOrders      int                                    `json:"unknown_orders"`
	PositionObservedAt time.Time                              `json:"position_observed_at"`
	RecoveryGate       bool                                   `json:"recovery_gate"`
	LiveStopped        bool                                   `json:"live_stopped"`
}

type PortfolioSessionObservation struct {
	Evidence             opsruntime.PortfolioSessionEvidence `json:"evidence"`
	Outcome              string                              `json:"outcome"`
	ScheduleState        string                              `json:"schedule_state"`
	ServicesCompleted    bool                                `json:"services_completed"`
	AccountReconciled    bool                                `json:"account_reconciled"`
	FullCycleCompleted   bool                                `json:"full_cycle_completed"`
	Unknowns             []string                            `json:"unknowns"`
	TransactionAuthority bool                                `json:"transaction_authority"`
	LiveEffect           string                              `json:"live_effect"`
}

// ObservePortfolioSession is a pure projection, not a command or a second FSM.
// Cash and successful inner calls never manufacture a completed trading cycle.
func ObservePortfolioSession(now time.Time, evidence opsruntime.PortfolioSessionEvidence, host *PortfolioHostObservation) PortfolioSessionObservation {
	r := PortfolioSessionObservation{Evidence: evidence, Outcome: "pending", ScheduleState: "unknown", Unknowns: append([]string{}, evidence.Unknowns...), LiveEffect: "none"}
	add := func(code string) {
		for _, old := range r.Unknowns {
			if old == code {
				return
			}
		}
		r.Unknowns = append(r.Unknowns, code)
	}
	fresh := func(at time.Time, age time.Duration) bool {
		return !at.IsZero() && !at.After(now) && now.Sub(at) <= age
	}
	if !evidence.IntegrityVerified {
		add("sqlite_integrity")
	}
	if !fresh(evidence.ObservedAt, time.Minute) {
		add("portfolio_observation_stale")
	}
	if !evidence.LedgerObserved {
		add("portfolio_ledger")
	}
	failed := false
	if host == nil || !fresh(host.CapturedAt, time.Minute) {
		add("fresh_host_snapshot")
	} else {
		if host.ReleaseID != evidence.ReleaseID || host.ProgramSHA256 != evidence.ProgramSHA256 {
			add("host_binding")
		}
		if !host.LiveStopped {
			add("live_isolation")
			failed = true
		}
		if host.RecoveryGate {
			add("recovery_gate")
			failed = true
		}
		if !host.PositionVerified || !host.OrdersVerified || !fresh(host.PositionObservedAt, time.Minute) {
			add("verified_account")
		} else if host.ActiveOrders != 0 || host.UnknownOrders != 0 {
			add("account_orders")
		} else if host.PositionContracts != evidence.PortfolioGrossContracts {
			add("account_ledger_mismatch")
		} else {
			r.AccountReconciled = true
		}
		known, enabled := 0, 0
		for _, name := range host.RequiredTimers {
			if value, ok := host.Timers[name]; ok {
				known++
				if value {
					enabled++
				}
			}
		}
		if len(host.RequiredTimers) == 0 || known != len(host.RequiredTimers) {
			add("systemd_timers")
		} else if enabled == known {
			r.ScheduleState = "enabled_active"
		} else if enabled == 0 {
			r.ScheduleState = "paused"
		} else {
			r.ScheduleState = "partial"
			add("systemd_timers_partial")
		}
		r.ServicesCompleted = len(host.RequiredServices) > 0
		if len(host.RequiredServices) == 0 {
			add("required_services")
		}
		for _, name := range host.RequiredServices {
			service, ok := host.Services[name]
			valid := ok && service.InvocationID != "" && service.TradingDate == evidence.TradingDate && service.Session == evidence.Session && fresh(service.ObservedAt, time.Minute) && !service.StartedAt.IsZero() && !service.StartedAt.After(now) && !service.StartedAt.Before(evidence.OpenAt.Add(-time.Hour)) && service.StartedAt.Before(evidence.CloseAt.Add(75*time.Minute))
			finished := valid && !service.FinishedAt.IsZero() && !service.FinishedAt.Before(service.StartedAt) && !service.FinishedAt.After(now)
			if !valid {
				add("service_observation")
				r.ServicesCompleted = false
				continue
			}
			if service.ActiveState == "failed" || finished && (service.Result != "success" || service.ExitStatus != 0) {
				failed = true
			}
			if !finished || service.ActiveState == "active" || service.ActiveState == "activating" || service.Result != "success" || service.ExitStatus != 0 {
				r.ServicesCompleted = false
			}
		}
		if !r.ServicesCompleted && !now.Before(evidence.CloseAt) {
			add("service_completion")
		}
	}
	if evidence.PendingOrder {
		add("pending_order")
	}
	if evidence.SelectionAction == "cash" && evidence.EntryFillCount == 0 && evidence.ExitFillCount == 0 {
		r.Outcome = "cash"
		if evidence.SessionClosed && evidence.SessionLaneFlat && r.AccountReconciled && r.ServicesCompleted {
			r.Outcome = "safe_cash"
		}
	} else if evidence.EntryFillCount > 0 && !evidence.SessionClosed {
		r.Outcome = "running"
	}
	if evidence.SelectionAction == "enter" && evidence.EntryFillCount == 0 && evidence.ExitFillCount == 0 {
		if risk := evidence.Risk; risk != nil {
			if risk.Status != "rejected" || risk.Allowed || !opsruntime.ValidPortfolioRiskRejection(risk.ReasonCode, risk.State) || risk.ObservedAt.IsZero() || risk.ObservedAt.After(now) {
				add("risk_evidence_invalid")
			} else {
				r.Outcome = "risk_rejected"
				if evidence.SessionClosed && evidence.SessionLaneFlat && r.AccountReconciled && r.ServicesCompleted {
					r.Outcome = "safe_risk_rejected"
				}
			}
		} else if evidence.SessionClosed && !evidence.PendingOrder {
			add("entry_execution_outcome")
		}
	}
	r.FullCycleCompleted = evidence.MatchedRoundTrip && evidence.EntryFillCount == 1 && evidence.ExitFillCount == 1 && evidence.SessionClosed && evidence.SessionLaneFlat && !evidence.PendingOrder && evidence.IntegrityVerified && r.ServicesCompleted && r.AccountReconciled && len(r.Unknowns) == 0 && !failed
	if r.FullCycleCompleted {
		r.Outcome = "completed"
	}
	if len(r.Unknowns) > 0 {
		r.Outcome = "unknown"
	}
	if failed {
		r.Outcome = "failed"
		r.FullCycleCompleted = false
	}
	return r
}
