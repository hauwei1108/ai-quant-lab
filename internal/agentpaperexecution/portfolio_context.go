package agentpaperexecution

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

var portfolioVersionPattern = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)
var portfolioIdentifierPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)

type PortfolioRuntimeContext struct {
	SchemaVersion          int                        `json:"portfolio_runtime_context_schema_version"`
	ContextID              string                     `json:"context_id"`
	Version                string                     `json:"version"`
	TaskID                 string                     `json:"task_id"`
	Mode                   string                     `json:"mode"`
	Status                 string                     `json:"status"`
	Product                string                     `json:"product"`
	StrategyID             string                     `json:"strategy_id"`
	StrategyVersion        string                     `json:"strategy_version"`
	StrategyStage          string                     `json:"strategy_stage"`
	Lane                   multidaypaper.Lane         `json:"lane"`
	ExecutionSession       multidaypaper.Session      `json:"execution_session"`
	MaximumContracts       int                        `json:"maximum_contracts"`
	PlannedLossTWD         int64                      `json:"planned_loss_twd"`
	RoundTripCostsTWD      float64                    `json:"round_trip_costs_twd"`
	StopDistancePoints     float64                    `json:"stop_distance_points"`
	MaximumHoldingDays     int                        `json:"maximum_holding_trading_days"`
	RegimePolicy           multidaypaper.RegimePolicy `json:"regime_policy"`
	HeldRegimes            []string                   `json:"held_regimes"`
	RegimeThreshold        float64                    `json:"regime_confidence_threshold"`
	OvernightStressTWD     float64                    `json:"overnight_stress_twd"`
	WeekendHolding         bool                       `json:"weekend_holding"`
	WeekendStressLossTWD   int64                      `json:"weekend_stress_loss_twd"`
	WeekendEvidenceID      string                     `json:"weekend_evidence_id"`
	RollAllowed            bool                       `json:"roll_allowed"`
	RollMaximumCostTWD     int64                      `json:"roll_maximum_cost_twd"`
	RollEvidenceID         string                     `json:"roll_evidence_id"`
	OperationalReleaseID   string                     `json:"operational_release_id"`
	StrategyStateReference PortfolioEvidenceRef       `json:"strategy_state_reference"`
	RepositoryEvidence     []PortfolioEvidenceRef     `json:"repository_evidence"`
	Simulation             bool                       `json:"simulation"`
	BrokerOrders           bool                       `json:"broker_orders"`
	AutomationInitialState string                     `json:"automation_initial_state"`
	LiveEffect             string                     `json:"live_effect"`
	path                   string
	sha256                 string
}

type PortfolioEvidenceRef struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

type PortfolioSignal struct {
	SchemaVersion    int       `json:"portfolio_signal_schema_version"`
	StrategyID       string    `json:"strategy_id"`
	StrategyVersion  string    `json:"strategy_version"`
	TradingDate      string    `json:"trading_date"`
	ContractID       string    `json:"contract_id"`
	Side             Side      `json:"side"`
	ObservedAt       time.Time `json:"observed_at"`
	Regime           string    `json:"regime"`
	RegimeConfidence float64   `json:"regime_confidence"`
	Simulation       bool      `json:"simulation"`
	LiveEffect       string    `json:"live_effect"`
	path             string
	sha256           string
}

func (c PortfolioRuntimeContext) SHA256() string { return c.sha256 }

func LoadPortfolioRuntimeContext(path, repositoryRoot string) (PortfolioRuntimeContext, error) {
	return loadPortfolioRuntimeContext(path, repositoryRoot, true)
}

func LoadActivePortfolioRuntimeContext(path, repositoryRoot string) (PortfolioRuntimeContext, error) {
	return loadPortfolioRuntimeContext(path, repositoryRoot, false)
}

