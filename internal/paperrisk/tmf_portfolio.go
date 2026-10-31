package paperrisk

import (
	"bytes"
	"context"
	"encoding/json"
	"math"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// TMFPortfolioRequest carries the account-wide broker snapshot as well as the
// strategy ledger. Filtering the broker snapshot to one lot is never enough to
// obtain a second order authorization.
//
// Limits are the active Context's account limits; an opening request must carry
// the same limits. ClosePositionID names the one strategy lot a Close order
// retires. Every order is still exactly one contract.
type TMFPortfolioRequest struct {
	Risk            TMFPolicy13Request
	Book            multidaypaper.Book
	Account         multidaypaper.AccountSnapshot
	Limits          multidaypaper.PortfolioLimits
	Opening         multidaypaper.OpenRequest
	ClosePositionID string
	// OffsetExit lets a Close order retire a day lot that another strategy
	// offsets. The order then adds one contract to the account, so Risk
	// checks it like new exposure; the runtime sets it only outside the
	// risk-reducing scope.
	OffsetExit bool
}

func EvaluateTMFPortfolio(ctx context.Context, request TMFPortfolioRequest) (Decision, error) {
	base := request.Risk
	limits, bookNet, rejected := portfolioPreflight(request)
	if rejected != "" {
		return decision(rejected, base.Evidence), nil
	}
	if base.Order.PositionEffect == PositionEffectClose {
		owned, held := request.Book.Position(request.ClosePositionID)
		if !held || request.ClosePositionID == "" || base.Order.ContractID != owned.ContractID || string(base.Proposal.StrategyID) != owned.StrategyID || string(base.Proposal.StrategyVersion) != owned.StrategyVersion || base.Order.Quantity != 1 || (owned.Side == multidaypaper.Long && base.Order.Side != OrderSideSell) || (owned.Side == multidaypaper.Short && base.Order.Side != OrderSideBuy) {
			return decision(ReasonCloseExposureMissing, base.Evidence), nil
		}
		if bookNet[owned.ContractID]*owned.Exposure() > 0 {
			return evaluateTMFPolicy(ctx, base, limits.MaximumAccountContracts, 0, TMFDailyForcedPauseTWD)
		}
		// An offset lot leaving by its own order moves the account to the
		// remaining strategies' net, one contract further from flat. It is
		// allowed only as an explicit offset exit of a day lot, and only when
		// the account could take that contract as new exposure; otherwise the
		// pair closes virtually together.
		if !request.OffsetExit || owned.Lane != multidaypaper.DayLane {
			return decision(ReasonCloseExposureMissing, base.Evidence), nil
		}
		return evaluateTMFOffsetExit(ctx, base, limits.MaximumAccountContracts)
	}
	if request.OffsetExit {
		return decision(ReasonInvalidPositionEffect, base.Evidence), nil
	}
	opening := request.Opening
	if !validPortfolioOpening(request) {
		return decision(ReasonInvalidIdentity, base.Evidence), nil
	}
	// An Open order must add to the account's net exposure. Strategies on the
	// other side are offset virtually, never by an opening order that nets.
	if bookNet[opening.ContractID]*opening.Exposure() < 0 {
		return decision("portfolio_opposite_contract_unsupported", base.Evidence), nil
	}
	gate := multidaypaper.GateNewRisk(request.Book, request.Account, opening)
	if !gate.Allowed {
		reason := "portfolio_new_risk_rejected"
		if len(gate.Reasons) > 0 {
			reason = "portfolio_" + gate.Reasons[0]
		}
		return decision(reason, base.Evidence), nil
	}
	lossLimit, overnightCap := float64(multidaypaper.IntradayLossCapTWD), TMFDailyForcedPauseTWD
	if opening.Lane == multidaypaper.MultiDayLane {
		// A multi-day lot declares its buffered worst overnight loss against
		// the aggregate cap, never the day lane's forced-pause bound.
		lossLimit, overnightCap = 6000, TMFMultiDayOvernightStressCapTWD
		if !base.Order.OvernightPosition {
			return decision(ReasonInvalidOvernightStress, base.Evidence), nil
		}
	}
	return evaluateTMFPolicy(ctx, base, limits.MaximumAccountContracts, lossLimit, overnightCap)
}

// portfolioPreflight proves the whole account before any order-specific
// check: the Context limits, the verified snapshot, and that the Broker net
// equals the strategy ledger's net. It returns a rejection reason or "".
func portfolioPreflight(request TMFPortfolioRequest) (multidaypaper.PortfolioLimits, map[string]int, string) {
	base := request.Risk
	if !validPortfolioContract(base.Order.ContractID) {
		return multidaypaper.PortfolioLimits{}, nil, ReasonInvalidIdentity
	}
	if request.Limits.Validate() != nil {
		return multidaypaper.PortfolioLimits{}, nil, ReasonOrderLimitExceeded
	}
	limits := request.Limits.Normalized()
	if !base.Evidence.Present() || request.Book.Validate() != nil || !request.Account.EquityVerified || !request.Account.Reconciled || request.Account.SnapshotID == "" || !request.Account.CapturedAt.Equal(base.Snapshot.AsOf) || request.Account.VerifiedEquityTWD != int64(math.Floor(base.Snapshot.EquityTWD)) {
		return limits, nil, ReasonSnapshotUnverified
	}
	bookNet := request.Book.NetByContract()
	total := 0
	for contract, count := range request.Account.NetByContract {
		if count != bookNet[contract] {
			return limits, nil, ReasonSnapshotUnverified
		}
		total += int(math.Abs(float64(count)))
	}
	for contract, count := range bookNet {
		if request.Account.NetByContract[contract] != count {
			return limits, nil, ReasonSnapshotUnverified
		}
	}
	if total != base.Snapshot.CurrentTotalContracts || total > limits.MaximumAccountContracts {
		return limits, nil, ReasonSnapshotUnverified
	}
	return limits, bookNet, ""
}

// validPortfolioOpening binds the ledger lot to the exact Risk order: same
// strategy, contract, side, quantity, time, planned loss and Context limits.
func validPortfolioOpening(request TMFPortfolioRequest) bool {
	base, opening := request.Risk, request.Opening
	return opening.Limits == request.Limits && opening.ContractID == base.Order.ContractID && opening.StrategyID == string(base.Proposal.StrategyID) && opening.StrategyVersion == string(base.Proposal.StrategyVersion) && opening.Contracts == base.Order.Quantity && opening.OpenedAt.Equal(base.EvaluatedAt) && float64(opening.PlannedLossTWD) == base.Order.PlannedLossTWD && (opening.Side == multidaypaper.Long && base.Order.Side == OrderSideBuy || opening.Side == multidaypaper.Short && base.Order.Side == OrderSideSell)
}

// EvaluateTMFVirtualOpen authorizes day lots whose exposures offset each
// other, so the account needs no Broker order. Each lot still passes the same
// Policy 1.3 checks as a real one-contract entry, and the batch as a whole
// passes the portfolio gate: every lot's planned loss counts against the
// Context and equity limits even though the account net does not change.
func EvaluateTMFVirtualOpen(ctx context.Context, requests []TMFPortfolioRequest) (Decision, error) {
	if len(requests) < 2 {
		return rejected(ReasonDecisionEvidenceMissing), nil
	}
	first := requests[0]
	openings := make([]multidaypaper.OpenRequest, 0, len(requests))
	var approved Decision
	for index, request := range requests {
		base := request.Risk
		if request.Limits != first.Limits || !samePortfolioFacts(request.Book, first.Book) || !samePortfolioFacts(request.Account, first.Account) || request.ClosePositionID != "" || base.Order.PositionEffect != PositionEffectOpen || request.Opening.Lane != multidaypaper.DayLane {
			return decision(ReasonInvalidIdentity, base.Evidence), nil
		}
		limits, _, rejectedReason := portfolioPreflight(request)
		if rejectedReason != "" {
			return decision(rejectedReason, base.Evidence), nil
		}
		if !validPortfolioOpening(request) {
			return decision(ReasonInvalidIdentity, base.Evidence), nil
		}
		evaluated, err := evaluateTMFPolicy(ctx, base, limits.MaximumAccountContracts, float64(multidaypaper.IntradayLossCapTWD), TMFDailyForcedPauseTWD)
		if err != nil || !evaluated.Allowed() {
			return evaluated, err
		}
		if index == 0 {
			approved = evaluated
		}
		openings = append(openings, request.Opening)
	}
	gate := multidaypaper.GateVirtualOpen(first.Book, first.Account, openings)
	if !gate.Allowed {
		reason := "portfolio_new_risk_rejected"
		if len(gate.Reasons) > 0 {
			reason = "portfolio_" + gate.Reasons[0]
		}
		return decision(reason, first.Risk.Evidence), nil
	}
	return approved, nil
}

func samePortfolioFacts(left, right any) bool {
	leftRaw, leftErr := json.Marshal(left)
	rightRaw, rightErr := json.Marshal(right)
	return leftErr == nil && rightErr == nil && bytes.Equal(leftRaw, rightRaw)
}

func validPortfolioContract(contract string) bool {
	if len(contract) != 9 || !strings.HasPrefix(contract, "TMF") {
		return false
	}
	month, err := time.Parse("200601", contract[3:])
	return err == nil && month.Year() >= 2000
}
