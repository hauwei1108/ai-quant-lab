package paperday

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
	"gopkg.in/yaml.v3"
)

const regimeShadowSpecPath = "rules/market-regime/tmf-daily-3.0.0.yaml"
const regimeShadowSpecSHA256 = "9a5ae5cde8196a96228cc333ea5e4003de253c5680ca178faab3a73220ecc301"

// RegimeSpecVersion is the only Market Regime specification the Runtime
// evaluates. v3 made the deterministic calculation the authority: the premarket
// worker computes it once for every frozen roster strategy and the separate
// regime-shadow lane recomputes it as an audit.
const RegimeSpecVersion = "3.0.0"

// RegimeShadowObservation is the deterministic TX-derived regime for one
// trading date. The premarket worker turns an observed one into the Market
// Regime artifact every strategy evaluates against; the regime-shadow lane
// records the same calculation as an audit. It has no Strategy, Risk, Broker
// or Live authority of its own.
type RegimeShadowObservation struct {
	SchemaVersion        int    `json:"regime_shadow_observation_schema_version"`
	Status               string `json:"status"`
	Reason               string `json:"reason,omitempty"`
	TradingDate          string `json:"trading_date"`
	SourceProduct        string `json:"source_product"`
	SourceAsOf           string `json:"source_as_of,omitempty"`
	SpecID               string `json:"spec_id"`
	SpecVersion          string `json:"spec_version"`
	SpecSHA256           string `json:"spec_sha256"`
	Direction            string `json:"direction,omitempty"`
	Volatility           string `json:"volatility,omitempty"`
	EvidenceSHA256       string `json:"evidence_sha256,omitempty"`
	ActiveRegimeObserved bool   `json:"active_regime_observed"`
	ActiveDirection      string `json:"active_direction,omitempty"`
	ActiveVolatility     string `json:"active_volatility,omitempty"`
	DirectionMatch       *bool  `json:"direction_match,omitempty"`
	VolatilityMatch      *bool  `json:"volatility_match,omitempty"`
	SelectorEffect       string `json:"selector_effect"`
	PaperEffect          string `json:"paper_effect"`
	LiveEffect           string `json:"live_effect"`
}

type regimeShadowSpec struct {
	ID      string `yaml:"regime_spec_id"`
	Version string `yaml:"version"`
	Status  string `yaml:"status"`
	Market  struct {
		Product       string `yaml:"product"`
		Session       string `yaml:"session"`
		SourceProduct string `yaml:"state_source_product"`
	} `yaml:"market"`
	Purpose struct {
		ActiveSelectorEffect      string `yaml:"active_selector_effect"`
		StrategyEligibilityEffect string `yaml:"strategy_eligibility_effect"`
		PaperEffect               string `yaml:"paper_effect"`
		LiveEffect                string `yaml:"live_effect"`
	} `yaml:"purpose"`
	Active struct {
		Evaluator                  string  `yaml:"evaluator"`
		FinalDecider               string  `yaml:"final_decider"`
		CompleteEvidenceConfidence float64 `yaml:"complete_evidence_confidence"`
		ConfidenceIsProfit         bool    `yaml:"confidence_is_profit_probability"`
		HardGatesRequired          bool    `yaml:"strategy_specific_hard_gates_required"`
		NoMatchResult              string  `yaml:"no_matching_strategy_result"`
		MissingResult              string  `yaml:"missing_or_conflicting_evidence_result"`
		IntradaySwitch             string  `yaml:"intraday_strategy_switch"`
		MaximumSwitches            int     `yaml:"maximum_switches_per_day"`
	} `yaml:"active_selection"`
	Dimensions struct {
		Direction struct {
			SMAWindow      int `yaml:"close_sma_window"`
			ReturnLookback int `yaml:"return_lookback"`
			Bull           struct {
				Minimum float64 `yaml:"minimum_return"`
			} `yaml:"bull"`
			Bear struct {
				Maximum float64 `yaml:"maximum_return"`
			} `yaml:"bear"`
		} `yaml:"direction"`
		Volatility struct {
			Window          int     `yaml:"realized_window"`
			ReferenceWindow int     `yaml:"trailing_reference_window"`
			LowPercentile   float64 `yaml:"low_percentile"`
			HighPercentile  float64 `yaml:"high_percentile"`
		} `yaml:"volatility"`
	} `yaml:"dimensions"`
	Integrity struct {
		RequiredIndicators       []string `yaml:"required_indicators"`
		MaximumSourceCalendarGap int      `yaml:"maximum_source_calendar_gap_days"`
	} `yaml:"integrity"`
	Shadow struct {
		Evaluator              string `yaml:"evaluator"`
		ActiveSelectorEffect   string `yaml:"active_selector_effect"`
		SelectionAuthority     bool   `yaml:"selection_authority"`
		QualificationAuthority bool   `yaml:"qualification_authority"`
		RiskAuthority          bool   `yaml:"risk_authority"`
		BrokerAuthority        bool   `yaml:"broker_authority"`
	} `yaml:"shadow_observation"`
}

