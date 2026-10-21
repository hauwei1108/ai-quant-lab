package dashboard

import (
	"sort"
	"strings"
	"time"
)

func (d dashboardData) tradingSession(pnl PNLResponse) TradingSessionView {
	position := d.positionView()
	orders := d.sessionOrders()
	points := d.sessionPriceSeries()
	eodAt, maximumContracts, maximumLoss := d.sessionSchedule()
	holdingSince := sessionHoldingSince(orders)
	risk := d.sessionRisk(eodAt, maximumContracts, maximumLoss)
	state := d.sessionState(orders, risk)
	next := sessionNextAction(state, eodAt)
	unknown := positionUnknownFields(d.position)
	if state == nil {
		unknown = append(unknown, "session.state")
	}
	if d.decision == nil || d.decision.StrategyID == "" {
		unknown = append(unknown, "session.strategy")
	}
	if eodAt == nil {
		unknown = append(unknown, "session.eod_flat_at")
	}
	if len(points) == 0 {
		unknown = append(unknown, "session.price_series")
	}
	var strategy *SessionStrategyView
	if d.decision != nil && d.decision.StrategyID != "" {
		strategy = &SessionStrategyView{ID: d.decision.StrategyID, Version: d.decision.StrategyVersion, Action: d.decision.Action, Side: d.decision.Side, Reason: d.decision.Rationale}
	}
	var distance *float64
	if position.CurrentPriceTWD != nil && position.StopPriceTWD != nil {
		value := *position.CurrentPriceTWD - *position.StopPriceTWD
		if value < 0 {
			value = -value
		}
		distance = &value
	}
	return TradingSessionView{
		State: state, Strategy: strategy, Position: position,
		TodayRealizedPNLTWD: pnl.TodayRealizedPNLTWD, TodayFeesTWD: pnl.TodayFeesTWD,
		HoldingSince: holdingSince, EODFlatAt: eodAt, NextExpectedAction: next,
		DistanceToStopPoints: distance, Risk: risk, Orders: orders,
		PriceSeries: points, Timeline: d.timeline(), UnknownFields: uniqueStrings(unknown),
	}
}

func (d dashboardData) sessionSchedule() (*time.Time, *int, *float64) {
	var at *time.Time
	var maximumContracts *int
	var maximumLoss *float64
	for _, event := range d.detail.operations {
		if event.stage != "runtime.session_schedule" || event.status != "succeeded" {
			continue
		}
		if value := stringValue(event.details, "eod_flat_at"); value != "" {
			if parsed, err := time.Parse(time.RFC3339Nano, value); err == nil {
				at = timePtr(parsed)
			}
		}
		if value, ok := intValueOK(event.details, "maximum_contracts"); ok {
			maximumContracts = intPtr(value)
		}
		if value, ok := floatValueOK(event.details, "maximum_planned_loss_twd"); ok {
			maximumLoss = float64Ptr(value)
		}
	}
	return at, maximumContracts, maximumLoss
}

func (d dashboardData) sessionOrders() []SessionOrderView {
	byID := map[string]*SessionOrderView{}
	for _, event := range d.detail.operations {
		id := stringValue(event.details, "client_order_id")
		if id == "" {
			continue
		}
		order := byID[id]
		if order == nil {
			order = &SessionOrderView{ClientOrderID: id, Status: "observed"}
			byID[id] = order
		}
		switch event.stage {
		case "order.intent", "order.exit_intent":
			order.Effect = "entry"
			if event.stage == "order.exit_intent" {
				order.Effect = "exit"
			}
			if side := stringValue(event.details, "side"); side != "" {
				value := normalizeSide(side)
				order.Side = &value
			}
			if quantity, ok := intValueOK(event.details, "quantity"); ok {
				order.Quantity = intPtr(quantity)
			}
			if priceType := stringValue(event.details, "price_type"); priceType != "" {
				order.PriceType = stringPtr(priceType)
			}
			if price, ok := floatValueOK(event.details, "limit_price_twd"); ok {
				order.LimitPriceTWD = float64Ptr(price)
			}
			if reason := stringValue(event.details, "reason"); reason != "" {
				order.ExitReason = stringPtr(reason)
			}
			order.SubmittedAt = timePtr(event.at)
			order.Status = "intent_recorded"
		case "broker.submit", "broker.exit_submit", "broker.order_state", "entry.result", "broker.exit_reconcile":
			if strings.HasPrefix(event.stage, "broker.exit_") {
				order.Effect = "exit"
			} else if event.stage == "entry.result" {
				order.Effect = "entry"
			}
			if state := stringValue(event.details, "state"); state != "" {
				order.Status = state
			} else if event.status == "failed" {
				order.Status = "failed"
			}
			if event.stage == "entry.result" || event.stage == "broker.exit_reconcile" {
				order.ConfirmedAt = timePtr(event.at)
			}
			if price := observedFillPrice(event.details, order.Effect); price != nil {
				order.FillPriceTWD = price
			}
		}
	}
	result := make([]SessionOrderView, 0, len(byID))
	for _, order := range byID {
		result = append(result, *order)
	}
	sort.SliceStable(result, func(i, j int) bool {
		if result[i].SubmittedAt == nil {
			return false
		}
		if result[j].SubmittedAt == nil {
			return true
		}
		return result[i].SubmittedAt.Before(*result[j].SubmittedAt)
	})
	return result
}

