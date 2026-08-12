package runtime

import (
	"context"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
)

const (
	PaperReviewPassed = "passed"
	PaperEdgeUnknown  = "UNKNOWN"
)

// PaperReview separates execution integrity from strategy qualification. A
// controlled cycle can pass operational review while Edge remains UNKNOWN.
type PaperReview struct {
	ExecutionIntegrity string `json:"execution_integrity"`
	EdgeQualification  string `json:"edge_qualification"`
	ReasonCode         string `json:"reason_code"`
}

// PaperCycleJournalInput is the one complete value accepted by the durable
// Paper journal. Partial cycles cannot be presented as completed evidence.
type PaperCycleJournalInput struct {
	CycleID         string
	Runtime         RunResult
	BrokerEvents    []paperbroker.TMFAuditEvent
	FinalPosition   int
	FinalReconciled bool
	Review          PaperReview
	CompletedAt     time.Time
}

type PaperCycleJournalPort interface {
	JournalPaperCycle(context.Context, PaperCycleJournalInput) (EvidenceReference, error)
}

type AgentDecisionJournalInput struct {
	CycleID          string
	At               time.Time
	RequestID        string
	AssessmentDigest string
	ContextDigest    string
	Decision         PortfolioDecision
}

type AgentDecisionJournalPort interface {
	JournalAgentDecision(context.Context, AgentDecisionJournalInput) (EvidenceReference, error)
}