func ObserveRegimeShadow(ctx context.Context, root, tradingDate string, active *papercontract.MarketRegime, runner toolclient.Runner) RegimeShadowObservation {
	result := RegimeShadowObservation{SchemaVersion: 1, Status: "not_observed", TradingDate: tradingDate, SourceProduct: "TX", SelectorEffect: "none", PaperEffect: "none", LiveEffect: "none"}
	if ctx == nil || root == "" {
		result.Reason = "shadow_configuration_invalid"
		return result
	}
	tradeDay, err := time.Parse(time.DateOnly, tradingDate)
	if err != nil || tradeDay.Format(time.DateOnly) != tradingDate {
		result.Reason = "shadow_trading_date_invalid"
		return result
	}
	specPath := filepath.Join(root, filepath.FromSlash(regimeShadowSpecPath))
	raw, err := os.ReadFile(specPath)
	if err != nil {
		result.Reason = "shadow_spec_unavailable"
		return result
	}
	digest := sha256.Sum256(raw)
	result.SpecSHA256 = hex.EncodeToString(digest[:])
	if result.SpecSHA256 != regimeShadowSpecSHA256 {
		result.Reason = "shadow_spec_drift"
		return result
	}
	var spec regimeShadowSpec
	if yaml.Unmarshal(raw, &spec) != nil || !validRegimeShadowSpec(spec) {
		result.Reason = "shadow_spec_invalid"
		return result
	}
	result.SpecID, result.SpecVersion = spec.ID, spec.Version
	if runner == nil {
		runner, err = toolclient.NewProductionAdapter(root)
		if err != nil {
			result.Reason = "shadow_market_tool_unavailable"
			return result
		}
	}
	summary, err := runner.Run(ctx, toolclient.Market, "summary", "--product", "TX", "--session", "day")
	if err != nil || summary.ExitCode != 0 || summary.Envelope.Status != "ok" {
		result.Reason = "shadow_summary_unavailable"
		return result
	}
	indicators, err := runner.Run(ctx, toolclient.Market, "indicators", "--product", "TX", "--indicators", toolclient.TXRegimeShadowIndicators)
	if err != nil || indicators.ExitCode != 0 || indicators.Envelope.Status != "ok" {
		result.Reason = "shadow_indicators_unavailable"
		return result
	}
	summaryData, ok := summary.Envelope.Data.(map[string]any)
	if !ok {
		result.Reason = "shadow_summary_invalid"
		return result
	}
	indicatorData, ok := indicators.Envelope.Data.(map[string]any)
	if !ok {
		result.Reason = "shadow_indicators_invalid"
		return result
	}
	sourceAsOf, ok := summaryData["date"].(string)
	sourceDay, dateErr := time.Parse(time.DateOnly, sourceAsOf)
	expectedSourceDay, calendarErr := priorTradingDate(root, tradeDay)
	complete, _ := summaryData["session_complete"].(bool)
	if !ok || dateErr != nil || calendarErr != nil || !complete || sourceDay.Format(time.DateOnly) != expectedSourceDay.Format(time.DateOnly) || !sourceDay.Before(tradeDay) || tradeDay.Sub(sourceDay) > time.Duration(spec.Integrity.MaximumSourceCalendarGap)*24*time.Hour || indicatorData["data_end"] != sourceAsOf {
		result.Reason = "shadow_source_date_invalid"
		return result
	}
	result.SourceAsOf = sourceAsOf
	sessions, ok := summaryData["sessions"].(map[string]any)
	position, positionOK := sessions["position"].(map[string]any)
	values, valuesOK := indicatorData["indicators"].(map[string]any)
	closeValue, closeOK := finiteNumber(position["close"])
	latestClose, latestOK := finiteNumber(indicatorData["latest_close"])
	sma, smaOK := finiteNumber(values["sma120"])
	return60, returnOK := finiteNumber(values["return60"])
	volatility, volatilityOK := finiteNumber(values["volatility20"])
	low, lowOK := finiteNumber(values["volatility20_p30_252"])
	high, highOK := finiteNumber(values["volatility20_p70_252"])
	if !positionOK || !valuesOK || !closeOK || !latestOK || !smaOK || !returnOK || !volatilityOK || !lowOK || !highOK || closeValue <= 0 || latestClose <= 0 || sma <= 0 || volatility <= 0 || low <= 0 || high <= 0 || latestClose != closeValue || low > high || summaryData["product"] != "TX" || summaryData["requested_session"] != "day" || indicatorData["product"] != "TX" || indicatorData["session"] != "day" {
		result.Reason = "shadow_market_evidence_incomplete"
		return result
	}
	result.Direction = "Sideway"
	if closeValue > sma && return60 >= spec.Dimensions.Direction.Bull.Minimum {
		result.Direction = "Bull"
	} else if closeValue < sma && return60 <= spec.Dimensions.Direction.Bear.Maximum {
		result.Direction = "Bear"
	}
	result.Volatility = "Normal"
	if volatility <= low {
		result.Volatility = "Low"
	} else if volatility >= high {
		result.Volatility = "High"
	}
	summaryEvidenceHash, summaryHashErr := papercontract.Digest(summary.Envelope.Evidence)
	indicatorEvidenceHash, indicatorHashErr := papercontract.Digest(indicators.Envelope.Evidence)
	if summaryHashErr != nil || indicatorHashErr != nil || summaryEvidenceHash != indicatorEvidenceHash {
		result.Reason = "shadow_evidence_digest_failed"
		return result
	}
	result.EvidenceSHA256 = summaryEvidenceHash
	if active != nil {
		result.ActiveRegimeObserved = true
		result.ActiveDirection, result.ActiveVolatility = active.Direction, active.Volatility
		directionMatch, volatilityMatch := active.Direction == result.Direction, active.Volatility == result.Volatility
		result.DirectionMatch, result.VolatilityMatch = &directionMatch, &volatilityMatch
	}
	result.Status, result.Reason = "observed", ""
	return result
}

