// Package multidaypaper defines the Paper portfolio's pure ledger and
// deterministic risk calculations: one short-horizon day lane that may hold one
// lot per independent strategy, and one multi-day lane that may hold one lot per
// multi-day strategy. It has no
// scheduler, broker, Risk authorization, Paper activation, or Live capability.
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
	// AggregateEquityBasisPoints turns verified equity into the Context-bound
	// aggregate planned-loss limit: 11.25 percent (Owner Decision
	// workspace/decisions/2026-11-01-paper-caps-scale-with-strategy-count.md,
	// model capital 320,000 → 36,000). The Context's own absolute cap still
	// bounds it. The historical multi-day rule below keeps its own five percent.
	AggregateEquityBasisPoints int64 = 1125
	MaximumHoldingTradingDays        = 20
	// MaximumDayPositions bounds the day lane by the roster's upper size. The
	// Context's own contract limit is enforced by the gate, never raised here.
	MaximumDayPositions = 7
	// MaximumMultiDayPositions bounds the multi-day lane: one lot per
	// multi-day strategy, at most three strategies (Owner Decision
	// 2026-11-01). The Context's own limit is enforced by the gate.
	MaximumMultiDayPositions = 3
	// MaximumProgramStrategies bounds one Portfolio program. Each strategy's
	// 1-based program slot names its own order identities with one digit.
	MaximumProgramStrategies = 9
	// MaximumObservedContracts is the structural ceiling an account read may
	// report: every day lot and every multi-day lot on one side. Reading never
	// grants risk; Risk still applies the Context's own account limit, and a
	// read beyond the ledger's net fails reconciliation.
	MaximumObservedContracts = MaximumDayPositions + MaximumMultiDayPositions
	RiskPollInterval         = 60 * time.Second
	// VerifiedSnapshotHeartbeat bounds how long an unchanged verified account
	// may go without a new append-only snapshot event, and how often a flat
	// account is read by the risk poll. A held account is read every minute;
	// only the unchanged repeat is not written to the chain.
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

// PortfolioLimits are the Owner's versioned account limits bound in the active
// Context. Zero values keep the historical single-lot limits so a request that
// never states them cannot widen the account.
type PortfolioLimits struct {
	MaximumDayContracts      int   `json:"maximum_day_contracts,omitempty"`
	MaximumMultiDayContracts int   `json:"maximum_multi_day_contracts,omitempty"`
	MaximumAccountContracts  int   `json:"maximum_account_contracts,omitempty"`
	MaximumPlannedLossTWD    int64 `json:"maximum_planned_loss_twd,omitempty"`
}

// Normalized returns the effective limits: unstated values keep the historical
// single day lot and the single multi-day lot.
func (l PortfolioLimits) Normalized() PortfolioLimits { return l.normalized() }

func (l PortfolioLimits) normalized() PortfolioLimits {
	if l.MaximumDayContracts == 0 {
		l.MaximumDayContracts = 1
	}
	if l.MaximumMultiDayContracts == 0 {
		l.MaximumMultiDayContracts = 1
	}
	if l.MaximumAccountContracts == 0 {
		l.MaximumAccountContracts = l.MaximumDayContracts + l.MaximumMultiDayContracts
	}
	if l.MaximumPlannedLossTWD == 0 {
		l.MaximumPlannedLossTWD = AbsoluteAggregateLossCapTWD
	}
	return l
}

// Validate bounds the limits themselves: at most one lot per roster strategy
// in the day lane, one lot per multi-day strategy in the multi-day lane, an
// account limit equal to their sum, and a planned-loss cap no larger than
// 4,000 per account contract (Owner Decisions 2026-10-31 and 2026-11-01).
func (l PortfolioLimits) Validate() error {
	limits := l.normalized()
	if limits.MaximumDayContracts < 1 || limits.MaximumDayContracts > MaximumDayPositions || limits.MaximumMultiDayContracts < 1 || limits.MaximumMultiDayContracts > MaximumMultiDayPositions || limits.MaximumAccountContracts != limits.MaximumDayContracts+limits.MaximumMultiDayContracts || limits.MaximumPlannedLossTWD <= 0 || limits.MaximumPlannedLossTWD > int64(limits.MaximumAccountContracts)*IntradayLossCapTWD && limits.MaximumPlannedLossTWD > AbsoluteAggregateLossCapTWD {
		return errors.New("portfolio limits are invalid")
	}
	return nil
}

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

// Exposure is the signed contract count: +1 long, -1 short.
func (p Position) Exposure() int {
	if p.Side == Short {
		return -p.Contracts
	}
	return p.Contracts
}

