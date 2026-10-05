package dashboard

import (
	"context"
	"encoding/json"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

const portfolioPaperCapitalTWD = 200_000.0

type portfolioPNL struct {
	todayRealized, todayFees                float64
	cumulativeRealized, cumulativeFees      float64
	unrealized                              *float64
	todayNet, cumulativeNet                 *float64
	asOf                                    *time.Time
	currentDayObserved, currentDayCompleted bool
}

type portfolioLedgerPayload struct {
	Schema     int                              `json:"portfolio_ledger_schema_version"`
	Ledger     opsruntime.PortfolioLedger       `json:"ledger"`
	Reason     string                           `json:"reason"`
	Transition opsruntime.PortfolioLedgerUpdate `json:"transition"`
}

func (d *agentData) collectPortfolio(ctx context.Context, events []runtimeEvent, requestedDate string) {
	var latest opsruntime.PortfolioLedger
	var previous opsruntime.PortfolioLedger
	var latestAccount *multidaypaper.AccountSnapshot
	var baselineTotal *float64
	var currentTotal *float64
	latestDate, latestReason := "", ""
	pnl := &portfolioPNL{}
	found := false
	for _, event := range events {
		if ctx.Err() != nil {
			return
		}
		if event.eventType != "paper.portfolio_ledger" {
			continue
		}
		logicalDate := portfolioCycleDate(event.cycleID)
		if logicalDate == "" || logicalDate > requestedDate {
			continue
		}
		var payload portfolioLedgerPayload
		if json.Unmarshal([]byte(event.payload), &payload) != nil || payload.Schema != 1 || payload.Ledger.Revision == 0 || payload.Ledger.State.Validate() != nil {
			continue
		}
		previous, latest = latest, payload.Ledger
		latestDate, latestReason = logicalDate, payload.Reason
		found = true
		if logicalDate == requestedDate {
			pnl.currentDayObserved = true
			pnl.currentDayCompleted = pnl.currentDayCompleted || payload.Reason == "completed_trading_date"
		}
		if account := portfolioTransitionAccount(payload); account != nil && account.EquityVerified && account.Reconciled {
			copy := *account
			latestAccount = &copy
		}
		if payload.Reason == "confirmed_open" && payload.Transition.Open != nil && logicalDate == requestedDate {
			d.trades = append(d.trades, portfolioOpenTrade(event, *payload.Transition.Open))
			d.hasObservedFill = true
		}
		if payload.Reason == "confirmed_close" && payload.Transition.Close != nil {
			if held, ok := portfolioClosedLot(previous, *payload.Transition.Close); ok {
				gross, fees := portfolioClosedPNL(held, payload.Transition.Close.ExitPricePoints)
				pnl.cumulativeRealized += gross
				pnl.cumulativeFees += fees
				if logicalDate == requestedDate {
					pnl.todayRealized += gross
					pnl.todayFees += fees
					d.trades = append(d.trades, portfolioCloseTrade(event, held, *payload.Transition.Close, gross, fees))
					d.hasObservedFill = true
				}
			}
		}
		if total, ok := portfolioTotalNet(latest, latestAccount); ok {
			value := total
			currentTotal = &value
			if logicalDate < requestedDate {
				baseline := total
				baselineTotal = &baseline
			}
		}
		if !event.createdAt.IsZero() {
			pnl.asOf = timePtr(event.createdAt)
		}
	}
	if !found {
		return
	}
	if len(latest.State.Positions) == 0 {
		zero := 0.0
		pnl.unrealized = &zero
	} else if latestAccount != nil {
		value := float64(latestAccount.VerifiedEquityTWD) - portfolioPaperCapitalTWD - latest.State.RealizedPNLTWD
		pnl.unrealized = &value
	}
	if currentTotal != nil {
		value := *currentTotal
		pnl.cumulativeNet = &value
		base := 0.0
		if baselineTotal != nil {
			base = *baselineTotal
		}
		today := value - base
		pnl.todayNet = &today
	}
	d.portfolioPNL = pnl
	d.positions = append(d.positions, portfolioPosition(latest, latestAccount, pnl.unrealized, pnl.asOf))
	if latestDate == requestedDate && len(latest.State.Positions) == 0 && latest.Pending == nil {
		d.explicitCash = d.explicitCash || len(d.trades) == 0
		d.completed = d.completed || latestReason == "completed_trading_date"
	}
}

func portfolioTransitionAccount(payload portfolioLedgerPayload) *multidaypaper.AccountSnapshot {
	if payload.Transition.Account != nil {
		return payload.Transition.Account
	}
	if payload.Transition.Open != nil {
		return &payload.Transition.Open.After
	}
	if payload.Transition.Close != nil {
		return &payload.Transition.Close.After
	}
	return nil
}

func portfolioCycleDate(cycleID string) string {
	const prefix = "agent-paper-"
	if !strings.HasPrefix(cycleID, prefix) || len(cycleID) != len(prefix)+8 {
		return ""
	}
	raw := strings.TrimPrefix(cycleID, prefix)
	parsed, err := time.Parse("20060102", raw)
	if err != nil {
		return ""
	}
	return parsed.Format(time.DateOnly)
}

func portfolioTotalNet(ledger opsruntime.PortfolioLedger, account *multidaypaper.AccountSnapshot) (float64, bool) {
	if len(ledger.State.Positions) == 0 {
		return ledger.State.RealizedPNLTWD, true
	}
	if account == nil || !account.EquityVerified || !account.Reconciled {
		return 0, false
	}
	return float64(account.VerifiedEquityTWD) - portfolioPaperCapitalTWD, true
}

func portfolioPosition(ledger opsruntime.PortfolioLedger, account *multidaypaper.AccountSnapshot, unrealized *float64, at *time.Time) positionEvidence {
	positions := ledger.State.Positions
	result := positionEvidence{known: true, cycleID: "portfolio", source: "runtime_evidence", at: at, asOf: at, unrealized: unrealized, verified: account != nil && account.EquityVerified && account.Reconciled && ledger.Pending == nil}
	product := "TMF"
	result.product = &product
	if len(positions) == 0 {
		direction := "flat"
		result.direction = &direction
		return result
	}
	result.contracts = len(positions)
	first := positions[0]
	direction := "long"
	if first.Risk.Side == multidaypaper.Short {
		direction = "short"
	}
	result.direction = &direction
	contract := first.Risk.ContractID
	sameContract, sameSide := true, true
	for _, held := range positions[1:] {
		sameContract = sameContract && held.Risk.ContractID == contract
		sameSide = sameSide && held.Risk.Side == first.Risk.Side
	}
	if sameContract {
		result.contract = &contract
	}
	if !sameSide {
		result.conflict = true
		result.verified = false
	}
	if len(positions) == 1 {
		result.entryPrice = float64Ptr(first.EntryPricePoints)
		result.stopPrice = float64Ptr(first.StopPricePoints)
		result.cycleID = first.EntryCycleID
	}
	return result
}

func portfolioClosedLot(ledger opsruntime.PortfolioLedger, close multidaypaper.CloseConfirmation) (multidaypaper.FilledPosition, bool) {
	for _, held := range ledger.State.Positions {
		if held.Risk.PositionID == close.PositionID && held.EntryOrderID == close.EntryOrderID && held.Risk.Lane == close.Lane {
			return held, true
		}
	}
	return multidaypaper.FilledPosition{}, false
}

func portfolioClosedPNL(held multidaypaper.FilledPosition, exit float64) (float64, float64) {
	sign := 1.0
	if held.Risk.Side == multidaypaper.Short {
		sign = -1
	}
	return sign * (exit - held.EntryPricePoints) * 10, held.CostsTWD
}

func portfolioOpenTrade(event runtimeEvent, confirmation opsruntime.PortfolioOpenConfirmation) TradeView {
	held := confirmation.Fill
	product, contract := "TMF", held.Risk.ContractID
	side, direction := "Buy", "long"
	if held.Risk.Side == multidaypaper.Short {
		side, direction = "Sell", "short"
	}
	quantity, price := held.Risk.Contracts, held.EntryPricePoints
	return TradeView{ID: held.EntryOrderID, Product: &product, Contract: &contract, Effect: "entry", Side: &side, Direction: &direction, Quantity: &quantity, PriceTWD: &price, Status: "filled", At: event.createdAt, CycleID: held.EntryCycleID, Source: "runtime_evidence"}
}

func portfolioCloseTrade(event runtimeEvent, held multidaypaper.FilledPosition, close multidaypaper.CloseConfirmation, gross, fees float64) TradeView {
	product, contract := "TMF", held.Risk.ContractID
	side, direction := "Sell", "long"
	if held.Risk.Side == multidaypaper.Short {
		side, direction = "Buy", "short"
	}
	quantity, price := close.FilledQuantity, close.ExitPricePoints
	return TradeView{ID: close.CloseOrderID, Product: &product, Contract: &contract, Effect: "exit", Side: &side, Direction: &direction, Quantity: &quantity, PriceTWD: &price, RealizedPNLTWD: &gross, FeeTWD: &fees, Status: "filled", At: close.FilledAt, CycleID: event.cycleID, Source: "runtime_evidence"}
}
