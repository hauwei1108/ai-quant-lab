package multidaypaper

import (
	"encoding/hex"
	"errors"
	"math"
	"time"
)

// FilledPosition is the strategy's own lot. Broker average price cannot replace
// this confirmed fill when two strategies share the same net contract.
type FilledPosition struct {
	Risk             Position `json:"risk"`
	OwnerTaskID      string   `json:"owner_task_id"`
	EntryCycleID     string   `json:"entry_cycle_id"`
	EntryOrderID     string   `json:"entry_order_id"`
	FillEvidenceSHA  string   `json:"fill_evidence_sha256"`
	RuleSHA          string   `json:"rule_sha256"`
	EntryPricePoints float64  `json:"entry_price_points"`
	StopPricePoints  float64  `json:"stop_price_points"`
	CostsTWD         float64  `json:"costs_twd"`
}

// Ledger is an append-only store's projection, not a second broker account.
// Cash P&L uses confirmed prices and the version's declared Paper cost model.
type Ledger struct {
	Positions              []FilledPosition     `json:"positions"`
	RealizedPNLTWD         float64              `json:"realized_pnl_twd"`
	AccountHighWaterTWD    int64                `json:"account_high_water_twd"`
	LastCountedTradingDate string               `json:"last_counted_trading_date"`
	StoppedAtByStrategy    map[string]time.Time `json:"stopped_at_by_strategy"`
	// LastVerifiedAccount and LastVerifiedAt are the most recent verified account
	// observation that was appended to the chain. They let a risk poll decide
	// whether an unchanged account needs another snapshot event. Ledgers written
	// before these fields existed decode as "never recorded".
	LastVerifiedAccount *AccountSnapshot `json:"last_verified_account,omitempty"`
	LastVerifiedAt      time.Time        `json:"last_verified_at,omitzero"`
}

// CloseConfirmation binds a broker-confirmed close to the original strategy
// lot. A late response for an earlier lot cannot close a replacement position.
type CloseConfirmation struct {
	Lane            Lane            `json:"lane"`
	PositionID      string          `json:"position_id"`
	EntryOrderID    string          `json:"entry_order_id"`
	CloseOrderID    string          `json:"close_order_id"`
	FillEvidenceSHA string          `json:"fill_evidence_sha256"`
	FilledQuantity  int             `json:"filled_quantity"`
	FilledAt        time.Time       `json:"filled_at"`
	ExitPricePoints float64         `json:"exit_price_points"`
	Reason          string          `json:"reason"`
	After           AccountSnapshot `json:"after"`
}

func (l Ledger) Book() Book {
	book := Book{}
	for _, held := range l.Positions {
		position := held.Risk
		position.HeldRegimes = append([]string(nil), held.Risk.HeldRegimes...)
		if position.Lane == DayLane {
			book.Day = &position
		} else if position.Lane == MultiDayLane {
			book.MultiDay = &position
		}
	}
	return book
}

func (l Ledger) Validate() error {
	if math.IsNaN(l.RealizedPNLTWD) || math.IsInf(l.RealizedPNLTWD, 0) || l.AccountHighWaterTWD < 0 || l.Book().Validate() != nil || len(l.Positions) != len(l.Book().Positions()) {
		return errors.New("invalid portfolio ledger")
	}
	for identity, at := range l.StoppedAtByStrategy {
		if identity == "" || at.IsZero() {
			return errors.New("invalid portfolio stop time")
		}
	}
	seen := map[string]bool{}
	orders := map[string]bool{}
	for _, held := range l.Positions {
		if seen[held.Risk.PositionID] || orders[held.EntryOrderID] || held.OwnerTaskID == "" || held.EntryCycleID == "" || held.EntryOrderID == "" || !proofSHA(held.FillEvidenceSHA) || !proofSHA(held.RuleSHA) || !positivePrice(held.EntryPricePoints) || !positivePrice(held.StopPricePoints) || !positivePrice(held.CostsTWD) || held.CostsTWD < 80 {
			return errors.New("portfolio lot lacks confirmed identity or prices")
		}
		seen[held.Risk.PositionID] = true
		orders[held.EntryOrderID] = true
		if held.Risk.Side == Long && held.StopPricePoints >= held.EntryPricePoints || held.Risk.Side == Short && held.StopPricePoints <= held.EntryPricePoints || math.Abs(held.EntryPricePoints-held.StopPricePoints)*10+held.CostsTWD > float64(held.Risk.PlannedLossTWD)+0.000001 {
			return errors.New("portfolio lot stop exceeds frozen planned loss")
		}
	}
	if l.LastCountedTradingDate != "" {
		if _, err := time.Parse(time.DateOnly, l.LastCountedTradingDate); err != nil {
			return errors.New("portfolio holding clock is invalid")
		}
	}
	return nil
}

