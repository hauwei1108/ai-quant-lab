// Package paperday owns the complete Experimental Paper operating-day policy.
// Callers select a closed action; they do not restate schedule, strategy, or
// risk authority.
package paperday

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"time"

	"gopkg.in/yaml.v3"
)

const PlanPath = "workspace/automation/definitions/tmf-agent-paper-day-plan-2.0.0.yaml"
const TrialPlanPath = "workspace/automation/definitions/qualified-single-day-paper-trial-day-plan-1.0.0.yaml"

var (
	ErrPlanInvalid       = errors.New("Paper day plan invalid")
	ErrAuthorityExceeded = errors.New("Paper day authority exceeded")
	ErrNotDue            = errors.New("Paper day action not due")
)

type ClockTime struct {
	Hour   int
	Minute int
}

func (t *ClockTime) UnmarshalYAML(node *yaml.Node) error {
	parsed, err := time.Parse("15:04", node.Value)
	if err != nil {
		return fmt.Errorf("%w: invalid clock time", ErrPlanInvalid)
	}
	t.Hour, t.Minute = parsed.Hour(), parsed.Minute()
	return nil
}

func (t ClockTime) On(day time.Time, location *time.Location) time.Time {
	return time.Date(day.Year(), day.Month(), day.Day(), t.Hour, t.Minute, 0, 0, location)
}

type Plan struct {
	trial         bool
	SchemaVersion int    `yaml:"paper_day_plan_schema_version"`
	ID            string `yaml:"plan_id"`
	Version       string `yaml:"version"`
	Timezone      string `yaml:"timezone"`
	Mode          string `yaml:"mode"`
	Simulation    bool   `yaml:"simulation"`
	LiveEffect    string `yaml:"live_effect"`
	Strategy      struct {
		SelectionMode string `yaml:"selection_mode"`
		ID            string `yaml:"id"`
		Version       string `yaml:"version"`
		RequiredStage string `yaml:"required_stage"`
	} `yaml:"strategy"`
	Limits struct {
		MaximumTotalContracts int     `yaml:"maximum_total_contracts"`
		MaximumPlannedLossTWD float64 `yaml:"maximum_planned_loss_twd"`
		MaximumSwitchesPerDay int     `yaml:"maximum_switches_per_day"`
	} `yaml:"limits"`
	Phases struct {
		PremarketDecision struct {
			DueAt          ClockTime `yaml:"due_at"`
			DeadlineAt     ClockTime `yaml:"deadline_at"`
			AllowedActions []string  `yaml:"allowed_actions"`
			MissingEffect  string    `yaml:"missing_effect"`
		} `yaml:"premarket_decision"`
		Session struct {
			StartAt                   ClockTime `yaml:"start_at"`
			OpeningObservationAt      ClockTime `yaml:"opening_observation_at"`
			EarliestEntryAt           ClockTime `yaml:"earliest_entry_at"`
			ProtectiveStopPollSeconds int       `yaml:"protective_stop_poll_seconds"`
		} `yaml:"session"`
		IntradayDecision struct {
			DueAt                        ClockTime `yaml:"due_at"`
			DeadlineAt                   ClockTime `yaml:"deadline_at"`
			ApplyAt                      ClockTime `yaml:"apply_at"`
			AllowedActions               []string  `yaml:"allowed_actions"`
			MissingWithPositionEffect    string    `yaml:"missing_with_position_effect"`
			MissingWithoutPositionEffect string    `yaml:"missing_without_position_effect"`
		} `yaml:"intraday_decision"`
		Close struct {
			PrimaryFlattenAt            ClockTime `yaml:"primary_flatten_at"`
			IndependentSafetyAt         ClockTime `yaml:"independent_safety_at"`
			IndependentSafetyDeadlineAt ClockTime `yaml:"independent_safety_deadline_at"`
			FailureSafetyDeadlineAt     ClockTime `yaml:"failure_safety_deadline_at"`
			RequiredPosition            int       `yaml:"required_position"`
			ExternalReconciliation      string    `yaml:"external_reconciliation"`
		} `yaml:"close"`
	} `yaml:"phases"`
	Schedules struct {
		RuntimeID               string `yaml:"runtime_id"`
		FailureSafetyID         string `yaml:"failure_safety_id"`
		EndOfDaySafetyID        string `yaml:"end_of_day_safety_id"`
		WatchdogIntervalMinutes int    `yaml:"watchdog_interval_minutes"`
	} `yaml:"schedules"`
	Operation struct {
		Duration                    string `yaml:"duration"`
		SessionTimeoutGraceMinutes  int    `yaml:"session_timeout_grace_minutes"`
		MarketClosedEffect          string `yaml:"market_closed_effect"`
		SafeDayKeepsFutureSchedules bool   `yaml:"safe_day_keeps_future_schedules_active"`
		SafetyUnknownEffect         string `yaml:"safety_unknown_effect"`
		MissedScheduleBackfill      string `yaml:"missed_schedule_backfill"`
	} `yaml:"operation"`
	RecoveryOverride struct {
		Date                string `yaml:"date"`
		PerformanceEligible bool   `yaml:"performance_eligible"`
		PremarketDecision   struct {
			DueAt      ClockTime `yaml:"due_at"`
			DeadlineAt ClockTime `yaml:"deadline_at"`
		} `yaml:"premarket_decision"`
		Session struct {
			StartAt              ClockTime `yaml:"start_at"`
			OpeningObservationAt ClockTime `yaml:"opening_observation_at"`
			EarliestEntryAt      ClockTime `yaml:"earliest_entry_at"`
		} `yaml:"session"`
	} `yaml:"recovery_override"`
}

