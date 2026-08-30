package multidaypaper

import (
	"sort"
	"time"
)

type Session string

const (
	DaySession   Session = "day"
	NightSession Session = "night"
)

type PollInput struct {
	Now                  time.Time
	Session              Session
	SessionOpen          bool
	BrokerSnapshotID     string
	BrokerCapturedAt     time.Time
	LossSnapshotID       string
	Reconciled           bool
	BrokerNetByContract  map[string]int
	LossByLaneTWD        map[Lane]int64
	ProtectiveStopByLane map[Lane]bool
}

type PollDecision struct {
	Due                  bool
	Action               string
	ExitLanes            []Lane
	Reasons              []string
	NextCheckAt          time.Time
	BlockNewRisk         bool
	ClosedSessionGapRisk bool
	ContinuousAIDecision bool
	LiveEffect           string
}

func EvaluateRiskPoll(book Book, lastCheckAt time.Time, input PollInput) PollDecision {
	decision := PollDecision{BlockNewRisk: true, ContinuousAIDecision: false, LiveEffect: "none"}
	if !input.SessionOpen {
		decision.Action = "closed_session_no_poll"
		decision.ClosedSessionGapRisk = len(book.Positions()) > 0
		return decision
	}
	if input.Session != DaySession && input.Session != NightSession {
		decision.Action = "reconcile_required"
		decision.Reasons = []string{"session_invalid"}
		return decision
	}
	if input.Now.IsZero() {
		decision.Action = "reconcile_required"
		decision.Reasons = []string{"poll_time_invalid"}
		return decision
	}
	if !lastCheckAt.IsZero() && input.Now.Before(lastCheckAt.Add(RiskPollInterval)) {
		decision.Action = "not_due"
		decision.NextCheckAt = lastCheckAt.Add(RiskPollInterval)
		return decision
	}
	decision.Due = true
	decision.NextCheckAt = input.Now.Add(RiskPollInterval)
	if err := book.Validate(); err != nil {
		decision.Action = "reconcile_required"
		decision.Reasons = []string{"book_invalid"}
		return decision
	}
	if input.BrokerSnapshotID == "" || input.LossSnapshotID == "" || input.BrokerCapturedAt.IsZero() || input.BrokerCapturedAt.After(input.Now) || input.Now.Sub(input.BrokerCapturedAt) > RiskPollInterval || !input.Reconciled || !equalNet(book.NetByContract(), input.BrokerNetByContract) {
		decision.Action = "reconcile_required"
		decision.Reasons = []string{"broker_or_loss_snapshot_unknown_stale_or_mismatched"}
		return decision
	}
	positions := book.Positions()
	if len(positions) == 0 {
		decision.Action = "flat"
		decision.BlockNewRisk = false
		return decision
	}
	for _, position := range positions {
		loss, exists := input.LossByLaneTWD[position.Lane]
		if !exists || loss < 0 {
			decision.Action = "reconcile_required"
			decision.Reasons = append(decision.Reasons, string(position.Lane)+"_loss_unknown")
			continue
		}
		if input.ProtectiveStopByLane[position.Lane] || loss >= position.PlannedLossTWD {
			decision.ExitLanes = append(decision.ExitLanes, position.Lane)
		}
		if position.Lane == MultiDayLane && position.HoldingTradingDays >= position.MaximumHoldingDays {
			decision.ExitLanes = append(decision.ExitLanes, position.Lane)
		}
	}
	if len(decision.Reasons) > 0 {
		sort.Strings(decision.Reasons)
		decision.Action = "reconcile_required"
		decision.ExitLanes = nil
		return decision
	}
	if len(decision.ExitLanes) > 0 {
		sort.Slice(decision.ExitLanes, func(i, j int) bool { return decision.ExitLanes[i] < decision.ExitLanes[j] })
		decision.ExitLanes = uniqueLanes(decision.ExitLanes)
		decision.Action = "exit_required"
		return decision
	}
	decision.Action = "hold"
	decision.BlockNewRisk = false
	return decision
}

func uniqueLanes(lanes []Lane) []Lane {
	if len(lanes) < 2 {
		return lanes
	}
	unique := lanes[:1]
	for _, lane := range lanes[1:] {
		if lane != unique[len(unique)-1] {
			unique = append(unique, lane)
		}
	}
	return unique
}