func (l Ledger) WithConfirmedOpen(before AccountSnapshot, request OpenRequest, after AccountSnapshot, fill FilledPosition) (Ledger, error) {
	if err := l.Validate(); err != nil {
		return l, err
	}
	if after.CapturedAt.Before(request.OpenedAt) {
		return l, errors.New("open confirmation predates the entry")
	}
	if !l.StoppedAtByStrategy[request.StrategyID+"@"+request.StrategyVersion].IsZero() {
		return l, errors.New("strategy requires a completed trend reset")
	}
	book, err := RecordConfirmedOpen(l.Book(), before, request, after)
	if err != nil {
		return l, err
	}
	for _, position := range book.Positions() {
		if position.PositionID == request.PositionID {
			fill.Risk = position
		}
	}
	updated := l.clone()
	updated.Positions = append(updated.Positions, fill)
	updated.observeEquity(before)
	updated.observeEquity(after)
	if err := updated.Validate(); err != nil {
		return l, err
	}
	return updated, nil
}

func (l Ledger) WithConfirmedClose(close CloseConfirmation) (Ledger, error) {
	lane, after, exitPricePoints, reason := close.Lane, close.After, close.ExitPricePoints, close.Reason
	if err := l.Validate(); err != nil || !positivePrice(exitPricePoints) || reason == "" || close.CloseOrderID == "" || close.CloseOrderID == close.EntryOrderID || !proofSHA(close.FillEvidenceSHA) || close.FilledQuantity != 1 || close.FilledAt.IsZero() || after.CapturedAt.Before(close.FilledAt) {
		return l, errors.New("confirmed portfolio close is invalid")
	}
	matched := false
	for _, held := range l.Positions {
		if held.Risk.Lane == lane {
			matched = held.Risk.PositionID == close.PositionID && held.EntryOrderID == close.EntryOrderID && !close.FilledAt.Before(held.Risk.OpenedAt)
		}
	}
	if !matched {
		return l, errors.New("confirmed close does not identify the current lot")
	}
	if _, err := RecordConfirmedClose(l.Book(), lane, after); err != nil {
		return l, err
	}
	updated := l.clone()
	updated.observeEquity(after)
	updated.Positions = nil
	for _, held := range l.Positions {
		if held.Risk.Lane != lane {
			updated.Positions = append(updated.Positions, held)
			continue
		}
		sign := 1.0
		if held.Risk.Side == Short {
			sign = -1
		}
		updated.RealizedPNLTWD += sign*(exitPricePoints-held.EntryPricePoints)*10 - held.CostsTWD
		if lane == MultiDayLane && reason == "protective_stop" {
			updated.StoppedAtByStrategy[held.Risk.StrategyID+"@"+held.Risk.StrategyVersion] = close.FilledAt
		}
	}
	return updated, updated.Validate()
}

