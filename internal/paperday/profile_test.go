package paperday

import (
	"path/filepath"
	"runtime"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func TestDefaultExecutionProfileKeepsFixedPlanAndPrompt(t *testing.T) {
	_, source, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("caller unavailable")
	}
	root := filepath.Clean(filepath.Join(filepath.Dir(source), "..", ".."))
	profile, err := LoadDefaultExecutionProfile(root)
	if err != nil {
		t.Fatal(err)
	}
	prompt, err := profile.Prompt(agentpaper.PhasePremarket)
	if err != nil {
		t.Fatal(err)
	}
	if profile.Plan().ID != "tmf-agent-paper-day-plan" || len(profile.PlanSHA256()) != 64 || prompt.Name != "agent-paper-premarket-1.2.0.md" || prompt.Version != "1.2.0" {
		t.Fatalf("profile=%+v prompt=%+v", profile, prompt)
	}
}

func TestTrialPromptIsConcentratedInTheExecutionProfile(t *testing.T) {
	profile := ExecutionProfile{promptRoot: "agent-paper-trial"}
	prompt, err := profile.Prompt(agentpaper.PhaseIntraday)
	if err != nil {
		t.Fatal(err)
	}
	if prompt.Name != "agent-paper-trial-intraday-1.0.0.md" || prompt.Version != "1.0.0" {
		t.Fatalf("prompt=%+v", prompt)
	}
}
