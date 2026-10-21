package dashboard

// Performance is counted per exchange trading day of the cycle. Each day is
// classified by the first rule that matches (Owner decision
// workspace/decisions/2026-10-20-dashboard-performance-day-rules.md):
//
//  1. future: after the current cycle day.
//  2. unknown: Live (no 200k model ledger), or no trusted revision 1.
//  3. pre_ledger: before trusted revision 1's cycle day. These days are not
//     performance and never make later days unknown.
//  4. unknown: a weekday of a year without a calendar.
//  5. unknown: on or after the ledger trust cutoff's cycle day.
//  6. unknown: a day whose exit attribution conflicts.
//  7. closed: a trusted end-of-day marker for the day.
//  8. in_progress: the current cycle day before its finalize deadline.
//  9. idle_flat (no rows, net 0) or proven_without_marker (rows, net of its
//     trips), only when all four Owner conditions hold: the book at the end
//     of the day's last trusted row (or, without rows, just before the first
//     trusted row of a later cycle) has no day-lane lot and no pending order;
//     a later cycle has trusted rows; the finalize deadline has passed; and
//     no other program traded that day.
//  10. unknown: the first three conditions hold but another program traded
//     that day (non_portfolio_trading_evidence); anything else
//     (day_not_closed).

type dayEvidence string

const (
	dayClosed              dayEvidence = "closed"
	dayIdleFlat            dayEvidence = "idle_flat"
	dayProvenWithoutMarker dayEvidence = "proven_without_marker"
	dayInProgress          dayEvidence = "in_progress"
	dayUnknown             dayEvidence = "unknown"
	dayPreLedger           dayEvidence = "pre_ledger"
	dayFuture              dayEvidence = "future"
)

const (
	reasonModeHasNoLedger     = "mode_has_no_portfolio_ledger"
	reasonLedgerUnavailable   = "portfolio_ledger_unavailable"
	reasonLedgerUntrusted     = "ledger_untrusted"
	reasonExitConflict        = "exit_attribution_conflict"
	reasonDayNotClosed        = "day_not_closed"
	reasonNonPortfolioTrading = "non_portfolio_trading_evidence"
	reasonCalendarUnavailable = "calendar_unavailable"
)

// dayClass is one trading day's classification. hasEvidence is set for a
// pre-ledger day with observed evidence or a trade row.
type dayClass struct {
	date        string
	evidence    dayEvidence
	reason      string
	hasEvidence bool
}

// known reports a day whose Portfolio net is proven.
func (c dayClass) known() bool {
	return c.evidence == dayClosed || c.evidence == dayIdleFlat || c.evidence == dayProvenWithoutMarker
}

func (s evidenceSnapshot) classifyDays(days []calendarDay) []dayClass {
	classes := make([]dayClass, 0, len(days))
	for _, day := range days {
		classes = append(classes, s.classifyDay(day))
	}
	return classes
}

func (s evidenceSnapshot) classifyDay(day calendarDay) dayClass {
	date := day.date
	class := dayClass{date: date}
	unknown := func(reason string) dayClass {
		class.evidence, class.reason = dayUnknown, reason
		return class
	}
	if s.currentDay != "" && date > s.currentDay {
		class.evidence = dayFuture
		return class
	}
	fold := s.fold
	if s.mode == ModeLive {
		return unknown(reasonModeHasNoLedger)
	}
	if fold == nil || fold.rev1 == nil {
		if fold == nil || fold.cut == nil {
			return unknown(reasonLedgerUnavailable)
		}
		return unknown(reasonLedgerUntrusted)
	}
	if date < fold.rev1.cycleDay {
		class.evidence = dayPreLedger
		class.hasEvidence = s.hasObservedDate(date) || s.hasTradeOn(date)
		return class
	}
	if day.calendarUnavailable {
		return unknown(reasonCalendarUnavailable)
	}
	if fold.untrustedOn(date) {
		return unknown(reasonLedgerUntrusted)
	}
	if s.ledgerView().conflictDays[date] {
		return unknown(reasonExitConflict)
	}
	if _, found := fold.markers[date]; found {
		class.evidence = dayClosed
		return class
	}
	deadline, err := s.calendars.finalizeDeadline(date)
	if err != nil {
		return unknown(reasonCalendarUnavailable)
	}
	if date == s.currentDay && s.now.Before(deadline) {
		class.evidence = dayInProgress
		return class
	}
	// Owner condition 4 is checked last: it may load the day's evidence.
	if !s.provenFlat(date) || fold.maxCycleDay <= date || s.now.Before(deadline) {
		return unknown(reasonDayNotClosed)
	}
	if s.nonPortfolioEvidence(date) {
		return unknown(reasonNonPortfolioTrading)
	}
	if fold.days[date] == nil {
		class.evidence = dayIdleFlat
	} else {
		class.evidence = dayProvenWithoutMarker
	}
	return class
}

