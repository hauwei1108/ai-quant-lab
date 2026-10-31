package paperrisk

import (
	"context"
	"math"
	"strings"
	"time"
)

const (
	TMFCapitalTWD                = 320_000.0
	TMFMaxContracts              = 1
	TMFMaxPlannedLossPerTradeTWD = 4_000.0
	TMFDailyNewRiskStopTWD       = 10_000.0
	TMFDailyForcedPauseTWD       = 15_000.0
	// TMFMultiDayOvernightStressCapTWD bounds the declared buffered worst
	// overnight loss of a multi-day lane lot. It equals the account's
	// aggregate planned-loss cap (Owner Decision 2026-10-31, 20,000); day and
	// night lane lots keep the daily forced-pause bound.
	TMFMultiDayOvernightStressCapTWD = 20_000.0
	TMFMajorAnomalyLossTWD           = 20_000.0
	TMFDrawdownWarningTWD            = 20_000.0
	TMFDrawdownDeRiskTWD             = 30_000.0
	TMFDrawdownHumanRestartTWD       = 40_000.0
	TMFMaxMarginUtilization          = 0.40
	TMFPointValueTWD                 = 10.0
	TMFRoundTripCostsTWD             = 80.0
	ReasonSnapshotUnverified         = "snapshot_unverified"
	ReasonSnapshotNotCurrent         = "snapshot_not_current"
	ReasonActiveStop                 = "active_stop"
	ReasonInvalidIdentity            = "invalid_identity"
	ReasonInvalidStrategy            = "invalid_strategy"
	ReasonInvalidSession             = "invalid_session"
	ReasonInvalidOvernightStress     = "invalid_overnight_stress"
	ReasonInvalidPositionEffect      = "invalid_position_effect"
	ReasonInvalidQuantity            = "invalid_quantity"
	ReasonCloseExposureMissing       = "close_exposure_missing"
	ReasonOrderLimitExceeded         = "order_limit_exceeded"
	ReasonPlannedLossExceeded        = "planned_loss_exceeded"
	ReasonMarginExceeded             = "margin_exceeded"
	ReasonDailyNewRiskBlocked        = "daily_new_risk_blocked"
	ReasonDailyForcedPause           = "daily_forced_pause"
	ReasonMajorAnomaly               = "major_anomaly"
	ReasonDrawdownWarning            = "drawdown_warning"
	ReasonDrawdownDeRisk             = "drawdown_de_risk"
	ReasonHumanRestartRequired       = "human_restart_required"
	ReasonApproved                   = "approved"
)

type PositionEffect string

const (
	PositionEffectOpen  PositionEffect = "Open"
	PositionEffectClose PositionEffect = "Close"
)

type OrderSide string

const (
	OrderSideBuy  OrderSide = "Buy"
	OrderSideSell OrderSide = "Sell"
)

// RiskState is the observable Policy 1.3 account state. It does not grant a
// caller permission to override a rejected decision.
type RiskState string

const (
	RiskStateNormal         RiskState = "normal"
	RiskStateWarning        RiskState = "warning"
	RiskStateNewRiskBlocked RiskState = "new_risk_blocked"
	RiskStateForcedPause    RiskState = "forced_pause"
	RiskStateDeRisk         RiskState = "de_risk"
	RiskStateHumanRestart   RiskState = "human_restart"
	RiskStateMajorAnomaly   RiskState = "major_anomaly"
)

type TMFTaskID string
type TMFMode string
type TMFProduct string
type TMFStrategyID string
type TMFStrategyVersion string
type TMFStrategyStatus string
type TMFSnapshotSource string
type TMFTradingSession string

const (
	TMFTradingSessionDay   TMFTradingSession = "day"
	TMFTradingSessionNight TMFTradingSession = "night"
)

// TMFProposalIdentity binds a risk proposal to the exact Paper context. The
// evaluator accepts only the fixed TMF/Paper strategy lifecycle values.
type TMFProposalIdentity struct {
	TaskID          TMFTaskID
	Mode            TMFMode
	Product         TMFProduct
	StrategyID      TMFStrategyID
	StrategyVersion TMFStrategyVersion
	StrategyStatus  TMFStrategyStatus
}

