package paperruntime

import (
	"context"
	"errors"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

var ErrCandidateRequestInvalid = errors.New("paper candidate caller input 無效")

// CandidateCaller 是與既有 offline runtime.Run 分離的 typed Caller。
// 它沒有 mode 字串或 mode setter，因此不能由任意設定切換至其他 Runtime 模式。
type CandidateCaller struct{ _ candidateCallerCapability }
type candidateCallerCapability struct{}

func NewCandidateCaller() CandidateCaller { return CandidateCaller{} }

// CandidateRequest 是 Candidate Caller 的固定輸入。它不接受 Portfolio target override 或外部 Execution port。
type CandidateRequest struct {
	CycleID      string
	At           time.Time
	LeaseJSON    []byte
	EvidencePath string
	Market       runtime.MarketSnapshotPort
	Signals      runtime.SignalCalculationPort
	Decision     paperrisk.Decision
	Ledger       *paperbroker.LocalLedger
	Evidence     runtime.EvidencePublisher
}

// Run 使用 runtime-owned Candidate ports。非零 target 必經 Candidate Risk Gate 並在 Operational QA 前被拒絕。
func (CandidateCaller) Run(ctx context.Context, request CandidateRequest) (runtime.RunResult, runtime.CandidatePortCalls, error) {
	if request.CycleID == "" || request.At.IsZero() || len(request.LeaseJSON) == 0 || request.EvidencePath == "" || request.Market == nil || request.Signals == nil || request.Ledger == nil || request.Evidence == nil {
		return runtime.RunResult{}, runtime.CandidatePortCalls{}, ErrCandidateRequestInvalid
	}
	candidate, err := runtime.NewPaperCandidatePorts(runtime.PaperCandidatePortsRequest{Market: request.Market, Signals: request.Signals, Decision: request.Decision, Ledger: request.Ledger, At: request.At})
	if err != nil {
		return runtime.RunResult{}, runtime.CandidatePortCalls{}, err
	}
	result, err := runtime.RunPaperCandidate(ctx, runtime.RunInput{CycleID: request.CycleID, At: request.At, LeaseJSON: append([]byte(nil), request.LeaseJSON...), EvidencePath: request.EvidencePath, Evidence: request.Evidence}, candidate)
	return result, candidate.Calls(), err
}