func loadPortfolioRuntimeContext(path, repositoryRoot string, rehearsal bool) (PortfolioRuntimeContext, error) {
	root, rootErr := filepath.Abs(repositoryRoot)
	target, targetErr := filepath.Abs(path)
	relative, relErr := filepath.Rel(root, target)
	cleanRelative := filepath.ToSlash(relative)
	expectedPrefix := "workspace/context/"
	if !rehearsal {
		expectedPrefix = "workspace/automation/runtime-control/contexts/"
	}
	if rootErr != nil || targetErr != nil || relErr != nil || !strings.HasPrefix(cleanRelative, expectedPrefix) || strings.HasPrefix(cleanRelative, "../") {
		return PortfolioRuntimeContext{}, ErrInvalidRequest
	}
	raw, err := readStrictPortfolioJSON(path, 64*1024)
	if err != nil {
		return PortfolioRuntimeContext{}, ErrInvalidRequest
	}
	var value PortfolioRuntimeContext
	if decodeStrictPortfolioJSON(raw, &value) != nil || value.validate(rehearsal) != nil {
		return PortfolioRuntimeContext{}, ErrInvalidRequest
	}
	expectedStatePath := "strategies/state/" + value.StrategyID + "/" + value.StrategyVersion + ".json"
	if value.StrategyStateReference.Path != expectedStatePath || !sha256Pattern.MatchString(value.StrategyStateReference.SHA256) {
		return PortfolioRuntimeContext{}, ErrInvalidRequest
	}
	stateRaw, stateErr := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(expectedStatePath)))
	if stateErr != nil || digestPortfolioBytes(stateRaw) != value.StrategyStateReference.SHA256 {
		return PortfolioRuntimeContext{}, ErrInvalidRequest
	}
	var state struct {
		StrategyID string `json:"strategy_id"`
		Version    string `json:"version"`
		Stage      string `json:"stage"`
	}
	if json.Unmarshal(stateRaw, &state) != nil || state.StrategyID != value.StrategyID || state.Version != value.StrategyVersion || state.Stage != value.StrategyStage {
		return PortfolioRuntimeContext{}, ErrInvalidRequest
	}
	for _, evidence := range value.RepositoryEvidence {
		clean := filepath.ToSlash(filepath.Clean(evidence.Path))
		if clean != evidence.Path || !strings.HasPrefix(clean, "workspace/") && !strings.HasPrefix(clean, "rules/") && !strings.HasPrefix(clean, "strategies/library/") || !sha256Pattern.MatchString(evidence.SHA256) {
			return PortfolioRuntimeContext{}, ErrInvalidRequest
		}
		content, readErr := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(clean)))
		if readErr != nil || digestPortfolioBytes(content) != evidence.SHA256 {
			return PortfolioRuntimeContext{}, ErrInvalidRequest
		}
	}
	value.path, value.sha256 = path, digestPortfolioBytes(raw)
	return value, nil
}

func LoadPortfolioSignal(path string, context PortfolioRuntimeContext, now time.Time) (PortfolioSignal, error) {
	raw, err := readStrictPortfolioJSON(path, 32*1024)
	if err != nil {
		return PortfolioSignal{}, ErrInvalidRequest
	}
	var value PortfolioSignal
	if decodeStrictPortfolioJSON(raw, &value) != nil || value.SchemaVersion != 1 || value.StrategyID != context.StrategyID || value.StrategyVersion != context.StrategyVersion || !validPortfolioContractID(value.ContractID) || value.Side != Buy && value.Side != Sell || value.ObservedAt.IsZero() || value.ObservedAt.After(now) || now.Sub(value.ObservedAt) > 5*time.Minute || value.Regime == "" || !slices.Contains(context.HeldRegimes, value.Regime) || math.IsNaN(value.RegimeConfidence) || value.RegimeConfidence < context.RegimeThreshold || value.RegimeConfidence > 1 || !value.Simulation || value.LiveEffect != "none" {
		return PortfolioSignal{}, ErrInvalidRequest
	}
	if day, parseErr := time.ParseInLocation(time.DateOnly, value.TradingDate, agentTaipei()); parseErr != nil || day.Format(time.DateOnly) != value.TradingDate {
		return PortfolioSignal{}, ErrInvalidRequest
	}
	value.path, value.sha256 = path, digestPortfolioBytes(raw)
	return value, nil
}

