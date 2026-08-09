package runtimehosttest

import (
	"context"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimehost"
)

func TestHostStartsStopsAndReportsOfflineHealth(t *testing.T) {
	task := newBlockingTask()
	host, err := runtimehost.New(task)
	if err != nil {
		t.Fatal(err)
	}
	if err := host.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	eventually(t, func() bool { return host.Health().State == "running" })
	if err := host.Stop(context.Background()); err != nil {
		t.Fatal(err)
	}
	if health := host.Health(); health.State != "stopped" || health.OperationalEffect != "none" {
		t.Fatalf("health=%#v", health)
	}
}

func TestHostWaitReturnsWhenFiniteTaskCompletes(t *testing.T) {
	host, err := runtimehost.New(finiteTask{})
	if err != nil {
		t.Fatal(err)
	}
	if err = host.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err = host.Wait(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got := host.Health().State; got != "stopped" {
		t.Fatalf("state = %s", got)
	}
}

type blockingTask struct{ started chan struct{} }

func newBlockingTask() *blockingTask                  { return &blockingTask{started: make(chan struct{})} }
func (t *blockingTask) Run(ctx context.Context) error { close(t.started); <-ctx.Done(); return nil }

type finiteTask struct{}

func (finiteTask) Run(context.Context) error { return nil }
func eventually(t *testing.T, condition func() bool) {
	t.Helper()
	deadline := time.Now().Add(time.Second)
	for time.Now().Before(deadline) {
		if condition() {
			return
		}
		time.Sleep(time.Millisecond)
	}
	t.Fatal("condition did not become true")
}
