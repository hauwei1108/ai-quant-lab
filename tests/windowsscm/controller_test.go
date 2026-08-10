package windowsscmtest

import (
	"context"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

func TestNativeAdapterImplementsBoundedQASCMSeam(t *testing.T) {
	var _ windowsscm.QAAdapter = windowsscm.NativeAdapter{}
}

func TestStopAndShutdownCancelBoundedRuntime(t *testing.T) {
	for _, control := range []windowsscm.Control{windowsscm.ControlStop, windowsscm.ControlShutdown} {
		t.Run(control.String(), func(t *testing.T) {
			controller, err := windowsscm.NewController(blockingRuntime{})
			if err != nil {
				t.Fatal(err)
			}
			if err = controller.Start(context.Background()); err != nil {
				t.Fatal(err)
			}
			if got := controller.Handle(control); got.State != windowsscm.StateStopPending {
				t.Fatalf("status=%#v", got)
			}
			if err = controller.Wait(context.Background()); err != nil {
				t.Fatal(err)
			}
			if got := controller.Status(); got.State != windowsscm.StateStopped {
				t.Fatalf("status=%#v", got)
			}
		})
	}
}

func TestInterrogateReportsRunningStateWithoutNewOperation(t *testing.T) {
	controller, err := windowsscm.NewController(blockingRuntime{})
	if err != nil {
		t.Fatal(err)
	}
	if err = controller.Start(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got := controller.Handle(windowsscm.ControlInterrogate); got.State != windowsscm.StateRunning {
		t.Fatalf("status=%#v", got)
	}
	_ = controller.Handle(windowsscm.ControlStop)
	if err = controller.Wait(context.Background()); err != nil {
		t.Fatal(err)
	}
}

type blockingRuntime struct{}

func (blockingRuntime) Run(ctx context.Context) error { <-ctx.Done(); return nil }
func TestUnsupportedNativeAdapterFailsClosedOffWindows(t *testing.T) {
	if windowsscm.NativeSupported() {
		t.Skip("Windows native adapter is covered by cross compilation")
	}
	if err := windowsscm.RunNative("AIQuantLabRuntime", mustController(t)); err == nil {
		t.Fatal("non-Windows adapter did not fail closed")
	}
}
func mustController(t *testing.T) *windowsscm.Controller {
	t.Helper()
	c, e := windowsscm.NewController(blockingRuntime{})
	if e != nil {
		t.Fatal(e)
	}
	return c
}

var _ = time.Second