// OpenRequest builds one strategy's entry. limits are the active Context's
// account limits; the zero value keeps the historical single day lot.
func (c PortfolioRuntimeContext) OpenRequest(signal PortfolioSignal, entryPricePoints float64, limits multidaypaper.PortfolioLimits) (paperrisk.TMFPortfolioRequest, error) {
	if limits.Validate() != nil || c.validate(c.Status == "rehearsal") != nil || c.sha256 == "" || signal.sha256 == "" || signal.StrategyID != c.StrategyID || signal.StrategyVersion != c.StrategyVersion || math.IsNaN(entryPricePoints) || math.IsInf(entryPricePoints, 0) || entryPricePoints <= 0 {
		return paperrisk.TMFPortfolioRequest{}, ErrInvalidRequest
	}
	evidence, err := paperrisk.NewEvidenceIdentity("portfolio_signal", filepath.ToSlash(signal.path), signal.sha256)
	if err != nil {
		return paperrisk.TMFPortfolioRequest{}, ErrInvalidRequest
	}
	identity := paperrisk.TMFProposalIdentity{TaskID: paperrisk.TMFTaskID(c.TaskID), Mode: "simulation", Product: "TMF", StrategyID: paperrisk.TMFStrategyID(c.StrategyID), StrategyVersion: paperrisk.TMFStrategyVersion(c.StrategyVersion), StrategyStatus: paperrisk.TMFStrategyStatus(c.StrategyStage)}
	orderSide, positionSide := paperrisk.OrderSide(signal.Side), multidaypaper.Long
	stop := entryPricePoints - c.StopDistancePoints
	if signal.Side == Sell {
		positionSide, stop = multidaypaper.Short, entryPricePoints+c.StopDistancePoints
	}
	overnight := c.Lane == multidaypaper.MultiDayLane || c.ExecutionSession == multidaypaper.NightSession
	risk := paperrisk.TMFPolicy13Request{
		Context: identity, Proposal: identity, Evidence: evidence, MaximumPlannedLossTWD: float64(c.PlannedLossTWD),
		Order: paperrisk.TMFOrder{ContractID: signal.ContractID, Session: paperrisk.TMFTradingSession(c.ExecutionSession), Quantity: 1, Side: orderSide, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: float64(c.PlannedLossTWD), EntryPriceTWD: entryPricePoints, ProtectiveStopTWD: stop, PointValueTWD: 10, CostsTWD: c.RoundTripCostsTWD, EstimatedMarginTWD: 31_800, OvernightPosition: overnight},
	}
	if overnight {
		risk.Stress = paperrisk.TMFOvernightStress{TaskID: identity.TaskID, Product: identity.Product, StrategyID: identity.StrategyID, StrategyVersion: identity.StrategyVersion, Passed: true, BufferedWorstLossTWD: c.OvernightStressTWD}
	}
	opening := multidaypaper.OpenRequest{
		PositionID: c.StrategyID + "-" + signal.TradingDate + "-" + string(c.Lane), Lane: c.Lane, StrategyID: c.StrategyID, StrategyVersion: c.StrategyVersion,
		ContractID: signal.ContractID, Side: positionSide, Contracts: 1, PlannedLossTWD: c.PlannedLossTWD, MaximumHoldingDays: c.MaximumHoldingDays,
		WeekendHoldingDeclared: c.WeekendHolding, WeekendStressPassed: c.WeekendHolding, WeekendStressLossTWD: c.WeekendStressLossTWD, WeekendStressEvidenceID: c.WeekendEvidenceID,
		RollDeclared: c.RollAllowed, RollMaximumCostTWD: c.RollMaximumCostTWD, RollEvidenceID: c.RollEvidenceID,
		EntryRegime: signal.Regime, HeldRegimes: append([]string(nil), c.HeldRegimes...), RegimePolicy: c.RegimePolicy, RegimeConfidenceThreshold: c.RegimeThreshold,
		Limits: limits,
	}
	return paperrisk.TMFPortfolioRequest{Risk: risk, Opening: opening, Limits: limits}, nil
}

