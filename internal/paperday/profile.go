package paperday

import (
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

// ExecutionProfile concentrates the Paper-day choices that vary by an already
// validated Context. Runtime callers use its Plan instead of
// learning which Context kind they hold.
type ExecutionProfile struct {
	plan    Plan
	planSHA string
	session string
}

// LoadDefaultExecutionProfile is the daily plan without a Context: the only
// callers are observation without a valid Context and the emergency safety
// path, neither of which can open exposure.
func LoadDefaultExecutionProfile(repositoryRoot string) (ExecutionProfile, error) {
	plan, sha, err := LoadDaily(repositoryRoot)
	if err != nil {
		return ExecutionProfile{}, err
	}
	return ExecutionProfile{plan: plan, planSHA: sha, session: "day"}, nil
}

func LoadExecutionProfile(repositoryRoot string, context agentpaper.ExecutionContext) (ExecutionProfile, error) {
	if context.IsDailySelection() {
		plan, sha, err := LoadDaily(repositoryRoot)
		if err != nil {
			return ExecutionProfile{}, err
		}
		return ExecutionProfile{plan: plan, planSHA: sha, session: context.ExecutionSession()}, nil
	}
	return LoadDefaultExecutionProfile(repositoryRoot)
}

func (p ExecutionProfile) Plan() Plan         { return p.plan }
func (p ExecutionProfile) PlanSHA256() string { return p.planSHA }
func (p Plan) ValidateForContext(agentpaper.ExecutionContext) error {
	return p.Validate()
}
