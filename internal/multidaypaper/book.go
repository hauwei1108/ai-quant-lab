// Package multidaypaper defines the disabled multi-day Paper lane's pure
// portfolio ledger and deterministic risk calculations. It has no scheduler,
// broker, Risk authorization, Paper activation, or Live capability.
package multidaypaper

import (
	"errors"
	"fmt"
	"sort"
	"time"
)

const (
	AbsoluteAggregateLossCapTWD int64 = 12_000
	IntradayLossCapTWD          int64 = 4_000
	MaximumHoldingTradingDays         = 20
	RiskPollInterval                  = 60 * time.Second
	// VerifiedSnapshotHeartbeat bounds how long an unchanged verified account
	// may go without a new append-only snapshot event. Every risk poll still
	// reads the Broker; only the unchanged repeat is not written to the chain.
	VerifiedSnapshotHeartbeat = 15 * time.Minute
)

type Lane string

const (
	DayLane      Lane = "day"
	MultiDayLane Lane = "multi_day"
)

type Side string

const (
	Long  Side = "long"
	Short Side = "short"
)

type RegimePolicy string

const (
	IgnoreRegimeAfterEntry RegimePolicy = "ignore_after_entry"
	ExitOutsideHeldRegimes RegimePolicy = "exit_outside_held_regimes"
)

type Position struct {
	PositionID                string
	Lane                      Lane
	StrategyID                string
	StrategyVersion           string
	ContractID                string
	Side                      Side
	Contracts                 int
	PlannedLossTWD            int64
	OpenedAt                  time.Time
	HoldingTradingDays        int
	MaximumHoldingDays        int
	WeekendHoldingAllowed     bool
	WeekendStressLossTWD      int64
	WeekendStressEvidenceID   string
	RollAllowed               bool
	RollMaximumCostTWD        int64
	RollEvidenceID            string
	RollCount                 int
	EntryRegime               string
	HeldRegimes               []string
	RegimePolicy              RegimePolicy
	RegimeConfidenceThreshold float64
	HedgeOfPositionID         string
	JointBacktestEvidenceID   string
}

type Book struct {
	Day      *Position
	MultiDay *Position
}

type AccountSnapshot struct {
	SnapshotID           string
	CapturedAt           time.Time
	VerifiedEquityTWD    int64
	EquityVerified       bool
	Reconciled           bool
	NetByContract        map[string]int
	ActiveStopConditions []string
}

type OpenRequest struct {
	PositionID                string
	Lane                      Lane
	StrategyID                string
	StrategyVersion           string
	ContractID                string
	Side                      Side
	Contracts                 int
	PlannedLossTWD            int64
	OpenedAt                  time.Time
	MaximumHoldingDays        int
	WeekendHoldingDeclared    bool
	RollDeclared              bool
	WeekendStressPassed       bool
	WeekendStressLossTWD      int64
	WeekendStressEvidenceID   string
	RollMaximumCostTWD        int64
	RollEvidenceID            string
	EntryRegime               string
	HeldRegimes               []string
	RegimePolicy              RegimePolicy
	RegimeConfidenceThreshold float64
	HedgeOfPositionID         string
	JointBacktestPassed       bool
	JointBacktestEvidenceID   string
}

type GateResult struct {
	Allowed                    bool
	Reasons                    []string
	AggregateLossLimitTWD      int64
	AggregatePlannedLossTWD    int64
	ExpectedNetAfterByContract map[string]int
	NewRisk                    bool
	LiveEffect                 string
}

func AggregateLossLimitTWD(snapshot AccountSnapshot) (int64, bool) {
	if !snapshot.EquityVerified || snapshot.VerifiedEquityTWD <= 0 {
		return 0, false
	}
	limit := snapshot.VerifiedEquityTWD / 20
	if limit > AbsoluteAggregateLossCapTWD {
		limit = AbsoluteAggregateLossCapTWD
	}
	if limit <= 0 {
		return 0, false
	}
	return limit, true
}

func (book Book) Positions() []Position {
	positions := make([]Position, 0, 2)
	if book.Day != nil {
		positions = append(positions, *book.Day)
	}
	if book.MultiDay != nil {
		positions = append(positions, *book.MultiDay)
	}
	return positions
}

func (book Book) PlannedLossTWD() int64 {
	var total int64
	for _, position := range book.Positions() {
		total += position.PlannedLossTWD
	}
	return total
}

func (book Book) NetByContract() map[string]int {
	net := map[string]int{}
	for _, position := range book.Positions() {
		delta := position.Contracts
		if position.Side == Short {
			delta = -delta
		}
		net[position.ContractID] += delta
		if net[position.ContractID] == 0 {
			delete(net, position.ContractID)
		}
	}
	return net
}

