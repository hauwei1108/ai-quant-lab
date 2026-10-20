package dashboard

import (
	"context"
	"encoding/json"
	"sort"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// The reference projection is the per-date algorithm the Dashboard used before
// the acquisition-wide Evidence index and the single-pass Portfolio ledger fold:
// verbatim copies of forDate (without its cache), projectDay, extractAgentData
// and collectPortfolio. It decodes every ledger event once per requested date. It
// exists only so the equivalence tests can prove the faster projection returns
// identical views; production code must not call it.

func referenceForDate(s evidenceSnapshot, date string) dashboardData {
	if s.canceled() {
		return dashboardData{}
	}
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
	operations := make([]operationEvent, 0)
	for _, event := range s.operationEvents {
		if operationEventDate(event) == date {
			operations = append(operations, event)
		}
	}
	data := dashboardData{mode: s.mode, tradingDate: date, runtimeEvents: s.runtimeEvents, runtimeChainValid: s.runtimeChainValid, warnings: append([]string(nil), s.warnings...), cycles: cycles, schedules: schedules, openAlerts: s.openAlerts, audits: s.audits, operationEvents: operations, operationAvailable: s.operationAvailable}
	ctx := s.ctx
	if ctx == nil {
		ctx = context.Background()
	}
	data.agent = referenceExtractAgentData(ctx, s.runtimeEvents, operations, date)
	if s.canceled() {
		return dashboardData{}
	}
	data.selection = dailySelection(ctx, s.runtimeEvents, date, s.repositoryRoot)
	data.decision = data.agent.decision
	data.position = data.choosePosition()
	return data
}

func referenceProjectDay(s evidenceSnapshot, date string, rows []HistoricalTrade) historyDayProjection {
	data := s.forDate(date)
	verified, partial := countTradeCompleteness(rows)
	projection := historyDayProjection{date: date, status: HistoryDataEmpty, message: "這段期間沒有可用資料", trades: rows}
	if !s.hasObservedDate(date) {
		return projection
	}
	projection.status = HistoryDataComplete
	projection.message = "資料完整"
	if partial > 0 || !s.runtimeChainValid || !s.operationAvailable {
		projection.status = HistoryDataPartial
		projection.message = "部分資料不完整；統計只使用已驗證紀錄"
	}
	if verified > 0 {
		var realized, fees float64
		for _, trade := range rows {
			if trade.Completeness != HistoryRecordComplete {
				continue
			}
			if trade.RealizedPNLTWD != nil {
				realized += *trade.RealizedPNLTWD
			}
			if trade.FeeTWD != nil {
				fees += *trade.FeeTWD
			}
		}
		projection.realized = float64Ptr(realized)
		projection.fees = float64Ptr(fees)
		projection.net = float64Ptr(realized - fees)
	} else if pnl := data.pnl(); pnl.todayRealized != nil && pnl.todayFees != nil {
		projection.realized = float64Ptr(*pnl.todayRealized)
		projection.fees = float64Ptr(*pnl.todayFees)
		projection.net = float64Ptr(*pnl.todayRealized - *pnl.todayFees)
		if pnl.evidenceStatus == "partial" {
			projection.status = HistoryDataPartial
			projection.message = pnl.evidenceMessage
		}
	} else if partial == 0 {
		projection.status = HistoryDataPartial
		projection.message = "有執行紀錄，但目前沒有足夠的損益證據"
	}
	if projection.status != HistoryDataEmpty {
		projection.verified = intPtr(verified)
		projection.partial = intPtr(partial)
	}
	return projection
}

func referenceExtractAgentData(ctx context.Context, events []runtimeEvent, operations []operationEvent, date string) agentData {
	data := agentData{entrySide: map[string]string{}, exitSide: map[string]string{}, quantity: map[string]int{}, entryOrder: map[string]string{}, exitOrder: map[string]string{}, contract: map[string]string{}}
	agentEvents := []agentEvent{}
	for _, event := range operations {
		if ctx.Err() != nil {
			return data
		}
		agentEvents = append(agentEvents, agentEvent{id: event.eventID, cycleID: event.cycleID, stage: event.stage, status: event.status, at: event.at, source: "operation_log", details: event.details, sequence: event.sequence})
	}
	for _, event := range events {
		if ctx.Err() != nil {
			return data
		}
		if !runtimeEventBelongsToDate(event, date) {
			continue
		}
		switch event.eventType {
		case "paper.agent_session.state":
			var payload struct {
				SchemaVersion int            `json:"agent_paper_state_schema_version"`
				State         string         `json:"state"`
				Details       map[string]any `json:"details"`
			}
			if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.SchemaVersion == 1 {
				agentEvents = append(agentEvents, agentEvent{id: event.eventID, cycleID: event.cycleID, state: payload.State, at: event.createdAt, source: "runtime_evidence", details: payload.Details, sequence: event.sequence})
			}
		case "paper.agent_session.day_result":
			var payload struct {
				SchemaVersion int `json:"agent_paper_day_result_schema_version"`
				Result        struct {
					TradingDate       string `json:"trading_date"`
					IntradayRechecked bool   `json:"intraday_rechecked"`
					EndOfDayFlat      bool   `json:"end_of_day_flat"`
					Reconciled        bool   `json:"reconciled"`
					FillCount         int    `json:"fill_count"`
				} `json:"result"`
			}
			if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.SchemaVersion == 1 && payload.Result.TradingDate == date {
				data.dayResult = &dayResultEvidence{fillCount: payload.Result.FillCount, complete: payload.Result.IntradayRechecked && payload.Result.EndOfDayFlat && payload.Result.Reconciled}
				data.completed = data.dayResult.complete
			}
		case "paper.agent_decision":
			var payload struct {
				SchemaVersion int `json:"agent_decision_schema_version"`
				Decision      struct {
					Decision        string `json:"decision"`
					StrategyID      string `json:"strategy_id"`
					StrategyVersion string `json:"strategy_version"`
				} `json:"decision"`
			}
			if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.SchemaVersion == 1 {
				agentEvents = append(agentEvents, agentEvent{id: event.eventID, cycleID: event.cycleID, stage: "agent.decision", state: payload.Decision.Decision, at: event.createdAt, source: "runtime_evidence", sequence: event.sequence})
			}
		case "paper.cycle":
			var payload persistedPaperCyclePayload
			if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.SchemaVersion == 1 && payload.Runtime.Cycle.State == "completed" {
				data.completed = true
			}
		}
	}
	sort.SliceStable(agentEvents, func(i, j int) bool {
		if agentEvents[i].at.Equal(agentEvents[j].at) {
			return agentEvents[i].sequence < agentEvents[j].sequence
		}
		return agentEvents[i].at.Before(agentEvents[j].at)
	})
	for _, event := range agentEvents {
		data.collectIntent(event)
	}
	for _, event := range agentEvents {
		data.collectObservation(event)
	}
	data.referenceCollectPortfolio(ctx, events, date)
	return data
}

func (d *agentData) referenceCollectPortfolio(ctx context.Context, events []runtimeEvent, requestedDate string) {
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
