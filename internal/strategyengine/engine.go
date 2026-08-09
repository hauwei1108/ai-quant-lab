// Package strategyengine 提供不含 I/O、權限或交易副作用的確定性策略訊號計算。
package strategyengine

import (
	"context"
	"errors"
	"math"
	"sort"
	"strings"
)

const (
	PriorDayCarryIntradayEngineID      = "tx-prior-day-carry-intraday"
	PriorDayPriceShockIntradayEngineID = "tx-prior-day-price-shock-intraday-reversal"
	DayPriceShockNightEngineID         = "tx-day-price-shock-night-reversal"
	DayPriceShockCrossSessionEngineID  = "tx-day-price-shock-cross-session-reversal"
)

var (
	ErrConfigInvalid            = errors.New("strategyengine: config invalid")
	ErrEngineUnsupported        = errors.New("strategyengine: engine unsupported")
	ErrObservationInvalid       = errors.New("strategyengine: observation invalid")
	ErrSignalDateUnavailable    = errors.New("strategyengine: signal date unavailable")
	ErrRegimeAlignment          = errors.New("strategyengine: regime alignment failed")
	ErrOfficialCalendarRequired = errors.New("strategyengine: official calendar required")
)

// Engine 是策略數學的公開 seam。它只接受 typed observations 並回傳 raw signal。
type Engine interface {
	Evaluate(context.Context, Request) (Result, error)
}

// Request 是單一策略引擎在固定 as-of 的完整、唯讀輸入。
type Request struct {
	EngineID               string
	AsOf                   string
	Parameters             PriorDayCarryParameters
	PriceShock             *PriceShockParameters
	NextCalendarDayTrading *bool
	RegimeEligibility      []RegimeRule
	Observations           []Observation
}

// PriorDayCarryParameters 合併既有 strategy frozen parameters 與 evaluate config。
type PriorDayCarryParameters struct {
	ReferenceObservations              int
	MinimumReferenceObservations       int
	LowerEntryPercentile               float64
	UpperEntryPercentile               float64
	MinimumNextToNearVolumeRatio       float64
	MaximumNextToNearVolumeRatio       float64
	MinimumTradingDaysToLastTradingDay int
}

// PriceShockParameters 固定價格衝擊分位、ATR 與到期安全門檻。
type PriceShockParameters struct {
	ReferenceObservations              int
	MinimumReferenceObservations       int
	ShockPercentile                    float64
	ATRLookback                        int
	MinimumTrueRangeATRRatio           float64
	MinimumTradingDaysToLastTradingDay int
}

// RegimeRule 是允許策略同時持有 long 與 short 能力的事前狀態規則。
type RegimeRule struct {
	Direction        string
	Volatility       []string
	AllowedPositions []string
}

// Observation 是已由上游對齊期限結構與 Regime 的單日觀察。
// 指標使用 pointer 表示來源缺值，避免以零值冒充有效資料。
type Observation struct {
	Date                                string
	Complete                            bool
	NearOpenInterest                    *float64
	NextOpenInterest                    *float64
	VolumeRatio                         *float64
	VerifiedLastTradingDay              *string
	TradingDaysToLastTradingDay         *int
	MonthlySlope                        *float64
	NearContract                        *string
	OperationalContractIdentityVerified bool
	OpenByContract                      map[string]float64
	HighByContract                      map[string]float64
	LowByContract                       map[string]float64
	CloseByContract                     map[string]float64
	RegimeDirection                     string
	RegimeVolatility                    string
}