// TMFAccountSnapshot is a broker-originated account view. The metadata is
// deliberately part of the typed request so callers cannot substitute a
// fixture or stale snapshot for a live Paper decision.
type TMFAccountSnapshot struct {
	SourceTool            TMFSnapshotSource
	Verified              bool
	Fixture               bool
	AsOf                  time.Time
	EquityTWD             float64
	AccountHighWaterTWD   float64
	AvailableMarginTWD    float64
	CurrentTotalContracts int
	DailyRealizedPNLTWD   float64
	DailyUnrealizedPNLTWD float64
	ActiveStopConditions  []string
}

// TMFOvernightStress is required only for an opening order that can remain
// open overnight. It is identity-bound to prevent reusing another strategy's
// stress evidence.
type TMFOvernightStress struct {
	TaskID               TMFTaskID
	Product              TMFProduct
	StrategyID           TMFStrategyID
	StrategyVersion      TMFStrategyVersion
	Passed               bool
	BufferedWorstLossTWD float64
}

// TMFOrder contains only the order facts the fixed Policy 1.3 evaluator requires.
type TMFOrder struct {
	ContractID         string
	Session            TMFTradingSession
	Quantity           int
	Side               OrderSide
	PositionEffect     PositionEffect
	PlannedLossTWD     float64
	EntryPriceTWD      float64
	ProtectiveStopTWD  float64
	PointValueTWD      float64
	CostsTWD           float64
	EstimatedMarginTWD float64
	OvernightPosition  bool
}

// TMFPolicy13Request is a deterministic, side-effect-free evaluation request.
type TMFPolicy13Request struct {
	Context               TMFProposalIdentity
	Proposal              TMFProposalIdentity
	Snapshot              TMFAccountSnapshot
	Order                 TMFOrder
	Stress                TMFOvernightStress
	EvaluatedAt           time.Time
	Evidence              EvidenceIdentity
	MaximumPlannedLossTWD float64
}

// EvaluateTMFPolicy13 evaluates the approved absolute TMF Paper limits. It neither
// connects to a broker nor changes account state. A Close may pass while new risk is
// blocked, but never bypasses identity, snapshot, active-stop, or exposure checks.
func EvaluateTMFPolicy13(ctx context.Context, request TMFPolicy13Request) (Decision, error) {
	return evaluateTMFPolicy(ctx, request, TMFMaxContracts, 0, TMFDailyForcedPauseTWD)
}

