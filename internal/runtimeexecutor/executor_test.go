package runtimeexecutor

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/integratedruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/scheduler"
)

func TestExecuteMapsSignalNoTradeAndFailureToTerminalTruth(t *testing.T) {
	job := scheduler.Job{ScheduleID: "day", Session: "day", ScheduledAt: time.Date(2026, 8, 10, 9, 0, 0, 0, time.FixedZone("CST", 8*3600)), InputPath: "input.json", EvidencePath: "out.json"}
	for _, scenario := range []struct {
		name    string
		result  runtime.RunResult
		err     error
		outcome string
		wantErr bool
	}{
		{"signal", runtime.RunResult{Outcome: "reconciled", Evidence: runtime.EvidenceReference{Path: "out.json", SHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}}, nil, "signal", false},
		{"no trade", runtime.RunResult{Outcome: "no_trade", Evidence: runtime.EvidenceReference{Path: "out.json", SHA256: "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}}, nil, "no_trade", false},
		{"failure", runtime.RunResult{Outcome: "failed"}, errors.New("runtime failed"), "failed", true},
		{"silent failure", runtime.RunResult{Outcome: "failed"}, nil, "failed", true},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			executor, err := New(fakeRunner{result: scenario.result, err: scenario.err}, "C:/repo")
			if err != nil {
				t.Fatal(err)
			}
			got, err := executor.Execute(context.Background(), scheduler.Execution{Job: job})
			if (!scenario.wantErr && err != nil) || (scenario.wantErr && err == nil) || (scenario.err != nil && !errors.Is(err, scenario.err)) || got.Outcome != scenario.outcome || got.TransactionState != "transaction_safe" || got.GovernanceState != "development" {
				t.Fatalf("result=%#v err=%v", got, err)
			}
		})
	}
}

type fakeRunner struct {
	result runtime.RunResult
	err    error
}

func (f fakeRunner) Run(context.Context, integratedruntime.Request) (runtime.RunResult, error) {
	return f.result, f.err
}
