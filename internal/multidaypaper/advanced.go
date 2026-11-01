package multidaypaper

import (
	"errors"
	"sort"
	"time"
)

type RegimeObservation struct {
	Known      bool
	Regime     string
	Confidence float64
}

type HeldRegimeDecision struct {
	Action     string
	Reason     string
	LiveEffect string
}

func EvaluateHeldRegime(position Position, observation RegimeObservation) HeldRegimeDecision {
	decision := HeldRegimeDecision{LiveEffect: "none"}
	if position.RegimePolicy == IgnoreRegimeAfterEntry {
		decision.Action = "hold"
		decision.Reason = "strategy_ignores_regime_after_entry"
		return decision
	}
	if position.RegimePolicy != ExitOutsideHeldRegimes {
		decision.Action = "reconcile_required"
		decision.Reason = "regime_policy_invalid"
		return decision
	}
	if !observation.Known || observation.Regime == "" || observation.Confidence < 0 || observation.Confidence > 1 {
		decision.Action = "reconcile_required"
		decision.Reason = "held_regime_unknown"
		return decision
	}
	if observation.Confidence < position.RegimeConfidenceThreshold || !contains(position.HeldRegimes, observation.Regime) {
		decision.Action = "exit_required"
		decision.Reason = "held_regime_rule_failed"
		return decision
	}
	decision.Action = "hold"
	decision.Reason = "held_regime_rule_passed"
	return decision
}

type WeekendDecision struct {
	Allowed               bool
	Reasons               []string
	AggregateLossLimitTWD int64
	WeekendStressLossTWD  int64
	NewRisk               bool
	LiveEffect            string
}

func GateWeekendHold(book Book, snapshot AccountSnapshot, now time.Time) WeekendDecision {
	decision := WeekendDecision{NewRisk: false, LiveEffect: "none"}
	add := func(reason string) { decision.Reasons = append(decision.Reasons, reason) }
	if err := book.Validate(); err != nil {
		add("book_invalid")
	}
	if book.Day != nil {
		add("day_lane_must_be_flat_before_weekend")
	}
	if len(book.MultiDay) == 0 {
		add("multi_day_lane_flat")
	}
	for _, position := range book.MultiDay {
		decision.WeekendStressLossTWD += position.WeekendStressLossTWD
		if !position.WeekendHoldingAllowed || position.WeekendStressEvidenceID == "" || position.WeekendStressLossTWD < position.PlannedLossTWD {
			add("weekend_not_predeclared_and_stress_tested")
		}
		if position.HoldingTradingDays >= position.MaximumHoldingDays {
			add("holding_limit_reached")
		}
	}
	limit, known := AggregateLossLimitTWD(snapshot)
	decision.AggregateLossLimitTWD = limit
	if !known {
		add("verified_equity_unknown")
	}
	if now.IsZero() || snapshot.SnapshotID == "" || snapshot.CapturedAt.IsZero() || snapshot.CapturedAt.After(now) || now.Sub(snapshot.CapturedAt) > RiskPollInterval || !snapshot.Reconciled || !equalNet(book.NetByContract(), snapshot.NetByContract) {
		add("account_state_unknown_or_unreconciled")
	}
	if known && decision.WeekendStressLossTWD > limit {
		add("weekend_stress_loss_over_aggregate_limit")
	}
	sort.Strings(decision.Reasons)
	decision.Allowed = len(decision.Reasons) == 0
	return decision
}

type RollInput struct {
	Now                   time.Time
	NewContractID         string
	ContractIdentityKnown bool
	LiquidityPassed       bool
	EstimatedCostTWD      int64
	RegimeAllows          bool
	EvidenceKnown         bool
}

type RollPlan struct {
	Action                     string
	Reasons                    []string
	OldContractID              string
	NewContractID              string
	PositionID                 string
	SourceSnapshotID           string
	ExpectedNetAfterByContract map[string]int
	NewRisk                    bool
	LiveEffect                 string
}