// ObserveVerifiedAccount preserves the historical equity peak in the same
// append-only projection as strategy lots. It never changes a position or
// authorizes new risk.
func (l Ledger) ObserveVerifiedAccount(snapshot AccountSnapshot, observedAt time.Time) (Ledger, error) {
	if err := l.Validate(); err != nil || observedAt.IsZero() || snapshot.SnapshotID == "" || snapshot.CapturedAt.IsZero() || snapshot.CapturedAt.After(observedAt) || observedAt.Sub(snapshot.CapturedAt) > RiskPollInterval || !snapshot.EquityVerified || !snapshot.Reconciled || !equalNet(l.Book().NetByContract(), snapshot.NetByContract) {
		return l, errors.New("verified account observation is invalid")
	}
	updated := l.clone()
	updated.observeEquity(snapshot)
	recorded := cloneAccountSnapshot(snapshot)
	updated.LastVerifiedAccount = &recorded
	updated.LastVerifiedAt = observedAt
	return updated, updated.Validate()
}

// VerifiedSnapshotDue reports whether observing snapshot at observedAt must be
// appended to the chain. A first observation, a changed account fact, a raised
// equity high-water, or an elapsed heartbeat is due; an unchanged repeat within
// the heartbeat is not. Callers that observed an order or an explicit
// reconciliation record regardless of this answer.
func (l Ledger) VerifiedSnapshotDue(snapshot AccountSnapshot, observedAt time.Time, heartbeat time.Duration) bool {
	if l.LastVerifiedAccount == nil || l.LastVerifiedAt.IsZero() || heartbeat <= 0 {
		return true
	}
	if observedAt.Before(l.LastVerifiedAt) || observedAt.Sub(l.LastVerifiedAt) >= heartbeat {
		return true
	}
	if snapshot.EquityVerified && snapshot.VerifiedEquityTWD > l.AccountHighWaterTWD {
		return true
	}
	return !sameAccountFacts(*l.LastVerifiedAccount, snapshot)
}

// sameAccountFacts ignores the snapshot identity and capture time, which change
// on every Broker read, and compares the facts the ledger and Risk consume.
func sameAccountFacts(left, right AccountSnapshot) bool {
	if left.VerifiedEquityTWD != right.VerifiedEquityTWD || left.EquityVerified != right.EquityVerified || left.Reconciled != right.Reconciled || !equalNet(left.NetByContract, right.NetByContract) || len(left.ActiveStopConditions) != len(right.ActiveStopConditions) {
		return false
	}
	for index := range left.ActiveStopConditions {
		if left.ActiveStopConditions[index] != right.ActiveStopConditions[index] {
			return false
		}
	}
	return true
}

func cloneAccountSnapshot(snapshot AccountSnapshot) AccountSnapshot {
	copied := snapshot
	if snapshot.NetByContract != nil {
		copied.NetByContract = make(map[string]int, len(snapshot.NetByContract))
		for contractID, contracts := range snapshot.NetByContract {
			copied.NetByContract[contractID] = contracts
		}
	}
	copied.ActiveStopConditions = append([]string(nil), snapshot.ActiveStopConditions...)
	return copied
}

func (l *Ledger) observeEquity(snapshot AccountSnapshot) {
	if snapshot.EquityVerified && snapshot.VerifiedEquityTWD > l.AccountHighWaterTWD {
		l.AccountHighWaterTWD = snapshot.VerifiedEquityTWD
	}
}

// CountCompletedTradingDate is idempotent even when EOD is retried after a
// restart. A position opened after that day's close is not aged by a late EOD.
func (l Ledger) CountCompletedTradingDate(tradingDate string, closedAt time.Time) (Ledger, error) {
	if err := l.Validate(); err != nil || closedAt.IsZero() {
		return l, errors.New("invalid portfolio holding clock")
	}
	if _, err := time.Parse(time.DateOnly, tradingDate); err != nil {
		return l, err
	}
	local := closedAt.In(time.FixedZone("Asia/Taipei", 8*60*60))
	if local.Format(time.DateOnly) != tradingDate || local.Weekday() == time.Saturday || local.Weekday() == time.Sunday || local.Hour() != 13 || local.Minute() != 45 {
		return l, errors.New("holding clock requires a completed normal trading session")
	}
	if tradingDate <= l.LastCountedTradingDate {
		return l, nil
	}
	updated := l.clone()
	updated.LastCountedTradingDate = tradingDate
	for i := range updated.Positions {
		position := &updated.Positions[i].Risk
		if position.Lane == MultiDayLane && !position.OpenedAt.After(closedAt) {
			position.HoldingTradingDays++
		}
	}
	return updated, updated.Validate()
}