func (book Book) Validate() error {
	positions := book.Positions()
	if len(positions) > 2 {
		return errors.New("book exceeds two lanes")
	}
	for _, position := range positions {
		if position.Lane != DayLane && position.Lane != MultiDayLane {
			return errors.New("position lane is invalid")
		}
		if position.Lane == DayLane && (book.Day == nil || book.Day.Lane != DayLane) {
			return errors.New("day position is stored in the wrong lane")
		}
		if position.Lane == MultiDayLane && (book.MultiDay == nil || book.MultiDay.Lane != MultiDayLane) {
			return errors.New("multi-day position is stored in the wrong lane")
		}
		if position.PositionID == "" || position.StrategyID == "" || position.StrategyVersion == "" || position.ContractID == "" {
			return errors.New("position identity is incomplete")
		}
		if position.Side != Long && position.Side != Short {
			return errors.New("position side is invalid")
		}
		if position.Contracts != 1 {
			return errors.New("each lane must contain exactly one contract")
		}
		if position.PlannedLossTWD <= 0 || position.OpenedAt.IsZero() {
			return errors.New("position risk or open time is invalid")
		}
		if position.Lane == DayLane && position.PlannedLossTWD > IntradayLossCapTWD {
			return errors.New("intraday position exceeds its planned loss ceiling")
		}
		if position.HoldingTradingDays < 0 || position.HoldingTradingDays > MaximumHoldingTradingDays {
			return errors.New("position holding days are invalid")
		}
		if position.MaximumHoldingDays < 1 || position.MaximumHoldingDays > MaximumHoldingTradingDays || position.HoldingTradingDays > position.MaximumHoldingDays {
			return errors.New("position maximum holding days are invalid")
		}
		if position.RegimePolicy != IgnoreRegimeAfterEntry && position.RegimePolicy != ExitOutsideHeldRegimes {
			return errors.New("position regime policy is invalid")
		}
		if position.EntryRegime == "" || position.RegimeConfidenceThreshold < 0.60 || position.RegimeConfidenceThreshold > 0.85 {
			return errors.New("position regime contract is invalid")
		}
		if position.RegimePolicy == ExitOutsideHeldRegimes && len(position.HeldRegimes) == 0 {
			return errors.New("position held regimes are missing")
		}
		if position.WeekendHoldingAllowed && (position.WeekendStressLossTWD < position.PlannedLossTWD || position.WeekendStressEvidenceID == "") {
			return errors.New("position weekend stress contract is invalid")
		}
		if !position.WeekendHoldingAllowed && (position.WeekendStressLossTWD != 0 || position.WeekendStressEvidenceID != "") {
			return errors.New("position contains an undeclared weekend stress contract")
		}
		if position.RollAllowed && (position.RollMaximumCostTWD <= 0 || position.RollEvidenceID == "") {
			return errors.New("position roll contract is invalid")
		}
		if !position.RollAllowed && (position.RollMaximumCostTWD != 0 || position.RollEvidenceID != "" || position.RollCount != 0) {
			return errors.New("position contains an undeclared roll contract")
		}
		if position.RollCount < 0 {
			return errors.New("position roll count is invalid")
		}
		if position.Lane == DayLane && (position.WeekendHoldingAllowed || position.RollAllowed) {
			return errors.New("day lane cannot hold through weekend or roll")
		}
		if position.HedgeOfPositionID != "" && (position.Lane != DayLane || position.JointBacktestEvidenceID == "") {
			return errors.New("cross-horizon hedge contract is invalid")
		}
		if position.HedgeOfPositionID == "" && position.JointBacktestEvidenceID != "" {
			return errors.New("joint backtest evidence lacks a hedge identity")
		}
	}
	if book.Day != nil && book.Day.MaximumHoldingDays != 1 {
		return errors.New("day lane maximum holding days must equal one")
	}
	if book.Day != nil && book.MultiDay != nil && book.Day.PositionID == book.MultiDay.PositionID {
		return errors.New("position identity is duplicated across lanes")
	}
	return nil
}