func evaluateTMFPolicy(ctx context.Context, request TMFPolicy13Request, accountContractLimit int, portfolioLossLimit, overnightStressCap float64) (Decision, error) {
	if err := ctx.Err(); err != nil {
		return Decision{reasonCode: ReasonRejected}, err
	}
	if !request.Evidence.Present() {
		return rejected(ReasonDecisionEvidenceMissing), nil
	}
	if !validProposalIdentity(request.Context) || !validProposalIdentity(request.Proposal) || request.Context != request.Proposal {
		return decision(ReasonInvalidIdentity, request.Evidence), nil
	}
	if !paperAllowedStrategyStatus(request.Proposal.StrategyStatus) {
		return decision(ReasonInvalidStrategy, request.Evidence), nil
	}
	if !validPolicySnapshot(request.Snapshot, request.EvaluatedAt, request.Order.PositionEffect == PositionEffectClose) {
		return decision(ReasonSnapshotUnverified, request.Evidence), nil
	}
	if hasActiveStop(request.Snapshot.ActiveStopConditions) {
		return decision(ReasonActiveStop, request.Evidence), nil
	}
	if !validTMFOrderNumbers(request.Order) || request.Order.Quantity <= 0 {
		return decision(ReasonInvalidQuantity, request.Evidence), nil
	}
	if request.Order.PositionEffect != PositionEffectOpen && request.Order.PositionEffect != PositionEffectClose {
		return decision(ReasonInvalidPositionEffect, request.Evidence), nil
	}
	state := tmfRiskState(request.Snapshot)
	if request.Order.PositionEffect == PositionEffectClose {
		if request.Snapshot.CurrentTotalContracts < request.Order.Quantity {
			return decision(ReasonCloseExposureMissing, request.Evidence), nil
		}
		return allowedInState(request.Evidence, state), nil
	}
	if request.Order.Side != OrderSideBuy && request.Order.Side != OrderSideSell {
		return decision(ReasonInvalidPositionEffect, request.Evidence), nil
	}
	if request.Order.Session != TMFTradingSessionDay && request.Order.Session != TMFTradingSessionNight {
		return decision(ReasonInvalidSession, request.Evidence), nil
	}
	if (request.Order.Side == OrderSideBuy && request.Order.ProtectiveStopTWD >= request.Order.EntryPriceTWD) || (request.Order.Side == OrderSideSell && request.Order.ProtectiveStopTWD <= request.Order.EntryPriceTWD) {
		return decision(ReasonPlannedLossExceeded, request.Evidence), nil
	}
	if request.Order.Quantity > TMFMaxContracts || request.Snapshot.CurrentTotalContracts+request.Order.Quantity > accountContractLimit {
		return decision(ReasonOrderLimitExceeded, request.Evidence), nil
	}
	if request.Order.Session == TMFTradingSessionNight && !request.Order.OvernightPosition {
		return decision(ReasonInvalidOvernightStress, request.Evidence), nil
	}
	if request.Order.OvernightPosition && !validOvernightStress(request.Proposal, request.Stress, overnightStressCap) {
		return decision(ReasonInvalidOvernightStress, request.Evidence), nil
	}
	maximumPlannedLoss := request.MaximumPlannedLossTWD
	if maximumPlannedLoss == 0 {
		maximumPlannedLoss = TMFMaxPlannedLossPerTradeTWD
	}
	validLoss := validMaximumPlannedLoss(request.Proposal, maximumPlannedLoss)
	if portfolioLossLimit > 0 {
		validLoss = finitePositive(maximumPlannedLoss) && maximumPlannedLoss <= portfolioLossLimit
	}
	if !validLoss {
		return decision(ReasonPlannedLossExceeded, request.Evidence), nil
	}
	recomputedLoss := math.Abs(request.Order.EntryPriceTWD-request.Order.ProtectiveStopTWD)*TMFPointValueTWD*float64(request.Order.Quantity) + request.Order.CostsTWD
	if request.Order.PlannedLossTWD <= 0 || request.Order.EntryPriceTWD <= 0 || request.Order.ProtectiveStopTWD <= 0 || request.Order.PointValueTWD != TMFPointValueTWD || request.Order.CostsTWD < TMFRoundTripCostsTWD || math.Abs(request.Order.PlannedLossTWD-recomputedLoss) > 0.000001 || recomputedLoss > maximumPlannedLoss {
		return decision(ReasonPlannedLossExceeded, request.Evidence), nil
	}
	usedMargin := request.Snapshot.EquityTWD - request.Snapshot.AvailableMarginTWD
	if request.Order.EstimatedMarginTWD <= 0 || usedMargin+request.Order.EstimatedMarginTWD > request.Snapshot.EquityTWD*TMFMaxMarginUtilization {
		return decision(ReasonMarginExceeded, request.Evidence), nil
	}
	switch state {
	case RiskStateMajorAnomaly:
		return decisionInState(ReasonMajorAnomaly, request.Evidence, state), nil
	case RiskStateForcedPause:
		return decisionInState(ReasonDailyForcedPause, request.Evidence, state), nil
	case RiskStateNewRiskBlocked:
		return decisionInState(ReasonDailyNewRiskBlocked, request.Evidence, state), nil
	case RiskStateHumanRestart:
		return decisionInState(ReasonHumanRestartRequired, request.Evidence, state), nil
	case RiskStateDeRisk:
		return decisionInState(ReasonDrawdownDeRisk, request.Evidence, state), nil
	case RiskStateWarning:
		return allowedInState(request.Evidence, state), nil
	}
	return allowedInState(request.Evidence, state), nil
}

