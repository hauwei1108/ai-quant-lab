package strategyengine

import (
	"math"
	"strings"
)

type priceShockRecord struct {
	nearContract           *string
	intradayReturn         *float64
	absoluteIntradayReturn *float64
	trueRange              *float64
	previousContractClose  *float64
	shockReferenceCount    int
	shockBoundary          *float64
	atrReferenceCount      int
	priorATR               *float64
	trueRangeATRRatio      *float64
	ohlcComplete           bool
	signalContractEligible bool
	referenceReady         bool
}

func evaluatePriceShockIntraday(request Request) (Result, error) {
	parameters := request.PriceShock
	if parameters == nil || !validPriceShockParameters(*parameters) {
		return Result{}, ErrConfigInvalid
	}
	asOfIndex := -1
	for index, observation := range request.Observations {
		if observation.Date == request.AsOf {
			asOfIndex = index
			break
		}
	}
	if asOfIndex < 0 {
		return Result{}, ErrSignalDateUnavailable
	}
	observation := request.Observations[asOfIndex]
	if strings.TrimSpace(observation.RegimeDirection) == "" || strings.TrimSpace(observation.RegimeVolatility) == "" {
		return Result{}, ErrRegimeAlignment
	}
	records, err := buildPriceShockRecords(request.Observations[:asOfIndex+1], *parameters)
	if err != nil {
		return Result{}, err
	}
	shock := records[len(records)-1]
	regimeIsApplicable := regimeApplicable(observation, request.RegimeEligibility)
	shockTriggered := shock.absoluteIntradayReturn != nil && shock.shockBoundary != nil && *shock.absoluteIntradayReturn >= *shock.shockBoundary
	rangeFilterPassed := shock.trueRangeATRRatio != nil && *shock.trueRangeATRRatio >= parameters.MinimumTrueRangeATRRatio

	position := 0
	reason := "cash"
	switch {
	case !shock.signalContractEligible:
		reason = "signal_contract_ineligible_cash"
	case !shock.ohlcComplete:
		reason = "signal_ohlc_incomplete_cash"
	case !regimeIsApplicable:
		reason = "regime_cash"
	case !shock.referenceReady:
		reason = "reference_warmup_cash"
	case !shockTriggered:
		reason = "shock_below_threshold_cash"
	case !rangeFilterPassed:
		reason = "true_range_filter_cash"
	case shock.intradayReturn != nil && *shock.intradayReturn > 0:
		position = -1
		reason = "positive_shock_intraday_short_next_session"
	case shock.intradayReturn != nil && *shock.intradayReturn < 0:
		position = 1
		reason = "negative_shock_intraday_long_next_session"
	default:
		reason = "zero_return_cash"
	}

	rawSignal := "flat"
	action := "cash"
	if position < 0 {
		rawSignal = "short"
		action = "open_at_next_day_session_then_force_close"
	} else if position > 0 {
		rawSignal = "long"
		action = "open_at_next_day_session_then_force_close"
	}
	return priceShockResult(observation, shock, regimeIsApplicable, shockTriggered, rangeFilterPassed, position, rawSignal, action, reason), nil
}

func evaluatePriceShockNight(request Request) (Result, error) {
	result, err := evaluatePriceShockIntraday(request)
	if err != nil {
		return Result{}, err
	}
	result.EffectiveSession = "same_trading_date_night_session_1500_to_0500"
	result.CalendarMidnightWithinSession = true
	if result.TargetPositionDuringSession != 0 {
		result.Action = "open_at_same_trading_date_night_session_then_force_close_0500"
	}
	return result, nil
}

