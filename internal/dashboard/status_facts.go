package dashboard

import (
	"regexp"
	"slices"
	"time"
	"unsafe"
)

// The facts /api/status reads, folded as rows arrive like the rest of a
// generation (evidence_ingest.go):
//
//   - Runtime, from rows before the first hash-chain break: the latest Paper
//     decision worker receipt and deferred control wake (their release and
//     image digest) and every Portfolio Risk rejection (its cycle and time).
//   - Operation Log: per command stage (paper-portfolio.* and paper-day.*, not
//     replayed) the latest row by (occurred_at, sequence), the latest started
//     row by sequence, the latest terminal row by (occurred_at, sequence) and
//     the greatest terminal sequence.

const (
	paperWorkerStartedEvent  = "paper.decision_worker_started"
	paperWorkerFinishedEvent = "paper.decision_worker_finished"
	controlWakeDeferredEvent = "paper.control_wake_deferred"
	riskRejectionEvent       = "paper.portfolio_risk_rejected"
)

// commandStagePattern is the Paper command stages the Runtime CLI logs
// (cmd/quant-cloud-runtime main.go).
var commandStagePattern = regexp.MustCompile(`^(paper-portfolio|paper-day)\.[a-z0-9-]+$`)

// imageFact is a verified row that names the running release and image.
type imageFact struct {
	seq       int64
	at        time.Time
	releaseID string
	digest    string
}

// runtimeFacts are the status facts of a Runtime generation.
type runtimeFacts struct {
	worker *imageFact
	wake   *imageFact
	// rejections are the Portfolio Risk rejections in sequence order.
	rejections []ledgerAction
}

func (f runtimeFacts) clip() runtimeFacts {
	f.rejections = slices.Clip(f.rejections)
	return f
}

// addRuntimeFact folds one verified non-ledger row; it returns the bytes it
// retained.
func (f *runtimeFacts) add(event *runtimeEvent) int64 {
	switch event.eventType {
	case paperWorkerStartedEvent, paperWorkerFinishedEvent, controlWakeDeferredEvent:
		var payload struct {
			Receipt struct {
				ReleaseID   string `json:"release_id"`
				ImageDigest string `json:"image_digest"`
				Binding     struct {
					ReleaseID   string `json:"release_id"`
					ImageDigest string `json:"image_digest"`
				} `json:"binding"`
			} `json:"receipt"`
		}
		if !decodeJSON(event.payload, &payload) {
			return 0
		}
		fact := imageFact{seq: event.sequence, at: event.createdAt, releaseID: payload.Receipt.ReleaseID, digest: imageDigest(payload.Receipt.ImageDigest)}
		if event.eventType == controlWakeDeferredEvent {
			fact.releaseID, fact.digest = payload.Receipt.Binding.ReleaseID, imageDigest(payload.Receipt.Binding.ImageDigest)
		}
		if !observedReleaseID.MatchString(fact.releaseID) {
			fact.releaseID = ""
		}
		if event.eventType == controlWakeDeferredEvent {
			f.wake = &fact
		} else {
			f.worker = &fact
		}
		return 0
	case riskRejectionEvent:
		if event.cycleID == "" || event.createdAt.IsZero() {
			return 0
		}
		var payload struct {
			Observation struct {
				ReasonCode string `json:"reason_code"`
			} `json:"observation"`
		}
		_ = decodeJSON(event.payload, &payload)
		reason := payload.Observation.ReasonCode
		if !logTokenPattern.MatchString(reason) {
			reason = ""
		}
		f.rejections = append(f.rejections, ledgerAction{seq: event.sequence, at: event.createdAt, cycleID: event.cycleID, reason: reason})
		return ledgerActionBytes + int64(len(event.cycleID)+len(reason))
	}
	return 0
}

// commandRow is one Operation Log row of a command stage.
type commandRow struct {
	seq         int64
	at          time.Time
	cycleID     string
	tradingDate string
	status      string
	errorCode   string
	exitCode    *int
}

// commandFold is one command stage's fold.
type commandFold struct {
	latest         commandRow
	started        commandRow
	hasStarted     bool
	terminal       commandRow
	hasTerminal    bool
	maxTerminalSeq int64
}

const commandFoldBytes = mapEntryBytes + stringHeaderBytes + 32 + int64(unsafe.Sizeof(commandFold{}))

// later reports whether a row orders after another by (occurred_at,
// sequence).
func (row commandRow) later(other commandRow) bool {
	return row.at.After(other.at) || row.at.Equal(other.at) && row.seq > other.seq
}

// addCommand folds one accepted, not replayed Operation Log row into the
// stage folds; it returns the bytes it retained.
func addCommand(commands *cowMap[string, commandFold], event *operationEvent) int64 {
	if event.replay || !commandStagePattern.MatchString(event.stage) {
		return 0
	}
	row := commandRow{seq: event.sequence, at: event.at, cycleID: event.cycleID, tradingDate: event.tradingDate, status: event.status, errorCode: event.errorCode}
	if value, ok := event.details["exit_code"].(float64); ok && value == float64(int(value)) && value >= 0 && value <= 255 {
		code := int(value)
		row.exitCode = &code
	}
	fold, found := commands.get(event.stage)
	added := int64(0)
	if !found {
		added = commandFoldBytes + int64(len(event.stage))
	}
	if !found || row.later(fold.latest) {
		fold.latest = row
	}
	switch event.status {
	case "started":
		if !fold.hasStarted || row.seq > fold.started.seq {
			fold.started, fold.hasStarted = row, true
		}
	case "succeeded", "failed", "skipped":
		if !fold.hasTerminal || row.later(fold.terminal) {
			fold.terminal, fold.hasTerminal = row, true
		}
		if row.seq > fold.maxTerminalSeq {
			fold.maxTerminalSeq = row.seq
		}
	}
	commands.set(event.stage, fold)
	return added
}
