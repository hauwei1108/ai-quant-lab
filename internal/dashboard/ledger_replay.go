package dashboard

import (
	"bytes"
	"encoding/json"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// A Portfolio ledger row is trusted only when replaying it on the previous
// trusted row reproduces the state and pending order intent it recorded. The
// replay repeats the production writer's checks (opsruntime.RecordPortfolioLedger
// and its unexported applyPortfolioTransition, validPortfolioIntent and
// pending matchers) with the exported multidaypaper transitions, so a row the
// writer would have refused, or one whose recorded state does not follow from
// its transition, is never read as Paper's book. The parity tests drive the
// real writer through every reason (ledger_replay_test.go).

// portfolioLedgerSchedule is the schedule id every Portfolio ledger row
// carries (opsruntime portfolioLedgerKey).
const portfolioLedgerSchedule = "tmf-paper-portfolio"

// The identifier and SHA-256 rules of opsruntime (opsruntime.go:33-34).
var (
	replayIdentifierPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)
	replaySHA256Pattern     = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

// Replay failure reasons, reported as the ledger cutoff reason.
const (
	ledgerFailUndecodable      = "ledger_row_undecodable"
	ledgerFailSchema           = "ledger_schema_unsupported"
	ledgerFailSchedule         = "ledger_schedule_mismatch"
	ledgerFailCycle            = "ledger_cycle_unparsable"
	ledgerFailRevision         = "ledger_revision_gap"
	ledgerFailReason           = "ledger_reason_unknown"
	ledgerFailFields           = "ledger_transition_fields"
	ledgerFailTime             = "ledger_transition_time"
	ledgerFailTransition       = "ledger_transition_rejected"
	ledgerFailPending          = "ledger_pending_order"
	ledgerFailStateMismatch    = "state_mismatch"
	ledgerFailPendingMismatch  = "pending_mismatch"
	ledgerFailSnapshotConflict = "snapshot_id_conflict"
	ledgerCutChainBreak        = "runtime_chain_break"
)

var ledgerReasons = map[string]bool{
	"initial_reconciliation": true, "confirmed_open": true, "confirmed_close": true, "completed_trading_date": true, "completed_trend_reset": true,
	"verified_account_snapshot": true, "authorized_order_intent": true, "cancelled_order_intent": true, "abandoned_unsubmitted_intent": true,
}

// trustedLedger is the replay state after a trusted row.
type trustedLedger struct {
	seq    int64
	ledger opsruntime.PortfolioLedger
}

// replayLedgerRow checks one Portfolio ledger row against the previous trusted
// row (nil before the first) and returns the recorded ledger when the row is
// trusted, or the reason it is not. ring holds the recent snapshot identities;
// it is checked here and updated by the caller once the row is trusted.
func replayLedgerRow(prev *trustedLedger, event *runtimeEvent, payload portfolioLedgerPayload, decoded bool, ring *snapshotRing) (opsruntime.PortfolioLedger, string) {
	if !decoded {
		return opsruntime.PortfolioLedger{}, ledgerFailUndecodable
	}
	if payload.Schema != 1 {
		return opsruntime.PortfolioLedger{}, ledgerFailSchema
	}
	if event.scheduleID != portfolioLedgerSchedule {
		return opsruntime.PortfolioLedger{}, ledgerFailSchedule
	}
	if portfolioCycleDate(event.cycleID) == "" {
		return opsruntime.PortfolioLedger{}, ledgerFailCycle
	}
	input := payload.Transition
	reason := payload.Reason
	recorded := payload.Ledger
	if prev == nil {
		if recorded.Revision != 1 || reason != "initial_reconciliation" {
			return opsruntime.PortfolioLedger{}, ledgerFailRevision
		}
	} else if recorded.Revision != prev.ledger.Revision+1 || reason == "initial_reconciliation" {
		return opsruntime.PortfolioLedger{}, ledgerFailRevision
	}
	if !ledgerReasons[reason] || input.Reason != reason {
		return opsruntime.PortfolioLedger{}, ledgerFailReason
	}
	if input.At.IsZero() {
		return opsruntime.PortfolioLedger{}, ledgerFailTime
	}
	// Each event carries only its own facts (applyPortfolioTransition).
	if (input.InitialState != nil) != (reason == "initial_reconciliation") ||
		(input.Open != nil) != (reason == "confirmed_open") ||
		(input.Close != nil) != (reason == "confirmed_close") ||
		(input.TradingDate != "" || !input.SessionClosedAt.IsZero()) != (reason == "completed_trading_date") ||
		(input.ResetStrategyID != "" || input.ResetStrategyVersion != "" || !input.ResetObservedAt.IsZero()) != (reason == "completed_trend_reset") ||
		(input.Account != nil) != (reason == "verified_account_snapshot") ||
		(input.Intent != nil) != (reason == "authorized_order_intent") ||
		(input.CancelClientOrderID != "") != (reason == "cancelled_order_intent" || reason == "abandoned_unsubmitted_intent") {
		return opsruntime.PortfolioLedger{}, ledgerFailFields
	}
	var previous opsruntime.PortfolioLedger
	if prev != nil {
		previous = prev.ledger
		// The writer reads the previous row through readPortfolioLedger, which
		// refuses an invalid pending intent.
		if previous.Pending != nil && !replayValidIntent(previous.State, *previous.Pending, previous.Pending.AuthorizedAt) {
			return opsruntime.PortfolioLedger{}, ledgerFailPending
		}
	}
	state, failure := replayTransition(previous.State, input, reason)
	if failure != "" {
		return opsruntime.PortfolioLedger{}, failure
	}
	if state.Validate() != nil {
		return opsruntime.PortfolioLedger{}, ledgerFailTransition
	}
	expected := opsruntime.PortfolioLedger{Revision: previous.Revision + 1, State: state, Pending: previous.Pending}
	switch reason {
	case "authorized_order_intent":
		if previous.Pending != nil || !replayValidIntent(previous.State, *input.Intent, input.At) {
			return opsruntime.PortfolioLedger{}, ledgerFailPending
		}
		copied := *input.Intent
		expected.Pending = &copied
	case "confirmed_open":
		if !replayPendingMatchesOpen(previous.Pending, input.Open) {
			return opsruntime.PortfolioLedger{}, ledgerFailPending
		}
		expected.Pending = nil
	case "confirmed_close":
		if !replayPendingMatchesClose(previous.Pending, input.Close) {
			return opsruntime.PortfolioLedger{}, ledgerFailPending
		}
		expected.Pending = nil
	case "cancelled_order_intent", "abandoned_unsubmitted_intent":
		if previous.Pending == nil || previous.Pending.ClientOrderID != input.CancelClientOrderID {
			return opsruntime.PortfolioLedger{}, ledgerFailPending
		}
		expected.Pending = nil
	default:
		if previous.Pending != nil && reason != "verified_account_snapshot" {
			return opsruntime.PortfolioLedger{}, ledgerFailPending
		}
	}
	// Both sides are compared as the writer encodes them, after the same JSON
	// normalization: the state first, then the pending intent.
	expectedState, err := json.Marshal(expected.State)
	if err != nil {
		return opsruntime.PortfolioLedger{}, ledgerFailStateMismatch
	}
	recordedState, err := json.Marshal(recorded.State)
	if err != nil || !bytes.Equal(expectedState, recordedState) {
		return opsruntime.PortfolioLedger{}, ledgerFailStateMismatch
	}
	if !replaySameFact(expected.Pending, recorded.Pending) {
		return opsruntime.PortfolioLedger{}, ledgerFailPendingMismatch
	}
	for _, snapshot := range transitionSnapshots(input) {
		if ring.conflicts(snapshot) {
			return opsruntime.PortfolioLedger{}, ledgerFailSnapshotConflict
		}
	}
	return recorded, ""
}

// replayTransition is applyPortfolioTransition after its field check: the
// time checks and the exported multidaypaper transition of the reason.
func replayTransition(previous multidaypaper.Ledger, input opsruntime.PortfolioLedgerUpdate, reason string) (multidaypaper.Ledger, string) {
	switch reason {
	case "initial_reconciliation":
		if len(input.InitialState.Positions) != 0 || input.InitialState.AccountHighWaterTWD != 0 || input.InitialState.Validate() != nil {
			return previous, ledgerFailTransition
		}
		return *input.InitialState, ""
	case "confirmed_open":
		if input.Open.Request.OpenedAt.After(input.At) || input.Open.After.CapturedAt.After(input.At) {
			return previous, ledgerFailTime
		}
		state, err := previous.WithConfirmedOpen(input.Open.Before, input.Open.Request, input.Open.After, input.Open.Fill)
		if err != nil {
			return previous, ledgerFailTransition
		}
		return state, ""
	case "confirmed_close":
		if input.Close.FilledAt.After(input.At) || input.Close.After.CapturedAt.After(input.At) {
			return previous, ledgerFailTime
		}
		state, err := previous.WithConfirmedClose(*input.Close)
		if err != nil {
			return previous, ledgerFailTransition
		}
		return state, ""
	case "completed_trading_date":
		if input.SessionClosedAt.After(input.At) {
			return previous, ledgerFailTime
		}
		state, err := previous.CountCompletedTradingDate(input.TradingDate, input.SessionClosedAt)
		if err != nil {
			return previous, ledgerFailTransition
		}
		return state, ""
	case "completed_trend_reset":
		if input.ResetStrategyID == "" || input.ResetStrategyVersion == "" || input.ResetObservedAt.IsZero() || input.ResetObservedAt.After(input.At) {
			return previous, ledgerFailTime
		}
		return previous.ObserveTrendReset(input.ResetStrategyID, input.ResetStrategyVersion, input.ResetObservedAt, true), ""
	case "verified_account_snapshot":
		state, err := previous.ObserveVerifiedAccount(*input.Account, input.At)
		if err != nil {
			return previous, ledgerFailTransition
		}
		return state, ""
	case "authorized_order_intent", "cancelled_order_intent", "abandoned_unsubmitted_intent":
		return previous, ""
	}
	return previous, ledgerFailReason
}

// replayValidIntent is opsruntime validPortfolioIntent.
func replayValidIntent(state multidaypaper.Ledger, intent opsruntime.PortfolioOrderIntent, at time.Time) bool {
	if !replayIdentifierPattern.MatchString(intent.ClientOrderID) || !replayIdentifierPattern.MatchString(intent.CycleID) || !replayIdentifierPattern.MatchString(intent.TaskID) || !replaySHA256Pattern.MatchString(intent.RuleSHA256) || !replaySHA256Pattern.MatchString(intent.AuthorizationSHA256) || intent.AuthorizedAt.IsZero() || intent.AuthorizedAt.After(at) || intent.CostsTWD < 80 {
		return false
	}
	if _, err := state.ObserveVerifiedAccount(intent.Before, intent.AuthorizedAt); err != nil {
		return false
	}
	switch intent.PositionEffect {
	case "Open":
		if intent.Lane != intent.Opening.Lane || intent.StopPricePoints <= 0 || intent.CloseReason != "" {
			return false
		}
		return multidaypaper.GateNewRisk(state.Book(), intent.Before, intent.Opening).Allowed
	case "Close":
		if intent.StopPricePoints != 0 || intent.Opening.PositionID != "" || intent.CloseReason == "" {
			return false
		}
		if intent.Lane == multidaypaper.DayLane {
			return len(state.Book().Day) > 0
		}
		return intent.Lane == multidaypaper.MultiDayLane && len(state.Book().MultiDay) > 0
	}
	return false
}

// replayPendingMatchesOpen is opsruntime pendingMatchesOpen.
func replayPendingMatchesOpen(intent *opsruntime.PortfolioOrderIntent, confirmation *opsruntime.PortfolioOpenConfirmation) bool {
	return intent != nil && confirmation != nil && intent.PositionEffect == "Open" && intent.ClientOrderID == confirmation.Fill.EntryOrderID && intent.CycleID == confirmation.Fill.EntryCycleID && intent.TaskID == confirmation.Fill.OwnerTaskID && intent.RuleSHA256 == confirmation.Fill.RuleSHA && intent.StopPricePoints == confirmation.Fill.StopPricePoints && intent.CostsTWD == confirmation.Fill.CostsTWD && replaySameFact(intent.Before, confirmation.Before) && replaySameFact(intent.Opening, confirmation.Request)
}

// replayPendingMatchesClose is opsruntime pendingMatchesClose.
func replayPendingMatchesClose(intent *opsruntime.PortfolioOrderIntent, confirmation *multidaypaper.CloseConfirmation) bool {
	return intent != nil && confirmation != nil && intent.PositionEffect == "Close" && intent.ClientOrderID == confirmation.CloseOrderID && intent.Lane == confirmation.Lane
}

// replaySameFact is opsruntime samePortfolioFact.
func replaySameFact(left, right any) bool {
	leftRaw, leftErr := json.Marshal(left)
	rightRaw, rightErr := json.Marshal(right)
	return leftErr == nil && rightErr == nil && bytes.Equal(leftRaw, rightRaw)
}

// transitionSnapshots are the account snapshots a transition records.
func transitionSnapshots(input opsruntime.PortfolioLedgerUpdate) []multidaypaper.AccountSnapshot {
	snapshots := make([]multidaypaper.AccountSnapshot, 0, 2)
	if input.Account != nil {
		snapshots = append(snapshots, *input.Account)
	}
	if input.Open != nil {
		snapshots = append(snapshots, input.Open.Before, input.Open.After)
	}
	if input.Close != nil {
		snapshots = append(snapshots, input.Close.After)
	}
	if input.Intent != nil {
		snapshots = append(snapshots, input.Intent.Before)
	}
	return snapshots
}

// snapshotRingSize bounds the SnapshotID uniqueness check: a map over every
// SnapshotID ever recorded grows by about 300k entries a year, past the
// generation budget, so only the most recent identities are compared. An
// identity reused after it left the ring is not detected.
const snapshotRingSize = 256

type snapshotRingEntry struct {
	id         string
	capturedAt time.Time
	equity     int64
}

// snapshotRing remembers the most recent SnapshotIDs with the capture time
// and equity they were recorded with. A ledger fold builder owns its ring
// (it is copied when a builder continues a published fold).
type snapshotRing struct {
	entries [snapshotRingSize]snapshotRingEntry
	index   map[string]int
	next    int
}

func (r *snapshotRing) clone() snapshotRing {
	copied := *r
	copied.index = make(map[string]int, len(r.index))
	for key, value := range r.index {
		copied.index[key] = value
	}
	return copied
}

// conflicts reports a SnapshotID in the ring recorded with another capture
// time or equity.
func (r *snapshotRing) conflicts(snapshot multidaypaper.AccountSnapshot) bool {
	if snapshot.SnapshotID == "" {
		return false
	}
	position, found := r.index[snapshot.SnapshotID]
	if !found {
		return false
	}
	entry := r.entries[position]
	return !entry.capturedAt.Equal(snapshot.CapturedAt) || entry.equity != snapshot.VerifiedEquityTWD
}

// remember adds a snapshot identity, evicting the oldest one when full.
func (r *snapshotRing) remember(snapshot multidaypaper.AccountSnapshot) {
	if snapshot.SnapshotID == "" {
		return
	}
	if r.index == nil {
		r.index = map[string]int{}
	}
	if _, found := r.index[snapshot.SnapshotID]; found {
		return
	}
	if old := r.entries[r.next]; old.id != "" {
		delete(r.index, old.id)
	}
	r.entries[r.next] = snapshotRingEntry{id: snapshot.SnapshotID, capturedAt: snapshot.CapturedAt, equity: snapshot.VerifiedEquityTWD}
	r.index[snapshot.SnapshotID] = r.next
	r.next = (r.next + 1) % snapshotRingSize
}