func evaluatePriceShockCrossSession(request Request) (Result, error) {
	result, err := evaluatePriceShockIntraday(request)
	if err != nil {
		return Result{}, err
	}
	result.EffectiveSession = "same_trading_date_night_1500_through_next_complete_day_1345"
	result.OvernightPositionAllowed = true
	result.CalendarMidnightWithinSession = true
	result.PostSessionPositionAllowed = true
	calendarDecisionRequired := result.SignalContractEligible && result.IntradayReturn != nil && result.RegimeApplicableEvidence && result.ReferenceReady && result.ShockTriggered && result.TrueRangeFilterPassed
	if !calendarDecisionRequired {
		return result, nil
	}
	if request.NextCalendarDayTrading == nil {
		return Result{}, ErrOfficialCalendarRequired
	}
	if !*request.NextCalendarDayTrading {
		result.RawSignal = "flat"
		result.Action = "cash"
		result.TargetPositionDuringSession = 0
		result.DecisionReason = "next_calendar_day_non_trading_cash"
		return result, nil
	}
	if result.TargetPositionDuringSession == 0 {
		return result, nil
	}
	position := result.TargetPositionDuringSession
	result.Action = "open_at_same_trading_date_night_then_hold_to_next_day_close"
	result.TargetPositionAfterSessionClose = position
	result.TargetPositionAfterNightClose = position
	result.TargetPositionDuringClosedInterval = position
	result.TargetPositionDuringNextDaySession = position
	if position < 0 {
		result.DecisionReason = "positive_shock_cross_session_short"
	} else {
		result.DecisionReason = "negative_shock_cross_session_long"
	}
	return result, nil
}

func priceShockResult(observation Observation, shock priceShockRecord, regimeIsApplicable, shockTriggered, rangeFilterPassed bool, position int, rawSignal, action, reason string) Result {
	return Result{
		AsOf:                               observation.Date,
		EffectiveSession:                   "next_complete_day_session_open_to_close",
		RawSignal:                          rawSignal,
		Action:                             action,
		TargetPositionDuringSession:        position,
		TargetPositionAfterSessionClose:    0,
		TargetPositionAfterNightClose:      0,
		TargetPositionDuringClosedInterval: 0,
		TargetPositionDuringNextDaySession: 0,
		TargetPositionAfterNextDayClose:    0,
		SignalNearContract:                 shock.nearContract,
		ExecutionContractRule:              "same_explicit_near_contract_if_still_near_and_expiry_safe",
		IntradayReturn:                     shock.intradayReturn,
		AbsoluteIntradayReturn:             shock.absoluteIntradayReturn,
		TrueRange:                          shock.trueRange,
		PreviousContractClose:              shock.previousContractClose,
		ShockReferenceCount:                shock.shockReferenceCount,
		ShockBoundary:                      shock.shockBoundary,
		ATRReferenceCount:                  shock.atrReferenceCount,
		PriorATR:                           shock.priorATR,
		TrueRangeATRRatio:                  shock.trueRangeATRRatio,
		SignalContractEligible:             shock.signalContractEligible,
		ReferenceReady:                     shock.referenceReady,
		ShockTriggered:                     shockTriggered,
		TrueRangeFilterPassed:              rangeFilterPassed,
		RegimeDirectionEvidence:            observation.RegimeDirection,
		RegimeVolatilityEvidence:           observation.RegimeVolatility,
		RegimeApplicableEvidence:           regimeIsApplicable,
		OvernightPositionAllowed:           false,
		CalendarMidnightWithinSession:      false,
		PostSessionPositionAllowed:         false,
		WeekendOrHolidayPositionAllowed:    false,
		FutureExecutionPricesRead:          false,
		DecisionReason:                     reason,
	}
}

