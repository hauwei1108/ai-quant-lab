package dashboard

import (
	"errors"
	"sort"
	"strconv"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// Each Portfolio lot is one round trip, keyed by (lane, position id, entry
// order id) and identified by its confirmed_open row (portfolio:<sequence>).
// Its fields come from the trusted ledger state: the new state for the open,
// the state before the close for the close. The exit day is the cycle
// trading day of the close intent. Two cross-checks run per request, so the
// generation stays calendar-free:
//
//   - the fill time's exchange trading day (day session 08:00-14:59, night
//     otherwise) must be the intent day; otherwise the trip is partial and
//     both days are unknown (exit_attribution_conflict);
//   - a close confirmed under a later cycle keeps the intent day and is
//     marked late_confirmation.
//
// Open lots are listed from the latest trusted state.

// portfolioTradeSource is the source of a Portfolio round trip row.
const portfolioTradeSource = "portfolio_ledger"

const (
	lifecycleClosed      = "closed"
	lifecycleOpen        = "open"
	lifecycleObservation = "observation"
	priceUnitIndexPoints = "index_points"
	feeBasisModelCost    = "model_round_trip_cost"
	feeBasisRecorded     = "recorded_fee"
)

// ledgerView is one request's projection of the fold's trips: the rows, and
// the days whose exit attribution conflicts.
type ledgerView struct {
	closed       []HistoricalTrade
	open         []HistoricalTrade
	conflictDays map[string]bool
}

// ledgerView projects the fold once per request.
func (s evidenceSnapshot) ledgerView() *ledgerView {
	if s.cache != nil && s.cache.ledger != nil {
		return s.cache.ledger
	}
	view := projectLedgerView(s.fold, s.calendars)
	if s.cache != nil {
		s.cache.ledger = view
	}
	return view
}

func projectLedgerView(fold *ledgerFold, calendars *calendarSet) *ledgerView {
	view := &ledgerView{closed: []HistoricalTrade{}, open: []HistoricalTrade{}, conflictDays: map[string]bool{}}
	if calendars == nil {
		calendars = &calendarSet{}
	}
	if fold == nil {
		return view
	}
	for index := range fold.trips {
		trip := &fold.trips[index]
		row, conflicts := closedTripRow(trip, calendars)
		for _, day := range conflicts {
			view.conflictDays[day] = true
		}
		view.closed = append(view.closed, row)
	}
	if latest, found := fold.latestState(); found {
		for _, lot := range latest.State.Positions {
			meta := fold.opens[lotKey{lane: string(lot.Risk.Lane), positionID: lot.Risk.PositionID, entryOrderID: lot.EntryOrderID}]
			row := lotRow(lot, meta.openSeq, meta.entryRecordedAt)
			row.Lifecycle = lifecycleOpen
			row.TradingDate = valueOrEmpty(row.EntryTradingDate)
			row.UnknownFields = append(row.UnknownFields, "exit_at", "exit_price_twd", "realized_pnl_twd", "fee_twd", "net_pnl_twd", "result", "exit_trading_date", "exit_reason")
			if !fold.trusted() {
				row.UnknownFields = append(row.UnknownFields, "portfolio.ledger_integrity")
			}
			row.UnknownFields = uniqueStrings(row.UnknownFields)
			view.open = append(view.open, row)
		}
	}
	return view
}

// lotRow is the part of a round trip row the lot itself determines.
func lotRow(lot multidaypaper.FilledPosition, openSeq int64, recordedAt time.Time) HistoricalTrade {
	product, contract := "TMF", lot.Risk.ContractID
	side, direction := "Buy", "long"
	if lot.Risk.Side == multidaypaper.Short {
		side, direction = "Sell", "short"
	}
	quantity := lot.Risk.Contracts
	entry, stop := lot.EntryPricePoints, lot.StopPricePoints
	planned := float64(lot.Risk.PlannedLossTWD)
	holding := lot.Risk.HoldingTradingDays
	lane, position := string(lot.Risk.Lane), lot.Risk.PositionID
	unit := priceUnitIndexPoints
	row := HistoricalTrade{
		ID: "portfolio:" + strconv.FormatInt(openSeq, 10), CycleID: lot.EntryCycleID,
		Product: &product, Contract: &contract, Side: &side, Direction: &direction, Quantity: &quantity,
		EntryPriceTWD: &entry, Completeness: HistoryRecordPartial, Source: portfolioTradeSource,
		Lane: &lane, PositionID: &position, StopPriceTWD: &stop, PlannedLossTWD: &planned, HoldingTradingDays: &holding, PriceUnit: &unit,
		EntryRecordedAt: timePtr(recordedAt), EntryAuthorizedAt: timePtr(lot.Risk.OpenedAt),
		UnknownFields: []string{"entry_at"},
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
	if date := portfolioCycleDate(lot.EntryCycleID); date != "" {
		row.EntryTradingDate = stringPtr(date)
	} else {
		row.UnknownFields = append(row.UnknownFields, "entry_trading_date")
	}
	if row.EntryRecordedAt == nil {
		row.UnknownFields = append(row.UnknownFields, "entry_recorded_at")
	}
	return row
}

// closedTripRow is a closed round trip and the days its exit attribution
// makes unknown.
func closedTripRow(trip *roundTrip, calendars *calendarSet) (HistoricalTrade, []string) {
	row := lotRow(trip.lot, trip.openSeq, trip.entryRecordedAt)
	row.Lifecycle = lifecycleClosed
	exitAt, exitPrice := trip.close.FilledAt, trip.close.ExitPricePoints
	realized, fee := trip.realized, trip.fee
	net := realized - fee
	result := tradeResult(net)
	basis := feeBasisModelCost
	row.ExitAt, row.ExitPriceTWD = timePtr(exitAt), &exitPrice
	row.RealizedPNLTWD, row.FeeTWD, row.NetPNLTWD, row.Result, row.FeeBasis = &realized, &fee, &net, &result, &basis
	if trip.close.Reason != "" {
		row.ExitReason = stringPtr(trip.close.Reason)
	}
	conflicts := []string{}
	exitDay := trip.exitDay
	mismatch := false
	if exitDay == "" {
		// The intent's cycle is not a Portfolio cycle: the exit day cannot be
		// proven, so the confirming row's day cannot be either.
		exitDay = trip.confirmCycleDay
		mismatch = true
		row.UnknownFields = append(row.UnknownFields, "exit_trading_date.intent_cycle_unparsable")
		conflicts = append(conflicts, exitDay)
	} else {
		session := "night"
		if hour := exitAt.In(taipei).Hour(); hour >= 8 && hour <= 14 {
			session = "day"
		}
		fillDay, err := calendars.exchangeTradingDateAt(exitAt, session)
		switch {
		case errors.Is(err, errCalendarUnavailable):
			row.UnknownFields = append(row.UnknownFields, "exit_trading_date.calendar_unavailable")
		case err != nil:
			mismatch = true
			row.UnknownFields = append(row.UnknownFields, "exit_trading_date.fill_session_mismatch")
			conflicts = append(conflicts, exitDay)
		case fillDay.Format(time.DateOnly) != exitDay:
			mismatch = true
			row.UnknownFields = append(row.UnknownFields, "exit_trading_date.fill_session_mismatch")
			conflicts = append(conflicts, exitDay, fillDay.Format(time.DateOnly))
		}
		if trip.confirmCycleDay != exitDay {
			row.UnknownFields = append(row.UnknownFields, "exit_trading_date.late_confirmation")
		}
	}
	row.TradingDate = exitDay
	row.ExitTradingDate = stringPtr(exitDay)
	if !mismatch {
		row.Completeness, row.Verified = HistoryRecordComplete, true
	}
	row.UnknownFields = uniqueStrings(row.UnknownFields)
	return row, conflicts
}

// isPortfolioTrade reports a Portfolio round trip row.
func isPortfolioTrade(trade HistoricalTrade) bool { return trade.Source == portfolioTradeSource }

// historicalTradeInWindow is the window membership of a trade row: a closed
// Portfolio trip by its exit day, an open lot while the window ends on or
// after its entry day (a lot held for weeks still appears in 7d), and every
// other row by its trading date.
func historicalTradeInWindow(trade HistoricalTrade, window historyWindow) bool {
	if isPortfolioTrade(trade) && trade.Lifecycle == lifecycleOpen {
		entry := valueOrEmpty(trade.EntryTradingDate)
		return entry != "" && !window.empty && window.to != "" && entry <= window.to
	}
	return dateInWindow(trade.TradingDate, window)
}

// historicalTradeOnDay is the day view's membership: a Portfolio trip on its
// entry or exit day, an open lot on every day from its entry, and every other
// row on its trading date.
func historicalTradeOnDay(trade HistoricalTrade, date string) bool {
	if isPortfolioTrade(trade) {
		entry := valueOrEmpty(trade.EntryTradingDate)
		if trade.Lifecycle == lifecycleOpen {
			return entry != "" && entry <= date
		}
		return entry == date || valueOrEmpty(trade.ExitTradingDate) == date
	}
	return trade.TradingDate == date
}

// sortHistoricalTrades orders rows by exit time, else entry time, else the
// entry's recorded time, newest first, then by id descending.
func sortHistoricalTrades(rows []HistoricalTrade) {
	sort.SliceStable(rows, func(i, j int) bool {
		left, right := historicalTradeAt(rows[i]), historicalTradeAt(rows[j])
		if left.Equal(right) {
			return rows[i].ID > rows[j].ID
		}
		return left.After(right)
	})
}
