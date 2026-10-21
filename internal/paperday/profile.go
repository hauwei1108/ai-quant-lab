package paperday

import (
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// ExecutionProfile concentrates the Paper-day choices that vary by an already
// validated Context. Runtime callers use its Plan and Prompt instead of
// learning whether the Context is the daily selection or a one-day Trial.
type ExecutionProfile struct {
	plan       Plan
	planSHA    string
	promptRoot string
	session    string
}

type SessionSchedule struct {
	TradingDate string
	Session     string
	OpenAt      time.Time
	ReviewAt    time.Time
	CloseAt     time.Time
}

type PromptSpec struct {
	Name    string
	Version string
}

// LoadDefaultExecutionProfile is the daily plan without a Context: the only
// callers are observation without a valid Context and the emergency safety
// path, neither of which can open exposure.
func LoadDefaultExecutionProfile(repositoryRoot string) (ExecutionProfile, error) {
	plan, sha, err := LoadDaily(repositoryRoot)
	if err != nil {
		return ExecutionProfile{}, err
	}
	return ExecutionProfile{plan: plan, planSHA: sha, promptRoot: "agent-paper-daily", session: "day"}, nil
}

func LoadExecutionProfile(repositoryRoot string, context agentpaper.ExecutionContext) (ExecutionProfile, error) {
	if context.IsDailySelection() {
		plan, sha, err := LoadDaily(repositoryRoot)
		if err != nil {
			return ExecutionProfile{}, err
		}
		return ExecutionProfile{plan: plan, planSHA: sha, promptRoot: "agent-paper-daily", session: context.ExecutionSession()}, nil
	}
	if context.ProfileKind() == agentpaper.ExecutionProfileTrial {
		plan, sha, err := LoadTrial(repositoryRoot)
		if err != nil {
			return ExecutionProfile{}, err
		}
		return ExecutionProfile{plan: plan, planSHA: sha, promptRoot: "agent-paper-trial", session: context.ExecutionSession()}, nil
	}
	return LoadDefaultExecutionProfile(repositoryRoot)
}

func (p ExecutionProfile) Plan() Plan               { return p.plan }
func (p ExecutionProfile) PlanSHA256() string       { return p.planSHA }
func (p ExecutionProfile) ExecutionSession() string { return p.session }

func (p ExecutionProfile) SessionSchedule(tradingDate string, calendar *tradingcalendar.Calendar) (SessionSchedule, error) {
	day, err := time.ParseInLocation(time.DateOnly, tradingDate, Taipei())
	if err != nil || day.Format(time.DateOnly) != tradingDate {
		return SessionSchedule{}, fmt.Errorf("%w: trading date", ErrPlanInvalid)
	}
	result := SessionSchedule{TradingDate: tradingDate, Session: p.session}
	switch p.session {
	case "day":
		result.OpenAt = p.plan.Phases.Session.EarliestEntryAt.On(day, Taipei())
		result.ReviewAt = p.plan.Phases.IntradayDecision.ApplyAt.On(day, Taipei())
		result.CloseAt = p.plan.Phases.Close.PrimaryFlattenAt.On(day, Taipei())
	case "night":
		if calendar == nil {
			return SessionSchedule{}, fmt.Errorf("%w: night calendar", ErrPlanInvalid)
		}
		window, windowErr := calendar.Window(day, "night")
		if windowErr != nil {
			return SessionSchedule{}, fmt.Errorf("%w: night window", ErrPlanInvalid)
		}
		at := func(clock ClockTime) time.Time {
			value := time.Date(window.OpenAt.Year(), window.OpenAt.Month(), window.OpenAt.Day(), clock.Hour, clock.Minute, 0, 0, Taipei())
			if value.Before(window.OpenAt) {
				value = value.AddDate(0, 0, 1)
			}
			return value
		}
		result.OpenAt = at(p.plan.Phases.Session.EarliestEntryAt)
		result.ReviewAt = at(p.plan.Phases.IntradayDecision.ApplyAt)
		result.CloseAt = at(p.plan.Phases.Close.PrimaryFlattenAt)
		if !window.Contains(result.OpenAt) || !window.Contains(result.ReviewAt) || !window.Contains(result.CloseAt) {
			return SessionSchedule{}, fmt.Errorf("%w: night schedule outside session", ErrPlanInvalid)
		}
	default:
		return SessionSchedule{}, fmt.Errorf("%w: execution session", ErrPlanInvalid)
	}
	if !result.OpenAt.Before(result.ReviewAt) || !result.ReviewAt.Before(result.CloseAt) {
		return SessionSchedule{}, fmt.Errorf("%w: execution schedule order", ErrPlanInvalid)
	}
	return result, nil
}

func (p ExecutionProfile) Prompt(phase agentpaper.Phase) (PromptSpec, error) {
	if phase != agentpaper.PhasePremarket && phase != agentpaper.PhaseIntraday {
		return PromptSpec{}, fmt.Errorf("%w: unsupported prompt phase", ErrPlanInvalid)
	}
	if p.promptRoot == "agent-paper-trial" {
		return PromptSpec{Name: p.promptRoot + "-" + string(phase) + "-1.1.0.md", Version: "1.1.0"}, nil
	}
	if p.promptRoot == "agent-paper-daily" {
		return PromptSpec{Name: p.promptRoot + "-" + string(phase) + "-1.0.0.md", Version: "1.0.0"}, nil
	}
	return PromptSpec{}, fmt.Errorf("%w: prompt profile", ErrPlanInvalid)
}

func (p Plan) ValidateForContext(context agentpaper.ExecutionContext) error {
	if context.ProfileKind() == agentpaper.ExecutionProfileTrial {
		return p.ValidateTrial()
	}
	return p.Validate()
}
