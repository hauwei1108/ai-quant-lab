package agentpaper

import (
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"
)

// The fixed daily Paper lane and the single-day Trial are gone: a Context
// without the daily schema marker is not executable, whatever else it says.
func TestLoadExecutionContextRejectsAContextWithoutADailySchema(t *testing.T) {
	root := t.TempDir()
	contextPath := filepath.Join(root, "runtime-context.json")
	raw := []byte(`{"context_schema_version":3,"context_id":"tmf-agent-paper-canary","version":"1.3.0","task_id":"tmf-agent-paper-canary-operational-release","mode":"paper","status":"active","product":"TMF","execution_session":"day","maximum_total_contracts":1,"maximum_planned_loss_twd":4000}`)
	if err := os.WriteFile(contextPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	now := taipeiTime(t, "2026-08-14T08:30:00+08:00")
	image := "sha256:" + testSHA
	if _, _, err := LoadExecutionContext(contextPath, root, image, now); !errors.Is(err, ErrSessionInvalid) {
		t.Fatalf("a fixed-lane Context must be rejected: %v", err)
	}
	trial := []byte(`{"trial_context_schema_version":1,"context_id":"qualified-single-day-paper-trial","version":"1.0.0","mode":"paper","status":"active"}`)
	if err := os.WriteFile(contextPath, trial, 0o600); err != nil {
		t.Fatal(err)
	}
	for _, load := range []func(string, string, string, time.Time) (ExecutionContext, string, error){LoadExecutionContext, LoadControlRehearsalContext} {
		if _, _, err := load(contextPath, root, image, now); !errors.Is(err, ErrSessionInvalid) {
			t.Fatalf("a retired Trial Context must be rejected: %v", err)
		}
	}
	if kind := (ExecutionContext{}).ProfileKind(); kind != "" {
		t.Fatalf("an empty Context has no profile kind: %q", kind)
	}
}
