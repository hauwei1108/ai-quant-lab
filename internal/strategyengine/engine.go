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
	DirectionalCarryEngineID           = "tx-directional-carry"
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
	ErrInsufficientHistory      = errors.New("strategyengine: insufficient history")
	ErrSignalPeriodEmpty        = errors.New("strategyengine: signal period empty")
	ErrHeldContractPriceMissing = errors.New("strategyengine: held contract price missing")
	ErrRegimeAlignment          = errors.New("strategyengine: regime alignment failed")
	ErrOfficialCalendarRequired = errors.New("strategyengine: official calendar required")
)

// Engine 是策略數學的公開 seam。它只接受 typed observations 並回傳 raw signal。
type Engine interface {
	Evaluate(context.Context, Request) (Result, error)
}

// Request 是單一策略引擎在固定 as-of 的完整、唯讀輸入。
type Request struct {
	EngineID string
	AsOf     string
	Inputs   StrategyInputs
}

// StrategyInputs groups all evidence and frozen strategy details required at
// the Evaluate seam. Engine-specific data stays behind its domain grouping
// rather than becoming another top-level Request field.
type StrategyInputs struct {
	EvaluationWindow EvaluationWindow
	TermStructure    TermStructureEvidence
	Regime           RegimeEvidence
	Session          SessionEvidence
	Details          StrategyDetails
}

type EvaluationWindow struct {
	StartDate string
}

type TermStructureEvidence struct {
	Observations []Observation
}

type RegimeEvidence struct {
	Eligibility []RegimeRule
}

type SessionEvidence struct {
	NextCalendarDayTrading *bool
}

type StrategyDetails struct {
	PriorDayCarry    *PriorDayCarryParameters
	DirectionalCarry *DirectionalCarryParameters
	PriceShock       *PriceShockParameters
}

// DirectionalCarryParameters 固定 Directional Carry 的進出場、流動性與持倉限制。
type DirectionalCarryParameters struct {
	ReferenceObservations              int     `json:"reference_observations"`
	MinimumReferenceObservations       int     `json:"minimum_reference_observations"`
	LowerEntryPercentile               float64 `json:"lower_entry_percentile"`
	UpperEntryPercentile               float64 `json:"upper_entry_percentile"`
	LowerExitPercentile                float64 `json:"lower_exit_percentile"`
	UpperExitPercentile                float64 `json:"upper_exit_percentile"`
	MinimumNextToNearVolumeRatio       float64 `json:"minimum_next_to_near_volume_ratio"`
	MaximumNextToNearVolumeRatio       float64 `json:"maximum_next_to_near_volume_ratio"`
	MinimumTradingDaysToLastTradingDay int     `json:"minimum_trading_days_to_last_trading_day"`
	MaxHoldingDays                     int     `json:"max_holding_days"`
	ComparisonWarmup                   int     `json:"comparison_warmup"`
}

// ContractPair 是當日可交易相鄰月份的固定識別。
type ContractPair struct {
	Near string
	Next string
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
	NextContract                        *string
	Pair                                *ContractPair
	SettlementByContract                map[string]float64
	ExpiryCalendarStatus                *string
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
	AsOf          string
	Signal        SignalDecision
	Position      PositionPath
	Contracts     ContractEvidence
	TermStructure TermStructureResult
	Regime        RegimeDecision
	PriceShock    PriceShockResult
	Session       SessionResult
}

type SignalDecision struct {
	EffectiveSession string
	RawSignal        string
	Action           string
	Reason           string
}

type PositionPath struct {
	From                      int
	Target                    int
	DuringSession             int
	AfterSessionClose         int
	AfterNightClose           int
	DuringClosedInterval      int
	DuringNextDaySession      int
	AfterNextDayClose         int
	HoldingPeriodsAfterSignal int
}

type ContractEvidence struct {
	SignalNearContract          *string
	TargetContract              *string
	NearContract                *string
	NextContract                *string
	ExecutionContractRule       string
	SignalEligible              bool
	ExpirySafe                  bool
	ExpiryCalendarStatus        *string
	VerifiedLastTradingDay      *string
	TradingDaysToLastTradingDay *int
}

type TermStructureResult struct {
	MonthlySlope   *float64
	VolumeRatio    *float64
	ReferenceCount int
	Boundaries     BoundaryEvidence
	CurveEligible  bool
}

type BoundaryEvidence struct {
	LowerEntry *float64
	UpperEntry *float64
	LowerExit  *float64
	UpperExit  *float64
}

type RegimeDecision struct {
	Direction  string
	Volatility string
	Applicable bool
}

