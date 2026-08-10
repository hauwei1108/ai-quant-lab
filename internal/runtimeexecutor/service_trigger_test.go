package runtimeexecutor

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/integratedruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceplan"
)

func TestProductionServiceTriggerExecutesOneBoundedOccurrenceThroughGoRuntime(t *testing.T) {
	want := integratedruntime.Request{RepositoryRoot: "C:/repo", InputPath: "C:/runtime-inputs/day.json", EvidencePath: "C:/runtime-evidence/day.json"}
	runner := &serviceRunner{result: runtime.RunResult{Outcome: "no_trade"}}
	executor, err := NewProductionServiceTriggerExecutor(runner, staticServiceRequestResolver{request: want})
	if err != nil {
		t.Fatal(err)
	}
	job := serviceplan.Job{ScheduleID: "day-open-state-gate", Session: "day", TradingDate: "2026-08-10"}
	occurrence := serviceplan.Occurrence{ID: "day-open-state-gate@2026-08-10T08:45:00+08:00", At: time.Date(2026, 8, 10, 8, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))}
	if err = executor.Execute(context.Background(), job, occurrence); err != nil {
		t.Fatal(err)
	}
	if runner.calls != 1 || runner.request != want {
		t.Fatalf("calls=%d request=%#v", runner.calls, runner.request)
	}
}

func TestProductionServiceTriggerFailsClosedWithoutARequestResolver(t *testing.T) {
	if _, err := NewProductionServiceTriggerExecutor(&serviceRunner{}, nil); !errors.Is(err, ErrServiceRequestResolverRequired) {
		t.Fatalf("error=%v", err)
	}
}

type staticServiceRequestResolver struct{ request integratedruntime.Request }

func (r staticServiceRequestResolver) Resolve(serviceplan.Job, serviceplan.Occurrence) (integratedruntime.Request, error) {
	return r.request, nil
}

type serviceRunner struct {
	result  runtime.RunResult
	err     error
	calls   int
	request integratedruntime.Request
}

func (r *serviceRunner) Run(_ context.Context, request integratedruntime.Request) (runtime.RunResult, error) {
	r.calls++
	r.request = request
	return r.result, r.err
}
