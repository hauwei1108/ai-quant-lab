package paperday

import (
	"path/filepath"
	"runtime"
	"testing"
)

func TestDefaultExecutionProfileKeepsFixedPlan(t *testing.T) {
	_, source, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("caller unavailable")
	}
	root := filepath.Clean(filepath.Join(filepath.Dir(source), "..", ".."))
	profile, err := LoadDefaultExecutionProfile(root)
	if err != nil {
		t.Fatal(err)
	}
	if profile.Plan().ID != "paper-day-plan" || len(profile.PlanSHA256()) != 64 {
		t.Fatalf("profile=%+v", profile)
	}
}
