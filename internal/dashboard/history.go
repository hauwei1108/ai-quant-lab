package dashboard

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
)

var ErrInvalidHistoryRequest = errors.New("dashboard historical request is invalid")

const maxHistoryDates = 3660

type historyWindow struct {
	rangeValue HistoryRange
	from       string
	to         string
	empty      bool
	// calendarUnavailable marks a named range anchored at the civil date
	// because the calendar could not resolve the current cycle trading day.
	calendarUnavailable bool
}

type strategyIdentity struct {
	id         *string
	version    *string
	lastUsedAt *time.Time
	conflict   bool
}

type strategyUse struct {
	identity strategyIdentity
	count    int
}

// HistoryBounds returns the dates for which this fixed-mode Reader observed
// persisted Runtime or Operation Log evidence. It deliberately does not
// infer market-open dates or manufacture zero-value days.
func (r *Reader) HistoryBounds(ctx context.Context) (HistoryBoundsResponse, error) {
	snapshot, release, err := r.evidence(ctx, "")
	if err != nil {
		return HistoryBoundsResponse{}, err
	}
	defer release()
	dates := snapshot.observedDates()
	meta := snapshot.boundsMeta(dates)
	return HistoryBoundsResponse{
		HistoryMeta:     meta,
		ObservedDates:   append([]string(nil), dates...),
		EvidenceSources: snapshot.evidenceSources(),
	}, ctx.Err()
}

// HistoricalPerformance returns the Portfolio's realized P&L per exchange
// trading day of the cycle and aggregate metrics. A day counts only when the
// trusted ledger proves its net (performance_days.go); from the first unknown
// day on the cumulative values are unknown, and the metrics are computed
// through the last day before it. Account equity, percentage return, Sharpe
// and formal account drawdown are not part of this contract.
func (r *Reader) HistoricalPerformance(ctx context.Context, request HistoryRequest) (HistoricalPerformanceResponse, error) {
	snapshot, release, err := r.evidence(ctx, "")
	if err != nil {
		return HistoricalPerformanceResponse{}, err
	}
	defer release()
	return r.historicalPerformance(ctx, snapshot, request)
}

func (r *Reader) historicalPerformance(ctx context.Context, snapshot evidenceSnapshot, request HistoryRequest) (HistoricalPerformanceResponse, error) {
	window, err := r.resolveHistoryWindow(snapshot, request)
	if err != nil {
		return HistoricalPerformanceResponse{}, err
	}
	classes := snapshot.classifyDays(snapshot.windowTradingDays(window))
	windowRows := filterHistoricalTradesInWindow(snapshot.historicalTrades(), window, request)
	fold := snapshot.fold
	exits := map[string][]HistoricalTrade{}
	nonPortfolioExcluded, preLedgerExcluded, partialRecords := 0, 0, 0
	for _, row := range windowRows {
		if isPortfolioTrade(row) {
			if row.Lifecycle == lifecycleClosed && row.Completeness == HistoryRecordComplete {
				exits[row.TradingDate] = append(exits[row.TradingDate], row)
			}
			if row.Completeness != HistoryRecordComplete {
				partialRecords++
			}
			continue
		}
		if fold != nil && fold.rev1 != nil && row.TradingDate < fold.rev1.cycleDay {
			preLedgerExcluded++
		} else {
			nonPortfolioExcluded++
		}
	}
	points := make([]PerformancePoint, 0, len(classes))
	observations := ObservationSummary{}
	cascading, preLedgerEvidence := false, false
	cumulative := 0.0
	knownThrough, firstUnknown := "", ""
	for _, class := range classes {
		if snapshot.canceled() {
			break
		}
		point := PerformancePoint{TradingDate: class.date, DayEvidence: string(class.evidence)}
		if class.reason != "" {
			point.UnknownReason = stringPtr(class.reason)
		}
		if class.evidence == dayUnknown && snapshot.mode != ModeLive && !cascading {
			cascading, firstUnknown = true, class.date
		}
		point.DataStatus = pointDataStatus(class, cascading)
		preLedgerEvidence = preLedgerEvidence || class.evidence == dayPreLedger && class.hasEvidence
		if class.known() {
			realized, fees := 0.0, 0.0
			for _, trip := range exits[class.date] {
				realized += *trip.RealizedPNLTWD
				fees += *trip.FeeTWD
			}
			point.RealizedPNLTWD, point.FeesTWD, point.NetRealizedPNLTWD = float64Ptr(realized), float64Ptr(fees), float64Ptr(realized-fees)
			point.VerifiedTrades, point.PartialRecords = intPtr(len(exits[class.date])), intPtr(0)
			if !cascading {
				cumulative += realized - fees
				point.CumulativeNetRealizedPNLTWD = float64Ptr(cumulative)
				knownThrough = class.date
			}
			observations.KnownPNLDays++
		}
		if snapshot.hasObservedDate(class.date) {
			observations.ObservedDays++
			data := snapshot.forDate(class.date)
			if data.completed() {
				observations.CompletedDays++
			} else if data.executionFailure() != nil {
				observations.FailedDays++
			}
			if explicitCompleteCash(data) {
				observations.CashDays++
			}
		}
		points = append(points, point)
	}
	metrics := PerformanceMetrics{}
	if snapshot.mode != ModeLive {
		metrics.NonPortfolioTradesExcluded, metrics.PreLedgerTradesExcluded = intPtr(nonPortfolioExcluded), intPtr(preLedgerExcluded)
		if firstUnknown != "" {
			metrics.FirstUnknownTradingDate = stringPtr(firstUnknown)
		}
		if knownThrough != "" {
			metrics.KnownThroughTradingDate = stringPtr(knownThrough)
			prefix := []HistoricalTrade{}
			for _, class := range classes {
				if class.date > knownThrough {
					break
				}
				if class.known() {
					prefix = append(prefix, exits[class.date]...)
				}
			}
			knownPrefixMetrics(&metrics, points, prefix, partialRecords)
		}
		if window.to != "" && window.to == snapshot.currentDay {
			metrics.CurrentUnrealizedPNLTWD = snapshot.currentUnrealized()
		}
	}
	unknown := performanceUnknownFields(metrics)
	reasons := []string{}
	if preLedgerEvidence || preLedgerExcluded > 0 {
		reasons = append(reasons, "performance.pre_ledger_trades_excluded")
	}
	if nonPortfolioExcluded > 0 {
		reasons = append(reasons, "performance.non_portfolio_trades_excluded")
	}
	meta := snapshot.classifiedMeta(window, classes, reasons, len(windowRows) > 0, unknown...)
	if snapshot.mode == ModeLive {
		meta.DataStatus, meta.DataMessage, meta.MissingDates = APIDataUnavailable, "Live 沒有模型帳戶績效", []string{}
		meta.UnknownFields = uniqueStrings(append(meta.UnknownFields, "performance.mode_has_no_portfolio_ledger"))
	}
	return HistoricalPerformanceResponse{HistoryMeta: meta, Metrics: metrics, Daily: points, Observations: observations}, ctx.Err()
}

// currentUnrealized is the account-level unrealized P&L of the latest trusted
// book, when its mark can be shown (mark_status.go).
func (s evidenceSnapshot) currentUnrealized() *float64 {
	fold := s.fold
	if !fold.trusted() {
		return nil
	}
	latest, found := fold.latestState()
	if !found {
		return nil
	}
	var account *multidaypaper.AccountSnapshot
	if fold.latestSnapshot != nil {
		account = &fold.latestSnapshot.account
	}
	switch markStatus(s.now, s.calendars, len(latest.State.Positions), latest.Pending != nil, account) {
	case markZeroFlat:
		return float64Ptr(0)
	case markKnown, markLastSessionMark:
		return float64Ptr(float64(account.VerifiedEquityTWD) - portfolioPaperCapitalTWD - latest.State.RealizedPNLTWD)
	}
	return nil
}