func Load(repositoryRoot string) (Plan, string, error) {
	return load(repositoryRoot, PlanPath, false)
}

func LoadTrial(repositoryRoot string) (Plan, string, error) {
	return load(repositoryRoot, TrialPlanPath, true)
}

func load(repositoryRoot, relative string, trial bool) (Plan, string, error) {
	raw, err := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(relative)))
	if err != nil {
		return Plan{}, "", fmt.Errorf("%w: read canonical plan", ErrPlanInvalid)
	}
	var plan Plan
	if err = yaml.Unmarshal(raw, &plan); err != nil {
		return Plan{}, "", fmt.Errorf("%w: parse canonical plan", ErrPlanInvalid)
	}
	plan.trial = trial
	if err = plan.validate(trial); err != nil {
		return Plan{}, "", err
	}
	digest := sha256.Sum256(raw)
	return plan, hex.EncodeToString(digest[:]), nil
}

func (p Plan) Validate() error {
	return p.validate(false)
}

func (p Plan) ValidateTrial() error { return p.validate(true) }

func (p Plan) validate(trial bool) error {
	if trial {
		if p.SchemaVersion != 1 || p.ID != "qualified-single-day-paper-trial" || p.Version != "1.0.0" || p.Timezone != "Asia/Taipei" || p.Mode != "paper" || !p.Simulation || p.LiveEffect != "none" {
			return fmt.Errorf("%w: trial identity", ErrPlanInvalid)
		}
		if p.Strategy.SelectionMode != "trial_context" || p.Strategy.ID != "" || p.Strategy.Version != "" || p.Strategy.RequiredStage != "experimental_paper" || p.Limits.MaximumTotalContracts != 1 || p.Limits.MaximumPlannedLossTWD != 6000 || p.Limits.MaximumSwitchesPerDay != 0 {
			return fmt.Errorf("%w: trial strategy and limits", ErrAuthorityExceeded)
		}
	} else {
		if p.SchemaVersion != 1 || p.ID != "tmf-agent-paper-day-plan" || p.Version != "2.0.0" || p.Timezone != "Asia/Taipei" || p.Mode != "paper" || !p.Simulation || p.LiveEffect != "none" {
			return fmt.Errorf("%w: identity", ErrPlanInvalid)
		}
		if p.Strategy.SelectionMode != "fixed" || p.Strategy.ID != "tmf-foreign-options-agreement-only" || p.Strategy.Version != "0.1.0" || p.Strategy.RequiredStage != "experimental_paper" || p.Limits.MaximumTotalContracts != 1 || p.Limits.MaximumPlannedLossTWD != 4000 || p.Limits.MaximumSwitchesPerDay != 0 {
			return fmt.Errorf("%w: fixed strategy and hard limits", ErrAuthorityExceeded)
		}
	}
	ordered := []ClockTime{
		p.Phases.PremarketDecision.DueAt,
		p.Phases.PremarketDecision.DeadlineAt,
		p.Phases.Session.OpeningObservationAt,
		p.Phases.Session.EarliestEntryAt,
		p.Phases.IntradayDecision.DueAt,
		p.Phases.IntradayDecision.DeadlineAt,
		p.Phases.Close.PrimaryFlattenAt,
		p.Phases.Close.IndependentSafetyAt,
		p.Phases.Close.IndependentSafetyDeadlineAt,
		p.Phases.Close.FailureSafetyDeadlineAt,
	}
	for index := 1; index < len(ordered); index++ {
		before, after := ordered[index-1], ordered[index]
		if after.Hour*60+after.Minute <= before.Hour*60+before.Minute {
			return fmt.Errorf("%w: phase order", ErrPlanInvalid)
		}
	}
	if p.Phases.Session.StartAt != p.Phases.PremarketDecision.DeadlineAt || p.Phases.IntradayDecision.ApplyAt != p.Phases.IntradayDecision.DeadlineAt || p.Phases.Session.ProtectiveStopPollSeconds != 60 || p.Phases.Close.RequiredPosition != 0 || p.Phases.Close.ExternalReconciliation != "required" {
		return fmt.Errorf("%w: runtime safety", ErrPlanInvalid)
	}
	if !trial && (p.Phases.Close.PrimaryFlattenAt != (ClockTime{Hour: 13, Minute: 43}) || p.Phases.Close.IndependentSafetyAt != (ClockTime{Hour: 13, Minute: 44})) {
		return fmt.Errorf("%w: daily flatten attempts must start before the 13:45 day-session close", ErrPlanInvalid)
	}
	if !trial {
		if p.Phases.PremarketDecision.DueAt != (ClockTime{Hour: 8, Minute: 15}) || p.Phases.PremarketDecision.DeadlineAt != (ClockTime{Hour: 8, Minute: 35}) || p.Phases.Session.StartAt != (ClockTime{Hour: 8, Minute: 35}) || p.Phases.Session.OpeningObservationAt != (ClockTime{Hour: 8, Minute: 46}) || p.Phases.Session.EarliestEntryAt != (ClockTime{Hour: 8, Minute: 47}) {
			return fmt.Errorf("%w: recurring daily schedule", ErrPlanInvalid)
		}
		recovery := p.RecoveryOverride
		if recovery.Date != "2026-09-04" || recovery.PerformanceEligible || recovery.PremarketDecision.DueAt != (ClockTime{Hour: 8, Minute: 50}) || recovery.PremarketDecision.DeadlineAt != (ClockTime{Hour: 9, Minute: 10}) || recovery.Session.StartAt != recovery.PremarketDecision.DeadlineAt || recovery.Session.OpeningObservationAt != (ClockTime{Hour: 9, Minute: 11}) || recovery.Session.EarliestEntryAt != (ClockTime{Hour: 9, Minute: 12}) {
			return fmt.Errorf("%w: bounded recovery override", ErrPlanInvalid)
		}
	}
	if !sameStrings(p.Phases.PremarketDecision.AllowedActions, []string{"cash", "enter"}) || p.Phases.PremarketDecision.MissingEffect != "cash" || !sameStrings(p.Phases.IntradayDecision.AllowedActions, []string{"flatten", "hold"}) || p.Phases.IntradayDecision.MissingWithPositionEffect != "flatten" || p.Phases.IntradayDecision.MissingWithoutPositionEffect != "cash" {
		return fmt.Errorf("%w: fail-closed decisions", ErrPlanInvalid)
	}
	if (!trial && (p.Schedules.RuntimeID != "agent-paper-aws-runtime" || p.Schedules.FailureSafetyID != "agent-paper-failure-safety" || p.Schedules.EndOfDaySafetyID != "agent-paper-eod-safety" || p.Operation.Duration != "until_human_pause_or_safety_failure" || !p.Operation.SafeDayKeepsFutureSchedules)) || (trial && (p.Schedules.RuntimeID != "qualified-paper-trial-runtime" || p.Schedules.FailureSafetyID != "qualified-paper-trial-failure-safety" || p.Schedules.EndOfDaySafetyID != "qualified-paper-trial-eod-safety" || p.Operation.Duration != "single_trading_day_then_paused" || p.Operation.SafeDayKeepsFutureSchedules)) || p.Schedules.WatchdogIntervalMinutes != 5 || p.Operation.SessionTimeoutGraceMinutes != 5 || p.Operation.MarketClosedEffect != "skipped_safe" || p.Operation.SafetyUnknownEffect != "pause_and_recovery_gate" || p.Operation.MissedScheduleBackfill != "forbidden" {
		return fmt.Errorf("%w: operating policy", ErrPlanInvalid)
	}
	return nil
}

