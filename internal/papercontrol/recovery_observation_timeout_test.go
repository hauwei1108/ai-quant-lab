package papercontrol

import (
	"context"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestObserveBoundsStatusTransportInsideShortRuntimeSample(t *testing.T) {
	f := newRecoveryFixture(t)
	base := f.r.cfg.Runner
	blocked := false
	f.r.cfg.Runner = recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		if strings.Contains(strings.Join(c.Args, " "), "paper-portfolio status") {
			deadline, ok := ctx.Deadline()
			if !ok || time.Until(deadline) > 2*time.Second {
				t.Fatal("status sample has no short deadline")
			}
			blocked = true
			<-ctx.Done()
			return CommandResult{}, ctx.Err()
		}
		return base.Run(ctx, c)
	})
	result, err := f.r.Observe(context.Background())
	if err != nil || !blocked || result["status"] != "unknown" || result["reason"] != "portfolio_observation_timeout" || f.locks.Owned(filepath.Join(f.r.host, "portfolio-runtime.lock")) {
		t.Fatal(result, err)
	}
	f.assertNoToggle()
	f.assertClean()
}