func PlanRoll(book Book, snapshot AccountSnapshot, input RollInput) RollPlan {
	plan := RollPlan{Action: "close_old_without_opening_new", NewRisk: false, LiveEffect: "none"}
	add := func(reason string) { plan.Reasons = append(plan.Reasons, reason) }
	if err := book.Validate(); err != nil {
		add("book_invalid")
	}
	position, sole := soleMultiDay(book)
	if !sole {
		add("multi_day_lane_not_single_lot")
		sort.Strings(plan.Reasons)
		return plan
	}
	plan.OldContractID = position.ContractID
	plan.NewContractID = input.NewContractID
	plan.PositionID = position.PositionID
	plan.SourceSnapshotID = snapshot.SnapshotID
	if !position.RollAllowed || position.RollEvidenceID == "" {
		add("roll_not_predeclared")
	}
	if book.Day != nil {
		add("day_lane_must_be_flat_before_roll")
	}
	if position.HoldingTradingDays >= position.MaximumHoldingDays {
		add("holding_limit_reached")
	}
	if !input.EvidenceKnown || !input.ContractIdentityKnown || input.NewContractID == "" || input.NewContractID == position.ContractID {
		add("roll_identity_or_evidence_unknown")
	}
	if !input.LiquidityPassed {
		add("roll_liquidity_failed_or_unknown")
	}
	if input.EstimatedCostTWD < 0 || input.EstimatedCostTWD > position.RollMaximumCostTWD {
		add("roll_cost_failed_or_unknown")
	}
	if !input.RegimeAllows {
		add("roll_regime_rule_failed_or_unknown")
	}
	limit, equityKnown := AggregateLossLimitTWD(snapshot)
	if !equityKnown || book.PlannedLossTWD() > limit {
		add("aggregate_risk_failed_or_unknown")
	}
	if input.Now.IsZero() || snapshot.SnapshotID == "" || snapshot.CapturedAt.IsZero() || snapshot.CapturedAt.After(input.Now) || input.Now.Sub(snapshot.CapturedAt) > RiskPollInterval || !snapshot.Reconciled || !equalNet(book.NetByContract(), snapshot.NetByContract) {
		add("account_state_unknown_stale_or_unreconciled")
	}
	if len(plan.Reasons) == 0 {
		updated := book
		rolled := *position
		rolled.ContractID = input.NewContractID
		rolled.RollCount++
		updated.MultiDay = []Position{rolled}
		plan.Action = "roll_close_old_then_open_new"
		plan.ExpectedNetAfterByContract = updated.NetByContract()
	}
	sort.Strings(plan.Reasons)
	return plan
}

func RecordConfirmedRoll(book Book, plan RollPlan, after AccountSnapshot) (Book, error) {
	held, sole := soleMultiDay(book)
	if plan.Action != "roll_close_old_then_open_new" || !sole || held.PositionID != plan.PositionID {
		return book, errors.New("confirmed roll requires an approved plan for the held position")
	}
	updated := book
	rolled := *held
	rolled.ContractID = plan.NewContractID
	rolled.RollCount++
	updated.MultiDay = []Position{rolled}
	if after.SnapshotID == "" || after.SnapshotID == plan.SourceSnapshotID || after.CapturedAt.IsZero() || !after.Reconciled || !equalNet(plan.ExpectedNetAfterByContract, after.NetByContract) {
		return book, errors.New("confirmed roll does not reconcile to expected broker position")
	}
	return updated, updated.Validate()
}

type HedgeCloseChoice string

const (
	RestoreOriginal HedgeCloseChoice = "restore_original_one_contract"
	KeepCash        HedgeCloseChoice = "cash"
)

type HedgeReviewInput struct {
	Choice                 HedgeCloseChoice
	Now                    time.Time
	CompleteDayData        bool
	OriginalHoldRule       bool
	StopTriggered          bool
	Regime                 RegimeObservation
	CurrentAccountSnapshot AccountSnapshot
}

type HedgeReviewPlan struct {
	Allowed                    bool
	Action                     string
	Reasons                    []string
	OrderSide                  Side
	OrderContracts             int
	ExpectedBook               Book
	ExpectedNetAfterByContract map[string]int
	NewRisk                    bool
	LiveEffect                 string
}