// evaluateTMFOffsetExit authorizes a Close order that adds one contract to
// the account: an offset strategy lot leaving while its partners keep their
// exposure. Their planned losses were authorized when they opened, so no new
// planned loss is introduced; the account still needs a strict verified
// snapshot, room under the account contract limit, margin, and a Risk state
// that permits new exposure. Any other state rejects it.
func evaluateTMFOffsetExit(ctx context.Context, request TMFPolicy13Request, accountContractLimit int) (Decision, error) {
	if err := ctx.Err(); err != nil {
		return Decision{reasonCode: ReasonRejected}, err
	}
	if !request.Evidence.Present() {
		return rejected(ReasonDecisionEvidenceMissing), nil
	}
	if !validProposalIdentity(request.Context) || !validProposalIdentity(request.Proposal) || request.Context != request.Proposal {
		return decision(ReasonInvalidIdentity, request.Evidence), nil
	}
	if !paperAllowedStrategyStatus(request.Proposal.StrategyStatus) {
		return decision(ReasonInvalidStrategy, request.Evidence), nil
	}
	if !validPolicySnapshot(request.Snapshot, request.EvaluatedAt, false) {
		return decision(ReasonSnapshotUnverified, request.Evidence), nil
	}
	if hasActiveStop(request.Snapshot.ActiveStopConditions) {
		return decision(ReasonActiveStop, request.Evidence), nil
	}
	if !validTMFOrderNumbers(request.Order) || request.Order.Quantity != 1 || request.Order.PositionEffect != PositionEffectClose || request.Order.Side != OrderSideBuy && request.Order.Side != OrderSideSell || request.Order.Session != TMFTradingSessionDay || request.Order.OvernightPosition {
		return decision(ReasonInvalidPositionEffect, request.Evidence), nil
	}
	if request.Snapshot.CurrentTotalContracts+request.Order.Quantity > accountContractLimit {
		return decision(ReasonOrderLimitExceeded, request.Evidence), nil
	}
	usedMargin := request.Snapshot.EquityTWD - request.Snapshot.AvailableMarginTWD
	if request.Order.EstimatedMarginTWD <= 0 || usedMargin+request.Order.EstimatedMarginTWD > request.Snapshot.EquityTWD*TMFMaxMarginUtilization {
		return decision(ReasonMarginExceeded, request.Evidence), nil
	}
	switch state := tmfRiskState(request.Snapshot); state {
	case RiskStateNormal, RiskStateWarning:
		return allowedInState(request.Evidence, state), nil
	case RiskStateMajorAnomaly:
		return decisionInState(ReasonMajorAnomaly, request.Evidence, state), nil
	case RiskStateForcedPause:
		return decisionInState(ReasonDailyForcedPause, request.Evidence, state), nil
	case RiskStateNewRiskBlocked:
		return decisionInState(ReasonDailyNewRiskBlocked, request.Evidence, state), nil
	case RiskStateHumanRestart:
		return decisionInState(ReasonHumanRestartRequired, request.Evidence, state), nil
	case RiskStateDeRisk:
		return decisionInState(ReasonDrawdownDeRisk, request.Evidence, state), nil
	default:
		return decisionInState(ReasonRejected, request.Evidence, state), nil
	}
}

func validMaximumPlannedLoss(proposal TMFProposalIdentity, value float64) bool {
	if proposal.StrategyStatus == "provisional_paper" && value > 4000 {
		return false
	}
	// A stricter bound never needs a special task name, and no task name lifts
	// the absolute cap.
	return finitePositive(value) && value <= TMFMaxPlannedLossPerTradeTWD
}

