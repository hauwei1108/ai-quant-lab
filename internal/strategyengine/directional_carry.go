package strategyengine

import (
	"context"
	"math"
	"strings"
)

type directionalBoundaries struct {
	referenceCount         int
	lowerEntry, upperEntry *float64
	lowerExit, upperExit   *float64
}

func evaluateDirectionalCarry(ctx context.Context, request Request) (Result, error) {
	parameters := request.Inputs.Details.DirectionalCarry
	if parameters == nil || !validDirectionalCarryParameters(*parameters) {
		return Result{}, ErrConfigInvalid
	}
	asOfIndex := observationIndex(request.Inputs.TermStructure.Observations, request.AsOf)
	if asOfIndex < 0 {
		return Result{}, ErrSignalDateUnavailable
	}
	observations := request.Inputs.TermStructure.Observations[:asOfIndex+1]
	if len(observations) < parameters.ComparisonWarmup || asOfIndex < parameters.ComparisonWarmup-1 {
		return Result{}, ErrInsufficientHistory
	}
	if err := validateRegimeAlignment(observations); err != nil {
		return Result{}, err
	}
	boundaries, err := directionalBoundariesThrough(ctx, observations, *parameters)
	if err != nil {
		return Result{}, err
	}
	startIndex := directionalStartIndex(observations, request.Inputs.EvaluationWindow.StartDate, parameters.ComparisonWarmup)
	if startIndex < 0 {
		return Result{}, ErrSignalPeriodEmpty
	}

	previousPosition, holdingPeriods := 0, 0
	var heldPair, lastSelectedPair *ContractPair
	var final Result
	for index := startIndex; index <= asOfIndex; index++ {
		if err := ctx.Err(); err != nil {
			return Result{}, err
		}
		observation := observations[index]
		currentPair := validPair(observation.Pair)
		pairChanged := lastSelectedPair != nil && !samePair(currentPair, lastSelectedPair)
		expiryIsSafe := expirySafe(observation, parameters.MinimumTradingDaysToLastTradingDay)
		curveIsEligible := directionalEligible(observation, *parameters)
		regimeIsApplicable := regimeApplicable(observation, request.Inputs.Regime.Eligibility)
		if previousPosition != 0 && heldPair != nil {
			if value, ok := observation.SettlementByContract[heldPair.Near]; !ok || !finite(value) {
				return Result{}, ErrHeldContractPriceMissing
			}
		}
		position, reason := directionalTransition(previousPosition, holdingPeriods, observation.MonthlySlope, boundaries[index], curveIsEligible, regimeIsApplicable, pairChanged, parameters.MaxHoldingDays, expiryIsSafe)
		if absInt(position-previousPosition) > 1 {
			return Result{}, ErrObservationInvalid
		}
		activePair := currentPair
		if previousPosition != 0 {
			activePair = heldPair
		}
		if position != 0 && activePair == nil {
			return Result{}, ErrObservationInvalid
		}
		if previousPosition == 0 && position != 0 {
			heldPair = activePair
		} else if previousPosition != 0 && position == 0 {
			heldPair = nil
		}
		if position == 0 {
			holdingPeriods = 0
		} else if previousPosition == position {
			holdingPeriods++
		} else {
			holdingPeriods = 1
		}
		final = directionalResult(observation, boundaries[index], previousPosition, position, heldPair, holdingPeriods, curveIsEligible, expiryIsSafe, regimeIsApplicable, reason)
		previousPosition = position
		lastSelectedPair = currentPair
	}
	return final, nil
}

func validDirectionalCarryParameters(p DirectionalCarryParameters) bool {
	return p.ReferenceObservations > 1 && p.MinimumReferenceObservations > 1 && p.MinimumReferenceObservations <= p.ReferenceObservations &&
		p.MinimumNextToNearVolumeRatio > 0 && p.MaximumNextToNearVolumeRatio > p.MinimumNextToNearVolumeRatio &&
		p.MinimumTradingDaysToLastTradingDay >= 1 && p.MaxHoldingDays > 0 && p.ComparisonWarmup > 0 &&
		p.LowerEntryPercentile >= 0 && p.LowerEntryPercentile < p.LowerExitPercentile && p.LowerExitPercentile < p.UpperExitPercentile && p.UpperExitPercentile < p.UpperEntryPercentile && p.UpperEntryPercentile <= 1 &&
		math.Abs(p.LowerEntryPercentile+p.UpperEntryPercentile-1) <= 1e-12 && math.Abs(p.LowerExitPercentile+p.UpperExitPercentile-1) <= 1e-12
}

func directionalBoundariesThrough(ctx context.Context, observations []Observation, p DirectionalCarryParameters) ([]directionalBoundaries, error) {
	qualified := make([]float64, 0, p.ReferenceObservations)
	result := make([]directionalBoundaries, 0, len(observations))
	for _, observation := range observations {
		if err := ctx.Err(); err != nil {
			return nil, err
		}
		reference := trailing(qualified, p.ReferenceObservations)
		boundaries := directionalBoundaries{referenceCount: len(reference)}
		if len(reference) >= p.MinimumReferenceObservations {
			lowerEntry, upperEntry := percentile(reference, p.LowerEntryPercentile), percentile(reference, p.UpperEntryPercentile)
			lowerExit, upperExit := percentile(reference, p.LowerExitPercentile), percentile(reference, p.UpperExitPercentile)
			boundaries.lowerEntry, boundaries.upperEntry = &lowerEntry, &upperEntry
			boundaries.lowerExit, boundaries.upperExit = &lowerExit, &upperExit
		}
		result = append(result, boundaries)
		if directionalEligible(observation, p) {
			if observation.MonthlySlope == nil || !finite(*observation.MonthlySlope) {
				return nil, ErrObservationInvalid
			}
			qualified = append(qualified, *observation.MonthlySlope)
		}
	}
	return result, nil
}

