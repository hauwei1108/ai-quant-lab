package paperday

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"os"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

type StepState string

const (
	StepPending     StepState = "pending"
	StepSucceeded   StepState = "succeeded"
	StepUnknown     StepState = "unknown"
	StepNotObserved StepState = "not_observed"
	StepFailed      StepState = "failed"
)

type StepObservation struct {
	ID       string    `json:"id"`
	Expected time.Time `json:"expected_at"`
	State    StepState `json:"state"`
}

type HostSnapshot struct {
	CapturedAt        time.Time                     `json:"captured_at"`
	Timers            map[string]bool               `json:"timers"`
	PositionVerified  bool                          `json:"position_verified"`
	PositionContracts int                           `json:"position_contracts"`
	Services          map[string]ServiceObservation `json:"services,omitempty"`
}

type ServiceObservation struct {
	ActiveState string    `json:"active_state"`
	Result      string    `json:"result"`
	ExitStatus  int       `json:"exit_status"`
	StartedAt   time.Time `json:"started_at"`
	FinishedAt  time.Time `json:"finished_at"`
}

func LoadHostSnapshot(path string) (*HostSnapshot, error) {
	if path == "" {
		return nil, nil
	}
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > 32*1024 {
		return nil, ErrPlanInvalid
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var snapshot HostSnapshot
	if err = decoder.Decode(&snapshot); err != nil {
		return nil, ErrPlanInvalid
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return nil, ErrPlanInvalid
	}
	return &snapshot, nil
}

type OperatingDayObservation struct {
	TradingDate        string                             `json:"trading_date"`
	OverallState       string                             `json:"overall_state"`
	Release            opsruntime.AgentPaperControlStatus `json:"release"`
	Steps              []StepObservation                  `json:"steps"`
	NextExpectedStep   *StepObservation                   `json:"next_expected_step,omitempty"`
	EndOfDayFlat       bool                               `json:"end_of_day_flat"`
	Reconciled         bool                               `json:"reconciled"`
	PositionContracts  int                                `json:"position_contracts"`
	ScheduleTimers     map[string]bool                    `json:"schedule_timers"`
	Unknowns           []string                           `json:"unknowns"`
	Simulation         bool                               `json:"simulation"`
	LiveEffect         string                             `json:"live_effect"`
	DayOutcome         string                             `json:"day_outcome"`
	PositionVerified   bool                               `json:"position_verified"`
	ScheduleState      string                             `json:"schedule_state"`
	Services           map[string]ServiceObservation      `json:"services"`
	FullCycleCompleted bool                               `json:"full_cycle_completed"`
	AdvisoryState      string                             `json:"advisory_state"`
}

// Observe reduces canonical SQLite results plus a fresh Host snapshot into one
// answer. CloudWatch remains diagnostic and is not treated as formal Evidence.
func (p Plan) Observe(now time.Time, release opsruntime.AgentPaperControlStatus, states []opsruntime.AgentPaperStateRecord, results []agentpaper.DayResult, host *HostSnapshot) OperatingDayObservation {
	now = now.In(Taipei())
	day := now.Format(time.DateOnly)
	observation := OperatingDayObservation{TradingDate: day, OverallState: "pending", DayOutcome: "not_observed", ScheduleState: "unknown", Release: release, Simulation: true, LiveEffect: "none", Unknowns: []string{}}
	stepTimes := []struct {
		id string
		at ClockTime
	}{
		{"premarket_decision", p.Phases.PremarketDecision.DueAt},
		{"session", p.Phases.Session.StartAt},
		{"opening_observation", p.Phases.Session.OpeningObservationAt},
		{"earliest_entry", p.Phases.Session.EarliestEntryAt},
		{"intraday_decision", p.Phases.IntradayDecision.DueAt},
		{"intraday_apply", p.Phases.IntradayDecision.ApplyAt},
		{"primary_flatten", p.Phases.Close.PrimaryFlattenAt},
		{"independent_safety", p.Phases.Close.IndependentSafetyAt},
	}
	for _, item := range stepTimes {
		step := StepObservation{ID: item.id, Expected: item.at.On(now, Taipei()), State: StepPending}
		if now.After(step.Expected) {
			step.State = StepUnknown
		}
		observation.Steps = append(observation.Steps, step)
	}
	completed := map[string]bool{}
	entryFilled, exitFilled, cash := false, false, false
	for _, state := range states {
		if state.At.IsZero() || state.At.After(now) || state.At.In(Taipei()).Format(time.DateOnly) != day {
			continue
		}
		switch state.State {
		case "premarket_decision_accepted":
			completed["premarket_decision"] = true
			cash = state.Details["action"] == "cash"
		case "opening_window_reached":
			completed["session"] = true
		case "agent_opening_observation_verified":
			completed["opening_observation"] = true
		case "agent_entry_reduced_to_cash":
			cash = true
		case "agent_entry_reconciled", "agent_entry_fill_observed":
			if state.Details["state"] == "filled" && state.Details["external_verified"] == true {
				entryFilled = true
				completed["earliest_entry"] = true
			}
		case "intraday_decision_applied":
			completed["intraday_decision"] = true
			completed["intraday_apply"] = true
		case "intraday_safety_checked":
			completed["intraday_apply"] = true
		case "intraday_advice_observed":
			if state.Details["status"] == "observed" {
				observation.AdvisoryState = "observed"
				completed["intraday_decision"] = true
			} else {
				observation.AdvisoryState = "unavailable"
			}
		case "agent_exit_reconciled":
			if state.Details["state"] == "filled" && state.Details["external_verified"] == true {
				exitFilled = true
				completed["primary_flatten"] = true
			}
		case "agent_end_of_day_safety_completed":
			completed["independent_safety"] = state.Details["reconciled"] == true
		}
	}
	for index := range observation.Steps {
		if completed[observation.Steps[index].ID] {
			observation.Steps[index].State = StepSucceeded
		}
	}
	dayComplete := false
	for _, result := range results {
		if result.TradingDate != day {
			continue
		}
		observation.EndOfDayFlat = result.EndOfDayFlat
		observation.Reconciled = result.Reconciled
		if result.IntradayRechecked && result.EndOfDayFlat && result.Reconciled {
			dayComplete = true
			cash = cash || result.FillCount == 0
			observation.DayOutcome = "flat_reconciled"
			if result.FillCount == 0 {
				observation.DayOutcome = "safe_cash"
			}
		} else {
			dayComplete = false
			observation.DayOutcome = "incomplete"
		}
	}
	if cash && !entryFilled {
		for index := range observation.Steps {
			if observation.Steps[index].ID == "earliest_entry" || observation.Steps[index].ID == "primary_flatten" {
				observation.Steps[index].State = StepNotObserved
			}
		}
	}
	freshHost := host != nil && !host.CapturedAt.IsZero() && !host.CapturedAt.After(now) && now.Sub(host.CapturedAt) <= 10*time.Minute
	if !freshHost {
		observation.Unknowns = append(observation.Unknowns, "fresh_host_snapshot")
	} else if !host.PositionVerified {
		observation.Unknowns = append(observation.Unknowns, "paper_position")
	} else {
		observation.PositionVerified = true
		observation.PositionContracts = host.PositionContracts
	}
	servicesComplete, serviceFailed := true, false
	if !freshHost {
		observation.Unknowns = append(observation.Unknowns, "systemd_timers")
		servicesComplete = false
	} else {
		observation.ScheduleTimers = host.Timers
		observation.Services = host.Services
		timers, timerErr := p.PortfolioTimers()
		if p.trial {
			timers, timerErr = p.Timers()
		}
		known, enabled := 0, 0
		for _, timer := range timers {
			if active, ok := host.Timers[timer.Unit+".timer"]; ok {
				known++
				if active {
					enabled++
				}
			}
		}
		// Independent decision workers no longer own normal timers. Their
		// terminal results still matter; changing the wake-up topology must
		// not turn a failed worker into a successful operating day.
		type serviceRequirement struct {
			Action Action
			Unit   string
		}
		services := []serviceRequirement{
			{ActionSession, "aiql-portfolio-paper-tick"},
			{ActionPremarketDecision, "aiql-agent-paper-decision-premarket"},
			{ActionIntradayDecision, "aiql-agent-paper-decision-intraday"},
		}
		if p.trial {
			services = nil
			for _, timer := range timers {
				services = append(services, serviceRequirement{timer.Action, timer.Unit})
			}
		}
		for _, timer := range services {
			service, ok := host.Services[timer.Unit+".service"]
			current := ok && !service.StartedAt.IsZero() && !service.StartedAt.After(now) && service.StartedAt.In(Taipei()).Format(time.DateOnly) == day
			finished := current && !service.FinishedAt.Before(service.StartedAt) && !service.FinishedAt.After(now)
			if p.Phases.IntradayDecision.AdviceOnly && timer.Action == ActionIntradayDecision {
				if !finished || service.Result != "success" || service.ExitStatus != 0 || service.ActiveState == "failed" {
					observation.AdvisoryState = "unavailable"
				}
				continue
			}
			if !finished || service.ActiveState == "active" || service.ActiveState == "activating" {
				servicesComplete = false
			}
			if current && (service.ActiveState == "failed" || finished && (service.Result != "success" || service.ExitStatus != 0)) {
				serviceFailed = true
				for index := range observation.Steps {
					id := observation.Steps[index].ID
					if timer.Action == ActionPremarketDecision && id == "premarket_decision" || timer.Action == ActionSession && id == "session" || timer.Action == ActionIntradayDecision && id == "intraday_decision" || timer.Action == ActionEODSafety && id == "independent_safety" {
						observation.Steps[index].State = StepFailed
					}
				}
			}
		}
		if timerErr != nil || len(timers) == 0 || known != len(timers) {
			observation.Unknowns = append(observation.Unknowns, "systemd_timers")
		} else if enabled == len(timers) {
			observation.ScheduleState = "enabled_active"
		} else if enabled == 0 {
			observation.ScheduleState = "not_running"
		} else {
			observation.ScheduleState = "partial"
		}
		for name, service := range host.Services {
			if name == "aiql-portfolio-paper-failure-safety.service" || name == "aiql-agent-paper-failure-safety.service" || name == "aiql-qualified-paper-trial-failure-safety.service" {
				if !service.StartedAt.IsZero() && !service.StartedAt.After(now) && service.StartedAt.In(Taipei()).Format(time.DateOnly) == day && (service.ActiveState == "failed" || service.Result != "success" || service.ExitStatus != 0) {
					serviceFailed = true
				}
			}
		}
	}
	if !servicesComplete {
		observation.Unknowns = append(observation.Unknowns, "current_day_service_completion")
	}
	if !release.IntegrityValid {
		observation.Unknowns = append(observation.Unknowns, "sqlite_integrity")
	}
	for index := range observation.Steps {
		if observation.Steps[index].State == StepPending {
			copy := observation.Steps[index]
			observation.NextExpectedStep = &copy
			break
		}
	}
	observation.FullCycleCompleted = dayComplete && entryFilled && exitFilled && servicesComplete && !serviceFailed && release.IntegrityValid && observation.PositionVerified && observation.PositionContracts == 0
	if dayComplete {
		observation.OverallState = observation.DayOutcome
	}
	if observation.PositionVerified && observation.PositionContracts != 0 && dayComplete {
		observation.Unknowns = append(observation.Unknowns, "position_disagrees_with_day_result")
	}
	if observation.ScheduleState == "not_running" || observation.ScheduleState == "partial" {
		observation.OverallState = "paused_or_partially_scheduled"
	}
	if len(observation.Unknowns) > 0 {
		observation.OverallState = "unknown"
	}
	if serviceFailed {
		observation.OverallState = "failed"
		observation.FullCycleCompleted = false
	}
	if p.Phases.IntradayDecision.AdviceOnly && observation.AdvisoryState == "" {
		observation.AdvisoryState = "not_observed"
	}
	return observation
}