// Book is the account's strategy ownership. The day lane holds one lot per
// independent strategy and the multi-day lane one lot per multi-day strategy;
// the Broker only ever sees their net.
type Book struct {
	Day      []Position
	MultiDay []Position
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
	// Limits are the Context's account limits this request was gated against.
	// They travel with the persisted intent so a restart replays the same gate.
	Limits PortfolioLimits
}

// Exposure is the requested signed contract count: +1 long, -1 short.
func (r OpenRequest) Exposure() int {
	if r.Side == Short {
		return -r.Contracts
	}
	return r.Contracts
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

// AggregateLossLimitTWD keeps the historical multi-day aggregate rule: five
// percent of verified equity, capped at the absolute 12,000.
func AggregateLossLimitTWD(snapshot AccountSnapshot) (int64, bool) {
	return aggregateLossLimit(snapshot, AbsoluteAggregateLossCapTWD, 500)
}

// AggregateLossLimitWithinTWD applies the Context's own absolute cap and the
// Decision's equity fraction (11.25 percent) instead of the historical rule.
func AggregateLossLimitWithinTWD(snapshot AccountSnapshot, limits PortfolioLimits) (int64, bool) {
	return aggregateLossLimit(snapshot, limits.normalized().MaximumPlannedLossTWD, AggregateEquityBasisPoints)
}

func aggregateLossLimit(snapshot AccountSnapshot, absoluteCap, equityBasisPoints int64) (int64, bool) {
	if !snapshot.EquityVerified || snapshot.VerifiedEquityTWD <= 0 || absoluteCap <= 0 || equityBasisPoints <= 0 {
		return 0, false
	}
	limit := snapshot.VerifiedEquityTWD * equityBasisPoints / 10_000
	if limit > absoluteCap {
		limit = absoluteCap
	}
	if limit <= 0 {
		return 0, false
	}
	return limit, true
}

// Positions lists the day lots in their recorded order, then the multi-day
// lots in theirs.
func (book Book) Positions() []Position {
	positions := make([]Position, 0, len(book.Day)+len(book.MultiDay))
	positions = append(positions, book.Day...)
	positions = append(positions, book.MultiDay...)
	return positions
}

// Position finds one lot by identity in either lane.
func (book Book) Position(positionID string) (Position, bool) {
	for _, position := range book.Positions() {
		if position.PositionID == positionID {
			return position, true
		}
	}
	return Position{}, false
}

// MultiDayPositionFor finds the multi-day lot a strategy version owns.
func (book Book) MultiDayPositionFor(strategyID, strategyVersion string) (Position, bool) {
	for _, position := range book.MultiDay {
		if position.StrategyID == strategyID && position.StrategyVersion == strategyVersion {
			return position, true
		}
	}
	return Position{}, false
}

// DayPositionFor finds the day lot a strategy version currently owns.
func (book Book) DayPositionFor(strategyID, strategyVersion string) (Position, bool) {
	for _, position := range book.Day {
		if position.StrategyID == strategyID && position.StrategyVersion == strategyVersion {
			return position, true
		}
	}
	return Position{}, false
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
		net[position.ContractID] += position.Exposure()
		if net[position.ContractID] == 0 {
			delete(net, position.ContractID)
		}
	}
	return net
}

// CarriesOnlyMultiDay reports whether a verified Broker net is exactly this
// book's multi-day lane: the day lane holds nothing and every contract's net
// (count and side) equals the multi-day lots'. A flat book matches only a flat
// account. It is the one definition of "the day lane is free while multi-day
// lots are carried" (Owner plan workspace/plans/2026-11-12-batch1-stop-self-locking.md,
// step 1); one lot more, one lot fewer or the opposite side never matches.
func (book Book) CarriesOnlyMultiDay(brokerNet map[string]int) bool {
	return len(book.Day) == 0 && equalNet(book.NetByContract(), brokerNet)
}

// DayNetByContract is the day lane's own net; multi-day lots are excluded.
func (book Book) DayNetByContract() map[string]int {
	net := map[string]int{}
	for _, position := range book.Day {
		net[position.ContractID] += position.Exposure()
		if net[position.ContractID] == 0 {
			delete(net, position.ContractID)
		}
	}
	return net
}

