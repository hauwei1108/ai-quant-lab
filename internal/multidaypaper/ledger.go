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
	// VirtualEntry marks a lot whose exposure was offset by another strategy's
	// opposite lot at entry, so no Broker order carried it. Its entry price is
	// the bound opening observation and FillEvidenceSHA names that observation.
	VirtualEntry bool `json:"virtual_entry,omitempty"`
}

// ClosedLot is one strategy lot's realized result. It is kept for the latest
// trading date only, so each strategy's own record survives the account's
// net execution without growing the ledger without bound.
type ClosedLot struct {
	PositionID       string    `json:"position_id"`
	StrategyID       string    `json:"strategy_id"`
	StrategyVersion  string    `json:"strategy_version"`
	Lane             Lane      `json:"lane"`
	Side             Side      `json:"side"`
	EntryPricePoints float64   `json:"entry_price_points"`
	ExitPricePoints  float64   `json:"exit_price_points"`
	CostsTWD         float64   `json:"costs_twd"`
	NetPNLTWD        float64   `json:"net_pnl_twd"`
	OpenedAt         time.Time `json:"opened_at"`
	ClosedAt         time.Time `json:"closed_at"`
	Reason           string    `json:"reason"`
	VirtualEntry     bool      `json:"virtual_entry,omitempty"`
	VirtualExit      bool      `json:"virtual_exit,omitempty"`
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
	// ClosedLots are the last week's per-strategy results, newest last.
	ClosedLots []ClosedLot `json:"closed_lots,omitempty"`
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
			book.Day = append(book.Day, position)
		} else if position.Lane == MultiDayLane {
			book.MultiDay = append(book.MultiDay, position)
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
		virtualIdentity := held.VirtualEntry && held.EntryOrderID == "" && held.Risk.Lane == DayLane
		brokerIdentity := !held.VirtualEntry && held.EntryOrderID != "" && !orders[held.EntryOrderID]
		if seen[held.Risk.PositionID] || !virtualIdentity && !brokerIdentity || held.OwnerTaskID == "" || held.EntryCycleID == "" || !proofSHA(held.FillEvidenceSHA) || !proofSHA(held.RuleSHA) || !positivePrice(held.EntryPricePoints) || !positivePrice(held.StopPricePoints) || !positivePrice(held.CostsTWD) || held.CostsTWD < 80 {
			return errors.New("portfolio lot lacks confirmed identity or prices")
		}
		seen[held.Risk.PositionID] = true
		if held.EntryOrderID != "" {
			orders[held.EntryOrderID] = true
		}
		if held.Risk.Side == Long && held.StopPricePoints >= held.EntryPricePoints || held.Risk.Side == Short && held.StopPricePoints <= held.EntryPricePoints || math.Abs(held.EntryPricePoints-held.StopPricePoints)*10+held.CostsTWD > float64(held.Risk.PlannedLossTWD)+0.000001 {
			return errors.New("portfolio lot stop exceeds frozen planned loss")
		}
	}
	if len(l.ClosedLots) > maximumClosedLots {
		return errors.New("portfolio closed lots exceed retention")
	}
	for _, closed := range l.ClosedLots {
		if closed.PositionID == "" || closed.StrategyID == "" || closed.StrategyVersion == "" || closed.Reason == "" || closed.ClosedAt.IsZero() || !positivePrice(closed.EntryPricePoints) || !positivePrice(closed.ExitPricePoints) || math.IsNaN(closed.NetPNLTWD) || math.IsInf(closed.NetPNLTWD, 0) {
			return errors.New("portfolio closed lot is invalid")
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
	if fill.VirtualEntry {
		return l, errors.New("a Broker-confirmed open cannot be virtual")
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
	fill.Risk, _ = book.Position(request.PositionID)
	updated := l.clone()
	updated.Positions = append(updated.Positions, fill)
	updated.observeEquity(before)
	updated.observeEquity(after)
	if err := updated.Validate(); err != nil {
		return l, err
	}
	return updated, nil
}

// WithVirtualOpen records offsetting day lots that no Broker order carries.
// Each fill must be virtual, priced at the bound opening observation, and
// match its request one to one in order.
func (l Ledger) WithVirtualOpen(account AccountSnapshot, requests []OpenRequest, fills []FilledPosition) (Ledger, error) {
	if err := l.Validate(); err != nil {
		return l, err
	}
	if len(requests) == 0 || len(requests) != len(fills) {
		return l, errors.New("virtual open requires one fill per request")
	}
	for index, request := range requests {
		if !fills[index].VirtualEntry || fills[index].EntryOrderID != "" {
			return l, errors.New("virtual open fill must not name a Broker order")
		}
		if !l.StoppedAtByStrategy[request.StrategyID+"@"+request.StrategyVersion].IsZero() {
			return l, errors.New("strategy requires a completed trend reset")
		}
	}
	book, err := RecordVirtualOpen(l.Book(), account, requests)
	if err != nil {
		return l, err
	}
	updated := l.clone()
	for index, request := range requests {
		fill := fills[index]
		fill.Risk, _ = book.Position(request.PositionID)
		updated.Positions = append(updated.Positions, fill)
	}
	updated.observeEquity(account)
	if err := updated.Validate(); err != nil {
		return l, err
	}
	return updated, nil
}

func (l Ledger) WithConfirmedClose(close CloseConfirmation) (Ledger, error) {
	after, exitPricePoints, reason := close.After, close.ExitPricePoints, close.Reason
	if err := l.Validate(); err != nil || !positivePrice(exitPricePoints) || reason == "" || close.CloseOrderID == "" || close.CloseOrderID == close.EntryOrderID || !proofSHA(close.FillEvidenceSHA) || close.FilledQuantity != 1 || close.FilledAt.IsZero() || after.CapturedAt.Before(close.FilledAt) {
		return l, errors.New("confirmed portfolio close is invalid")
	}
	held, ok := l.held(close.PositionID)
	if !ok || held.Risk.Lane != close.Lane || held.EntryOrderID != close.EntryOrderID || close.FilledAt.Before(held.Risk.OpenedAt) {
		return l, errors.New("confirmed close does not identify the current lot")
	}
	// A Broker close retires a lot on the account's net side. Only a day lot
	// may also leave by its own order while another strategy offsets it: the
	// account then holds exactly the remaining strategies' net, which Risk
	// authorized as an offset exit.
	if held.Risk.Lane != DayLane && l.Book().NetByContract()[held.Risk.ContractID]*held.Risk.Exposure() <= 0 {
		return l, errors.New("confirmed close would increase account exposure")
	}
	if _, err := RecordConfirmedClose(l.Book(), close.PositionID, after); err != nil {
		return l, err
	}
	updated := l.withoutLots(map[string]float64{close.PositionID: exitPricePoints}, close.FilledAt, map[string]string{close.PositionID: reason}, false)
	updated.observeEquity(after)
	return updated, updated.Validate()
}

// VirtualCloseConfirmation removes offsetting day lots without a Broker order.
// Each lot exits at the same bound mark observation, so the pair's combined
// result is exactly its two frozen cost reserves. Reasons are per lot, in the
// same order as PositionIDs, so a stopped lot and the partner it releases keep
// their own record.
type VirtualCloseConfirmation struct {
	PositionIDs         []string        `json:"position_ids"`
	Reasons             []string        `json:"reasons"`
	ObservedAt          time.Time       `json:"observed_at"`
	MarkPricePoints     float64         `json:"mark_price_points"`
	ObservationEvidence string          `json:"observation_evidence_sha256"`
	After               AccountSnapshot `json:"after"`
}

func (l Ledger) WithVirtualClose(close VirtualCloseConfirmation) (Ledger, error) {
	if err := l.Validate(); err != nil || !positivePrice(close.MarkPricePoints) || !proofSHA(close.ObservationEvidence) || close.ObservedAt.IsZero() || len(close.PositionIDs) == 0 || len(close.Reasons) != len(close.PositionIDs) {
		return l, errors.New("virtual portfolio close is invalid")
	}
	exits := map[string]float64{}
	reasons := map[string]string{}
	for index, positionID := range close.PositionIDs {
		held, ok := l.held(positionID)
		if !ok || exits[positionID] != 0 || close.Reasons[index] == "" || close.ObservedAt.Before(held.Risk.OpenedAt) {
			return l, errors.New("virtual close does not identify current lots")
		}
		exits[positionID] = close.MarkPricePoints
		reasons[positionID] = close.Reasons[index]
	}
	if _, err := RecordVirtualClose(l.Book(), close.PositionIDs, close.After); err != nil {
		return l, err
	}
	updated := l.withoutLots(exits, close.ObservedAt, reasons, true)
	return updated, updated.Validate()
}

// ClosedToday reports whether a strategy version already closed a day lot on
// the trading date, so a retried open cannot re-enter it.
func (l Ledger) ClosedToday(strategyID, strategyVersion, tradingDate string) bool {
	for _, closed := range l.ClosedLots {
		if closed.Lane == DayLane && closed.StrategyID == strategyID && closed.StrategyVersion == strategyVersion && taipeiDate(closed.OpenedAt) == tradingDate {
			return true
		}
	}
	return false
}

func (l Ledger) held(positionID string) (FilledPosition, bool) {
	for _, held := range l.Positions {
		if held.Risk.PositionID == positionID {
			return held, true
		}
	}
	return FilledPosition{}, false
}

// withoutLots realizes the named lots at their exit prices and records each
// strategy's own result. A multi-day protective stop still waits for a trend
// reset before that strategy may enter again.
func (l Ledger) withoutLots(exits map[string]float64, closedAt time.Time, reasons map[string]string, virtual bool) Ledger {
	updated := l.clone()
	updated.Positions = nil
	// The next morning's review reads the finished day's lots after the night
	// lane has closed, so a bounded week of results is retained.
	retainFrom := taipeiDate(closedAt.AddDate(0, 0, -closedLotRetentionDays))
	kept := updated.ClosedLots[:0]
	for _, closed := range updated.ClosedLots {
		if taipeiDate(closed.ClosedAt) > retainFrom {
			kept = append(kept, closed)
		}
	}
	updated.ClosedLots = kept
	for _, held := range l.Positions {
		exit, closing := exits[held.Risk.PositionID]
		if !closing {
			updated.Positions = append(updated.Positions, held)
			continue
		}
		sign := 1.0
		if held.Risk.Side == Short {
			sign = -1
		}
		net := sign*(exit-held.EntryPricePoints)*10 - held.CostsTWD
		updated.RealizedPNLTWD += net
		reason := reasons[held.Risk.PositionID]
		updated.ClosedLots = append(updated.ClosedLots, ClosedLot{PositionID: held.Risk.PositionID, StrategyID: held.Risk.StrategyID, StrategyVersion: held.Risk.StrategyVersion, Lane: held.Risk.Lane, Side: held.Risk.Side, EntryPricePoints: held.EntryPricePoints, ExitPricePoints: exit, CostsTWD: held.CostsTWD, NetPNLTWD: net, OpenedAt: held.Risk.OpenedAt, ClosedAt: closedAt, Reason: reason, VirtualEntry: held.VirtualEntry, VirtualExit: virtual})
		if held.Risk.Lane == MultiDayLane && reason == "protective_stop" {
			updated.StoppedAtByStrategy[held.Risk.StrategyID+"@"+held.Risk.StrategyVersion] = closedAt
		}
	}
	return updated
}

const (
	closedLotRetentionDays = 7
	// A week of at most seven day lots plus night and multi-day lots per day.
	maximumClosedLots = 128
)

func taipeiDate(at time.Time) string {
	return at.In(time.FixedZone("Asia/Taipei", 8*60*60)).Format(time.DateOnly)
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

// Losses values every strategy lot from its own entry, keyed by position id.
func (l Ledger) Losses(markByContract map[string]float64) (map[string]int64, map[string]bool, error) {
	losses, stops := map[string]int64{}, map[string]bool{}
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
		losses[held.Risk.PositionID] = int64(loss)
		stops[held.Risk.PositionID] = sign*(mark-held.StopPricePoints) <= 0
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
	updated.ClosedLots = append([]ClosedLot(nil), l.ClosedLots...)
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
