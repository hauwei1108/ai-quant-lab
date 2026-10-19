package papercontrol

import (
	"context"
	"strings"
	"testing"
	"time"
)

func TestControllerRechecksInputBoundaryBeforeOpen(t *testing.T) {
	for _, fault := range []string{"gate", "deadline", "binding"} {
		t.Run(fault, func(t *testing.T) {
			f := newDecisionFixture(t)
			f.now = time.Date(2026, 10, 13, 8, 47, 0, 0, f.now.Location())
			opened := 0
			r := recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
				if decisionCommand(c.Args, "paper-day") == "ensure-decision" {
					switch fault {
					case "gate":
						f.write(f.c.recovery.gate, []byte("foreign safety gate"))
					case "deadline":
						f.now = f.now.Add(11 * time.Minute)
					case "binding":
						f.binding.ProgramSHA256 = strings.Repeat("c", 64)
					}
					return recoveryTestObject(map[string]any{"status": "ready"}), nil
				}
				if decisionCommand(c.Args, "paper-portfolio") == "open-daily" {
					opened++
					return recoveryTestObject(map[string]any{"status": "filled"}), nil
				}
				return f.run(ctx, c)
			})
			f.c.cfg.Runner = r
			f.c.recovery.cfg.Runner = r
			_, err := f.c.Tick(context.Background())
			if err == nil || opened != 0 {
				t.Fatalf("input proof not rechecked: fault=%s opened=%d error=%v", fault, opened, err)
			}
		})
	}
}