func (d dashboardData) sessionPriceSeries() []SessionPricePoint {
	points := []SessionPricePoint{}
	seen := map[string]bool{}
	for _, event := range d.detail.operations {
		if event.status != "succeeded" || event.stage != "broker.position_poll" && event.stage != "broker.snapshot.entry" && event.stage != "risk.protective_stop_check" && event.stage != "entry.result" {
			continue
		}
		price, ok := floatValueOK(event.details, "mark_price_twd")
		if !ok || price <= 0 {
			continue
		}
		at := event.at
		if value := stringValue(event.details, "as_of"); value != "" {
			if parsed, err := time.Parse(time.RFC3339Nano, value); err == nil {
				at = parsed
			}
		}
		key := at.Format(time.RFC3339Nano)
		if seen[key] {
			continue
		}
		seen[key] = true
		var unrealized *float64
		if value, exists := floatValueOK(event.details, "unrealized_pnl_twd"); exists {
			unrealized = float64Ptr(value)
		}
		points = append(points, SessionPricePoint{At: at, PriceTWD: price, UnrealizedPNLTWD: unrealized})
	}
	sort.SliceStable(points, func(i, j int) bool { return points[i].At.Before(points[j].At) })
	return points
}

func (d dashboardData) sessionRisk(eodAt *time.Time, maximumContracts *int, maximumLoss *float64) SessionRiskView {
	view := SessionRiskView{Status: "unknown", PositionContracts: d.position.contractsPtr(), MaximumContracts: maximumContracts, MaximumPlannedLossTWD: maximumLoss, AsOf: d.position.asOf}
	if eodAt != nil {
		value := true
		view.EODFlatArmed = &value
	}
	if d.position.known && d.position.contracts != 0 && d.position.stopPrice != nil {
		value := true
		view.StopActive = &value
	}
	for _, event := range d.detail.operations {
		if event.stage == "broker.position_poll" {
			value := event.status == "succeeded"
			view.BrokerConnected = &value
			view.AsOf = timePtr(event.at)
		}
		if event.stage == "risk.protective_stop_check" && event.status == "succeeded" {
			value := !boolValue(event.details, "loss_exceeded")
			view.DailyLossWithinLimit = &value
			view.AsOf = timePtr(event.at)
		}
	}
	if boolPtrTrue(view.BrokerConnected) && boolPtrTrue(view.DailyLossWithinLimit) && (d.position.contracts == 0 || boolPtrTrue(view.StopActive)) && boolPtrTrue(view.EODFlatArmed) {
		view.Status = "normal"
	} else if boolPtrFalse(view.BrokerConnected) || boolPtrFalse(view.DailyLossWithinLimit) {
		view.Status = "warning"
	}
	return view
}

func (d dashboardData) sessionState(orders []SessionOrderView, risk SessionRiskView) *TradingSessionState {
	if d.completed() {
		value := SessionCompleted
		return &value
	}
	if d.executionFailure() != nil {
		value := SessionFailedClosed
		return &value
	}
	for _, schedule := range d.schedules {
		if schedule.outcome == "failed_closed" || schedule.transactionState == "unsafe_or_unknown" {
			value := SessionFailedClosed
			return &value
		}
	}
	if risk.DailyLossWithinLimit != nil && !*risk.DailyLossWithinLimit {
		value := SessionStopTriggered
		return &value
	}
	if d.position.known && d.position.contracts != 0 {
		value := SessionHolding
		return &value
	}
	if d.position.known && d.position.contracts == 0 {
		for _, cycle := range d.audits.cycles {
			trade, ok := historicalAuditTrade(cycle, strategyIdentity{})
			if ok && trade.TradingDate == d.tradingDate && trade.Verified && trade.ExitAt != nil {
				value := SessionFlat
				return &value
			}
		}
	}
	for index := len(orders) - 1; index >= 0; index-- {
		order := orders[index]
		if order.Effect == "exit" {
			if strings.EqualFold(order.Status, "filled") && d.position.known && d.position.contracts == 0 {
				value := SessionFlat
				return &value
			}
			value := SessionExitSubmitted
			return &value
		}
		if strings.EqualFold(order.Status, "filled") {
			value := SessionFilled
			return &value
		}
		value := SessionEntrySubmitted
		return &value
	}
	if d.decision != nil {
		if strings.EqualFold(d.decision.Action, "enter") {
			value := SessionWaitingForEntry
			return &value
		}
		if strings.EqualFold(d.decision.Action, "cash") || strings.EqualFold(d.decision.Action, "flatten") || strings.EqualFold(d.decision.Action, "flat") {
			value := SessionNoPosition
			return &value
		}
	}
	return nil
}

func sessionHoldingSince(orders []SessionOrderView) *time.Time {
	for _, order := range orders {
		if order.Effect == "entry" && strings.EqualFold(order.Status, "filled") && order.ConfirmedAt != nil {
			return order.ConfirmedAt
		}
	}
	return nil
}

func sessionNextAction(state *TradingSessionState, eodAt *time.Time) *string {
	if state == nil {
		return nil
	}
	value := "await_evidence"
	switch *state {
	case SessionHolding, SessionFilled:
		if eodAt == nil {
			return nil
		}
		value = "stop_or_eod_flat"
	case SessionWaitingForEntry:
		value = "await_entry_checks"
	case SessionEntrySubmitted:
		value = "await_order_confirmation"
	case SessionStopTriggered, SessionExitSubmitted:
		value = "await_flat_reconciliation"
	case SessionFlat:
		value = "await_eod_reconciliation"
	case SessionCompleted:
		value = "session_complete"
	case SessionFailedClosed:
		value = "risk_reduction_only"
	case SessionNoPosition:
		value = "await_next_scheduled_check"
	}
	return &value
}

func boolPtrTrue(value *bool) bool  { return value != nil && *value }
func boolPtrFalse(value *bool) bool { return value != nil && !*value }