// provenFlat is Owner condition (i): the book had no day-lane lot and no
// pending order at the end of the day's last trusted row; for a day without
// rows, just before the first trusted row (in sequence order) whose cycle day
// is later.
func (s evidenceSnapshot) provenFlat(date string) bool {
	fold := s.fold
	if day := fold.days[date]; day != nil {
		return !day.endDayLot && !day.endPending
	}
	var first *ledgerDay
	for cycleDay, day := range fold.days {
		if cycleDay > date && (first == nil || day.firstSeq < first.firstSeq) {
			first = day
		}
	}
	return first != nil && !first.beforeFirstDayLot && !first.beforeFirstPending
}

// hasTradeOn reports a trade row dated date.
func (s evidenceSnapshot) hasTradeOn(date string) bool {
	for _, trade := range s.historicalTrades() {
		if trade.TradingDate == date {
			return true
		}
	}
	return false
}

// pointDataStatus maps a day's class to its performance point status. A
// proven day after the first unknown day keeps its own net but not the
// cumulative, so it is partial.
func pointDataStatus(class dayClass, cascading bool) APIDataStatus {
	switch class.evidence {
	case dayClosed, dayIdleFlat, dayProvenWithoutMarker:
		if cascading {
			return APIDataPartial
		}
		return APIDataComplete
	case dayInProgress:
		return APIDataPartial
	case dayUnknown:
		if class.reason == reasonModeHasNoLedger {
			return APIDataUnavailable
		}
		return APIDataUnknown
	case dayPreLedger:
		if class.hasEvidence {
			return APIDataUnavailable
		}
		return APIDataEmpty
	}
	return APIDataEmpty
}

// dayMessage is the human message of a day's class.
func dayMessage(class dayClass) string {
	switch class.evidence {
	case dayClosed:
		return "交易日已收盤結算"
	case dayIdleFlat:
		// Owner condition 1 checks only the day lane: a multi-day lot may be
		// held through the day.
		return "帳本證明當日沒有交易，也沒有日內部位或待處理委託"
	case dayProvenWithoutMarker:
		return "缺收盤結算標記，但帳本證明當日收盤時沒有日內部位或待處理委託"
	case dayInProgress:
		return "交易日進行中"
	case dayPreLedger:
		return "模型帳戶開始記帳前的日子，不列入績效"
	case dayFuture:
		return "尚未到這個交易日"
	}
	switch class.reason {
	case reasonModeHasNoLedger:
		return "Live 沒有模型帳戶績效"
	case reasonLedgerUnavailable:
		return "沒有可用的模型帳戶帳本"
	case reasonLedgerUntrusted:
		return "帳本完整性未通過驗證，無法確認當日損益"
	case reasonExitConflict:
		return "平倉的交易日歸屬互相矛盾，無法確認當日損益"
	case reasonCalendarUnavailable:
		return "缺少交易日曆，無法確認當日損益"
	case reasonNonPortfolioTrading:
		return "當日有模型帳本以外的 Paper 交易證據，無法確認當日損益"
	}
	return "交易日尚未結算，無法確認當日損益"
}
