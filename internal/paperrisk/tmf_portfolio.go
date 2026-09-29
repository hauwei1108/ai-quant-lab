package paperrisk

import (
	"context"
	"math"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// TMFPortfolioRequest carries the account-wide broker snapshot as well as the
// strategy ledger. Filtering the broker snapshot to one lot is never enough to
// obtain a second order authorization.
type TMFPortfolioRequest struct {
	Risk      TMFPolicy13Request
	Book      multidaypaper.Book
	Account   multidaypaper.AccountSnapshot
	Opening   multidaypaper.OpenRequest
	CloseLane multidaypaper.Lane
}

func EvaluateTMFPortfolio(ctx context.Context, request TMFPortfolioRequest) (Decision, error) {
	base := request.Risk
	if !validPortfolioContract(base.Order.ContractID) {
		return decision(ReasonInvalidIdentity, base.Evidence), nil
	}
	if !base.Evidence.Present() || request.Book.Validate() != nil || !request.Account.EquityVerified || !request.Account.Reconciled || request.Account.SnapshotID == "" || !request.Account.CapturedAt.Equal(base.Snapshot.AsOf) || request.Account.VerifiedEquityTWD != int64(math.Floor(base.Snapshot.EquityTWD)) {
		return decision(ReasonSnapshotUnverified, base.Evidence), nil
	}
	bookNet := request.Book.NetByContract()
	total := 0
	for contract, count := range request.Account.NetByContract {
		if count != bookNet[contract] {
			return decision(ReasonSnapshotUnverified, base.Evidence), nil
		}
		total += int(math.Abs(float64(count)))
	}
	for contract, count := range bookNet {
		if request.Account.NetByContract[contract] != count {
			return decision(ReasonSnapshotUnverified, base.Evidence), nil
		}
	}
	if total != base.Snapshot.CurrentTotalContracts || total > 2 {
		return decision(ReasonSnapshotUnverified, base.Evidence), nil
	}
	if base.Order.PositionEffect == PositionEffectClose {
		owned := request.Book.Day
		if request.CloseLane == multidaypaper.MultiDayLane {
			owned = request.Book.MultiDay
		} else if request.CloseLane != multidaypaper.DayLane {
			return decision(ReasonCloseExposureMissing, base.Evidence), nil
		}
		if owned == nil || base.Order.ContractID != owned.ContractID || string(base.Proposal.StrategyID) != owned.StrategyID || string(base.Proposal.StrategyVersion) != owned.StrategyVersion || base.Order.Quantity != 1 || (owned.Side == multidaypaper.Long && base.Order.Side != OrderSideSell) || (owned.Side == multidaypaper.Short && base.Order.Side != OrderSideBuy) {
			return decision(ReasonCloseExposureMissing, base.Evidence), nil
		}
		return evaluateTMFPolicy(ctx, base, 2, 0)
	}
	opening := request.Opening
	if opening.ContractID != base.Order.ContractID || opening.StrategyID != string(base.Proposal.StrategyID) || opening.StrategyVersion != string(base.Proposal.StrategyVersion) || opening.Contracts != base.Order.Quantity || !opening.OpenedAt.Equal(base.EvaluatedAt) || float64(opening.PlannedLossTWD) != base.Order.PlannedLossTWD || (opening.Side == multidaypaper.Long && base.Order.Side != OrderSideBuy) || (opening.Side == multidaypaper.Short && base.Order.Side != OrderSideSell) {
		return decision(ReasonInvalidIdentity, base.Evidence), nil
	}
	for _, held := range request.Book.Positions() {
		if held.ContractID == opening.ContractID && held.Side != opening.Side {
			return decision("portfolio_opposite_contract_unsupported", base.Evidence), nil
		}
	}
	gate := multidaypaper.GateNewRisk(request.Book, request.Account, opening)
	if !gate.Allowed {
		reason := "portfolio_new_risk_rejected"
		if len(gate.Reasons) > 0 {
			reason = "portfolio_" + gate.Reasons[0]
		}
		return decision(reason, base.Evidence), nil
	}
	lossLimit := float64(multidaypaper.IntradayLossCapTWD)
	if opening.Lane == multidaypaper.MultiDayLane {
		lossLimit = 6000
		if !base.Order.OvernightPosition {
			return decision(ReasonInvalidOvernightStress, base.Evidence), nil
		}
	}
	return evaluateTMFPolicy(ctx, base, 2, lossLimit)
}

func validPortfolioContract(contract string) bool {
	if len(contract) != 9 || !strings.HasPrefix(contract, "TMF") {
		return false
	}
	month, err := time.Parse("200601", contract[3:])
	return err == nil && month.Year() >= 2000
}