func buildPriceShockRecords(observations []Observation, parameters PriceShockParameters) ([]priceShockRecord, error) {
	shockReferences := make([]float64, 0, parameters.ReferenceObservations)
	trueRangeReferences := make([]float64, 0, parameters.ATRLookback)
	lastCloseByContract := make(map[string]float64)
	records := make([]priceShockRecord, 0, len(observations))
	for _, observation := range observations {
		contract := ""
		if observation.NearContract != nil {
			contract = strings.TrimSpace(*observation.NearContract)
		}
		openPrice, hasOpen := observation.OpenByContract[contract]
		highPrice, hasHigh := observation.HighByContract[contract]
		lowPrice, hasLow := observation.LowByContract[contract]
		closePrice, hasClose := observation.CloseByContract[contract]
		previousClose, hasPreviousClose := lastCloseByContract[contract]
		ohlcComplete := hasOpen && hasHigh && hasLow && hasClose && hasPreviousClose
		var intradayReturn, absoluteIntradayReturn, trueRange *float64
		if ohlcComplete {
			if !finitePositive(openPrice) || !finite(highPrice) || !finite(lowPrice) || !finite(closePrice) || !finite(previousClose) {
				return nil, ErrObservationInvalid
			}
			intraday := closePrice/openPrice - 1
			absolute := math.Abs(intraday)
			rangeValue := math.Max(highPrice-lowPrice, math.Max(math.Abs(highPrice-previousClose), math.Abs(lowPrice-previousClose)))
			intradayReturn = &intraday
			absoluteIntradayReturn = &absolute
			trueRange = &rangeValue
		}
		signalContractEligible := contract != "" && observation.Complete && (observation.NearOpenInterest != nil || observation.OperationalContractIdentityVerified) && expirySafe(observation, parameters.MinimumTradingDaysToLastTradingDay)
		shockReference := trailing(shockReferences, parameters.ReferenceObservations)
		atrReference := trailing(trueRangeReferences, parameters.ATRLookback)
		var shockBoundary, priorATR, trueRangeATRRatio *float64
		if len(shockReference) >= parameters.MinimumReferenceObservations {
			boundary := percentile(shockReference, parameters.ShockPercentile)
			shockBoundary = &boundary
		}
		if len(atrReference) >= parameters.ATRLookback {
			atr := mean(atrReference)
			priorATR = &atr
		}
		if trueRange != nil && priorATR != nil && *priorATR > 0 {
			ratio := *trueRange / *priorATR
			trueRangeATRRatio = &ratio
		}
		currentReferenceEligible := signalContractEligible && ohlcComplete && intradayReturn != nil && trueRange != nil
		records = append(records, priceShockRecord{
			nearContract:           observation.NearContract,
			intradayReturn:         intradayReturn,
			absoluteIntradayReturn: absoluteIntradayReturn,
			trueRange:              trueRange,
			previousContractClose:  optionalFloat(previousClose, hasPreviousClose),
			shockReferenceCount:    len(shockReference),
			shockBoundary:          shockBoundary,
			atrReferenceCount:      len(atrReference),
			priorATR:               priorATR,
			trueRangeATRRatio:      trueRangeATRRatio,
			ohlcComplete:           ohlcComplete,
			signalContractEligible: signalContractEligible,
			referenceReady:         shockBoundary != nil && priorATR != nil && trueRangeATRRatio != nil,
		})
		if currentReferenceEligible {
			shockReferences = append(shockReferences, *absoluteIntradayReturn)
			trueRangeReferences = append(trueRangeReferences, *trueRange)
		}
		for availableContract, availableClose := range observation.CloseByContract {
			if !finite(availableClose) {
				return nil, ErrObservationInvalid
			}
			lastCloseByContract[availableContract] = availableClose
		}
	}
	return records, nil
}

func validPriceShockParameters(parameters PriceShockParameters) bool {
	return parameters.ReferenceObservations > 1 && parameters.MinimumReferenceObservations > 1 && parameters.MinimumReferenceObservations <= parameters.ReferenceObservations && parameters.ShockPercentile > 0 && parameters.ShockPercentile < 1 && parameters.ATRLookback >= 2 && parameters.MinimumTrueRangeATRRatio > 0 && parameters.MinimumTradingDaysToLastTradingDay >= 1
}

func expirySafe(observation Observation, minimumExpiryDays int) bool {
	return observation.VerifiedLastTradingDay != nil && observation.TradingDaysToLastTradingDay != nil && *observation.TradingDaysToLastTradingDay > minimumExpiryDays
}

func trailing(values []float64, count int) []float64 {
	if len(values) <= count {
		return values
	}
	return values[len(values)-count:]
}

func mean(values []float64) float64 {
	total := 0.0
	for _, value := range values {
		total += value
	}
	return total / float64(len(values))
}

func optionalFloat(value float64, present bool) *float64 {
	if !present {
		return nil
	}
	return &value
}

func finite(value float64) bool         { return !math.IsNaN(value) && !math.IsInf(value, 0) }
func finitePositive(value float64) bool { return finite(value) && value > 0 }