func (book Book) Validate() error {
	positions := book.Positions()
	if len(book.Day) > MaximumDayPositions {
		return errors.New("day lane exceeds the roster bound")
	}
	if len(book.MultiDay) > MaximumMultiDayPositions {
		return errors.New("multi-day lane exceeds its bound")
	}
	seen := map[string]bool{}
	strategies := map[string]bool{}
	multiDayStrategies := map[string]bool{}
	for _, position := range book.MultiDay {
		if position.Lane != MultiDayLane {
			return errors.New("multi-day position is stored in the wrong lane")
		}
		key := position.StrategyID + "@" + position.StrategyVersion
		if multiDayStrategies[key] {
			return errors.New("strategy holds two multi-day lots")
		}
		multiDayStrategies[key] = true
	}
	for _, position := range positions {
		if position.Lane != DayLane && position.Lane != MultiDayLane {
			return errors.New("position lane is invalid")
		}
		if position.PositionID == "" || position.StrategyID == "" || position.StrategyVersion == "" || position.ContractID == "" {
			return errors.New("position identity is incomplete")
		}
		if seen[position.PositionID] {
			return errors.New("position identity is duplicated")
		}
		seen[position.PositionID] = true
		if position.Lane == DayLane {
			key := position.StrategyID + "@" + position.StrategyVersion
			if strategies[key] {
				return errors.New("strategy holds two day lots")
			}
			strategies[key] = true
		}
		if err := validatePositionContract(position); err != nil {
			return err
		}
	}
	for _, position := range book.Day {
		if position.Lane != DayLane {
			return errors.New("day position is stored in the wrong lane")
		}
		if position.MaximumHoldingDays != 1 {
			return errors.New("day lane maximum holding days must equal one")
		}
	}
	return nil
}

