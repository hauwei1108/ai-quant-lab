package agentpaper

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"time"
)

// NightSignalEvidence retains the exact read-only backtest.signal envelope.
// It is evidence, never a DailyProposal or an execution authorization.
type NightSignalEvidence struct {
	EnvelopeBytes  []byte `json:"envelope_bytes"`
	EnvelopeSHA256 string `json:"envelope_sha256"`
}

type NightSignalBinding struct {
	StrategyID, StrategyVersion, SignalDate string
}

// NightSignalSummary is the complete public projection. Unknown envelope
// fields, paths, diagnostics and arbitrary reason text never leave this seam.
type NightSignalSummary struct {
	Status                 string `json:"status"`
	Category               string `json:"category"`
	DecisionReason         string `json:"decision_reason"`
	RawSignal              string `json:"raw_signal,omitempty"`
	EnvelopeSHA256         string `json:"envelope_sha256,omitempty"`
	SignalContractEligible *bool  `json:"signal_contract_eligible,omitempty"`
	OHLCComplete           *bool  `json:"ohlc_complete,omitempty"`
	ReferenceReady         *bool  `json:"reference_ready,omitempty"`
	ShockTriggered         *bool  `json:"shock_triggered,omitempty"`
	TrueRangeFilterPassed  *bool  `json:"true_range_filter_passed,omitempty"`
	RegimeApplicable       *bool  `json:"regime_applicable,omitempty"`
	RegimeDirection        string `json:"regime_direction,omitempty"`
	TransactionAuthority   bool   `json:"transaction_authority"`
	LiveEffect             string `json:"live_effect"`
}

type nightSignalEnvelope struct {
	SchemaVersion string          `json:"schema_version"`
	Tool          string          `json:"tool"`
	Command       string          `json:"command"`
	Status        string          `json:"status"`
	Error         json.RawMessage `json:"error"`
	Data          struct {
		EngineID            string `json:"engine_id"`
		StrategyID          string `json:"strategy_id"`
		StrategyVersion     string `json:"strategy_version"`
		Product             string `json:"data_product"`
		PortfolioDecision   *bool  `json:"portfolio_decision"`
		RiskApproved        *bool  `json:"risk_approved"`
		ExecutionAuthorized *bool  `json:"execution_authorized"`
		LifecycleEffect     string `json:"lifecycle_effect"`
		Signal              struct {
			AsOf             string `json:"as_of"`
			Raw              string `json:"raw_signal"`
			Reason           string `json:"decision_reason"`
			EffectiveSession string `json:"effective_session"`
			ContractRule     string `json:"execution_contract_rule"`
			FuturePrices     *bool  `json:"future_execution_prices_read"`
			RegimeDirection  string `json:"regime_direction_evidence"`
			ContractEligible *bool  `json:"signal_contract_eligible"`
			OHLCComplete     *bool  `json:"ohlc_complete"`
			ReferenceReady   *bool  `json:"reference_ready"`
			ShockTriggered   *bool  `json:"shock_triggered"`
			RangePassed      *bool  `json:"true_range_filter_passed"`
			RegimeApplicable *bool  `json:"regime_applicable_evidence"`
		} `json:"signal"`
	} `json:"data"`
}

func NewNightSignalEvidence(raw []byte, binding NightSignalBinding) (NightSignalEvidence, error) {
	hash := sha256.Sum256(raw)
	value := NightSignalEvidence{EnvelopeBytes: append([]byte(nil), raw...), EnvelopeSHA256: hex.EncodeToString(hash[:])}
	return value, value.Validate(binding)
}

func (v NightSignalEvidence) Validate(binding NightSignalBinding) error {
	_, err := v.Observation(binding)
	return err
}