// ForDate applies the single approved recovery-day timing override without
// changing the recurring weekday timer contract used after that date.
func (p Plan) ForDate(day time.Time) Plan {
	if p.trial || p.RecoveryOverride.Date == "" || day.In(Taipei()).Format(time.DateOnly) != p.RecoveryOverride.Date {
		return p
	}
	p.Phases.PremarketDecision.DueAt = p.RecoveryOverride.PremarketDecision.DueAt
	p.Phases.PremarketDecision.DeadlineAt = p.RecoveryOverride.PremarketDecision.DeadlineAt
	p.Phases.Session.StartAt = p.RecoveryOverride.Session.StartAt
	p.Phases.Session.OpeningObservationAt = p.RecoveryOverride.Session.OpeningObservationAt
	p.Phases.Session.EarliestEntryAt = p.RecoveryOverride.Session.EarliestEntryAt
	return p
}

func sameStrings(left, right []string) bool {
	leftCopy, rightCopy := append([]string(nil), left...), append([]string(nil), right...)
	sort.Strings(leftCopy)
	sort.Strings(rightCopy)
	if len(leftCopy) != len(rightCopy) {
		return false
	}
	for index := range leftCopy {
		if leftCopy[index] != rightCopy[index] {
			return false
		}
	}
	return true
}

func Taipei() *time.Location { return time.FixedZone("Asia/Taipei", 8*60*60) }