// CloseRequest binds a risk-reducing order to the exact active strategy
// Context that owns the confirmed ledger lot. It cannot manufacture or close
// another strategy's exposure.
func (c PortfolioRuntimeContext) CloseRequest(held multidaypaper.Position, session multidaypaper.Session, limits multidaypaper.PortfolioLimits) (paperrisk.TMFPortfolioRequest, error) {
	if limits.Validate() != nil || c.validate(false) != nil || c.sha256 == "" || held.StrategyID != c.StrategyID || held.StrategyVersion != c.StrategyVersion || held.PlannedLossTWD != c.PlannedLossTWD || held.Contracts != 1 || held.Lane != c.Lane || held.ContractID == "" || session != multidaypaper.DaySession && session != multidaypaper.NightSession {
		return paperrisk.TMFPortfolioRequest{}, ErrInvalidRequest
	}
	evidence, err := paperrisk.NewEvidenceIdentity("portfolio_runtime_context", filepath.ToSlash(c.path), c.sha256)
	if err != nil {
		return paperrisk.TMFPortfolioRequest{}, ErrInvalidRequest
	}
	identity := paperrisk.TMFProposalIdentity{TaskID: paperrisk.TMFTaskID(c.TaskID), Mode: "simulation", Product: "TMF", StrategyID: paperrisk.TMFStrategyID(c.StrategyID), StrategyVersion: paperrisk.TMFStrategyVersion(c.StrategyVersion), StrategyStatus: paperrisk.TMFStrategyStatus(c.StrategyStage)}
	side := paperrisk.OrderSideSell
	if held.Side == multidaypaper.Short {
		side = paperrisk.OrderSideBuy
	} else if held.Side != multidaypaper.Long {
		return paperrisk.TMFPortfolioRequest{}, ErrInvalidRequest
	}
	return paperrisk.TMFPortfolioRequest{
		Risk: paperrisk.TMFPolicy13Request{
			Context: identity, Proposal: identity, Evidence: evidence, MaximumPlannedLossTWD: float64(c.PlannedLossTWD),
			Order: paperrisk.TMFOrder{ContractID: held.ContractID, Session: paperrisk.TMFTradingSession(session), Quantity: 1, Side: side, PositionEffect: paperrisk.PositionEffectClose, PointValueTWD: 10, CostsTWD: c.RoundTripCostsTWD, EstimatedMarginTWD: 31_800},
		},
		Limits:          limits,
		ClosePositionID: held.PositionID,
	}, nil
}

