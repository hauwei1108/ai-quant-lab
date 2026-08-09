package runtime

import (
	"context"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
)

// TMFJournalInput carries an immutable broker audit value across the runtime seam.
type TMFJournalInput struct {
	CycleID string
	Event   paperbroker.TMFAuditEvent
}

// TMFJournalPort is the only runtime-owned append capability for TMF audit events.
type TMFJournalPort interface {
	JournalTMFAudit(context.Context, TMFJournalInput) error
}