// windowTradingDays lists the window's trading days.
func (s evidenceSnapshot) windowTradingDays(window historyWindow) []calendarDay {
	if window.empty || window.from == "" || window.to == "" {
		return []calendarDay{}
	}
	return s.calendars.tradingDays(window.from, window.to)
}

func performanceUnknownFields(metrics PerformanceMetrics) []string {
	unknown := []string{
		"performance.account_equity_twd",
		"performance.return_pct",
		"performance.sharpe",
		"performance.max_drawdown_twd",
	}
	if metrics.RealizedPNLTWD == nil {
		unknown = append(unknown, "performance.realized_pnl_twd")
	}
	if metrics.FeesTWD == nil {
		unknown = append(unknown, "performance.fees_twd")
	}
	if metrics.NetRealizedPNLTWD == nil {
		unknown = append(unknown, "performance.net_realized_pnl_twd")
	}
	if metrics.CurrentUnrealizedPNLTWD == nil {
		unknown = append(unknown, "performance.current_unrealized_pnl_twd")
	}
	if metrics.WinRate == nil {
		unknown = append(unknown, "performance.win_rate")
	}
	if metrics.ProfitFactor == nil {
		unknown = append(unknown, "performance.profit_factor")
	}
	if metrics.AverageWinTWD == nil {
		unknown = append(unknown, "performance.average_win_twd")
	}
	if metrics.AverageLossTWD == nil {
		unknown = append(unknown, "performance.average_loss_twd")
	}
	if metrics.RealizedDrawdownTWD == nil {
		unknown = append(unknown, "performance.realized_drawdown_twd")
	}
	if metrics.FirstUnknownTradingDate != nil {
		unknown = append(unknown, "performance.after_first_unknown_trading_date")
	}
	return unknown
}

// HistoricalTrades returns all observed round trips and partial observations
// in the requested inclusive date range. Pagination limits the response but
// total_records remains the count of the filtered range.
func (r *Reader) HistoricalTrades(ctx context.Context, request HistoryRequest) (HistoricalTradesResponse, error) {
	snapshot, release, err := r.evidence(ctx, "")
	if err != nil {
		return HistoricalTradesResponse{}, err
	}
	defer release()
	return r.historicalTrades(ctx, snapshot, request)
}

func (r *Reader) historicalTrades(ctx context.Context, snapshot evidenceSnapshot, request HistoryRequest) (HistoricalTradesResponse, error) {
	window, err := r.resolveHistoryWindow(snapshot, request)
	if err != nil {
		return HistoricalTradesResponse{}, err
	}
	rows := snapshot.historicalTrades()
	filtered := filterHistoricalTradesInWindow(rows, window, request)
	total := len(filtered)
	verified, partial := countTradeCompleteness(filtered)
	start, end := historyPagination(request, total)
	visible := filtered[start:end]
	unknown := []string{}
	for _, trade := range visible {
		unknown = append(unknown, trade.UnknownFields...)
	}
	reasons := []string{}
	if partial > 0 {
		reasons = append(reasons, "history.partial_records")
	}
	undated := countUndated(rows)
	if undated > 0 {
		unknown = append(unknown, "history.undated_records")
	}
	meta := snapshot.classifiedMeta(window, snapshot.classifyDays(snapshot.windowTradingDays(window)), reasons, total > 0, unknown...)
	var totalPtr, verifiedPtr, partialPtr *int
	if !window.empty && meta.DataStatus != APIDataEmpty {
		totalPtr, verifiedPtr, partialPtr = intPtr(total), intPtr(verified), intPtr(partial)
	}
	return HistoricalTradesResponse{HistoryMeta: meta, Trades: visible, TotalRecords: totalPtr, VerifiedTrades: verifiedPtr, PartialRecords: partialPtr, UndatedRecords: intPtr(undated)}, ctx.Err()
}

// countUndated counts the rows no dating rule places on a trading day.
func countUndated(rows []HistoricalTrade) int {
	undated := 0
	for _, row := range rows {
		if row.TradingDate == "" {
			undated++
		}
	}
	return undated
}

// HistoricalStrategies aggregates strategy usage and only verified trade
// outcomes. A strategy with a known decision but no reliable result keeps its
// usage count while its P&L metrics stay null.
func (r *Reader) HistoricalStrategies(ctx context.Context, request HistoryRequest) (HistoricalStrategiesResponse, error) {
	if r.configurationGone {
		// Without Paper's frozen strategy files the library would show the image's
		// copies, which can differ from what Paper runs; report unavailable instead.
		return HistoricalStrategiesResponse{}, fmt.Errorf("%w: strategy configuration", ErrDatabaseUnavailable)
	}
	snapshot, release, err := r.evidence(ctx, "")
	if err != nil {
		return HistoricalStrategiesResponse{}, err
	}
	defer release()
	return r.historicalStrategies(ctx, snapshot, request)
}