func GateNewRisk(book Book, snapshot AccountSnapshot, request OpenRequest) GateResult {
	result := GateResult{LiveEffect: "none", NewRisk: false}
	addReason := func(reason string) { result.Reasons = append(result.Reasons, reason) }
	if err := book.Validate(); err != nil {
		addReason("book_invalid")
	}
	limit, equityKnown := AggregateLossLimitTWD(snapshot)
	result.AggregateLossLimitTWD = limit
	if !equityKnown {
		addReason("verified_equity_unknown")
	}
	if snapshot.SnapshotID == "" || snapshot.CapturedAt.IsZero() || !snapshot.Reconciled {
		addReason("account_state_unknown_or_unreconciled")
	}
	if len(snapshot.ActiveStopConditions) != 0 {
		addReason("account_stop_active")
	}
	if !snapshot.CapturedAt.IsZero() && !request.OpenedAt.IsZero() && (snapshot.CapturedAt.After(request.OpenedAt) || request.OpenedAt.Sub(snapshot.CapturedAt) > RiskPollInterval) {
		addReason("account_snapshot_not_current_for_open")
	}
	if !equalNet(book.NetByContract(), snapshot.NetByContract) {
		addReason("broker_position_mismatch")
	}
	if request.Lane != DayLane && request.Lane != MultiDayLane {
		addReason("lane_invalid")
	}
	if (request.Lane == DayLane && book.Day != nil) || (request.Lane == MultiDayLane && book.MultiDay != nil) {
		addReason("lane_already_occupied")
	}
	// The existing joint plan only covers an intraday hedge of an already-held
	// multi-day position. Reversing that order is not the same validated plan.
	if request.Lane == MultiDayLane && book.Day != nil && request.ContractID == book.Day.ContractID && request.Side != book.Day.Side {
		addReason("multi_day_entry_would_net_existing_intraday_position")
	}
	if request.PositionID == "" || request.StrategyID == "" || request.StrategyVersion == "" || request.ContractID == "" {
		addReason("request_identity_incomplete")
	}
	if request.Side != Long && request.Side != Short {
		addReason("request_side_invalid")
	}
	if request.Contracts != 1 {
		addReason("request_must_be_exactly_one_contract")
	}
	if request.PlannedLossTWD <= 0 || request.OpenedAt.IsZero() {
		addReason("request_risk_or_open_time_invalid")
	}
	if request.Lane == DayLane && request.PlannedLossTWD > IntradayLossCapTWD {
		addReason("intraday_planned_loss_over_limit")
	}
	if request.Lane == DayLane && request.MaximumHoldingDays != 1 {
		addReason("day_lane_must_flatten_same_trading_day")
	}
	if request.Lane == MultiDayLane && (request.MaximumHoldingDays < 1 || request.MaximumHoldingDays > MaximumHoldingTradingDays) {
		addReason("multi_day_holding_limit_invalid")
	}
	if request.Lane == DayLane && (request.WeekendHoldingDeclared || request.RollDeclared) {
		addReason("day_lane_cannot_declare_weekend_or_roll")
	}
	if request.EntryRegime == "" || request.RegimeConfidenceThreshold < 0.60 || request.RegimeConfidenceThreshold > 0.85 || (request.RegimePolicy != IgnoreRegimeAfterEntry && request.RegimePolicy != ExitOutsideHeldRegimes) {
		addReason("regime_contract_invalid")
	}
	if request.RegimePolicy == ExitOutsideHeldRegimes && len(request.HeldRegimes) == 0 {
		addReason("held_regimes_missing")
	}
	if request.WeekendHoldingDeclared && (!request.WeekendStressPassed || request.WeekendStressLossTWD < request.PlannedLossTWD || request.WeekendStressEvidenceID == "") {
		addReason("weekend_stress_contract_invalid")
	}
	if !request.WeekendHoldingDeclared && (request.WeekendStressPassed || request.WeekendStressLossTWD != 0 || request.WeekendStressEvidenceID != "") {
		addReason("undeclared_weekend_contract_present")
	}
	if request.RollDeclared && (request.RollMaximumCostTWD <= 0 || request.RollEvidenceID == "") {
		addReason("roll_contract_invalid")
	}
	if !request.RollDeclared && (request.RollMaximumCostTWD != 0 || request.RollEvidenceID != "") {
		addReason("undeclared_roll_contract_present")
	}
	held := oppositeDayHedge(book, request)
	if held != nil && (request.HedgeOfPositionID != held.PositionID || !request.JointBacktestPassed || request.JointBacktestEvidenceID == "") {
		addReason("cross_horizon_joint_backtest_missing")
	}
	if held == nil && (request.HedgeOfPositionID != "" || request.JointBacktestPassed || request.JointBacktestEvidenceID != "") {
		addReason("cross_horizon_contract_without_opposite_held_position")
	}

	result.AggregatePlannedLossTWD = book.PlannedLossTWD() + request.PlannedLossTWD
	if equityKnown && result.AggregatePlannedLossTWD > limit {
		addReason("aggregate_planned_loss_over_limit")
	}
	if len(book.Positions())+request.Contracts > 2 {
		addReason("account_contract_limit_exceeded")
	}
	result.ExpectedNetAfterByContract = copyNet(book.NetByContract())
	if request.ContractID != "" && request.Contracts == 1 && (request.Side == Long || request.Side == Short) {
		delta := request.Contracts
		if request.Side == Short {
			delta = -delta
		}
		result.ExpectedNetAfterByContract[request.ContractID] += delta
		if result.ExpectedNetAfterByContract[request.ContractID] == 0 {
			delete(result.ExpectedNetAfterByContract, request.ContractID)
		}
	}
	sort.Strings(result.Reasons)
	result.Allowed = len(result.Reasons) == 0
	return result
}

