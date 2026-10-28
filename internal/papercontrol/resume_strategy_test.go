package papercontrol

import (
	"context"
	"testing"
	"time"
)

func TestResumeStrategyIsOwnerCommandRoutedToTheBoundedRuntime(t *testing.T) {
	f := newDecisionFixture(t)
	calls := 0
	f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, c Command) (CommandResult, error) {
		calls++
		if c.Name != "docker" || decisionCommand(c.Args, "paper-portfolio") != "resume-strategy" || decisionArg(c.Args, "--environment") != "paper" || decisionArg(c.Args, "--repository-root") != "/opt/aiql" || decisionArg(c.Args, "--db") != "/var/lib/aiql/runtime.sqlite3" || decisionArg(c.Args, "--strategy-id") != "tmf-bank" || decisionArg(c.Args, "--strategy-version") != "0.1.0" || decisionArg(c.Args, "--task-context") != "" || c.Timeout <= 0 || c.Timeout > 170*time.Second {
			t.Fatal("resume-strategy escaped the canonical bounded runtime call", c.Args, c.Timeout)
		}
		return recoveryTestObject(recoveryObject{"status": "resumed", "live_effect": "none"}), nil
	})
	value, err := f.c.Execute(context.Background(), []string{"resume-strategy", "tmf-bank", "0.1.0"})
	if err != nil || calls != 1 {
		t.Fatal(err, calls)
	}
	if object, ok := value.(recoveryObject); !ok || object["status"] != "resumed" {
		t.Fatalf("resume result = %#v", value)
	}
	for _, args := range [][]string{{"resume-strategy", "tmf-bank"}, {"resume-strategy", "tmf-bank", "0.1.0", "extra"}, {"resume-strategy", "../etc", "0.1.0"}, {"resume-strategy", "tmf-bank", "0.1.0 --x"}} {
		if _, err = f.c.Execute(context.Background(), args); err == nil {
			t.Fatalf("malformed resume-strategy %v was accepted", args)
		}
	}
	if calls != 1 {
		t.Fatal("rejected arguments reached the runtime")
	}
}