// Result 保留 Python evaluate 既有決策欄位，使後續 Adapter 可做逐欄 parity。
type Result struct {
	AsOf                               string
	EffectiveSession                   string
	RawSignal                          string
	Action                             string
	TargetPositionDuringSession        int
	TargetPositionAfterSessionClose    int
	SignalNearContract                 *string
	ExecutionContractRule              string
	MonthlySlope                       *float64
	VolumeRatio                        *float64
	ReferenceCount                     int
	LowerEntryBoundary                 *float64
	UpperEntryBoundary                 *float64
	CurveEligible                      bool
	RegimeDirectionEvidence            string
	RegimeVolatilityEvidence           string
	RegimeApplicableEvidence           bool
	OvernightPositionAllowed           bool
	DecisionReason                     string
	IntradayReturn                     *float64
	AbsoluteIntradayReturn             *float64
	TrueRange                          *float64
	PreviousContractClose              *float64
	ShockReferenceCount                int
	ShockBoundary                      *float64
	ATRReferenceCount                  int
	PriorATR                           *float64
	TrueRangeATRRatio                  *float64
	SignalContractEligible             bool
	ReferenceReady                     bool
	ShockTriggered                     bool
	TrueRangeFilterPassed              bool
	TargetPositionAfterNightClose      int
	TargetPositionDuringClosedInterval int
	TargetPositionDuringNextDaySession int
	TargetPositionAfterNextDayClose    int
	CalendarMidnightWithinSession      bool
	PostSessionPositionAllowed         bool
	WeekendOrHolidayPositionAllowed    bool
	FutureExecutionPricesRead          bool
}

type deterministicEngine struct{}

// New 建立沒有外部相依與可變狀態的策略引擎。
func New() Engine { return deterministicEngine{} }

func (deterministicEngine) Evaluate(ctx context.Context, request Request) (Result, error) {
	if err := ctx.Err(); err != nil {
		return Result{}, err
	}
	if request.EngineID == PriorDayPriceShockIntradayEngineID {
		return evaluatePriceShockIntraday(request)
	}
	if request.EngineID == DayPriceShockNightEngineID {
		return evaluatePriceShockNight(request)
	}
	if request.EngineID == DayPriceShockCrossSessionEngineID {
		return evaluatePriceShockCrossSession(request)
	}
	if request.EngineID != PriorDayCarryIntradayEngineID {
		return Result{}, ErrEngineUnsupported
	}
	return evaluatePriorDayCarryIntraday(request)
}

