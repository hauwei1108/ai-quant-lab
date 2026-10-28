package papercontrol

import (
	"context"
	"testing"
	"time"
)

func TestTimelineShadowUsesReadOnlyShadowLedgerRuntime(t *testing.T) {
	f := newDecisionFixture(t)
	calls := 0
	f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, c Command) (CommandResult, error) {
		calls++
		if c.Name != "docker" || decisionCommand(c.Args, "paper-portfolio") != "shadow-ledger" || decisionArg(c.Args, "--environment") != "paper" || decisionArg(c.Args, "--repository-root") != "/opt/aiql" || decisionArg(c.Args, "--db") != "/var/lib/aiql/runtime.sqlite3" || decisionArg(c.Args, "--trading-date") != "2026-10-29" || c.Timeout <= 0 || c.Timeout > 170*time.Second {
			t.Fatal("shadow ledger escaped the canonical bounded read", c.Args, c.Timeout)
		}
		return recoveryTestObject(recoveryObject{"status": "ok", "trading_date": "2026-10-29", "records": []any{}, "live_effect": "none"}), nil
	})
	value, err := f.c.Execute(context.Background(), []string{"timeline", "2026-10-29/shadow"})
	if err != nil || calls != 1 {
		t.Fatal(err, calls)
	}
	if object, ok := value.(recoveryObject); !ok || object["status"] != "ok" {
		t.Fatalf("shadow ledger result = %#v", value)
	}
	if _, err = f.c.Execute(context.Background(), []string{"timeline", "2026-10-29/shadow/extra"}); err == nil {
		t.Fatal("malformed shadow timeline argument was accepted")
	}
}