type PriceShockResult struct {
	IntradayReturn         *float64
	AbsoluteIntradayReturn *float64
	TrueRange              *float64
	PreviousContractClose  *float64
	ReferenceCount         int
	ShockBoundary          *float64
	ATRReferenceCount      int
	PriorATR               *float64
	TrueRangeATRRatio      *float64
	ReferenceReady         bool
	Triggered              bool
	TrueRangeFilterPassed  bool
}

type SessionResult struct {
	OvernightPositionAllowed        bool
	CalendarMidnightWithinSession   bool
	PostSessionPositionAllowed      bool
	WeekendOrHolidayPositionAllowed bool
	FutureExecutionPricesRead       bool
}

type deterministicEngine struct{}

// New 建立沒有外部相依與可變狀態的策略引擎。
func New() Engine { return deterministicEngine{} }

// observationIndex locates the requested as-of observation without exposing a
// second evaluation seam. Callers must reject a missing as-of date.
func observationIndex(observations []Observation, asOf string) int {
	for index, observation := range observations {
		if observation.Date == asOf {
			return index
		}
	}
	return -1
}

// validateRegimeAlignment rejects incomplete regime evidence. Strategies pass
// exactly the portion of their evaluation window that their contract requires.
func validateRegimeAlignment(observations []Observation) error {
	for _, observation := range observations {
		if strings.TrimSpace(observation.RegimeDirection) == "" || strings.TrimSpace(observation.RegimeVolatility) == "" {
			return ErrRegimeAlignment
		}
	}
	return nil
}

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
	if request.EngineID == DirectionalCarryEngineID {
		return evaluateDirectionalCarry(ctx, request)
	}
	if request.EngineID != PriorDayCarryIntradayEngineID {
		return Result{}, ErrEngineUnsupported
	}
	return evaluatePriorDayCarryIntraday(request)
}

func evaluatePriorDayCarryIntraday(request Request) (Result, error) {
	parameters := request.Inputs.Details.PriorDayCarry
	if parameters == nil || !validParameters(*parameters) {
		return Result{}, ErrConfigInvalid
	}
	asOfIndex := observationIndex(request.Inputs.TermStructure.Observations, request.AsOf)
	if asOfIndex < 0 {
		return Result{}, ErrSignalDateUnavailable
	}
	observation := request.Inputs.TermStructure.Observations[asOfIndex]
	if err := validateRegimeAlignment(request.Inputs.TermStructure.Observations[asOfIndex : asOfIndex+1]); err != nil {
		return Result{}, err
	}

	priorSlopes := make([]float64, 0, parameters.ReferenceObservations)
	for _, item := range request.Inputs.TermStructure.Observations[:asOfIndex] {
		if priorDayCarryEligible(item, *parameters) {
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
	curveEligible := priorDayCarryEligible(observation, *parameters)
	regimeApplicable := regimeApplicable(observation, request.Inputs.Regime.Eligibility)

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
		AsOf:          observation.Date,
		Signal:        SignalDecision{EffectiveSession: "next_complete_day_session_open_to_close", RawSignal: rawSignal, Action: action, Reason: reason},
		Position:      PositionPath{DuringSession: position},
		Contracts:     ContractEvidence{SignalNearContract: observation.NearContract, ExecutionContractRule: "same_explicit_near_contract_if_still_near_and_expiry_safe"},
		TermStructure: TermStructureResult{MonthlySlope: observation.MonthlySlope, VolumeRatio: observation.VolumeRatio, ReferenceCount: len(priorSlopes), Boundaries: BoundaryEvidence{LowerEntry: lowerBoundary, UpperEntry: upperBoundary}, CurveEligible: curveEligible},
		Regime:        RegimeDecision{Direction: observation.RegimeDirection, Volatility: observation.RegimeVolatility, Applicable: regimeApplicable},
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

func priorDayCarryEligible(observation Observation, parameters PriorDayCarryParameters) bool {
	return liquidAndExpiryEligible(observation, liquidityExpiryRequirements{
		minimumVolumeRatio: parameters.MinimumNextToNearVolumeRatio,
		maximumVolumeRatio: parameters.MaximumNextToNearVolumeRatio,
		minimumExpiryDays:  parameters.MinimumTradingDaysToLastTradingDay,
	})
}

type liquidityExpiryRequirements struct {
	minimumVolumeRatio float64
	maximumVolumeRatio float64
	minimumExpiryDays  int
}

func liquidAndExpiryEligible(observation Observation, requirements liquidityExpiryRequirements) bool {
	return observation.Complete && observation.NearOpenInterest != nil && observation.NextOpenInterest != nil && observation.VolumeRatio != nil &&
		finite(*observation.VolumeRatio) && *observation.VolumeRatio >= requirements.minimumVolumeRatio && *observation.VolumeRatio < requirements.maximumVolumeRatio &&
		expirySafe(observation, requirements.minimumExpiryDays)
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