func (r *Reader) historicalStrategies(ctx context.Context, snapshot evidenceSnapshot, request HistoryRequest) (HistoricalStrategiesResponse, error) {
	window, err := r.resolveHistoryWindow(snapshot, request)
	if err != nil {
		return HistoricalStrategiesResponse{}, err
	}
	allRows := snapshot.historicalTrades()
	rows := filterHistoricalTradesInWindow(allRows, window, request)
	identities := snapshot.strategyIdentities()
	uses, undatedUses := snapshot.strategyUses(identities, window, request)
	type aggregate struct {
		id, version            *string
		usage                  int
		verified, partial      int
		realized, fees         float64
		wins, losses           int
		grossWins, grossLosses float64
		lastUsedAt             *time.Time
		byDate                 map[string][]HistoricalTrade
	}
	aggregates := map[string]*aggregate{}
	for key, use := range uses {
		aggregates[key] = &aggregate{id: use.identity.id, version: use.identity.version, usage: use.count, lastUsedAt: use.identity.lastUsedAt, byDate: map[string][]HistoricalTrade{}}
	}
	unknownStrategy := 0
	for _, trade := range rows {
		if trade.StrategyID == nil {
			unknownStrategy++
			continue
		}
		key := strategyKey(trade.StrategyID, trade.StrategyVersion)
		agg := aggregates[key]
		if agg == nil {
			agg = &aggregate{id: trade.StrategyID, version: trade.StrategyVersion, byDate: map[string][]HistoricalTrade{}}
			aggregates[key] = agg
		}
		agg.byDate[trade.TradingDate] = append(agg.byDate[trade.TradingDate], trade)
		if trade.Completeness == HistoryRecordComplete {
			agg.verified++
			if trade.RealizedPNLTWD != nil {
				agg.realized += *trade.RealizedPNLTWD
				value, _ := netTradePNL(trade)
				if value > 0 {
					agg.wins++
					agg.grossWins += value
				} else if value < 0 {
					agg.losses++
					agg.grossLosses += -value
				}
			}
			if trade.FeeTWD != nil {
				agg.fees += *trade.FeeTWD
			}
		} else {
			agg.partial++
		}
		at := historicalTradeAt(trade)
		if !at.IsZero() && (agg.lastUsedAt == nil || at.After(*agg.lastUsedAt)) {
			value := at
			agg.lastUsedAt = &value
		}
	}
	keys := make([]string, 0, len(aggregates))
	for key := range aggregates {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	strategies := make([]StrategyPerformance, 0, len(keys))
	for _, key := range keys {
		agg := aggregates[key]
		performance := StrategyPerformance{
			StrategyID:      valueOrEmpty(agg.id),
			StrategyVersion: agg.version,
			UsageCount:      intPtr(agg.usage),
			VerifiedTrades:  intPtr(agg.verified),
			PartialRecords:  intPtr(agg.partial),
			LastUsedAt:      agg.lastUsedAt,
			Trend:           strategyTrend(agg.byDate),
		}
		if agg.verified > 0 {
			performance.RealizedPNLTWD = float64Ptr(agg.realized)
			performance.FeesTWD = float64Ptr(agg.fees)
			performance.NetRealizedPNLTWD = float64Ptr(agg.realized - agg.fees)
			performance.WinRate = float64Ptr(float64(agg.wins) / float64(agg.verified))
			if agg.grossLosses > 0 {
				performance.ProfitFactor = float64Ptr(agg.grossWins / agg.grossLosses)
			}
			if agg.verified > 0 {
				performance.MaxRealizedDrawdownTWD = maxRealizedDrawdown(agg.byDate)
			}
		}
		strategies = append(strategies, performance)
	}
	unknown := []string{"strategies.account_equity_twd", "strategies.formal_drawdown_twd"}
	if unknownStrategy > 0 {
		unknown = append(unknown, "strategies.unknown_strategy")
	}
	_, partialRows := countTradeCompleteness(rows)
	reasons := []string{}
	if partialRows > 0 || unknownStrategy > 0 {
		reasons = append(reasons, "history.partial_records")
	}
	undated := countUndated(allRows) + undatedUses
	if undated > 0 {
		unknown = append(unknown, "history.undated_records")
	}
	meta := snapshot.classifiedMeta(window, snapshot.classifyDays(snapshot.windowTradingDays(window)), reasons, len(rows) > 0 || len(uses) > 0, unknown...)
	unknownPtr := intPtr(unknownStrategy)
	if meta.DataStatus == APIDataEmpty {
		unknownPtr = nil
	}
	if err := ctx.Err(); err != nil {
		return HistoricalStrategiesResponse{}, err
	}
	result := HistoricalStrategiesResponse{HistoryMeta: meta, Strategies: strategies, UnknownStrategyRecords: unknownPtr, UndatedRecords: intPtr(undated), Library: r.strategyLibrary(), Research: r.researchTrials(ctx)}
	return result, ctx.Err()
}

// HistoricalOperations exposes the technical drill-down only.  It is kept
// separate from Overview-facing responses so internal error codes and source
// details remain an Operations concern.
func (r *Reader) HistoricalOperations(ctx context.Context, request HistoryRequest) (HistoricalOperationsResponse, error) {
	snapshot, release, err := r.evidence(ctx, "")
	if err != nil {
		return HistoricalOperationsResponse{}, err
	}
	defer release()
	return r.historicalOperations(ctx, snapshot, request)
}

func (r *Reader) historicalOperations(ctx context.Context, snapshot evidenceSnapshot, request HistoryRequest) (HistoricalOperationsResponse, error) {
	window, err := r.resolveHistoryWindow(snapshot, request)
	if err != nil {
		return HistoricalOperationsResponse{}, err
	}
	dates := window.dates()
	total := 0
	days := make([]operationsPageDay, 0)
	for index, date := range dates {
		items, latest := snapshot.source.timelineStats(date)
		if items > 0 {
			total += items
			days = append(days, operationsPageDay{date: date, index: index, items: items, latest: latest})
		}
	}
	start, end := historyPagination(request, total)
	visible, err := snapshot.operationsPage(days, end)
	if err != nil {
		return HistoricalOperationsResponse{}, err
	}
	visible = visible[start:end]
	meta := snapshot.historyMeta(window, dates, false)
	var totalPtr *int
	if meta.DataStatus != APIDataEmpty && len(dates) > 0 {
		totalPtr = intPtr(total)
	}
	return HistoricalOperationsResponse{HistoryMeta: meta, Events: visible, TotalRecords: totalPtr}, ctx.Err()
}

// operationsPageDay is a date of the window with timeline items: its position
// in the window, its item count and its latest item time.
type operationsPageDay struct {
	date   string
	index  int
	items  int
	latest time.Time
}

// operationsPage returns the first want operations of the window in the order
// of the full listing: every date's timeline concatenated in date order, then
// stably sorted by time and id, both descending. It loads dates in descending
// order of their latest item and stops once no unloaded date can place an
// item among the first want (an unloaded date's items are no later than its
// latest item, and a tie may sort either way, so equal dates are loaded). The
// order key (time, id, date position, timeline position) is the stable sort's,
// so the first want of the loaded dates are the first want overall.
func (s evidenceSnapshot) operationsPage(days []operationsPageDay, want int) ([]HistoricalOperation, error) {
	order := append([]operationsPageDay(nil), days...)
	sort.SliceStable(order, func(i, j int) bool { return order[i].latest.After(order[j].latest) })
	type ranked struct {
		operation HistoricalOperation
		day, item int
	}
	top := make([]ranked, 0)
	less := func(a, b ranked) bool {
		if !a.operation.At.Equal(b.operation.At) {
			return a.operation.At.After(b.operation.At)
		}
		if a.operation.ID != b.operation.ID {
			return a.operation.ID > b.operation.ID
		}
		if a.day != b.day {
			return a.day < b.day
		}
		return a.item < b.item
	}
	for _, day := range order {
		if want == 0 || len(top) >= want && day.latest.Before(top[want-1].operation.At) {
			break
		}
		if s.canceled() {
			return nil, s.ctx.Err()
		}
		data, err := s.detailUncached(day.date)
		if err != nil {
			return nil, err
		}
		events := data.timeline()
		if len(events) != day.items {
			return nil, fmt.Errorf("%w: timeline of %s changed", ErrDatabaseUnavailable, day.date)
		}
		for position, event := range events {
			top = append(top, ranked{operation: HistoricalOperation{ID: event.ID, TradingDate: day.date, CycleID: event.CycleID, Stage: event.Stage, OriginalStage: event.OriginalStage, Status: event.Status, HumanStatus: humanOperationStatus(event.Status), ErrorCode: event.ErrorCode, At: event.At, Source: event.Source}, day: day.index, item: position})
		}
		sort.Slice(top, func(i, j int) bool { return less(top[i], top[j]) })
		if len(top) > want {
			top = top[:want]
		}
	}
	result := make([]HistoricalOperation, 0, len(top))
	for _, item := range top {
		result = append(result, item.operation)
	}
	return result, nil
}

// HistoricalDay composes the existing daily views with the historical trade
// shape. It is the drill-down seam for any selected prior trading date.
func (r *Reader) HistoricalDay(ctx context.Context, tradingDate string) (HistoricalDayResponse, error) {
	date, err := r.resolveTradingDate(tradingDate)
	if err != nil {
		return HistoricalDayResponse{}, err
	}
	snapshot, release, err := r.evidence(ctx, "")
	if err != nil {
		return HistoricalDayResponse{}, err
	}
	defer release()
	return r.historicalDay(ctx, snapshot, date)
}

func (r *Reader) historicalDay(ctx context.Context, snapshot evidenceSnapshot, date string) (HistoricalDayResponse, error) {
	data, err := snapshot.detailForDate(date)
	if err != nil {
		return HistoricalDayResponse{}, err
	}
	today, position, pnl, timeline, system := composeDailyViews(data)
	session := data.tradingSession(pnl)
	rows := snapshot.historicalTrades()
	dayRows := make([]HistoricalTrade, 0)
	for _, row := range rows {
		if historicalTradeOnDay(row, date) {
			dayRows = append(dayRows, row)
		}
	}
	verified, partial := countTradeCompleteness(dayRows)
	window := historyWindow{rangeValue: HistoryRangeCustom, from: date, to: date}
	days := snapshot.windowTradingDays(window)
	classes := snapshot.classifyDays(days)
	reasons := []string{}
	if partial > 0 {
		reasons = append(reasons, "history.partial_records")
	}
	tradeMeta := snapshot.classifiedMeta(window, classes, reasons, len(dayRows) > 0)
	var totalPtr, verifiedPtr, partialPtr *int
	if tradeMeta.DataStatus != APIDataEmpty {
		totalPtr, verifiedPtr, partialPtr = intPtr(len(dayRows)), intPtr(verified), intPtr(partial)
	}
	historicalTrades := HistoricalTradesResponse{HistoryMeta: tradeMeta, Trades: dayRows, TotalRecords: totalPtr, VerifiedTrades: verifiedPtr, PartialRecords: partialPtr, UndatedRecords: intPtr(countUndated(rows))}
	status, message := APIDataEmpty, "非交易日"
	unknown := append([]string{}, today.UnknownFields...)
	if len(classes) == 1 {
		status, message = pointDataStatus(classes[0], false), dayMessage(classes[0])
		if classes[0].evidence == dayUnknown {
			unknown = append(unknown, "history.day_unknown")
		}
	} else if snapshot.hasObservedDate(date) {
		status, message = APIDataPartial, "非交易日；這一天的紀錄不列入交易日績效"
	}
	if status == APIDataEmpty {
		unknown = append(unknown, "history.day")
	}
	unknown = append(unknown, pnl.UnknownFields...)
	unknown = append(unknown, timeline.UnknownFields...)
	unknown = append(unknown, system.UnknownFields...)
	unknown = append(unknown, session.UnknownFields...)
	if partial > 0 {
		unknown = append(unknown, "history.partial_records")
	}
	if !snapshot.operationAvailable {
		unknown = append(unknown, "history.operation_log")
	}
	meta := data.meta(unknown)
	return HistoricalDayResponse{
		ResponseMeta: meta,
		DataStatus:   status,
		DataMessage:  message,
		Today:        today,
		Position:     position,
		PNL:          pnl,
		Trades:       historicalTrades,
		Timeline:     timeline,
		System:       system,
		Session:      session,
		Review:       dailyReviewForDate(snapshot.source.records(), date),
		LatestReview: latestDailyReview(snapshot.source.records()),
	}, ctx.Err()
}

func composeDailyViews(data dashboardData) (TodayResponse, PositionResponse, PNLResponse, TimelineResponse, SystemStatusResponse) {
	pnlData := data.pnl()
	positionView := data.positionView()
	status, source := data.todayStatus()
	todayUnknown := append([]string{}, positionUnknownFields(data.position)...)
	if status == nil {
		todayUnknown = append(todayUnknown, "today.status")
	}
	today := TodayResponse{ResponseMeta: data.meta(todayUnknown), Status: status, StatusSource: source, CycleID: data.latestCycleID(), Selection: data.selection, Decision: data.decision, Position: positionView, System: data.systemStatus(pnlData), Execution: data.executionSummary(), Advice: data.agent.advice}
	position := PositionResponse{ResponseMeta: data.meta(positionUnknownFields(data.position)), Position: positionView}
	pnl := PNLResponse{ResponseMeta: data.meta(pnlUnknownFields(pnlData)), TodayRealizedPNLTWD: pnlData.todayRealized, CumulativeRealizedPNLTWD: pnlData.cumulativeRealized, TodayFeesTWD: pnlData.todayFees, CumulativeFeesTWD: pnlData.cumulativeFees, TodayNetPNLTWD: pnlData.todayNet, CumulativePNLTWD: pnlData.cumulative, CurrentUnrealizedPNLTWD: pnlData.currentUnrealized, AsOf: pnlData.asOf, EvidenceStatus: pnlData.evidenceStatus, EvidenceMessage: pnlData.evidenceMessage, Source: pnlData.source}
	timelineEvents := data.timeline()
	seen := map[TimelineStage]bool{}
	for _, event := range timelineEvents {
		seen[event.Stage] = true
	}
	missing := make([]TimelineStage, 0, len(ExpectedTimelineStages))
	for _, stage := range ExpectedTimelineStages {
		if !seen[stage] {
			missing = append(missing, stage)
		}
	}
	timelineUnknown := []string{}
	if !data.operationAvailable {
		timelineUnknown = append(timelineUnknown, "timeline.operation_log")
	}
	timeline := TimelineResponse{ResponseMeta: data.meta(timelineUnknown), ExpectedStages: append([]TimelineStage(nil), ExpectedTimelineStages...), MissingStages: missing, Events: timelineEvents}
	system := SystemStatusResponse{ResponseMeta: data.meta(systemUnknownFields(data)), SystemStatusView: data.systemStatus(pnlData)}
	return today, position, pnl, timeline, system
}

// forDate is the summary projection of one date, shared by every route of
// the request (agent data, P&L, completion, failure, position).
func (s evidenceSnapshot) forDate(date string) dashboardData {
	if s.canceled() {
		return dashboardData{}
	}
	if s.cache != nil {
		if data, found := s.cache.days[date]; found {
			return data
		}
	}
	data := s.project(date, s.source.day(date))
	if s.cache != nil && !s.canceled() {
		s.cache.days[date] = data
	}
	return data
}

// detailForDate is the projection of one date with every row its timeline and
// session views read. It replaces the date's summary for the rest of the
// request: both project the same agent data, P&L, completion and failure.
func (s evidenceSnapshot) detailForDate(date string) (dashboardData, error) {
	data, err := s.detailUncached(date)
	if err == nil && s.cache != nil {
		s.cache.days[date] = data
	}
	return data, err
}

// detailUncached is detailForDate without keeping the result for the request:
// the operations page loads dates one after another and keeps only their
// ranked items.
func (s evidenceSnapshot) detailUncached(date string) (dashboardData, error) {
	ctx := s.ctx
	if ctx == nil {
		ctx = context.Background()
	}
	if err := ctx.Err(); err != nil {
		return dashboardData{}, err
	}
	if s.cache != nil {
		if data, found := s.cache.days[date]; found && data.detail != nil {
			return data, nil
		}
	}
	in, err := s.source.detail(ctx, date)
	if err != nil {
		return dashboardData{}, err
	}
	data := s.project(date, in)
	if err := ctx.Err(); err != nil {
		return dashboardData{}, err
	}
	return data, nil
}

func (s evidenceSnapshot) project(date string, in dayInputs) dashboardData {
	cycles := make([]cycleRow, 0)
	cycleIDs := map[string]bool{}
	for _, cycle := range s.cycles {
		if cycle.tradingDate == date {
			cycles = append(cycles, cycle)
			cycleIDs[cycle.cycleID] = true
		}
	}
	schedules := make([]scheduleRow, 0)
	for _, schedule := range s.schedules {
		if cycleIDs[schedule.cycleID] {
			schedules = append(schedules, schedule)
		}
	}
	data := dashboardData{mode: s.mode, tradingDate: date, runtimeChainValid: s.runtimeChainValid, warnings: append([]string(nil), s.warnings...), cycles: cycles, schedules: schedules, openAlerts: s.openAlerts, audits: s.audits, operationAvailable: s.operationAvailable,
		runtimeDay: in.runtime, operationDay: in.operation, failures: in.failures, reports: s.source.brokerReports(), detail: in.detail,
		ledger: s.fold, integrity: s.integrity, now: s.now, currentDay: s.currentDay, calendars: s.calendars}
	ctx := s.ctx
	if ctx == nil {
		ctx = context.Background()
	}
	data.agent = extractAgentDataFrom(ctx, in.belongs, in.operations, date, s.source.portfolio(), s.portfolioUntrustedOn(date))
	if s.canceled() {
		return dashboardData{}
	}
	data.selection = dailySelection(ctx, in.selection, date, s.repositoryRoot)
	data.decision = data.agent.decision
	data.position = data.choosePosition()
	return data
}

// portfolioUntrustedOn reports a date on or after the ledger trust cutoff's
// cycle day, when the ledger had trusted rows or a ledger row failed: no
// Portfolio value of that date is shown. A hash-chain break before any ledger
// row leaves the legacy sources to the chain warning.
func (s evidenceSnapshot) portfolioUntrustedOn(date string) bool {
	fold := s.fold
	if !fold.untrustedOn(date) {
		return false
	}
	return fold.trustedRows > 0 || fold.cut.reason != ledgerCutChainBreak
}

func (s evidenceSnapshot) observedDates() []string {
	if s.canceled() {
		return nil
	}
	if s.cache != nil && s.cache.dates != nil {
		return s.cache.dates
	}
	seen := map[string]bool{}
	for _, cycle := range s.cycles {
		addHistoryDate(seen, cycle.tradingDate)
	}
	s.source.addObservedDates(func(date string) { addHistoryDate(seen, date) })
	for _, cycle := range s.audits.cycles {
		addHistoryDate(seen, cycle.latestDate)
	}
	result := make([]string, 0, len(seen))
	for date := range seen {
		result = append(result, date)
	}
	sort.Strings(result)
	if s.cache != nil {
		s.cache.dates = result
	}
	return result
}

func (s evidenceSnapshot) hasObservedDate(date string) bool {
	for _, observed := range s.observedDates() {
		if observed == date {
			return true
		}
	}
	return false
}

func (s evidenceSnapshot) evidenceSources() []string {
	sources := []string{}
	if s.source.runtimeRows() > 0 {
		sources = append(sources, "runtime_evidence")
	}
	if s.operationAvailable {
		sources = append(sources, "operation_log")
	}
	if len(s.cycles) > 0 {
		sources = append(sources, "runtime_cycles")
	}
	sort.Strings(sources)
	return sources
}

func (s evidenceSnapshot) boundsMeta(dates []string) HistoryMeta {
	var from, to *string
	if len(dates) > 0 {
		from = stringPtr(dates[0])
		to = stringPtr(dates[len(dates)-1])
	}
	status := APIDataEmpty
	message := "這段期間沒有可用資料"
	if len(dates) > 0 {
		status = APIDataComplete
		message = "已找到保存的歷史資料"
		if !s.runtimeChainValid || !s.operationAvailable {
			status = APIDataPartial
			message = "部分資料來源不完整；請到 Operations 查看細節"
		}
	}
	unknown := []string{}
	if !s.runtimeChainValid {
		unknown = append(unknown, "history.runtime_evidence_integrity")
	}
	if !s.operationAvailable {
		unknown = append(unknown, "history.operation_log")
	}
	return HistoryMeta{SchemaVersion: SchemaVersion, Mode: s.mode, Range: HistoryRangeAll, RequestedFrom: valueOrEmpty(from), RequestedTo: valueOrEmpty(to), AvailableFrom: from, AvailableTo: to, DataStatus: status, DataMessage: message, MissingDates: []string{}, UnknownFields: uniqueStrings(unknown), Integrity: s.integrity}
}

func (s evidenceSnapshot) historyMeta(window historyWindow, dates []string, partialRecords bool, extra ...string) HistoryMeta {
	if s.canceled() {
		return HistoryMeta{}
	}
	observed := map[string]bool{}
	for _, date := range s.observedDates() {
		observed[date] = true
	}
	missing := []string{}
	for _, date := range dates {
		if !observed[date] {
			missing = append(missing, date)
		}
	}
	status := APIDataEmpty
	message := "這段期間沒有可用資料"
	anyObserved := len(dates) > 0 && len(missing) < len(dates)
	if anyObserved {
		status = APIDataComplete
		message = "資料完整"
		if len(missing) > 0 || partialRecords || !s.runtimeChainValid || !s.operationAvailable {
			status = APIDataPartial
			message = "部分資料不完整；統計只使用已驗證紀錄"
		}
	}
	unknown := append([]string{}, extra...)
	if len(missing) > 0 {
		unknown = append(unknown, "history.missing_dates")
	}
	if partialRecords {
		unknown = append(unknown, "history.partial_records")
	}
	return s.metaOf(window, status, message, missing, unknown)
}

// metaOf completes a history meta with the acquisition's bounds, integrity
// and source warnings.
func (s evidenceSnapshot) metaOf(window historyWindow, status APIDataStatus, message string, missing, unknown []string) HistoryMeta {
	var availableFrom, availableTo *string
	observedDates := s.observedDates()
	if len(observedDates) > 0 {
		availableFrom = stringPtr(observedDates[0])
		availableTo = stringPtr(observedDates[len(observedDates)-1])
	}
	if !s.runtimeChainValid {
		unknown = append(unknown, "history.runtime_evidence_integrity")
	}
	if !s.operationAvailable {
		unknown = append(unknown, "history.operation_log")
	}
	if window.calendarUnavailable {
		unknown = append(unknown, "trading_date.calendar_unavailable")
	}
	return HistoryMeta{SchemaVersion: SchemaVersion, Mode: s.mode, Range: window.rangeValue, RequestedFrom: window.from, RequestedTo: window.to, AvailableFrom: availableFrom, AvailableTo: availableTo, DataStatus: status, DataMessage: message, MissingDates: missing, UnknownFields: uniqueStrings(unknown), Integrity: s.integrity}
}

// classifiedMeta is the meta of a window whose trading days were classified:
// the missing dates are the unknown days, and the response is partial with
// an unknown day, an untrusted ledger or chain, a missing Operation Log, or
// any of partialReasons (which are also reported as unknown fields). A window
// without a classified day, a pre-ledger day with evidence, or a row is
// empty. Live has no Portfolio ledger, so its rows keep the observed-date
// meta.
func (s evidenceSnapshot) classifiedMeta(window historyWindow, classes []dayClass, partialReasons []string, anyRows bool, extra ...string) HistoryMeta {
	if s.canceled() {
		return HistoryMeta{}
	}
	if s.mode == ModeLive {
		return s.historyMeta(window, window.dates(), len(partialReasons) > 0, append(extra, partialReasons...)...)
	}
	missing := []string{}
	considered := anyRows
	for _, class := range classes {
		switch {
		case class.evidence == dayUnknown:
			missing = append(missing, class.date)
			considered = true
		case class.known() || class.evidence == dayInProgress || class.evidence == dayPreLedger && class.hasEvidence:
			considered = true
		}
	}
	status := APIDataEmpty
	message := "這段期間沒有可用資料"
	if considered {
		status = APIDataComplete
		message = "資料完整"
		if len(missing) > 0 || len(partialReasons) > 0 || !s.runtimeChainValid || !s.fold.trusted() || !s.operationAvailable {
			status = APIDataPartial
			message = "部分資料不完整；統計只使用已驗證紀錄"
		}
	}
	unknown := append(append([]string{}, extra...), partialReasons...)
	if len(missing) > 0 {
		unknown = append(unknown, "history.missing_dates")
	}
	if !s.fold.trusted() {
		unknown = append(unknown, "portfolio.ledger_integrity")
	}
	return s.metaOf(window, status, message, missing, unknown)
}

func (r *Reader) resolveHistoryWindow(snapshot evidenceSnapshot, request HistoryRequest) (historyWindow, error) {
	rangeValue := HistoryRange(strings.ToLower(strings.TrimSpace(string(request.Range))))
	if rangeValue == "" {
		rangeValue = HistoryRangeAll
	}
	switch rangeValue {
	case "1w":
		rangeValue = HistoryRange7D
	case "1month":
		rangeValue = HistoryRange1M
	case "3month":
		rangeValue = HistoryRange3M
	}
	if rangeValue == HistoryRangeAll {
		dates := snapshot.observedDates()
		if len(dates) == 0 {
			return historyWindow{rangeValue: rangeValue, empty: true}, nil
		}
		return historyWindow{rangeValue: rangeValue, from: dates[0], to: dates[len(dates)-1]}, nil
	}
	if rangeValue == HistoryRangeCustom {
		from, err := parseHistoryDate(request.From)
		if err != nil {
			return historyWindow{}, fmt.Errorf("%w: from", ErrInvalidHistoryRequest)
		}
		to, err := parseHistoryDate(request.To)
		if err != nil || from.After(to) {
			return historyWindow{}, fmt.Errorf("%w: to", ErrInvalidHistoryRequest)
		}
		return historyWindow{rangeValue: rangeValue, from: from.Format(time.DateOnly), to: to.Format(time.DateOnly)}, nil
	}
	// A named range ends on the current cycle trading day.
	if snapshot.currentDay == "" {
		return historyWindow{}, fmt.Errorf("%w: clock", ErrInvalidHistoryRequest)
	}
	to, err := parseHistoryDate(snapshot.currentDay)
	if err != nil {
		return historyWindow{}, fmt.Errorf("%w: clock", ErrInvalidHistoryRequest)
	}
	from := to
	switch rangeValue {
	case HistoryRangeToday:
	case HistoryRange7D:
		from = from.AddDate(0, 0, -6)
	case HistoryRange1M:
		from = from.AddDate(0, -1, 0).AddDate(0, 0, 1)
	case HistoryRange3M:
		from = from.AddDate(0, -3, 0).AddDate(0, 0, 1)
	case HistoryRangeYTD:
		from = time.Date(to.Year(), time.January, 1, 0, 0, 0, 0, taipei)
	default:
		return historyWindow{}, fmt.Errorf("%w: range", ErrInvalidHistoryRequest)
	}
	return historyWindow{rangeValue: rangeValue, from: from.Format(time.DateOnly), to: to.Format(time.DateOnly), calendarUnavailable: snapshot.calendarUnavailable}, nil
}

func (w historyWindow) dates() []string {
	if w.empty || w.from == "" || w.to == "" {
		return []string{}
	}
	from, err := parseHistoryDate(w.from)
	if err != nil {
		return []string{}
	}
	to, err := parseHistoryDate(w.to)
	if err != nil || from.After(to) {
		return []string{}
	}
	result := make([]string, 0)
	for current := from; !current.After(to); current = current.AddDate(0, 0, 1) {
		if len(result) >= maxHistoryDates {
			break
		}
		result = append(result, current.Format(time.DateOnly))
	}
	return result
}

func parseHistoryDate(value string) (time.Time, error) {
	value = strings.TrimSpace(value)
	parsed, err := time.ParseInLocation(time.DateOnly, value, taipei)
	if err != nil || parsed.Format(time.DateOnly) != value {
		return time.Time{}, ErrInvalidHistoryRequest
	}
	return parsed, nil
}

// historicalTrades lists every trade row once per request: the audited round
// trips, the Portfolio round trips and open lots (round_trips.go), and the
// agent observations of cycles without Portfolio ledger rows.
func (s evidenceSnapshot) historicalTrades() []HistoricalTrade {
	if s.canceled() {
		return nil
	}
	if s.cache != nil && s.cache.tradesReady {
		return s.cache.trades
	}
	identities := s.strategyIdentities()
	result := make([]HistoricalTrade, 0)
	auditIDs := map[string]bool{}
	for _, cycle := range s.audits.cycles {
		trade, ok := historicalAuditTrade(cycle, identities[cycle.cycleID])
		if !ok {
			continue
		}
		result = append(result, trade)
		auditIDs[cycle.cycleID] = true
	}
	view := s.ledgerView()
	result = append(result, view.closed...)
	result = append(result, view.open...)
	result = append(result, s.historicalAgentTrades(identities, auditIDs)...)
	sortHistoricalTrades(result)
	if s.cache != nil && !s.canceled() {
		s.cache.trades, s.cache.tradesReady = result, true
	}
	return result
}

func historicalAuditTrade(cycle *auditCycle, identity strategyIdentity) (HistoricalTrade, bool) {
	if cycle == nil {
		return HistoricalTrade{}, false
	}
	var entry, exit *paperbroker.TMFAuditEvent
	for index := range cycle.events {
		event := &cycle.events[index]
		if event.Kind() == paperbroker.TMFAuditFilled && entry == nil {
			entry = event
			continue
		}
		if entry != nil && (event.Kind() == paperbroker.TMFAuditStopFilled || event.Kind() == paperbroker.TMFAuditForceFlat) && auditHadPositionBefore(cycle.events, event.Sequence()) {
			exit = event
		}
	}
	if entry == nil {
		return HistoricalTrade{}, false
	}
	tradeDate := entry.TradingDate()
	if exit != nil && exit.TradingDate() != "" {
		tradeDate = exit.TradingDate()
	}
	product := "TMF"
	trade := HistoricalTrade{ID: entry.CycleID() + ":roundtrip", TradingDate: tradeDate, CycleID: entry.CycleID(), StrategyID: identity.id, StrategyVersion: identity.version, Product: &product, Completeness: HistoryRecordPartial, Verified: false, Source: "runtime_evidence", UnknownFields: []string{}, Lifecycle: lifecycleObservation}
	if entryDate := entry.TradingDate(); entryDate != "" {
		trade.EntryTradingDate = stringPtr(entryDate)
	}
	if exit == nil && cycle.position != 0 {
		trade.Lifecycle = lifecycleOpen
	}
	trade.EntryAt = timePtr(entry.EventAt())
	entryPrice := entry.FillPriceTWD()
	trade.EntryPriceTWD = &entryPrice
	quantity := entry.Quantity()
	if quantity > 0 {
		trade.Quantity = &quantity
	}
	side := string(entry.Side())
	if side != "" {
		trade.Side = &side
		direction := sideDirection(side)
		trade.Direction = &direction
	}
	if exit != nil {
		trade.Completeness = HistoryRecordComplete
		trade.Verified = true
		trade.Lifecycle = lifecycleClosed
		basis, reason := feeBasisRecorded, string(exit.Kind())
		trade.FeeBasis, trade.ExitReason = &basis, &reason
		if exitDate := exit.TradingDate(); exitDate != "" {
			trade.ExitTradingDate = stringPtr(exitDate)
		}
		trade.ExitAt = timePtr(exit.EventAt())
		exitPrice := exit.FillPriceTWD()
		trade.ExitPriceTWD = &exitPrice
		realized := cycle.realized
		fees := cycle.fees
		trade.RealizedPNLTWD = &realized
		trade.FeeTWD = &fees
		trade.NetPNLTWD = float64Ptr(realized - fees)
		result := tradeResult(realized - fees)
		trade.Result = &result
	}
	if trade.StrategyID == nil {
		trade.UnknownFields = append(trade.UnknownFields, "strategy_id")
	}
	if trade.StrategyVersion == nil {
		trade.UnknownFields = append(trade.UnknownFields, "strategy_version")
	}
	trade.UnknownFields = append(trade.UnknownFields, "contract")
	if trade.ExitAt == nil {
		trade.UnknownFields = append(trade.UnknownFields, "exit_at", "exit_price_twd", "realized_pnl_twd", "fee_twd", "result")
	}
	trade.UnknownFields = uniqueStrings(trade.UnknownFields)
	return trade, true
}

// historicalAgentTrades are the agent observations of cycles without
// Portfolio ledger rows (a Portfolio lot is its round trip). A cycle is dated
// by its Portfolio cycle id, then by its agent day result; otherwise it is
// undated.
func (s evidenceSnapshot) historicalAgentTrades(identities map[string]strategyIdentity, auditIDs map[string]bool) []HistoricalTrade {
	byCycle := map[string][]TradeView{}
	dateSet := s.observedDates()
	for _, date := range dateSet {
		if s.canceled() {
			return nil
		}
		agent := s.forDate(date).agent
		for _, trade := range agent.trades {
			if trade.CycleID != "" && !trade.portfolio && !s.source.ledgerCycle(trade.CycleID) {
				byCycle[trade.CycleID] = append(byCycle[trade.CycleID], trade)
			}
		}
	}
	result := make([]HistoricalTrade, 0, len(byCycle))
	for cycleID, observed := range byCycle {
		if auditIDs[cycleID] {
			continue
		}
		sort.SliceStable(observed, func(i, j int) bool { return observed[i].At.Before(observed[j].At) })
		var entry, exit *TradeView
		for index := range observed {
			trade := &observed[index]
			if trade.Effect == "entry" && entry == nil {
				entry = trade
			}
			if trade.Effect == "exit" {
				exit = trade
			}
		}
		if entry == nil && exit == nil {
			continue
		}
		tradeDate := portfolioCycleDate(cycleID)
		if tradeDate == "" {
			tradeDate = s.source.dayResultDate(cycleID)
		}
		trade := HistoricalTrade{ID: cycleID + ":agent", TradingDate: tradeDate, CycleID: cycleID, Completeness: HistoryRecordPartial, Verified: false, Source: "observation", Lifecycle: lifecycleObservation, UnknownFields: []string{"verified_execution_evidence", "realized_pnl_twd", "fee_twd", "result"}}
		if tradeDate == "" {
			trade.UnknownFields = append(trade.UnknownFields, "trading_date")
		}
		if entry != nil {
			trade.StrategyID = identities[cycleID].id
			trade.StrategyVersion = identities[cycleID].version
			trade.Product = entry.Product
			trade.Contract = entry.Contract
			trade.Side = entry.Side
			trade.Direction = entry.Direction
			trade.Quantity = entry.Quantity
			trade.EntryAt = timePtr(entry.At)
			trade.EntryPriceTWD = entry.PriceTWD
		} else {
			trade.StrategyID = identities[cycleID].id
			trade.StrategyVersion = identities[cycleID].version
			trade.Product = exit.Product
			trade.Contract = exit.Contract
			trade.Side = exit.Side
			trade.Direction = exit.Direction
			trade.Quantity = exit.Quantity
		}
		if exit != nil {
			trade.ExitAt = timePtr(exit.At)
			trade.ExitPriceTWD = exit.PriceTWD
		}
		if trade.StrategyID == nil {
			trade.UnknownFields = append(trade.UnknownFields, "strategy_id")
		}
		if trade.StrategyVersion == nil {
			trade.UnknownFields = append(trade.UnknownFields, "strategy_version")
		}
		if trade.Product == nil {
			trade.UnknownFields = append(trade.UnknownFields, "product")
		}
		if trade.Contract == nil {
			trade.UnknownFields = append(trade.UnknownFields, "contract")
		}
		if trade.EntryAt == nil {
			trade.UnknownFields = append(trade.UnknownFields, "entry_at")
		}
		if trade.EntryPriceTWD == nil {
			trade.UnknownFields = append(trade.UnknownFields, "entry_price_twd")
		}
		if trade.ExitAt == nil {
			trade.UnknownFields = append(trade.UnknownFields, "exit_at")
		}
		if trade.ExitPriceTWD == nil {
			trade.UnknownFields = append(trade.UnknownFields, "exit_price_twd")
		}
		trade.UnknownFields = uniqueStrings(trade.UnknownFields)
		result = append(result, trade)
	}
	return result
}

// strategyIdentities folds every Operation Log row, then every Runtime agent
// decision and agent state, in sequence order (addStrategyUse).
func (s evidenceSnapshot) strategyIdentities() map[string]strategyIdentity {
	if s.canceled() {
		return nil
	}
	return normalizeStrategyIdentities(s.source.strategyIdentities())
}

// strategyUses counts each cycle's strategy identity on its cycle trading day;
// undated counts the identities no rule dates.
func (s evidenceSnapshot) strategyUses(identities map[string]strategyIdentity, window historyWindow, request HistoryRequest) (map[string]strategyUse, int) {
	result := map[string]strategyUse{}
	undated := 0
	for cycleID, identity := range identities {
		if identity.id == nil || identity.conflict {
			continue
		}
		date := s.cycleDate(cycleID)
		if date == "" {
			undated++
			continue
		}
		if !dateInWindow(date, window) || (request.StrategyID != "" && request.StrategyID != *identity.id) {
			continue
		}
		key := strategyKey(identity.id, identity.version)
		use := result[key]
		if use.count == 0 {
			use = strategyUse{identity: identity}
		}
		use.count++
		result[key] = use
	}
	return result, undated
}

// cycleDate dates a cycle by its Portfolio cycle id, else by the latest date
// its audits, the cycles table or its Operation Log rows declare; it is
// never dated by a timestamp.
func (s evidenceSnapshot) cycleDate(cycleID string) string {
	if date := portfolioCycleDate(cycleID); date != "" {
		return date
	}
	date := ""
	for _, cycle := range s.cycles {
		if cycle.cycleID == cycleID && cycle.tradingDate > date {
			date = cycle.tradingDate
		}
	}
	for _, cycle := range s.audits.cycles {
		if cycle.cycleID == cycleID && cycle.latestDate > date {
			date = cycle.latestDate
		}
	}
	if operationDate := s.source.cycleOperationDate(cycleID); operationDate > date {
		date = operationDate
	}
	return date
}

func explicitCompleteCash(data dashboardData) bool {
	if !data.completed() {
		return false
	}
	if data.agent.dayResult != nil && data.agent.dayResult.complete && data.agent.dayResult.fillCount == 0 {
		return true
	}
	if data.agent.explicitCash && data.completed() && !data.agent.hasObservedFill {
		status, _ := data.todayStatus()
		return status != nil && (*status == StatusCash || *status == StatusCompleted)
	}
	return false
}

// knownPrefixMetrics fills the metrics of the known prefix of a window: the
// closed Portfolio trips exiting on its days and the points' cumulative net.
// partial counts the window's partial Portfolio rows (open lots).
func knownPrefixMetrics(metrics *PerformanceMetrics, points []PerformancePoint, trades []HistoricalTrade, partial int) {
	verified := len(trades)
	metrics.TotalTrades = intPtr(verified)
	metrics.VerifiedTrades = intPtr(verified)
	metrics.PartialRecords = intPtr(partial)
	wins, losses, flats := 0, 0, 0
	realized, fees := 0.0, 0.0
	grossWins, grossLosses, winSum, lossSum := 0.0, 0.0, 0.0, 0.0
	for _, trade := range trades {
		realized += *trade.RealizedPNLTWD
		fees += *trade.FeeTWD
		value, _ := netTradePNL(trade)
		switch {
		case value > 0:
			wins++
			grossWins += value
			winSum += value
		case value < 0:
			losses++
			grossLosses += -value
			lossSum += value
		default:
			flats++
		}
	}
	metrics.WinningTrades = intPtr(wins)
	metrics.LosingTrades = intPtr(losses)
	metrics.FlatTrades = intPtr(flats)
	net := realized - fees
	metrics.RealizedPNLTWD = float64Ptr(realized)
	metrics.FeesTWD = float64Ptr(fees)
	metrics.NetRealizedPNLTWD = float64Ptr(net)
	metrics.CumulativeRealizedPNLTWD = float64Ptr(realized)
	metrics.CumulativeFeesTWD = float64Ptr(fees)
	metrics.CumulativeNetRealizedPNLTWD = float64Ptr(net)
	if verified > 0 {
		metrics.WinRate = float64Ptr(float64(wins) / float64(verified))
		if grossLosses > 0 {
			metrics.ProfitFactor = float64Ptr(grossWins / grossLosses)
		}
		if wins > 0 {
			metrics.AverageWinTWD = float64Ptr(winSum / float64(wins))
		}
		if losses > 0 {
			metrics.AverageLossTWD = float64Ptr(lossSum / float64(losses))
		}
	}
	if len(points) > 0 {
		metrics.RealizedDrawdownTWD, metrics.MaxRealizedDrawdownTWD = realizedDrawdownFromPoints(points)
	}
}

func netTradePNL(trade HistoricalTrade) (float64, bool) {
	if trade.RealizedPNLTWD == nil || trade.FeeTWD == nil {
		return 0, false
	}
	return *trade.RealizedPNLTWD - *trade.FeeTWD, true
}

func realizedDrawdownFromPoints(points []PerformancePoint) (*float64, *float64) {
	highWater := 0.0
	current := 0.0
	maxDD := 0.0
	known := false
	for _, point := range points {
		if point.CumulativeNetRealizedPNLTWD == nil {
			continue
		}
		known = true
		current = *point.CumulativeNetRealizedPNLTWD
		if current > highWater {
			highWater = current
		}
		if dd := highWater - current; dd > maxDD {
			maxDD = dd
		}
	}
	if !known {
		return nil, nil
	}
	return float64Ptr(highWater - current), float64Ptr(maxDD)
}

func strategyTrend(byDate map[string][]HistoricalTrade) []StrategyPoint {
	dates := make([]string, 0, len(byDate))
	for date := range byDate {
		dates = append(dates, date)
	}
	sort.Strings(dates)
	result := make([]StrategyPoint, 0, len(dates))
	for _, date := range dates {
		trades := byDate[date]
		verified := 0
		realized := 0.0
		for _, trade := range trades {
			if trade.Completeness != HistoryRecordComplete {
				continue
			}
			verified++
			if trade.RealizedPNLTWD != nil {
				realized += *trade.RealizedPNLTWD
			}
		}
		point := StrategyPoint{TradingDate: date, VerifiedTrades: intPtr(verified)}
		if verified > 0 {
			point.RealizedPNLTWD = float64Ptr(realized)
		}
		result = append(result, point)
	}
	return result
}

func maxRealizedDrawdown(byDate map[string][]HistoricalTrade) *float64 {
	dates := make([]string, 0, len(byDate))
	for date := range byDate {
		dates = append(dates, date)
	}
	sort.Strings(dates)
	highWater, cumulative, maxDD := 0.0, 0.0, 0.0
	known := false
	for _, date := range dates {
		for _, trade := range byDate[date] {
			if trade.Completeness != HistoryRecordComplete || trade.RealizedPNLTWD == nil {
				continue
			}
			known = true
			cumulative += *trade.RealizedPNLTWD
			if cumulative > highWater {
				highWater = cumulative
			}
			if dd := highWater - cumulative; dd > maxDD {
				maxDD = dd
			}
		}
	}
	if !known {
		return nil
	}
	return float64Ptr(maxDD)
}

func filterHistoricalTradesInWindow(rows []HistoricalTrade, window historyWindow, request HistoryRequest) []HistoricalTrade {
	result := make([]HistoricalTrade, 0)
	for _, row := range rows {
		if historicalTradeInWindow(row, window) && historicalTradeMatches(row, request) {
			result = append(result, row)
		}
	}
	sortHistoricalTrades(result)
	return result
}

func historicalTradeMatches(row HistoricalTrade, request HistoryRequest) bool {
	if request.StrategyID != "" && (row.StrategyID == nil || *row.StrategyID != request.StrategyID) {
		return false
	}
	if request.Product != "" && (row.Product == nil || !strings.EqualFold(*row.Product, request.Product)) {
		return false
	}
	if request.Side != "" && (row.Side == nil || !strings.EqualFold(normalizeSide(*row.Side), normalizeSide(request.Side))) {
		return false
	}
	return true
}

func historyPagination(request HistoryRequest, total int) (int, int) {
	limit := request.Limit
	if limit <= 0 {
		limit = 100
	}
	if limit > 500 {
		limit = 500
	}
	offset := request.Offset
	if offset < 0 {
		offset = 0
	}
	if offset > total {
		offset = total
	}
	end := offset + limit
	if end > total {
		end = total
	}
	return offset, end
}

func countTradeCompleteness(rows []HistoricalTrade) (int, int) {
	verified, partial := 0, 0
	for _, row := range rows {
		if row.Completeness == HistoryRecordComplete {
			verified++
		} else {
			partial++
		}
	}
	return verified, partial
}

func historicalTradeAt(trade HistoricalTrade) time.Time {
	if trade.ExitAt != nil {
		return *trade.ExitAt
	}
	if trade.EntryAt != nil {
		return *trade.EntryAt
	}
	if trade.EntryRecordedAt != nil {
		return *trade.EntryRecordedAt
	}
	return time.Time{}
}

func dateInWindow(date string, window historyWindow) bool {
	if date == "" || window.empty {
		return false
	}
	return date >= window.from && date <= window.to
}

func strategyKey(id, version *string) string {
	if id == nil {
		return ""
	}
	if version == nil {
		return *id + "\x00"
	}
	return *id + "\x00" + *version
}

func tradeResult(value float64) string {
	switch {
	case value > 0:
		return "win"
	case value < 0:
		return "loss"
	default:
		return "flat"
	}
}

func humanOperationStatus(status string) string {
	switch strings.ToLower(status) {
	case "succeeded", "success", "completed":
		return "已完成"
	case "failed", "error":
		return "執行失敗"
	case "skipped":
		return "已略過"
	case "started", "running":
		return "進行中"
	default:
		return "狀態未知"
	}
}

func operationEventDate(event operationEvent) string {
	if event.tradingDate != "" {
		return event.tradingDate
	}
	if event.at.IsZero() {
		return ""
	}
	return event.at.In(taipei).Format(time.DateOnly)
}

func runtimeEventDates(event runtimeEvent) []string {
	if event.projection != nil {
		return event.projection.historyDates
	}
	dates := []string{}
	switch event.eventType {
	case "tmf.audit":
		var payload tmfAuditPayload
		if json.Unmarshal([]byte(event.payload), &payload) == nil {
			if audit, err := paperbroker.ParseTMFAuditRecord(payload.Record); err == nil && audit.TradingDate() != "" {
				return []string{audit.TradingDate()}
			}
		}
	case "paper.agent_session.day_result":
		var payload struct {
			Result struct {
				TradingDate string `json:"trading_date"`
			} `json:"result"`
		}
		if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.Result.TradingDate != "" {
			return []string{payload.Result.TradingDate}
		}
	case "paper.agent_session.state":
		if observation, ok := brokerProfitLossFromEvent(event); ok {
			return []string{observation.tradingDate}
		}
	case dailyDecisionAcceptedEvent, dailyRegimeAuditEvent, "paper.daily_selection.requested":
		if observed := dailySelectionEventDate(event); observed != "" {
			return []string{observed}
		}
	case "paper.portfolio_ledger":
		if value := portfolioCycleDate(event.cycleID); value != "" {
			return []string{value}
		}
	}
	if !event.createdAt.IsZero() {
		dates = append(dates, event.createdAt.In(taipei).Format(time.DateOnly))
	}
	return dates
}

func addHistoryDate(seen map[string]bool, date string) {
	if _, err := parseHistoryDate(date); err == nil {
		seen[date] = true
	}
}

func valueOrEmpty(value *string) string {
	if value == nil {
		return ""
	}
	return *value
}

func intPtr(value int) *int { return &value }