func priorTradingDate(root string, tradingDate time.Time) (time.Time, error) {
	for candidate := tradingDate.AddDate(0, 0, -1); tradingDate.Sub(candidate) <= 10*24*time.Hour; candidate = candidate.AddDate(0, 0, -1) {
		calendar, err := tradingcalendar.Load(filepath.Join(root, "rules", "calendars", "taifex-"+candidate.Format("2006")+".json"))
		if err != nil {
			return time.Time{}, err
		}
		open, err := calendar.IsTradingDate(candidate)
		if err != nil {
			return time.Time{}, err
		}
		if open {
			return candidate, nil
		}
	}
	return time.Time{}, os.ErrNotExist
}

// PriorTradingDate uses the versioned TAIFEX calendar rather than calendar-day
// arithmetic. Read-only review callers can share the selector's date mapping.
func PriorTradingDate(root string, tradingDate time.Time) (time.Time, error) {
	return priorTradingDate(root, tradingDate)
}

func validRegimeShadowSpec(spec regimeShadowSpec) bool {
	required := strings.Split(toolclient.TXRegimeShadowIndicators, ",")
	return spec.ID == "tmf-daily-tx-source-two-dimensional" && spec.Version == RegimeSpecVersion && spec.Status == "paper_active" && spec.Market.Product == "TMF" && spec.Market.Session == "day" && spec.Market.SourceProduct == "TX" && spec.Purpose.ActiveSelectorEffect == "tx_derived_regime_gates_each_frozen_strategy_independently" && spec.Purpose.StrategyEligibilityEffect == "preserve_strategy_specific_hard_gates" && spec.Purpose.PaperEffect == "premarket_strategy_intents" && spec.Purpose.LiveEffect == "none" && spec.Active.Evaluator == "deterministic_runtime" && spec.Active.FinalDecider == "Runtime" && spec.Active.CompleteEvidenceConfidence == 0.80 && !spec.Active.ConfidenceIsProfit && spec.Active.HardGatesRequired && spec.Active.NoMatchResult == "cash" && spec.Active.MissingResult == "cash" && spec.Active.IntradaySwitch == "forbidden" && spec.Active.MaximumSwitches == 0 && spec.Dimensions.Direction.SMAWindow > 1 && spec.Dimensions.Direction.ReturnLookback > 0 && spec.Dimensions.Direction.Bull.Minimum > 0 && spec.Dimensions.Direction.Bear.Maximum < 0 && spec.Dimensions.Volatility.Window > 1 && spec.Dimensions.Volatility.ReferenceWindow > 1 && spec.Dimensions.Volatility.LowPercentile >= 0 && spec.Dimensions.Volatility.LowPercentile < spec.Dimensions.Volatility.HighPercentile && spec.Dimensions.Volatility.HighPercentile <= 1 && slices.Equal(spec.Integrity.RequiredIndicators, required) && spec.Integrity.MaximumSourceCalendarGap == 4 && spec.Shadow.Evaluator == "deterministic_runtime_recomputation" && spec.Shadow.ActiveSelectorEffect == "none" && !spec.Shadow.SelectionAuthority && !spec.Shadow.QualificationAuthority && !spec.Shadow.RiskAuthority && !spec.Shadow.BrokerAuthority
}

