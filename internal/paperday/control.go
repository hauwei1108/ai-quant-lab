package paperday

import (
	"fmt"
	"time"
)

type Action string

const (
	ActionPremarketDecision Action = "premarket-decision"
	ActionSession           Action = "session"
	ActionIntradayDecision  Action = "intraday-decision"
	ActionEODSafety         Action = "eod-safety"
	ActionFailureSafety     Action = "failure-safety"
)

type RiskPosture string

const (
	RiskPostureSelectInitial  RiskPosture = "select_initial"
	RiskPostureMaintainReduce RiskPosture = "maintain_or_reduce"
	RiskPostureSafetyFlatten  RiskPosture = "safety_flatten"
	RiskPostureObserveOnly    RiskPosture = "observe_only"
)

type Directive struct {
	Action        Action      `json:"action"`
	DueAt         time.Time   `json:"due_at"`
	DeadlineAt    time.Time   `json:"deadline_at"`
	RiskPosture   RiskPosture `json:"risk_posture"`
	MissingEffect string      `json:"missing_effect"`
	Independent   bool        `json:"independent"`
}

// Resolve is the only executable clock policy. systemd may wake the Runtime,
// but it cannot make a late action valid or restate its fallback.
func (p Plan) Resolve(action Action, now time.Time) (Directive, error) {
	if err := p.validate(p.trial); err != nil {
		return Directive{}, err
	}
	now = now.In(Taipei())
	directive := Directive{Action: action}
	switch action {
	case ActionPremarketDecision:
		directive.DueAt = p.Phases.PremarketDecision.DueAt.On(now, Taipei())
		directive.DeadlineAt = p.Phases.PremarketDecision.DeadlineAt.On(now, Taipei())
		directive.RiskPosture = RiskPostureSelectInitial
		directive.MissingEffect = p.Phases.PremarketDecision.MissingEffect
	case ActionSession:
		directive.DueAt = p.Phases.Session.StartAt.On(now, Taipei())
		directive.DeadlineAt = p.Phases.Session.OpeningObservationAt.On(now, Taipei())
		directive.RiskPosture = RiskPostureMaintainReduce
		directive.MissingEffect = "cash"
	case ActionIntradayDecision:
		directive.DueAt = p.Phases.IntradayDecision.DueAt.On(now, Taipei())
		directive.DeadlineAt = p.Phases.IntradayDecision.DeadlineAt.On(now, Taipei())
		directive.RiskPosture = RiskPostureMaintainReduce
		directive.MissingEffect = p.Phases.IntradayDecision.MissingWithPositionEffect
		if p.Phases.IntradayDecision.AdviceOnly {
			directive.RiskPosture = RiskPostureObserveOnly
		}
	case ActionEODSafety:
		directive.DueAt = p.Phases.Close.IndependentSafetyAt.On(now, Taipei())
		directive.DeadlineAt = p.Phases.Close.IndependentSafetyDeadlineAt.On(now, Taipei())
		directive.RiskPosture = RiskPostureSafetyFlatten
		directive.MissingEffect = "pause_and_recovery_gate"
		directive.Independent = true
	case ActionFailureSafety:
		directive.DueAt = p.Phases.Session.StartAt.On(now, Taipei())
		directive.DeadlineAt = p.Phases.Close.FailureSafetyDeadlineAt.On(now, Taipei())
		directive.RiskPosture = RiskPostureSafetyFlatten
		directive.MissingEffect = "pause_and_recovery_gate"
		directive.Independent = true
	default:
		return Directive{}, fmt.Errorf("%w: unknown action", ErrPlanInvalid)
	}
	deadlinePassed := now.After(directive.DeadlineAt)
	if action == ActionPremarketDecision || action == ActionIntradayDecision {
		deadlinePassed = !now.Before(directive.DeadlineAt)
	}
	if now.Before(directive.DueAt) || deadlinePassed {
		return directive, fmt.Errorf("%w: %s is valid from %s through %s", ErrNotDue, action, directive.DueAt.Format(time.RFC3339), directive.DeadlineAt.Format(time.RFC3339))
	}
	return directive, nil
}

type TimerSpec struct {
	Action         Action `json:"action"`
	Unit           string `json:"unit"`
	Calendar       string `json:"on_calendar"`
	Persistent     bool   `json:"persistent"`
	TimeoutSeconds int    `json:"timeout_seconds,omitempty"`
}

// Timers is derived from the approved Plan; deploy/aws/template.yaml must not
// carry a second hand-written schedule.
func (p Plan) Timers() ([]TimerSpec, error) {
	if err := p.validate(p.trial); err != nil {
		return nil, err
	}
	clock := func(value ClockTime) string {
		return fmt.Sprintf("Mon..Fri *-*-* %02d:%02d:00 Asia/Taipei", value.Hour, value.Minute)
	}
	units := []string{
		"aiql-agent-paper-decision-premarket",
		"aiql-agent-paper-session",
		"aiql-agent-paper-decision-intraday",
		"aiql-agent-paper-eod",
	}
	if p.trial {
		units = []string{
			"aiql-qualified-paper-trial-decision-premarket",
			"aiql-qualified-paper-trial-session",
			"aiql-qualified-paper-trial-decision-intraday",
			"aiql-qualified-paper-trial-eod",
		}
	}
	sessionMinutes := (p.Phases.Close.IndependentSafetyAt.Hour*60 + p.Phases.Close.IndependentSafetyAt.Minute) - (p.Phases.Session.StartAt.Hour*60 + p.Phases.Session.StartAt.Minute) + p.Operation.SessionTimeoutGraceMinutes
	return []TimerSpec{
		{Action: ActionPremarketDecision, Unit: units[0], Calendar: clock(p.Phases.PremarketDecision.DueAt), Persistent: true},
		{Action: ActionSession, Unit: units[1], Calendar: clock(p.Phases.Session.StartAt), Persistent: false, TimeoutSeconds: sessionMinutes * 60},
		{Action: ActionIntradayDecision, Unit: units[2], Calendar: clock(p.Phases.IntradayDecision.DueAt), Persistent: true},
		{Action: ActionEODSafety, Unit: units[3], Calendar: clock(p.Phases.Close.IndependentSafetyAt), Persistent: false},
	}, nil
}
