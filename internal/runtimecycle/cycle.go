// Package runtimecycle implements the deterministic lifecycle of one offline
// trading cycle. It has no clocks, storage, network, or broker capability.
package runtimecycle

import (
	"fmt"
	"strings"
)

// Session identifies a required trading session.
type Session string

const (
	SessionDay           Session = "day"
	SessionNight         Session = "night"
	SessionCrossMidnight Session = "cross_midnight"
)

// State is the current forward-only lifecycle state.
type State string

const (
	StatePending            State = "pending"
	StateLeaseValidated     State = "lease_validated"
	StateSignalComputed     State = "signal_computed"
	StateTargetPlanned      State = "target_planned"
	StateRiskApproved       State = "risk_approved"
	StateRiskRejected       State = "risk_rejected"
	StateExecutionSubmitted State = "execution_submitted"
	StateReconciled         State = "reconciled"
	StateNoTrade            State = "no_trade"
	StateCompleted          State = "completed"
	StateFailed             State = "failed"
)

// EventType is an accepted lifecycle event.
type EventType string

const (
	EventLeaseValidated     EventType = "lease_validated"
	EventSignalComputed     EventType = "signal_computed"
	EventTargetPlanned      EventType = "target_planned"
	EventRiskApproved       EventType = "risk_approved"
	EventRiskRejected       EventType = "risk_rejected"
	EventExecutionSubmitted EventType = "execution_submitted"
	EventReconciled         EventType = "reconciled"
	EventNoTrade            EventType = "no_trade"
	EventCompleted          EventType = "completed"
	EventFailed             EventType = "failed"
)

// Event is one accepted lifecycle transition request and its audit reason.
type Event struct {
	Type       EventType
	ReasonCode string
}

// RecordedEvent is an accepted event with a deterministic sequence number.
type RecordedEvent struct {
	Sequence   uint64
	Type       EventType
	ReasonCode string
}

// Snapshot is a read-only view of a cycle at a point in time. Events is copied
// on return and can therefore be safely modified by the caller.
type Snapshot struct {
	CycleID string
	Session Session
	State   State
	Events  []RecordedEvent
}

// Cycle owns one deterministic state machine.
type Cycle struct {
	cycleID string
	session Session
	state   State
	events  []RecordedEvent
}

// New creates a pending cycle for one of the three required sessions.
func New(cycleID string, session string) (*Cycle, error) {
	if strings.TrimSpace(cycleID) == "" {
		return nil, fmt.Errorf("cycle id must not be empty")
	}
	parsedSession := Session(session)
	if !isKnownSession(parsedSession) {
		return nil, fmt.Errorf("unknown session %q", session)
	}
	return &Cycle{cycleID: cycleID, session: parsedSession, state: StatePending}, nil
}

// Apply validates and records one forward transition. A matching final
// terminal event is idempotent and is not appended a second time.
func (c *Cycle) Apply(event Event) error {
	if c == nil {
		return fmt.Errorf("cycle must not be nil")
	}
	if !isKnownEvent(event.Type) {
		return fmt.Errorf("unknown event %q", event.Type)
	}
	if strings.TrimSpace(event.ReasonCode) == "" {
		return fmt.Errorf("reason code must not be empty")
	}
	if c.isTerminal() {
		last := c.events[len(c.events)-1]
		if EventType(last.Type) == event.Type && last.ReasonCode == event.ReasonCode {
			return nil
		}
		return fmt.Errorf("terminal cycle cannot accept event %q", event.Type)
	}

	next, ok := transition(c.state, event.Type)
	if !ok {
		return fmt.Errorf("invalid transition from %q with event %q", c.state, event.Type)
	}
	c.events = append(c.events, RecordedEvent{
		Sequence:   uint64(len(c.events) + 1),
		Type:       event.Type,
		ReasonCode: event.ReasonCode,
	})
	c.state = next
	return nil
}

// Snapshot returns a defensive copy of the cycle identity, state, and history.
func (c *Cycle) Snapshot() Snapshot {
	if c == nil {
		return Snapshot{}
	}
	events := make([]RecordedEvent, len(c.events))
	copy(events, c.events)
	return Snapshot{
		CycleID: c.cycleID,
		Session: c.session,
		State:   c.state,
		Events:  events,
	}
}

func (c *Cycle) isTerminal() bool {
	return c.state == StateCompleted || c.state == StateFailed
}

func isKnownSession(session Session) bool {
	switch session {
	case SessionDay, SessionNight, SessionCrossMidnight:
		return true
	default:
		return false
	}
}

func isKnownEvent(event EventType) bool {
	switch event {
	case EventLeaseValidated, EventSignalComputed, EventTargetPlanned,
		EventRiskApproved, EventRiskRejected, EventExecutionSubmitted,
		EventReconciled, EventNoTrade, EventCompleted, EventFailed:
		return true
	default:
		return false
	}
}

func transition(state State, event EventType) (State, bool) {
	if event == EventFailed && state != StateCompleted && state != StateFailed {
		return StateFailed, true
	}
	switch state {
	case StatePending:
		if event == EventLeaseValidated {
			return StateLeaseValidated, true
		}
	case StateLeaseValidated:
		switch event {
		case EventSignalComputed:
			return StateSignalComputed, true
		case EventNoTrade:
			return StateNoTrade, true
		}
	case StateSignalComputed:
		switch event {
		case EventTargetPlanned:
			return StateTargetPlanned, true
		case EventNoTrade:
			return StateNoTrade, true
		}
	case StateTargetPlanned:
		switch event {
		case EventRiskApproved:
			return StateRiskApproved, true
		case EventRiskRejected:
			return StateRiskRejected, true
		case EventNoTrade:
			return StateNoTrade, true
		}
	case StateRiskApproved:
		if event == EventExecutionSubmitted {
			return StateExecutionSubmitted, true
		}
	case StateExecutionSubmitted:
		if event == EventReconciled {
			return StateReconciled, true
		}
	case StateNoTrade, StateRiskRejected:
		if event == EventReconciled {
			return StateReconciled, true
		}
	case StateReconciled:
		if event == EventCompleted {
			return StateCompleted, true
		}
	}
	return "", false
}