func finiteNumber(value any) (float64, bool) {
	var result float64
	switch typed := value.(type) {
	case json.Number:
		parsed, err := typed.Float64()
		if err != nil {
			return 0, false
		}
		result = parsed
	case float64:
		result = typed
	case int:
		result = float64(typed)
	default:
		return 0, false
	}
	return result, math.IsNaN(result) == false && math.IsInf(result, 0) == false
}

func (value RegimeShadowObservation) Details() map[string]any {
	return map[string]any{
		"shadow_status": value.Status, "shadow_reason": value.Reason,
		"shadow_spec_id": value.SpecID, "shadow_spec_version": value.SpecVersion, "shadow_spec_sha256": value.SpecSHA256,
		"source_product": value.SourceProduct, "source_as_of": value.SourceAsOf,
		"shadow_direction": value.Direction, "shadow_volatility": value.Volatility, "source_evidence_sha256": value.EvidenceSHA256,
		"active_regime_observed": value.ActiveRegimeObserved, "active_direction": value.ActiveDirection, "active_volatility": value.ActiveVolatility,
		"direction_match": value.DirectionMatch, "volatility_match": value.VolatilityMatch,
		"selector_effect": value.SelectorEffect, "paper_effect": value.PaperEffect, "live_effect": value.LiveEffect,
	}
}

// ValidatesActiveSelector proves that the proposal's Regime labels are the
// deterministic v3 calculation for the same date before acceptance.
func (value RegimeShadowObservation) ValidatesActiveSelector() bool {
	return value.Status == "observed" && value.SpecID == "tmf-daily-tx-source-two-dimensional" && value.SpecVersion == RegimeSpecVersion && value.SpecSHA256 == regimeShadowSpecSHA256 && value.ActiveRegimeObserved && value.DirectionMatch != nil && *value.DirectionMatch && value.VolatilityMatch != nil && *value.VolatilityMatch && value.SelectorEffect == "none" && value.PaperEffect == "none" && value.LiveEffect == "none"
}
