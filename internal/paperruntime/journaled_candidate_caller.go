package paperruntime

import (
	"context"
	"errors"
	"fmt"

	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

var ErrCandidateJournalUnavailable = errors.New("Candidate Journal 不可用")

// JournaledCandidateCaller 是正式 Candidate Caller seam：Runtime 終態與 Domain Journal 由同一介面完成，
// 呼叫端不取得 Event append 能力，也不能自行拼接 portfolio_cash／risk_rejected／runtime_terminal。
type JournaledCandidateCaller struct {
	journal runtime.CandidateJournalPort
	caller  CandidateCaller
}

func NewJournaledCandidateCaller(journal runtime.CandidateJournalPort) (JournaledCandidateCaller, error) {
	if journal == nil {
		return JournaledCandidateCaller{}, ErrCandidateJournalUnavailable
	}
	return JournaledCandidateCaller{journal: journal, caller: NewCandidateCaller()}, nil
}

func (c JournaledCandidateCaller) Run(ctx context.Context, request CandidateRequest) (runtime.RunResult, runtime.CandidatePortCalls, error) {
	result, calls, err := c.caller.Run(ctx, request)
	if err != nil {
		return result, calls, err
	}
	if result.Cycle.CycleID != request.CycleID {
		return journalFailure(result, calls, fmt.Errorf("%w：Runtime CycleID 不一致", ErrCandidateJournalUnavailable))
	}
	session, err := journalSession(result.Cycle.Session)
	if err != nil {
		return journalFailure(result, calls, err)
	}
	if calls.Execution != 0 || result.Receipt != nil || result.Reconciliation == nil || result.Reconciliation.ActualPosition != 0 {
		return journalFailure(result, calls, fmt.Errorf("%w：Candidate 終態不是零部位", ErrCandidateJournalUnavailable))
	}
	var outcome runtime.CandidateJournalOutcome
	switch result.Outcome {
	case "no_trade":
		outcome = runtime.CandidateJournalOutcomeCash
	case "risk_rejected":
		outcome = runtime.CandidateJournalOutcomeRiskRejected
	default:
		return journalFailure(result, calls, fmt.Errorf("%w：不支援的 Candidate outcome %q", ErrCandidateJournalUnavailable, result.Outcome))
	}
	if err = c.journal.JournalCandidate(ctx, runtime.CandidateJournalInput{
		CycleID: request.CycleID,
		Session: session,
		Outcome: outcome,
		At:      request.At,
	}); err != nil {
		return journalFailure(result, calls, err)
	}
	return result, calls, nil
}

func journalFailure(result runtime.RunResult, calls runtime.CandidatePortCalls, cause error) (runtime.RunResult, runtime.CandidatePortCalls, error) {
	result.GovernancePending = true
	return result, calls, fmt.Errorf("Candidate Journal 寫入失敗：%w", cause)
}

func journalSession(value string) (runtime.CandidateJournalSession, error) {
	switch value {
	case "day":
		return runtime.CandidateJournalSessionDay, nil
	case "night":
		return runtime.CandidateJournalSessionNight, nil
	case "cross_midnight":
		return runtime.CandidateJournalSessionCrossMidnight, nil
	default:
		return 0, fmt.Errorf("%w：不支援的 Runtime Session %q", ErrCandidateJournalUnavailable, value)
	}
}