func (l Ledger) ObserveTrendReset(strategyID, version string, observedAt time.Time, completedReset bool) Ledger {
	updated := l.clone()
	stoppedAt := l.StoppedAtByStrategy[strategyID+"@"+version]
	if completedReset && !observedAt.IsZero() && !stoppedAt.IsZero() && observedAt.After(stoppedAt) {
		delete(updated.StoppedAtByStrategy, strategyID+"@"+version)
	}
	return updated
}

func (l Ledger) Losses(markByContract map[string]float64) (map[Lane]int64, map[Lane]bool, error) {
	losses, stops := map[Lane]int64{}, map[Lane]bool{}
	if err := l.Validate(); err != nil {
		return losses, stops, err
	}
	for _, held := range l.Positions {
		mark := markByContract[held.Risk.ContractID]
		if !positivePrice(mark) {
			return nil, nil, errors.New("portfolio lot mark is unavailable")
		}
		sign := 1.0
		if held.Risk.Side == Short {
			sign = -1
		}
		loss := math.Ceil(math.Max(0, -sign*(mark-held.EntryPricePoints)*10+held.CostsTWD))
		if math.IsInf(loss, 0) || math.IsNaN(loss) || loss >= float64(math.MaxInt64) {
			return nil, nil, errors.New("portfolio lot loss is outside supported range")
		}
		losses[held.Risk.Lane] = int64(loss)
		stops[held.Risk.Lane] = sign*(mark-held.StopPricePoints) <= 0
	}
	return losses, stops, nil
}

// UnrealizedPNLTWD values each strategy lot from its own confirmed fill rather
// than the Broker's account-average cost. Frozen round-trip costs are reserved
// once while the lot is open and become part of realized P&L when it closes.
func (l Ledger) UnrealizedPNLTWD(markByContract map[string]float64) (float64, error) {
	if err := l.Validate(); err != nil {
		return 0, err
	}
	total := 0.0
	for _, held := range l.Positions {
		mark, ok := markByContract[held.Risk.ContractID]
		if !ok || !positivePrice(mark) {
			return 0, errors.New("portfolio lot mark is unavailable")
		}
		sign := 1.0
		if held.Risk.Side == Short {
			sign = -1
		}
		total += sign*(mark-held.EntryPricePoints)*10 - held.CostsTWD
		if math.IsNaN(total) || math.IsInf(total, 0) {
			return 0, errors.New("portfolio unrealized P&L is outside supported range")
		}
	}
	return total, nil
}

func (l Ledger) clone() Ledger {
	updated := l
	updated.Positions = append([]FilledPosition(nil), l.Positions...)
	for i := range updated.Positions {
		updated.Positions[i].Risk.HeldRegimes = append([]string(nil), l.Positions[i].Risk.HeldRegimes...)
	}
	updated.StoppedAtByStrategy = map[string]time.Time{}
	for key, value := range l.StoppedAtByStrategy {
		updated.StoppedAtByStrategy[key] = value
	}
	if l.LastVerifiedAccount != nil {
		recorded := cloneAccountSnapshot(*l.LastVerifiedAccount)
		updated.LastVerifiedAccount = &recorded
	}
	return updated
}

func positivePrice(value float64) bool {
	return !math.IsNaN(value) && !math.IsInf(value, 0) && value > 0
}

func proofSHA(value string) bool {
	_, err := hex.DecodeString(value)
	return len(value) == 64 && err == nil
}