func directionalStartIndex(observations []Observation, evaluationStartDate string, warmup int) int {
	for index := warmup - 1; index < len(observations); index++ {
		if observations[index].Date >= evaluationStartDate {
			return index
		}
	}
	return -1
}

func directionalEligible(observation Observation, p DirectionalCarryParameters) bool {
	return liquidAndExpiryEligible(observation, liquidityExpiryRequirements{
		minimumVolumeRatio: p.MinimumNextToNearVolumeRatio,
		maximumVolumeRatio: p.MaximumNextToNearVolumeRatio,
		minimumExpiryDays:  p.MinimumTradingDaysToLastTradingDay,
	})
}

func directionalTransition(previousPosition, holdingPeriods int, slope *float64, boundaries directionalBoundaries, curveIsEligible, regimeIsApplicable, pairChanged bool, maxHoldingDays int, expiryIsSafe bool) (int, string) {
	boundariesReady := boundaries.lowerEntry != nil && boundaries.upperEntry != nil && boundaries.lowerExit != nil && boundaries.upperExit != nil
	if previousPosition != 0 {
		switch {
		case !expiryIsSafe:
			return 0, "expiry_safety_exit"
		case pairChanged:
			return 0, "contract_pair_change_exit"
		case !curveIsEligible || slope == nil:
			return 0, "liquidity_or_curve_exit"
		case !regimeIsApplicable:
			return 0, "regime_exit"
		case !boundariesReady:
			return 0, "reference_unavailable_exit"
		case holdingPeriods >= maxHoldingDays:
			return 0, "max_holding_exit"
		case previousPosition == 1 && *slope >= *boundaries.lowerExit:
			return 0, "curve_convergence_exit"
		case previousPosition == -1 && *slope <= *boundaries.upperExit:
			return 0, "curve_convergence_exit"
		default:
			return previousPosition, "hold"
		}
	}
	switch {
	case !expiryIsSafe:
		return 0, "expiry_safety_cash"
	case pairChanged:
		return 0, "contract_pair_change_cash"
	case !curveIsEligible || slope == nil:
		return 0, "liquidity_or_curve_cash"
	case !regimeIsApplicable:
		return 0, "regime_cash"
	case !boundariesReady:
		return 0, "reference_warmup_cash"
	case *slope <= *boundaries.lowerEntry:
		return 1, "long_calendar_spread_entry"
	case *slope >= *boundaries.upperEntry:
		return -1, "short_calendar_spread_entry"
	default:
		return 0, "cash"
	}
}

func directionalResult(observation Observation, boundaries directionalBoundaries, fromPosition, targetPosition int, heldPair *ContractPair, holdingPeriods int, curveIsEligible, expiryIsSafe, regimeIsApplicable bool, reason string) Result {
	rawSignal, action := "flat", "cash"
	if targetPosition > 0 {
		rawSignal = "long"
	} else if targetPosition < 0 {
		rawSignal = "short"
	}
	switch {
	case fromPosition == 0 && targetPosition == 1:
		action = "open_long"
	case fromPosition == 0 && targetPosition == -1:
		action = "open_short"
	case fromPosition == targetPosition && targetPosition == 1:
		action = "hold_long"
	case fromPosition == targetPosition && targetPosition == -1:
		action = "hold_short"
	case fromPosition != 0 && targetPosition == 0:
		action = "exit"
	}
	var targetContract *string
	if targetPosition != 0 && heldPair != nil {
		contract := heldPair.Near
		targetContract = &contract
	}
	return Result{
		AsOf:          observation.Date,
		Signal:        SignalDecision{EffectiveSession: "next_complete_day_session", RawSignal: rawSignal, Action: action, Reason: reason},
		Position:      PositionPath{From: fromPosition, Target: targetPosition, DuringSession: targetPosition, AfterSessionClose: targetPosition, HoldingPeriodsAfterSignal: holdingPeriods},
		Contracts:     ContractEvidence{TargetContract: targetContract, NearContract: observation.NearContract, NextContract: observation.NextContract, ExpirySafe: expiryIsSafe, ExpiryCalendarStatus: observation.ExpiryCalendarStatus, VerifiedLastTradingDay: observation.VerifiedLastTradingDay, TradingDaysToLastTradingDay: observation.TradingDaysToLastTradingDay},
		TermStructure: TermStructureResult{MonthlySlope: observation.MonthlySlope, VolumeRatio: observation.VolumeRatio, ReferenceCount: boundaries.referenceCount, Boundaries: BoundaryEvidence{LowerEntry: boundaries.lowerEntry, UpperEntry: boundaries.upperEntry, LowerExit: boundaries.lowerExit, UpperExit: boundaries.upperExit}, CurveEligible: curveIsEligible},
		Regime:        RegimeDecision{Direction: observation.RegimeDirection, Volatility: observation.RegimeVolatility, Applicable: regimeIsApplicable},
	}
}

func validPair(pair *ContractPair) *ContractPair {
	if pair == nil || strings.TrimSpace(pair.Near) == "" || strings.TrimSpace(pair.Next) == "" {
		return nil
	}
	return pair
}

func samePair(left, right *ContractPair) bool {
	return left != nil && right != nil && left.Near == right.Near && left.Next == right.Next
}

func absInt(value int) int {
	if value < 0 {
		return -value
	}
	return value
}
