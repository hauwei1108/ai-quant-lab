package agentpaperexecution

import (
	"context"
	"errors"
	"io"
	"net"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
)

func TestSnapshotErrorEnvelopePreservesSafeFailureCode(t *testing.T) {
	root := t.TempDir()
	host := &fakeHostTool{results: []hosttool.Result{{ExitCode: 4, Stdout: []byte(`{"schema_version":"1","tool":"broker","command":"simulation-snapshot","status":"error","data":null,"error":{"code":"simulation_snapshot_failed","message":"private provider content"}}`)}}}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: root + "/workspace", CycleID: "agent-paper-20260911", TaskID: "fixture", HostTool: host})
	if err != nil {
		t.Fatal(err)
	}
	defer broker.Cleanup()
	_, err = broker.Snapshot(context.Background(), "agent-paper-20260911")
	if err == nil || !strings.Contains(err.Error(), "simulation_snapshot_failed") || strings.Contains(err.Error(), "private provider") {
		t.Fatalf("safe provider code lost: %v", err)
	}
}

type snapshotRetryBroker struct {
	recordingBroker
	at              time.Time
	calls, failures int
	protocol        bool
	retryDeadline   time.Time
}

func (b *snapshotRetryBroker) Snapshot(ctx context.Context, _ string) (AccountSnapshot, error) {
	if err := ctx.Err(); err != nil {
		return AccountSnapshot{}, err
	}
	b.calls++
	if b.calls == 2 {
		b.retryDeadline, _ = ctx.Deadline()
	}
	if b.calls <= b.failures {
		if b.protocol {
			return AccountSnapshot{}, ErrBrokerStateUnknown
		}
		return AccountSnapshot{}, &net.OpError{Op: "read", Net: "unix", Err: io.ErrUnexpectedEOF}
	}
	return snapshotFixture(b.at, 0, 0), nil
}

func TestPositionPollRetriesOnlyOneTransportRead(t *testing.T) {
	at := time.Date(2026, 9, 11, 8, 40, 0, 0, taipei())
	for _, tc := range []struct {
		name      string
		failures  int
		protocol  bool
		wantCalls int
		wantError bool
	}{
		{"transient", 1, false, 2, false}, {"persistent", 3, false, 2, true}, {"invalid_evidence", 1, true, 1, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			broker := &snapshotRetryBroker{at: at, failures: tc.failures, protocol: tc.protocol}
			executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260911", TaskID: "fixture", Broker: broker, Journal: &recordingJournal{}, Now: func() time.Time { return at }})
			if err != nil {
				t.Fatal(err)
			}
			position, err := executor.HasPosition(context.Background())
			if (err != nil) != tc.wantError || broker.calls != tc.wantCalls || position {
				t.Fatalf("calls=%d position=%v err=%v", broker.calls, position, err)
			}
			if len(broker.orders) != 0 {
				t.Fatal("snapshot retry submitted an order")
			}
			if tc.wantCalls == 2 && (broker.retryDeadline.IsZero() || time.Until(broker.retryDeadline) > 3*time.Second) {
				t.Fatal("retry has no three-second bound")
			}
			if tc.wantError && !errors.Is(err, ErrBrokerStateUnknown) {
				t.Fatalf("uncertainty was not preserved: %v", err)
			}
		})
	}
}

func TestPositionPollNeverRetriesCancellationOrFutureEvidence(t *testing.T) {
	if snapshotTransportFailure(&net.OpError{Op: "dial", Net: "unix", Err: os.ErrPermission}) {
		t.Fatal("permission failure was marked retryable")
	}
	at := time.Date(2026, 9, 11, 8, 40, 0, 0, taipei())
	broker := &snapshotRetryBroker{at: at.Add(time.Second)}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260911", TaskID: "fixture", Broker: broker, Journal: &recordingJournal{}, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = executor.HasPosition(context.Background()); err == nil || broker.calls != 1 {
		t.Fatalf("future evidence accepted/retried: %v", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	broker.calls = 0
	if _, err = executor.HasPosition(ctx); !errors.Is(err, context.Canceled) || broker.calls != 0 {
		t.Fatalf("cancelled read retried: %v", err)
	}
}