func ReviewCrossHorizonHedge(book Book, input HedgeReviewInput) HedgeReviewPlan {
	plan := HedgeReviewPlan{NewRisk: false, LiveEffect: "none", ExpectedBook: book}
	add := func(reason string) { plan.Reasons = append(plan.Reasons, reason) }
	if err := book.Validate(); err != nil {
		add("book_invalid")
	}
	var hedge *Position
	held, sole := soleMultiDay(book)
	for index := range book.Day {
		if sole && book.Day[index].HedgeOfPositionID == held.PositionID {
			hedge = &book.Day[index]
		}
	}
	if len(book.Day) != 1 || hedge == nil || hedge.JointBacktestEvidenceID == "" || hedge.ContractID != held.ContractID || hedge.Side == held.Side {
		add("jointly_tested_cross_horizon_pair_missing")
	}
	if !input.CompleteDayData {
		add("complete_day_data_missing")
	}
	if input.Now.IsZero() || input.CurrentAccountSnapshot.SnapshotID == "" || input.CurrentAccountSnapshot.CapturedAt.IsZero() || input.CurrentAccountSnapshot.CapturedAt.After(input.Now) || input.Now.Sub(input.CurrentAccountSnapshot.CapturedAt) > RiskPollInterval || !input.CurrentAccountSnapshot.Reconciled || !equalNet(book.NetByContract(), input.CurrentAccountSnapshot.NetByContract) {
		add("current_position_unknown_or_unreconciled")
	}
	if input.Choice == KeepCash {
		plan.Action = "keep_cash_and_close_both_logical_lanes"
		plan.ExpectedBook = Book{}
		plan.ExpectedNetAfterByContract = map[string]int{}
	} else if input.Choice == RestoreOriginal {
		plan.Action = "restore_original_one_contract"
		if !atOrAfterTaipeiNightOpen(input.Now) {
			add("restore_before_15_00_taipei")
		}
		if !input.OriginalHoldRule {
			add("original_hold_rule_failed")
		}
		if input.StopTriggered {
			add("protective_stop_triggered")
		}
		if sole {
			if held.HoldingTradingDays >= held.MaximumHoldingDays {
				add("holding_limit_reached")
			}
			regime := EvaluateHeldRegime(*held, input.Regime)
			if regime.Action != "hold" {
				add("held_regime_rule_not_passed")
			}
		}
		limit, known := AggregateLossLimitTWD(input.CurrentAccountSnapshot)
		if !known || (sole && held.PlannedLossTWD > limit) {
			add("aggregate_risk_failed_or_unknown")
		}
		if sole {
			plan.OrderSide = held.Side
			plan.OrderContracts = 1
			plan.ExpectedBook = Book{MultiDay: []Position{*clonePosition(held)}}
			plan.ExpectedNetAfterByContract = plan.ExpectedBook.NetByContract()
		}
	} else {
		add("hedge_close_choice_invalid")
	}
	sort.Strings(plan.Reasons)
	plan.Allowed = len(plan.Reasons) == 0
	return plan
}

func atOrAfterTaipeiNightOpen(value time.Time) bool {
	if value.IsZero() {
		return false
	}
	_, offset := value.Zone()
	return offset == 8*60*60 && value.Hour()*60+value.Minute() >= 15*60
}

// soleMultiDay returns the multi-day lot when the lane holds exactly one. The
// weekend-independent roll and hedge plans were validated for a single lot
// only; with more lots they refuse rather than guess which lot is meant.
func soleMultiDay(book Book) (*Position, bool) {
	if len(book.MultiDay) != 1 {
		return nil, false
	}
	held := book.MultiDay[0]
	return &held, true
}

func clonePosition(source *Position) *Position {
	if source == nil {
		return nil
	}
	cloned := *source
	cloned.HeldRegimes = append([]string(nil), source.HeldRegimes...)
	return &cloned
}

func contains(values []string, target string) bool {
	for _, value := range values {
		if value == target {
			return true
		}
	}
	return false
}