func RecordConfirmedOpen(book Book, before AccountSnapshot, request OpenRequest, after AccountSnapshot) (Book, error) {
	gate := GateNewRisk(book, before, request)
	if !gate.Allowed {
		return book, fmt.Errorf("new risk rejected: %v", gate.Reasons)
	}
	if after.SnapshotID == "" || after.SnapshotID == before.SnapshotID || after.CapturedAt.Before(before.CapturedAt) || !after.Reconciled || !equalNet(gate.ExpectedNetAfterByContract, after.NetByContract) {
		return book, errors.New("confirmed open does not reconcile to expected broker position")
	}
	position := &Position{
		PositionID: request.PositionID, Lane: request.Lane, StrategyID: request.StrategyID, StrategyVersion: request.StrategyVersion,
		ContractID: request.ContractID, Side: request.Side, Contracts: request.Contracts,
		PlannedLossTWD: request.PlannedLossTWD, OpenedAt: request.OpenedAt,
		MaximumHoldingDays:      request.MaximumHoldingDays,
		WeekendHoldingAllowed:   request.WeekendHoldingDeclared,
		WeekendStressLossTWD:    request.WeekendStressLossTWD,
		WeekendStressEvidenceID: request.WeekendStressEvidenceID,
		RollAllowed:             request.RollDeclared, RollMaximumCostTWD: request.RollMaximumCostTWD,
		RollEvidenceID: request.RollEvidenceID, EntryRegime: request.EntryRegime,
		HeldRegimes: append([]string(nil), request.HeldRegimes...), RegimePolicy: request.RegimePolicy,
		RegimeConfidenceThreshold: request.RegimeConfidenceThreshold,
		HedgeOfPositionID:         request.HedgeOfPositionID, JointBacktestEvidenceID: request.JointBacktestEvidenceID,
	}
	updated := book
	if request.Lane == DayLane {
		updated.Day = position
	} else {
		updated.MultiDay = position
	}
	return updated, updated.Validate()
}

func oppositeDayHedge(book Book, request OpenRequest) *Position {
	if request.Lane != DayLane || book.MultiDay == nil || request.ContractID != book.MultiDay.ContractID {
		return nil
	}
	if (request.Side == Long && book.MultiDay.Side == Short) || (request.Side == Short && book.MultiDay.Side == Long) {
		return book.MultiDay
	}
	return nil
}

func RecordConfirmedClose(book Book, lane Lane, after AccountSnapshot) (Book, error) {
	if err := book.Validate(); err != nil {
		return book, err
	}
	updated := book
	switch lane {
	case DayLane:
		if book.Day == nil {
			return book, errors.New("day lane is already flat")
		}
		updated.Day = nil
	case MultiDayLane:
		if book.MultiDay == nil {
			return book, errors.New("multi-day lane is already flat")
		}
		updated.MultiDay = nil
	default:
		return book, errors.New("lane is invalid")
	}
	if after.SnapshotID == "" || after.CapturedAt.IsZero() || !after.Reconciled || !equalNet(updated.NetByContract(), after.NetByContract) {
		return book, errors.New("confirmed close does not reconcile to expected broker position")
	}
	return updated, nil
}

// AdvanceTradingDay increments the multi-day clock after one complete trading
// day. It identifies the lane that must exit but does not place an order.
func AdvanceTradingDay(book Book) (Book, []Lane, error) {
	if err := book.Validate(); err != nil {
		return book, nil, err
	}
	updated := book
	exit := []Lane{}
	if book.MultiDay != nil {
		position := *book.MultiDay
		position.HoldingTradingDays++
		updated.MultiDay = &position
		if position.HoldingTradingDays >= position.MaximumHoldingDays {
			exit = append(exit, MultiDayLane)
		}
	}
	return updated, exit, nil
}

func equalNet(left, right map[string]int) bool {
	return fmt.Sprint(normalizeNet(left)) == fmt.Sprint(normalizeNet(right))
}

func normalizeNet(source map[string]int) []string {
	values := make([]string, 0, len(source))
	for contractID, contracts := range source {
		if contracts != 0 {
			values = append(values, fmt.Sprintf("%s=%d", contractID, contracts))
		}
	}
	sort.Strings(values)
	return values
}

func copyNet(source map[string]int) map[string]int {
	target := make(map[string]int, len(source))
	for contractID, contracts := range source {
		if contracts != 0 {
			target[contractID] = contracts
		}
	}
	return target
}