func (v NightSignalEvidence) Observation(binding NightSignalBinding) (NightSignalSummary, error) {
	unknown := NightSignalSummary{Status: "unknown", Category: "unknown", DecisionReason: "signal_evidence_invalid", LiveEffect: "none"}
	day, err := time.Parse(time.DateOnly, binding.SignalDate)
	if err != nil || day.Format(time.DateOnly) != binding.SignalDate || binding.StrategyID == "" || binding.StrategyVersion == "" || len(v.EnvelopeBytes) == 0 || len(v.EnvelopeBytes) > 256*1024 {
		return unknown, fmt.Errorf("night signal evidence unavailable")
	}
	hash := sha256.Sum256(v.EnvelopeBytes)
	var envelope nightSignalEnvelope
	if v.EnvelopeSHA256 != hex.EncodeToString(hash[:]) || json.Unmarshal(v.EnvelopeBytes, &envelope) != nil {
		return unknown, fmt.Errorf("night signal evidence integrity invalid")
	}
	d, signal := envelope.Data, envelope.Data.Signal
	isFalse := func(v *bool) bool { return v != nil && !*v }
	if envelope.SchemaVersion != "1" || envelope.Tool != "backtest" || envelope.Command != "signal" || envelope.Status != "ok" || len(envelope.Error) != 0 && string(envelope.Error) != "null" || d.EngineID != "tx-day-price-shock-night-reversal" || d.StrategyID != binding.StrategyID || d.StrategyVersion != binding.StrategyVersion || d.Product != "TMF" || signal.AsOf != binding.SignalDate || !isFalse(d.PortfolioDecision) || !isFalse(d.RiskApproved) || !isFalse(d.ExecutionAuthorized) || d.LifecycleEffect != "none" || !isFalse(signal.FuturePrices) || signal.EffectiveSession != "next_exchange_trading_date_night_session_1500_to_0500" || signal.ContractRule != "same_explicit_near_contract_if_still_near_and_expiry_safe" || signal.Raw != "flat" && signal.Raw != "long" && signal.Raw != "short" || len(signal.Reason) == 0 || len(signal.Reason) > 128 || signal.ContractEligible == nil || signal.ReferenceReady == nil || signal.ShockTriggered == nil || signal.RangePassed == nil || signal.RegimeApplicable == nil {
		return unknown, fmt.Errorf("night signal identity or authority invalid")
	}
	if signal.RegimeDirection != "Bull" && signal.RegimeDirection != "Bear" && signal.RegimeDirection != "Sideway" && signal.RegimeDirection != "uncertain" || signal.Raw != "flat" && (signal.RegimeDirection != "Bull" || !*signal.RegimeApplicable) {
		return unknown, fmt.Errorf("night signal regime invalid")
	}
	category, reason := "unknown", "unknown_reason"
	switch signal.Reason {
	case "signal_ohlc_incomplete_cash", "reference_warmup_cash":
		category, reason = "data_insufficient_cash", signal.Reason
	case "signal_contract_ineligible_cash", "regime_cash", "shock_below_threshold_cash", "true_range_filter_cash", "zero_return_cash":
		category, reason = "normal_cash", signal.Reason
	case "positive_shock_intraday_short_next_session", "negative_shock_intraday_long_next_session":
		category, reason = "entry_signal", signal.Reason
	}
	if signal.Reason == "next_calendar_day_non_trading_cash" {
		return unknown, fmt.Errorf("night signal contains cross-session reason")
	}
	if signal.Reason == "regime_cash" && signal.RegimeDirection == "uncertain" {
		category = "data_insufficient_cash"
	}
	if category == "entry_signal" && signal.Raw == "flat" || (category == "normal_cash" || category == "data_insufficient_cash") && signal.Raw != "flat" {
		return unknown, fmt.Errorf("night signal reason contradicts action")
	}
	if signal.Reason == "signal_ohlc_incomplete_cash" && signal.OHLCComplete != nil && *signal.OHLCComplete || signal.Reason == "reference_warmup_cash" && *signal.ReferenceReady || signal.Reason == "positive_shock_intraday_short_next_session" && signal.Raw != "short" || signal.Reason == "negative_shock_intraday_long_next_session" && signal.Raw != "long" || signal.Raw != "flat" && (!*signal.ContractEligible || !*signal.ReferenceReady || !*signal.ShockTriggered || !*signal.RangePassed || signal.OHLCComplete != nil && !*signal.OHLCComplete) {
		return unknown, fmt.Errorf("night signal data flags contradict outcome")
	}
	// Preserve the producer's first-rejection precedence. In particular, a
	// missing OHLC/reference must not become a normal threshold-based cash.
	ohlcReady := signal.OHLCComplete == nil || *signal.OHLCComplete
	priorReady := *signal.ContractEligible && ohlcReady
	dataReady := priorReady && *signal.RegimeApplicable && *signal.ReferenceReady
	validReason := true
	switch signal.Reason {
	case "signal_contract_ineligible_cash":
		validReason = !*signal.ContractEligible
	case "signal_ohlc_incomplete_cash":
		validReason = *signal.ContractEligible && (signal.OHLCComplete == nil || !*signal.OHLCComplete)
	case "regime_cash":
		validReason = priorReady && !*signal.RegimeApplicable
	case "reference_warmup_cash":
		validReason = priorReady && *signal.RegimeApplicable && !*signal.ReferenceReady
	case "shock_below_threshold_cash":
		validReason = dataReady && !*signal.ShockTriggered
	case "true_range_filter_cash":
		validReason = dataReady && *signal.ShockTriggered && !*signal.RangePassed
	case "zero_return_cash":
		validReason = dataReady && *signal.ShockTriggered && *signal.RangePassed
	}
	if !validReason {
		return unknown, fmt.Errorf("night signal reason precedence invalid")
	}
	return NightSignalSummary{Status: "observed", Category: category, DecisionReason: reason, RawSignal: signal.Raw, EnvelopeSHA256: v.EnvelopeSHA256, SignalContractEligible: signal.ContractEligible, OHLCComplete: signal.OHLCComplete, ReferenceReady: signal.ReferenceReady, ShockTriggered: signal.ShockTriggered, TrueRangeFilterPassed: signal.RangePassed, RegimeApplicable: signal.RegimeApplicable, RegimeDirection: signal.RegimeDirection, LiveEffect: "none"}, nil
}