func validatePositionContract(position Position) error {
	if position.Side != Long && position.Side != Short {
		return errors.New("position side is invalid")
	}
	if position.Contracts != 1 {
		return errors.New("each lot must contain exactly one contract")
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
	return nil
}

// accountReasons are the gate checks every new lot shares: a valid book, a
// verified and current reconciled account, no account stop, and a Broker net
// that still equals the ledger.
func accountReasons(book Book, snapshot AccountSnapshot, openedAt time.Time, limits PortfolioLimits) ([]string, int64, bool) {
	reasons := []string{}
	if err := book.Validate(); err != nil {
		reasons = append(reasons, "book_invalid")
	}
	if limits.Validate() != nil {
		reasons = append(reasons, "limits_invalid")
	}
	limit, equityKnown := AggregateLossLimitWithinTWD(snapshot, limits)
	if !equityKnown {
		reasons = append(reasons, "verified_equity_unknown")
	}
	if snapshot.SnapshotID == "" || snapshot.CapturedAt.IsZero() || !snapshot.Reconciled {
		reasons = append(reasons, "account_state_unknown_or_unreconciled")
	}
	if len(snapshot.ActiveStopConditions) != 0 {
		reasons = append(reasons, "account_stop_active")
	}
	if !snapshot.CapturedAt.IsZero() && !openedAt.IsZero() && (snapshot.CapturedAt.After(openedAt) || openedAt.Sub(snapshot.CapturedAt) > RiskPollInterval) {
		reasons = append(reasons, "account_snapshot_not_current_for_open")
	}
	if !equalNet(book.NetByContract(), snapshot.NetByContract) {
		reasons = append(reasons, "broker_position_mismatch")
	}
	return reasons, limit, equityKnown
}

// requestReasons validates one lot's own contract against the current book.
func requestReasons(book Book, request OpenRequest, limits PortfolioLimits) []string {
	reasons := []string{}
	addReason := func(reason string) { reasons = append(reasons, reason) }
	if request.Lane != DayLane && request.Lane != MultiDayLane {
		addReason("lane_invalid")
	}
	if _, held := book.MultiDayPositionFor(request.StrategyID, request.StrategyVersion); held && request.Lane == MultiDayLane {
		addReason("lane_already_occupied")
	}
	if request.Lane == MultiDayLane && len(book.MultiDay) >= limits.MaximumMultiDayContracts {
		addReason("multi_day_lane_full")
	}
	if request.Lane == DayLane && len(book.Day) >= limits.MaximumDayContracts {
		addReason("day_lane_full")
	}
	if _, held := book.Position(request.PositionID); held && request.PositionID != "" {
		addReason("position_identity_duplicated")
	}
	if _, held := book.DayPositionFor(request.StrategyID, request.StrategyVersion); held && request.Lane == DayLane {
		addReason("strategy_already_holds_day_lot")
	}
	// The existing joint plan only covers an intraday hedge of an already-held
	// multi-day position. Reversing that order is not the same validated plan.
	if request.Lane == MultiDayLane {
		for _, day := range book.Day {
			if request.ContractID == day.ContractID && request.Side != day.Side {
				addReason("multi_day_entry_would_net_existing_intraday_position")
				break
			}
		}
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
	return reasons
}

// GateNewRisk evaluates one Broker-backed lot against the Context's limits
// carried by the request. It never widens a limit the request does not state.
func GateNewRisk(book Book, snapshot AccountSnapshot, request OpenRequest) GateResult {
	limits := request.Limits.normalized()
	result := GateResult{LiveEffect: "none", NewRisk: false}
	reasons, limit, equityKnown := accountReasons(book, snapshot, request.OpenedAt, limits)
	result.AggregateLossLimitTWD = limit
	reasons = append(reasons, requestReasons(book, request, limits)...)
	result.AggregatePlannedLossTWD = book.PlannedLossTWD() + request.PlannedLossTWD
	if equityKnown && result.AggregatePlannedLossTWD > limit {
		reasons = append(reasons, "aggregate_planned_loss_over_limit")
	}
	if len(book.Positions())+request.Contracts > limits.MaximumAccountContracts {
		reasons = append(reasons, "account_contract_limit_exceeded")
	}
	result.ExpectedNetAfterByContract = copyNet(book.NetByContract())
	if request.ContractID != "" && request.Contracts == 1 && (request.Side == Long || request.Side == Short) {
		result.ExpectedNetAfterByContract[request.ContractID] += request.Exposure()
		if result.ExpectedNetAfterByContract[request.ContractID] == 0 {
			delete(result.ExpectedNetAfterByContract, request.ContractID)
		}
	}
	sort.Strings(reasons)
	result.Reasons = reasons
	result.Allowed = len(reasons) == 0
	return result
}

// GateVirtualOpen evaluates a batch of day lots whose exposures cancel out, so
// no Broker order is created and the account net is unchanged. Each lot still
// carries its own frozen planned loss, so the batch counts fully against the
// aggregate limit and the day-lane contract limit.
func GateVirtualOpen(book Book, snapshot AccountSnapshot, requests []OpenRequest) GateResult {
	result := GateResult{LiveEffect: "none", NewRisk: false}
	if len(requests) == 0 {
		result.Reasons = []string{"virtual_open_empty"}
		return result
	}
	limits := requests[0].Limits.normalized()
	reasons, limit, equityKnown := accountReasons(book, snapshot, requests[0].OpenedAt, limits)
	projected := book
	projected.Day = append([]Position(nil), book.Day...)
	netDelta := map[string]int{}
	var plannedLoss int64
	for _, request := range requests {
		if request.Lane != DayLane {
			reasons = append(reasons, "virtual_open_requires_day_lane")
		}
		if request.Limits != requests[0].Limits || !request.OpenedAt.Equal(requests[0].OpenedAt) {
			reasons = append(reasons, "virtual_open_batch_inconsistent")
		}
		reasons = append(reasons, requestReasons(projected, request, limits)...)
		netDelta[request.ContractID] += request.Exposure()
		plannedLoss += request.PlannedLossTWD
		projected.Day = append(projected.Day, positionFromRequest(request))
	}
	for _, delta := range netDelta {
		if delta != 0 {
			reasons = append(reasons, "virtual_open_must_net_to_zero")
			break
		}
	}
	result.AggregateLossLimitTWD = limit
	result.AggregatePlannedLossTWD = book.PlannedLossTWD() + plannedLoss
	if equityKnown && result.AggregatePlannedLossTWD > limit {
		reasons = append(reasons, "aggregate_planned_loss_over_limit")
	}
	if len(book.Positions())+len(requests) > limits.MaximumAccountContracts || len(book.Day)+len(requests) > limits.MaximumDayContracts {
		reasons = append(reasons, "account_contract_limit_exceeded")
	}
	result.ExpectedNetAfterByContract = copyNet(book.NetByContract())
	sort.Strings(reasons)
	result.Reasons = uniqueStrings(reasons)
	result.Allowed = len(result.Reasons) == 0
	return result
}

func positionFromRequest(request OpenRequest) Position {
	return Position{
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
}

func (book Book) withPosition(position Position) Book {
	updated := book
	updated.Day = append([]Position(nil), book.Day...)
	if position.Lane == DayLane {
		updated.Day = append(updated.Day, position)
	} else {
		updated.MultiDay = append(append([]Position(nil), book.MultiDay...), position)
	}
	return updated
}

func RecordConfirmedOpen(book Book, before AccountSnapshot, request OpenRequest, after AccountSnapshot) (Book, error) {
	gate := GateNewRisk(book, before, request)
	if !gate.Allowed {
		return book, fmt.Errorf("new risk rejected: %v", gate.Reasons)
	}
	if after.SnapshotID == "" || after.SnapshotID == before.SnapshotID || after.CapturedAt.Before(before.CapturedAt) || !after.Reconciled || !equalNet(gate.ExpectedNetAfterByContract, after.NetByContract) {
		return book, errors.New("confirmed open does not reconcile to expected broker position")
	}
	updated := book.withPosition(positionFromRequest(request))
	return updated, updated.Validate()
}

// RecordVirtualOpen adds offsetting day lots without a Broker order. The
// account must still reconcile to the unchanged net.
func RecordVirtualOpen(book Book, account AccountSnapshot, requests []OpenRequest) (Book, error) {
	gate := GateVirtualOpen(book, account, requests)
	if !gate.Allowed {
		return book, fmt.Errorf("virtual open rejected: %v", gate.Reasons)
	}
	updated := book
	for _, request := range requests {
		updated = updated.withPosition(positionFromRequest(request))
	}
	if !equalNet(updated.NetByContract(), account.NetByContract) {
		return book, errors.New("virtual open changed the expected broker position")
	}
	return updated, updated.Validate()
}

// oppositeDayHedge finds a held multi-day lot that a day request would net
// against on the same contract.
func oppositeDayHedge(book Book, request OpenRequest) *Position {
	if request.Lane != DayLane {
		return nil
	}
	for index := range book.MultiDay {
		held := &book.MultiDay[index]
		if request.ContractID == held.ContractID && request.Side != held.Side {
			return held
		}
	}
	return nil
}

// RecordConfirmedClose removes one lot after the Broker account reconciles to
// the remaining ownership. Other lots in either lane are never collateral.
func RecordConfirmedClose(book Book, positionID string, after AccountSnapshot) (Book, error) {
	if err := book.Validate(); err != nil {
		return book, err
	}
	updated, removed := book.without([]string{positionID})
	if len(removed) != 1 {
		return book, errors.New("position to close is not held")
	}
	if after.SnapshotID == "" || after.CapturedAt.IsZero() || !after.Reconciled || !equalNet(updated.NetByContract(), after.NetByContract) {
		return book, errors.New("confirmed close does not reconcile to expected broker position")
	}
	return updated, nil
}

// RecordVirtualClose removes offsetting day lots without a Broker order. The
// removed exposures must cancel per contract and the account must reconcile
// to the remaining ownership.
func RecordVirtualClose(book Book, positionIDs []string, after AccountSnapshot) (Book, error) {
	if err := book.Validate(); err != nil {
		return book, err
	}
	if len(positionIDs) == 0 {
		return book, errors.New("virtual close names no position")
	}
	updated, removed := book.without(positionIDs)
	if len(removed) != len(positionIDs) {
		return book, errors.New("position to close is not held")
	}
	netDelta := map[string]int{}
	for _, position := range removed {
		if position.Lane != DayLane {
			return book, errors.New("virtual close requires day lots")
		}
		netDelta[position.ContractID] += position.Exposure()
	}
	for _, delta := range netDelta {
		if delta != 0 {
			return book, errors.New("virtual close must net to zero")
		}
	}
	if after.SnapshotID == "" || after.CapturedAt.IsZero() || !after.Reconciled || !equalNet(updated.NetByContract(), after.NetByContract) {
		return book, errors.New("virtual close does not reconcile to expected broker position")
	}
	return updated, nil
}

func (book Book) without(positionIDs []string) (Book, []Position) {
	wanted := map[string]bool{}
	for _, id := range positionIDs {
		wanted[id] = true
	}
	updated := Book{}
	removed := []Position{}
	for _, position := range book.Day {
		if wanted[position.PositionID] {
			removed = append(removed, position)
			continue
		}
		updated.Day = append(updated.Day, position)
	}
	for _, position := range book.MultiDay {
		if wanted[position.PositionID] {
			removed = append(removed, position)
			continue
		}
		updated.MultiDay = append(updated.MultiDay, position)
	}
	return updated, removed
}

// AdvanceTradingDay increments every multi-day clock after one complete
// trading day. It identifies the lots that must exit but places no order.
func AdvanceTradingDay(book Book) (Book, []string, error) {
	if err := book.Validate(); err != nil {
		return book, nil, err
	}
	updated := book
	updated.MultiDay = nil
	exit := []string{}
	for _, position := range book.MultiDay {
		position.HoldingTradingDays++
		updated.MultiDay = append(updated.MultiDay, position)
		if position.HoldingTradingDays >= position.MaximumHoldingDays {
			exit = append(exit, position.PositionID)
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

func uniqueStrings(values []string) []string {
	unique := make([]string, 0, len(values))
	for _, value := range values {
		if len(unique) == 0 || unique[len(unique)-1] != value {
			unique = append(unique, value)
		}
	}
	return unique
}