func evaluatePriorDayCarryIntraday(request Request) (Result, error) {
	parameters := request.Parameters
	if !validParameters(parameters) {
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

	priorSlopes := make([]float64, 0, parameters.ReferenceObservations)
	for _, item := range request.Observations[:asOfIndex] {
		if eligible(item, parameters) {
			if item.MonthlySlope == nil || math.IsNaN(*item.MonthlySlope) || math.IsInf(*item.MonthlySlope, 0) {
				return Result{}, ErrObservationInvalid
			}
			priorSlopes = append(priorSlopes, *item.MonthlySlope)
		}
	}
	if len(priorSlopes) > parameters.ReferenceObservations {
		priorSlopes = priorSlopes[len(priorSlopes)-parameters.ReferenceObservations:]
	}

	boundariesReady := len(priorSlopes) >= parameters.MinimumReferenceObservations
	var lowerBoundary, upperBoundary *float64
	if boundariesReady {
		lower := percentile(priorSlopes, parameters.LowerEntryPercentile)
		upper := percentile(priorSlopes, parameters.UpperEntryPercentile)
		lowerBoundary = &lower
		upperBoundary = &upper
	}
	curveEligible := eligible(observation, parameters)
	regimeApplicable := regimeApplicable(observation, request.RegimeEligibility)

	position := 0
	reason := "cash"
	switch {
	case !curveEligible:
		reason = "signal_curve_ineligible_cash"
	case !regimeApplicable:
		reason = "regime_cash"
	case !boundariesReady:
		reason = "reference_warmup_cash"
	case observation.MonthlySlope != nil && *observation.MonthlySlope <= *lowerBoundary:
		position = 1
		reason = "intraday_long_next_session"
	case observation.MonthlySlope != nil && *observation.MonthlySlope >= *upperBoundary:
		position = -1
		reason = "intraday_short_next_session"
	}

	rawSignal := "flat"
	action := "cash"
	if position > 0 {
		rawSignal = "long"
		action = "open_at_next_day_session_then_force_close"
	} else if position < 0 {
		rawSignal = "short"
		action = "open_at_next_day_session_then_force_close"
	}
	return Result{
		AsOf:                            observation.Date,
		EffectiveSession:                "next_complete_day_session_open_to_close",
		RawSignal:                       rawSignal,
		Action:                          action,
		TargetPositionDuringSession:     position,
		TargetPositionAfterSessionClose: 0,
		SignalNearContract:              observation.NearContract,
		ExecutionContractRule:           "same_explicit_near_contract_if_still_near_and_expiry_safe",
		MonthlySlope:                    observation.MonthlySlope,
		VolumeRatio:                     observation.VolumeRatio,
		ReferenceCount:                  len(priorSlopes),
		LowerEntryBoundary:              lowerBoundary,
		UpperEntryBoundary:              upperBoundary,
		CurveEligible:                   curveEligible,
		RegimeDirectionEvidence:         observation.RegimeDirection,
		RegimeVolatilityEvidence:        observation.RegimeVolatility,
		RegimeApplicableEvidence:        regimeApplicable,
		OvernightPositionAllowed:        false,
		DecisionReason:                  reason,
	}, nil
}

func validParameters(parameters PriorDayCarryParameters) bool {
	return parameters.ReferenceObservations > 1 &&
		parameters.MinimumReferenceObservations > 1 &&
		parameters.MinimumReferenceObservations <= parameters.ReferenceObservations &&
		parameters.MinimumNextToNearVolumeRatio > 0 &&
		parameters.MaximumNextToNearVolumeRatio > parameters.MinimumNextToNearVolumeRatio &&
		parameters.MinimumTradingDaysToLastTradingDay >= 1 &&
		parameters.LowerEntryPercentile >= 0 &&
		parameters.LowerEntryPercentile < parameters.UpperEntryPercentile &&
		parameters.UpperEntryPercentile <= 1 &&
		math.Abs(parameters.LowerEntryPercentile+parameters.UpperEntryPercentile-1) <= 1e-12
}

func eligible(observation Observation, parameters PriorDayCarryParameters) bool {
	return observation.Complete &&
		observation.NearOpenInterest != nil &&
		observation.NextOpenInterest != nil &&
		observation.VolumeRatio != nil &&
		*observation.VolumeRatio >= parameters.MinimumNextToNearVolumeRatio &&
		*observation.VolumeRatio < parameters.MaximumNextToNearVolumeRatio &&
		observation.VerifiedLastTradingDay != nil &&
		observation.TradingDaysToLastTradingDay != nil &&
		*observation.TradingDaysToLastTradingDay > parameters.MinimumTradingDaysToLastTradingDay
}

func regimeApplicable(observation Observation, rules []RegimeRule) bool {
	if observation.RegimeDirection == "uncertain" || observation.RegimeVolatility == "uncertain" {
		return false
	}
	for _, rule := range rules {
		if rule.Direction != observation.RegimeDirection || !contains(rule.Volatility, observation.RegimeVolatility) {
			continue
		}
		if contains(rule.AllowedPositions, "long") && contains(rule.AllowedPositions, "short") {
			return true
		}
	}
	return false
}

func contains(values []string, wanted string) bool {
	for _, value := range values {
		if value == wanted {
			return true
		}
	}
	return false
}

func percentile(values []float64, fraction float64) float64 {
	ordered := append([]float64(nil), values...)
	sort.Float64s(ordered)
	position := float64(len(ordered)-1) * fraction
	lower := int(math.Floor(position))
	upper := int(math.Ceil(position))
	if lower == upper {
		return ordered[lower]
	}
	weight := position - float64(lower)
	return ordered[lower]*(1-weight) + ordered[upper]*weight
}
