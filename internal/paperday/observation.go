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
	StepPending   StepState = "pending"
	StepSucceeded StepState = "succeeded"
	StepUnknown   StepState = "unknown"
)

type StepObservation struct {
	ID       string    `json:"id"`
	Expected time.Time `json:"expected_at"`
	State    StepState `json:"state"`
}

type HostSnapshot struct {
	CapturedAt        time.Time       `json:"captured_at"`
	Timers            map[string]bool `json:"timers"`
	PositionVerified  bool            `json:"position_verified"`
	PositionContracts int             `json:"position_contracts"`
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
	TradingDate       string                             `json:"trading_date"`
	OverallState      string                             `json:"overall_state"`
	Release           opsruntime.AgentPaperControlStatus `json:"release"`
	Steps             []StepObservation                  `json:"steps"`
	NextExpectedStep  *StepObservation                   `json:"next_expected_step,omitempty"`
	EndOfDayFlat      bool                               `json:"end_of_day_flat"`
	Reconciled        bool                               `json:"reconciled"`
	PositionContracts int                                `json:"position_contracts"`
	ScheduleTimers    map[string]bool                    `json:"schedule_timers"`
	Unknowns          []string                           `json:"unknowns"`
	Simulation        bool                               `json:"simulation"`
	LiveEffect        string                             `json:"live_effect"`
}

// Observe reduces canonical SQLite results plus a fresh Host snapshot into one
// answer. CloudWatch remains diagnostic and is not treated as formal Evidence.
func (p Plan) Observe(now time.Time, release opsruntime.AgentPaperControlStatus, states []opsruntime.AgentPaperStateRecord, results []agentpaper.DayResult, host *HostSnapshot) OperatingDayObservation {
	now = now.In(Taipei())
	day := now.Format(time.DateOnly)
	observation := OperatingDayObservation{TradingDate: day, OverallState: "pending", Release: release, Simulation: true, LiveEffect: "none"}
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
	for _, state := range states {
		switch state.State {
		case "premarket_decision_accepted":
			completed["premarket_decision"] = true
		case "opening_window_reached":
			completed["session"] = true
			completed["opening_observation"] = true
		case "agent_entry_reduced_to_cash", "agent_entry_submitted", "agent_entry_reconciled":
			completed["earliest_entry"] = true
		case "intraday_decision_applied":
			completed["intraday_decision"] = true
			completed["intraday_apply"] = true
		case "agent_exit_reconciled":
			completed["primary_flatten"] = true
		case "agent_end_of_day_safety_completed":
			completed["independent_safety"] = true
		}
	}
	for index := range observation.Steps {
		if completed[observation.Steps[index].ID] {
			observation.Steps[index].State = StepSucceeded
		}
	}
	for _, result := range results {
		if result.TradingDate != day {
			continue
		}
		observation.EndOfDayFlat = result.EndOfDayFlat
		observation.Reconciled = result.Reconciled
		if result.IntradayRechecked && result.EndOfDayFlat && result.Reconciled {
			observation.OverallState = "flat_reconciled"
			for index := range observation.Steps {
				observation.Steps[index].State = StepSucceeded
			}
		}
	}
	if host == nil || host.CapturedAt.IsZero() || now.Sub(host.CapturedAt.In(Taipei())) > 10*time.Minute {
		observation.Unknowns = append(observation.Unknowns, "fresh_host_snapshot")
	} else if !host.PositionVerified {
		observation.Unknowns = append(observation.Unknowns, "paper_position")
	} else {
		observation.PositionContracts = host.PositionContracts
	}
	if host == nil || len(host.Timers) == 0 {
		observation.Unknowns = append(observation.Unknowns, "systemd_timers")
	} else {
		observation.ScheduleTimers = host.Timers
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
	if len(observation.Unknowns) > 0 && observation.OverallState != "flat_reconciled" {
		observation.OverallState = "unknown"
	}
	return observation
}
