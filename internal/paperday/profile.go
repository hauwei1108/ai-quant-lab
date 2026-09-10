package paperday

import (
	"fmt"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

// ExecutionProfile concentrates the Paper-day choices that vary by an already
// validated Context. Runtime callers use its Plan and Prompt instead of
// learning whether the Context was fixed daily Paper or a one-day Trial.
type ExecutionProfile struct {
	plan       Plan
	planSHA    string
	promptRoot string
}

type PromptSpec struct {
	Name    string
	Version string
}

func LoadDefaultExecutionProfile(repositoryRoot string) (ExecutionProfile, error) {
	plan, sha, err := Load(repositoryRoot)
	if err != nil {
		return ExecutionProfile{}, err
	}
	return ExecutionProfile{plan: plan, planSHA: sha, promptRoot: "agent-paper"}, nil
}

func LoadExecutionProfile(repositoryRoot string, context agentpaper.ExecutionContext) (ExecutionProfile, error) {
	if context.IsDailySelection() {
		plan, sha, err := LoadDaily(repositoryRoot)
		if err != nil {
			return ExecutionProfile{}, err
		}
		return ExecutionProfile{plan: plan, planSHA: sha, promptRoot: "agent-paper-daily"}, nil
	}
	if context.ProfileKind() == agentpaper.ExecutionProfileTrial {
		plan, sha, err := LoadTrial(repositoryRoot)
		if err != nil {
			return ExecutionProfile{}, err
		}
		return ExecutionProfile{plan: plan, planSHA: sha, promptRoot: "agent-paper-trial"}, nil
	}
	return LoadDefaultExecutionProfile(repositoryRoot)
}

func (p ExecutionProfile) Plan() Plan         { return p.plan }
func (p ExecutionProfile) PlanSHA256() string { return p.planSHA }

func (p ExecutionProfile) Prompt(phase agentpaper.Phase) (PromptSpec, error) {
	if phase != agentpaper.PhasePremarket && phase != agentpaper.PhaseIntraday {
		return PromptSpec{}, fmt.Errorf("%w: unsupported prompt phase", ErrPlanInvalid)
	}
	if p.promptRoot == "agent-paper-trial" {
		return PromptSpec{Name: p.promptRoot + "-" + string(phase) + "-1.0.0.md", Version: "1.0.0"}, nil
	}
	if p.promptRoot == "agent-paper" {
		return PromptSpec{Name: p.promptRoot + "-" + string(phase) + "-1.3.0.md", Version: "1.3.0"}, nil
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
