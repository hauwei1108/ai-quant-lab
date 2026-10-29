package dashboard

import (
	"context"
	"math"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// /api/portfolio/positions is the Portfolio book now: the lots of the latest
// trusted ledger row, its pending order intent and the 200k model account.
//
//   - flat ([] lots) and holding need the ledger trusted through its tail, no
//     pending order and no other program trading in the Paper account today
//     (non_portfolio_sources.go).
//   - A pending order or another program's evidence makes the book unknown:
//     the confirmed lots are listed, but exposure may be changing.
//   - An untrusted ledger (a replay failure or a chain break) lists no lots;
//     last_verified_state is the last trusted book.
//   - No ledger rows on a verified chain, or Live mode, is unavailable.
//
// The lots come only from the ledger state, never from a fill's Risk copy.
// The account's unrealized P&L is the latest verified account recorded after
// the last change of the book (mark_status.go); per-lot marks are not
// persisted, so a lot's own value is known only when the account value
// determines it (one lot, or lots of one contract and side).

const (
	positionsHolding     = "holding"
	positionsFlat        = "flat"
	positionsUnknown     = "unknown"
	positionsUnavailable = "unavailable"

	reasonPositionsPending    = "pending_order"
	reasonNonPortfolioSource  = "non_portfolio_position_source"
	unrealizedSingleLot       = "single_lot_account_residual"
	unrealizedSharedMark      = "shared_mark_solved"
	accountBasisModel         = "model_320k"
	modelCapitalTWD           = int64(portfolioPaperCapitalTWD)
	unknownPerLotMarkNotSaved = "per_lot_mark_not_persisted"
)

// PortfolioPositions reads the book at the current cycle trading day.
func (r *Reader) PortfolioPositions(ctx context.Context) (PortfolioPositionsResponse, error) {
	if ctx == nil {
		return PortfolioPositionsResponse{}, ErrInvalidConfig
	}
	date, calendarUnavailable, err := r.resolveTradingDay("")
	if err != nil {
		return PortfolioPositionsResponse{}, err
	}
	snapshot, release, err := r.evidence(ctx, date)
	if err != nil {
		return PortfolioPositionsResponse{}, err
	}
	defer release()
	response := snapshot.portfolioPositions(date, calendarUnavailable)
	return response, ctx.Err()
}

// apiMeta is the common metadata of an acquisition's Phase 2a response.
func (s evidenceSnapshot) apiMeta(status APIDataStatus, asOf *time.Time, unknown []string) APIMeta {
	return APIMeta{SchemaVersion: SchemaVersion, Mode: s.mode, GeneratedAt: s.now.In(taipei), EvidenceAsOf: asOf, DataStatus: status, UnknownFields: uniqueStrings(unknown), Integrity: s.integrity}
}

// ledgerIntegrityView is the latest trusted row and the cutoff of a fold.
func ledgerIntegrityView(fold *ledgerFold) LedgerIntegrityView {
	view := LedgerIntegrityView{Integrity: "verified"}
	if fold != nil && fold.latest != nil {
		revision, seq, at := fold.latest.revision, fold.latest.seq, fold.latest.createdAt
		view.Revision, view.EventSequence, view.RecordedAt = &revision, &seq, timePtr(at)
	}
	switch {
	case fold != nil && fold.cut != nil:
		seq, reason := fold.cut.seq, fold.cut.reason
		view.Integrity, view.UntrustedFromSequence, view.UntrustedReason = "untrusted", &seq, &reason
	case fold == nil || fold.latest == nil:
		view.Integrity = "unavailable"
	}
	return view
}

// portfolioPositions projects the book of an acquisition for the cycle
// trading day date.
func (s evidenceSnapshot) portfolioPositions(date string, calendarUnavailable bool) PortfolioPositionsResponse {
	unknown := []string{}
	if calendarUnavailable {
		unknown = append(unknown, "trading_date.calendar_unavailable")
	}
	fold := s.fold
	response := PortfolioPositionsResponse{
		StatusReasons: []string{},
		Ledger:        ledgerIntegrityView(fold),
		Account:       PortfolioAccountView{Basis: accountBasisModel, ModelCapitalTWD: modelCapitalTWD, UnrealizedStatus: string(markUnknown)},
	}
	var asOf *time.Time
	if fold != nil && fold.latest != nil {
		asOf = timePtr(fold.latest.createdAt)
	}
	finish := func(status string, data APIDataStatus, reasons ...string) PortfolioPositionsResponse {
		response.Status = status
		response.StatusReasons = append(response.StatusReasons, reasons...)
		if response.Positions == nil {
			unknown = append(unknown, "positions")
		}
		response.APIMeta = s.apiMeta(data, asOf, append(unknown, accountUnknownFields(response.Account)...))
		return response
	}
	if s.mode == ModeLive {
		return finish(positionsUnavailable, APIDataUnavailable, reasonModeHasNoLedger)
	}
	if fold != nil && fold.cut != nil {
		if latest := fold.latest; latest != nil {
			response.LastVerifiedState = &LastVerifiedState{AsOfSequence: latest.seq, Revision: latest.revision, RecordedAt: latest.createdAt, LotCount: len(latest.ledger.State.Positions), PendingOrder: latest.ledger.Pending != nil}
		}
		unknown = append(unknown, "portfolio.ledger_integrity")
		return finish(positionsUnknown, APIDataUnknown, reasonLedgerUntrusted)
	}
	if fold == nil || fold.latest == nil {
		return finish(positionsUnavailable, APIDataUnavailable, reasonLedgerUnavailable)
	}
	latest := fold.latest.ledger
	lots := latest.State.Positions
	if pending := latest.Pending; pending != nil {
		view := &PendingOrderView{ClientOrderID: pending.ClientOrderID, PositionEffect: pending.PositionEffect, Lane: string(pending.Lane), AuthorizedAt: pending.AuthorizedAt}
		if pending.CloseReason != "" {
			view.CloseReason = stringPtr(pending.CloseReason)
		}
		response.PendingOrder = view
	}
	account := fold.markSnapshot()
	mark, reason := markClassify(s.now, s.calendars, len(lots), latest.Pending != nil, account)
	realized := latest.State.RealizedPNLTWD
	response.Account.RealizedPNLTWD = float64Ptr(realized)
	response.Account.UnrealizedStatus = string(mark)
	if reason != markReasonNone {
		response.Account.UnrealizedReason = stringPtr(string(reason))
	}
	gross := 0
	for _, lot := range lots {
		gross += lot.Risk.Contracts
	}
	response.Account.GrossContracts = intPtr(gross)
	if account != nil {
		equity, captured := account.VerifiedEquityTWD, account.CapturedAt
		response.Account.VerifiedEquityTWD, response.Account.CapturedAt = &equity, timePtr(captured)
		if age := s.now.Sub(captured); age >= 0 {
			seconds := int64(age / time.Second)
			response.Account.SnapshotAgeSeconds = &seconds
		}
	}
	var accountUnrealized *float64
	switch mark {
	case markZeroFlat:
		accountUnrealized = float64Ptr(0)
	case markKnown, markLastSessionMark:
		accountUnrealized = float64Ptr(float64(account.VerifiedEquityTWD) - portfolioPaperCapitalTWD - realized)
	}
	response.Account.UnrealizedPNLTWD = accountUnrealized
	response.Positions = portfolioLots(fold, lots, mark, accountUnrealized)
	reasons := []string{}
	if latest.Pending != nil {
		reasons = append(reasons, reasonPositionsPending)
	}
	if s.nonPortfolioEvidence(date) {
		reasons = append(reasons, reasonNonPortfolioSource)
		unknown = append(unknown, "positions.non_portfolio_activity")
	}
	if len(reasons) > 0 {
		return finish(positionsUnknown, APIDataPartial, reasons...)
	}
	if len(lots) == 0 {
		return finish(positionsFlat, APIDataComplete)
	}
	data := APIDataComplete
	for _, lot := range response.Positions {
		if lot.UnrealizedPNLTWD == nil {
			data = APIDataPartial
		}
	}
	return finish(positionsHolding, data)
}

func accountUnknownFields(account PortfolioAccountView) []string {
	unknown := []string{}
	if account.VerifiedEquityTWD == nil {
		unknown = append(unknown, "account.verified_equity_twd")
	}
	if account.RealizedPNLTWD == nil {
		unknown = append(unknown, "account.realized_pnl_twd")
	}
	if account.UnrealizedPNLTWD == nil {
		unknown = append(unknown, "account.unrealized_pnl_twd")
	}
	if account.GrossContracts == nil {
		unknown = append(unknown, "account.gross_contracts")
	}
	return unknown
}

// portfolioLots lists the held lots with their unrealized P&L where the
// account value determines it.
func portfolioLots(fold *ledgerFold, lots []multidaypaper.FilledPosition, mark markState, accountUnrealized *float64) []PortfolioLot {
	result := make([]PortfolioLot, 0, len(lots))
	values, basis, solved := perLotUnrealized(lots, accountUnrealized)
	for index, lot := range lots {
		meta := fold.opens[lotKey{lane: string(lot.Risk.Lane), positionID: lot.Risk.PositionID, entryOrderID: lot.EntryOrderID}]
		row := PortfolioLot{
			Lane: string(lot.Risk.Lane), PositionID: lot.Risk.PositionID, EntryOrderID: lot.EntryOrderID,
			Product: "TMF", Side: string(lot.Risk.Side), Contracts: lot.Risk.Contracts, PriceUnit: priceUnitIndexPoints,
			EntryPriceTWD: lot.EntryPricePoints, StopPriceTWD: lot.StopPricePoints, PlannedLossTWD: lot.Risk.PlannedLossTWD,
			ModelRoundTripCostTWD: lot.CostsTWD, EntryCycleID: lot.EntryCycleID,
			HoldingTradingDays: lot.Risk.HoldingTradingDays, MaximumHoldingDays: lot.Risk.MaximumHoldingDays,
			UnrealizedStatus: string(mark), UnknownFields: []string{"entry_at"},
		}
		if lot.Risk.StrategyID != "" {
			row.StrategyID = stringPtr(lot.Risk.StrategyID)
		} else {
			row.UnknownFields = append(row.UnknownFields, "strategy_id")
		}
		if lot.Risk.StrategyVersion != "" {
			row.StrategyVersion = stringPtr(lot.Risk.StrategyVersion)
		} else {
			row.UnknownFields = append(row.UnknownFields, "strategy_version")
		}
		if lot.Risk.ContractID != "" {
			row.Contract = stringPtr(lot.Risk.ContractID)
		} else {
			row.UnknownFields = append(row.UnknownFields, "contract")
		}
		if day := portfolioCycleDate(lot.EntryCycleID); day != "" {
			row.EntryTradingDate = stringPtr(day)
		} else {
			row.UnknownFields = append(row.UnknownFields, "entry_trading_date")
		}
		if row.EntryRecordedAt = timePtr(meta.entryRecordedAt); row.EntryRecordedAt == nil {
			row.UnknownFields = append(row.UnknownFields, "entry_recorded_at")
		}
		if row.EntryAuthorizedAt = timePtr(lot.Risk.OpenedAt); row.EntryAuthorizedAt == nil {
			row.UnknownFields = append(row.UnknownFields, "entry_authorized_at")
		}
		if markValueKnown(mark) && accountUnrealized != nil {
			if solved {
				row.UnrealizedPNLTWD, row.UnrealizedBasis = float64Ptr(values[index]), stringPtr(basis)
			} else {
				row.UnknownFields = append(row.UnknownFields, unknownPerLotMarkNotSaved)
			}
		}
		if row.UnrealizedPNLTWD == nil {
			row.UnknownFields = append(row.UnknownFields, "unrealized_pnl_twd")
		}
		row.UnknownFields = uniqueStrings(row.UnknownFields)
		result = append(result, row)
	}
	return result
}

// perLotUnrealized splits the account's unrealized P&L U over the lots when
// it determines each lot's value. A lot's value is sign*(m-entry)*10-cost at
// the contract mark m (multidaypaper.Ledger.UnrealizedPNLTWD), so for lots of
// one contract and side the common mark is
// m = mean(entry) + (U + sum(cost)) / (10*sign*n). Lots of different contracts
// or sides do not determine their marks.
func perLotUnrealized(lots []multidaypaper.FilledPosition, accountUnrealized *float64) ([]float64, string, bool) {
	if accountUnrealized == nil || len(lots) == 0 {
		return nil, "", false
	}
	if len(lots) == 1 {
		return []float64{*accountUnrealized}, unrealizedSingleLot, true
	}
	first := lots[0].Risk
	sumEntry, sumCost := 0.0, 0.0
	for _, lot := range lots {
		if lot.Risk.ContractID != first.ContractID || lot.Risk.Side != first.Side || first.ContractID == "" {
			return nil, "", false
		}
		sumEntry += lot.EntryPricePoints
		sumCost += lot.CostsTWD
	}
	sign := 1.0
	if first.Side == multidaypaper.Short {
		sign = -1
	}
	n := float64(len(lots))
	mark := sumEntry/n + (*accountUnrealized+sumCost)/(10*sign*n)
	values := make([]float64, len(lots))
	for index, lot := range lots {
		value := sign*(mark-lot.EntryPricePoints)*10 - lot.CostsTWD
		if math.IsNaN(value) || math.IsInf(value, 0) {
			return nil, "", false
		}
		values[index] = value
	}
	return values, unrealizedSharedMark, true
}
