package paperday

import (
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestObservationAnswersTheWholeSafeDay(t *testing.T) {
	plan := validTestPlan(t)
	now := time.Date(2026, 8, 25, 13, 50, 0, 0, Taipei())
	status := opsruntime.AgentPaperControlStatus{ReleaseID: "release", ReleaseState: "canary", IntegrityValid: true}
	result := agentpaper.DayResult{TradingDate: "2026-08-25", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true}
	host := &HostSnapshot{CapturedAt: now, PositionVerified: true, PositionContracts: 0, Timers: map[string]bool{"premarket": true, "session": true, "intraday": true, "eod": true}}
	observation := plan.Observe(now, status, nil, []agentpaper.DayResult{result}, host)
	if observation.OverallState != "flat_reconciled" || len(observation.Unknowns) != 0 || observation.PositionContracts != 0 {
		t.Fatalf("observation=%+v", observation)
	}
}

func TestObservationDoesNotGuessMissingHostState(t *testing.T) {
	plan := validTestPlan(t)
	now := time.Date(2026, 8, 25, 9, 0, 0, 0, Taipei())
	observation := plan.Observe(now, opsruntime.AgentPaperControlStatus{IntegrityValid: true}, nil, nil, nil)
	if observation.OverallState != "unknown" || len(observation.Unknowns) == 0 {
		t.Fatalf("observation=%+v", observation)
	}
}