func (c PortfolioRuntimeContext) validate(rehearsal bool) error {
	validStage := c.StrategyStage == "provisional_paper" || c.StrategyStage == "experimental_paper" || c.StrategyStage == "validated_candidate" || c.StrategyStage == "paper"
	modeValid := (rehearsal && c.Mode == "development" && c.Status == "rehearsal" && !c.BrokerOrders && c.AutomationInitialState == "PAUSED") ||
		(!rehearsal && c.Mode == "paper" && c.Status == "active" && c.BrokerOrders && c.AutomationInitialState == "ACTIVE")
	if c.SchemaVersion != 1 || c.ContextID != "tmf-portfolio-runtime" || c.Version != "1.0.0" || !modeValid || c.Product != "TMF" || !validStage || !portfolioIdentifierPattern.MatchString(c.StrategyID) || !portfolioVersionPattern.MatchString(c.StrategyVersion) || !portfolioIdentifierPattern.MatchString(c.TaskID) || !portfolioIdentifierPattern.MatchString(c.OperationalReleaseID) || c.MaximumContracts != 1 || c.PlannedLossTWD <= 0 || c.RoundTripCostsTWD < 80 || c.StopDistancePoints <= 0 || math.Abs(c.StopDistancePoints*10+c.RoundTripCostsTWD-float64(c.PlannedLossTWD)) > .000001 || c.RegimeThreshold < .6 || c.RegimeThreshold > .85 || len(c.HeldRegimes) == 0 || !c.Simulation || c.LiveEffect != "none" || c.StrategyStateReference.Path == "" || len(c.RepositoryEvidence) == 0 {
		return ErrInvalidRequest
	}
	if c.ExecutionSession != multidaypaper.DaySession && c.ExecutionSession != multidaypaper.NightSession || c.Lane != multidaypaper.DayLane && c.Lane != multidaypaper.MultiDayLane || c.RegimePolicy != multidaypaper.IgnoreRegimeAfterEntry && c.RegimePolicy != multidaypaper.ExitOutsideHeldRegimes {
		return ErrInvalidRequest
	}
	// A multi-day lot declares its buffered worst overnight loss against the
	// aggregate cap (Owner Decision 2026-10-31); a day-lane night lot stays
	// within the daily forced pause. Risk re-applies the same bounds.
	overnightCap := paperrisk.TMFDailyForcedPauseTWD
	if c.Lane == multidaypaper.MultiDayLane {
		overnightCap = paperrisk.TMFMultiDayOvernightStressCapTWD
	}
	if c.Lane == multidaypaper.DayLane && (c.PlannedLossTWD > multidaypaper.IntradayLossCapTWD || c.MaximumHoldingDays != 1 || c.WeekendHolding || c.RollAllowed) || c.Lane == multidaypaper.MultiDayLane && (c.PlannedLossTWD > 6000 || c.MaximumHoldingDays < 1 || c.MaximumHoldingDays > multidaypaper.MaximumHoldingTradingDays) {
		return ErrInvalidRequest
	}
	overnight := c.Lane == multidaypaper.MultiDayLane || c.ExecutionSession == multidaypaper.NightSession
	if overnight && (c.OvernightStressTWD < float64(c.PlannedLossTWD) || c.OvernightStressTWD > overnightCap) || !overnight && c.OvernightStressTWD != 0 {
		return ErrInvalidRequest
	}
	if c.RegimePolicy == multidaypaper.ExitOutsideHeldRegimes && len(c.HeldRegimes) == 0 || c.WeekendHolding && (c.WeekendStressLossTWD < c.PlannedLossTWD || c.WeekendEvidenceID == "") || !c.WeekendHolding && (c.WeekendStressLossTWD != 0 || c.WeekendEvidenceID != "") || c.RollAllowed && (c.RollMaximumCostTWD <= 0 || c.RollEvidenceID == "") || !c.RollAllowed && (c.RollMaximumCostTWD != 0 || c.RollEvidenceID != "") {
		return ErrInvalidRequest
	}
	return nil
}

func readStrictPortfolioJSON(path string, maximum int64) ([]byte, error) {
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() <= 0 || info.Size() > maximum {
		return nil, ErrInvalidRequest
	}
	return os.ReadFile(path)
}

func decodeStrictPortfolioJSON(raw []byte, target any) error {
	if len(raw) == 0 || bytes.HasPrefix(raw, []byte{0xef, 0xbb, 0xbf}) || bytes.IndexByte(raw, 0) >= 0 {
		return ErrInvalidRequest
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return ErrInvalidRequest
	}
	return nil
}

func digestPortfolioBytes(raw []byte) string {
	digest := sha256.Sum256(raw)
	return hex.EncodeToString(digest[:])
}

func validPortfolioContractID(value string) bool {
	if !portfolioContractPattern.MatchString(value) {
		return false
	}
	month, err := time.Parse("200601", strings.TrimPrefix(value, "TMF"))
	return err == nil && month.Format("200601") == strings.TrimPrefix(value, "TMF")
}