func decision(reason string, evidence EvidenceIdentity) Decision {
	return Decision{reasonCode: reason, evidence: evidence, riskState: RiskStateNormal}
}
func decisionInState(reason string, evidence EvidenceIdentity, state RiskState) Decision {
	return Decision{reasonCode: reason, evidence: evidence, riskState: state}
}
func allowedInState(evidence EvidenceIdentity, state RiskState) Decision {
	reason := ReasonApproved
	if state == RiskStateWarning {
		reason = ReasonDrawdownWarning
	}
	return Decision{allowed: true, reasonCode: reason, evidence: evidence, riskState: state}
}
func validProposalIdentity(identity TMFProposalIdentity) bool {
	return requiredPolicyString(string(identity.TaskID)) && (identity.Mode == "paper" || identity.Mode == "simulation") && identity.Product == "TMF" && requiredPolicyString(string(identity.StrategyID)) && requiredPolicyString(string(identity.StrategyVersion)) && requiredPolicyString(string(identity.StrategyStatus))
}
func paperAllowedStrategyStatus(status TMFStrategyStatus) bool {
	switch status {
	case "provisional_paper", "experimental_paper", "validated_candidate", "paper", "live_eligible", "live":
		return true
	default:
		return false
	}
}
func validPolicySnapshot(snapshot TMFAccountSnapshot, evaluatedAt time.Time, closeOnly bool) bool {
	equityValid := finitePositive(snapshot.EquityTWD) && snapshot.AvailableMarginTWD <= snapshot.EquityTWD
	if closeOnly {
		equityValid = finite(snapshot.EquityTWD) && (snapshot.EquityTWD > 0 && snapshot.AvailableMarginTWD <= snapshot.EquityTWD || snapshot.EquityTWD <= 0 && snapshot.AvailableMarginTWD == 0)
	}
	return snapshot.SourceTool == "broker" && snapshot.Verified && !snapshot.Fixture && !snapshot.AsOf.IsZero() && !evaluatedAt.IsZero() && !snapshot.AsOf.After(evaluatedAt) && evaluatedAt.Sub(snapshot.AsOf) <= 15*time.Minute && snapshot.CurrentTotalContracts >= 0 && equityValid && snapshot.AccountHighWaterTWD >= TMFCapitalTWD && finiteNonNegative(snapshot.AvailableMarginTWD) && finite(snapshot.DailyRealizedPNLTWD) && finite(snapshot.DailyUnrealizedPNLTWD)
}
func hasActiveStop(conditions []string) bool {
	for _, condition := range conditions {
		if !requiredPolicyString(condition) {
			return true
		}
		return true
	}
	return false
}
func validOvernightStress(proposal TMFProposalIdentity, stress TMFOvernightStress, cap float64) bool {
	if cap != TMFDailyForcedPauseTWD && cap != TMFMultiDayOvernightStressCapTWD {
		return false
	}
	return stress.TaskID == proposal.TaskID && stress.Product == proposal.Product && stress.StrategyID == proposal.StrategyID && stress.StrategyVersion == proposal.StrategyVersion && stress.Passed && finiteNonNegative(stress.BufferedWorstLossTWD) && stress.BufferedWorstLossTWD <= cap
}
func requiredPolicyString(value string) bool {
	return strings.TrimSpace(value) != "" && strings.TrimSpace(value) == value
}
func validTMFOrderNumbers(order TMFOrder) bool {
	return finite(order.PlannedLossTWD) && finite(order.EntryPriceTWD) && finite(order.ProtectiveStopTWD) && finite(order.PointValueTWD) && finite(order.CostsTWD) && finite(order.EstimatedMarginTWD)
}
func finite(value float64) bool            { return !math.IsNaN(value) && !math.IsInf(value, 0) }
func finitePositive(value float64) bool    { return finite(value) && value > 0 }
func finiteNonNegative(value float64) bool { return finite(value) && value >= 0 }
func tmfRiskState(snapshot TMFAccountSnapshot) RiskState {
	loss := negativeLoss(snapshot.DailyRealizedPNLTWD + snapshot.DailyUnrealizedPNLTWD)
	drawdown := negativeLoss(snapshot.EquityTWD - snapshot.AccountHighWaterTWD)
	switch {
	case loss >= TMFMajorAnomalyLossTWD:
		return RiskStateMajorAnomaly
	case drawdown >= TMFDrawdownHumanRestartTWD:
		return RiskStateHumanRestart
	case loss >= TMFDailyForcedPauseTWD:
		return RiskStateForcedPause
	case drawdown >= TMFDrawdownDeRiskTWD:
		return RiskStateDeRisk
	case loss >= TMFDailyNewRiskStopTWD:
		return RiskStateNewRiskBlocked
	case drawdown >= TMFDrawdownWarningTWD:
		return RiskStateWarning
	default:
		return RiskStateNormal
	}
}
func negativeLoss(value float64) float64 {
	if value < 0 {
		return -value
	}
	return 0
}
