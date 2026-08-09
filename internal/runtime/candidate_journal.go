package runtime

import (
	"context"
	"time"
)

// CandidateJournalSession 是 Runtime coverage 的窄型別；它不代表 Broker Policy session。
type CandidateJournalSession uint8

const (
	CandidateJournalSessionDay CandidateJournalSession = iota + 1
	CandidateJournalSessionNight
	CandidateJournalSessionCrossMidnight
)

// CandidateJournalOutcome 限制 Journaled Candidate Caller 可寫入的終態。
type CandidateJournalOutcome uint8

const (
	CandidateJournalOutcomeCash CandidateJournalOutcome = iota + 1
	CandidateJournalOutcomeRiskRejected
)

// CandidateJournalInput 是完整 Candidate cycle 的 typed journal 請求。
// Domain Event 的 identity、順序與 payload 由 adapter 擁有，呼叫端不能自行拼接。
type CandidateJournalInput struct {
	CycleID string
	Session CandidateJournalSession
	Outcome CandidateJournalOutcome
	At      time.Time
}

// CandidateJournalPort 只允許完整描述一個已完成的 Candidate cycle。
type CandidateJournalPort interface {
	JournalCandidate(context.Context, CandidateJournalInput) error
}
