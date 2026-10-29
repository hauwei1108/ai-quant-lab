package opsruntime

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func portfolioObservationFixture(t *testing.T) (*Store, PortfolioSessionQuery, PortfolioNightSignalObservation, agentpaper.NightSignalEvidence) {
	t.Helper()
	store, at := dailyStoreFixture(t)
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	at = time.Date(2026, 9, 10, 15, 1, 0, 0, at.Location())
	initial := multidaypaper.Ledger{}
	if _, err = store.RecordPortfolioLedger(context.Background(), PortfolioLedgerUpdate{ReleaseID: "daily-release", CycleID: "agent-paper-20260911", InitialState: &initial, Reason: "initial_reconciliation", SourceSHA256: testSHA256, At: at}); err != nil {
		t.Fatal(err)
	}
	q := PortfolioSessionQuery{TradingDate: "2026-09-11", Session: "night", Now: at, Calendar: calendar, Binding: PortfolioReviewBinding{ReleaseID: "daily-release", ProgramSHA256: testSHA256, Strategies: map[string]bool{"night@1": true}}}
	raw := []byte(`{"schema_version":"1","tool":"backtest","command":"signal","status":"ok","error":null,"private":"PRIVATE_SECRET_SENTINEL","data":{"engine_id":"tx-day-price-shock-night-reversal","strategy_id":"night","strategy_version":"1","data_product":"TMF","portfolio_decision":false,"risk_approved":false,"execution_authorized":false,"lifecycle_effect":"none","signal":{"as_of":"2026-09-10","raw_signal":"flat","decision_reason":"reference_warmup_cash","effective_session":"next_exchange_trading_date_night_session_1500_to_0500","execution_contract_rule":"same_explicit_near_contract_if_still_near_and_expiry_safe","future_execution_prices_read":false,"regime_direction_evidence":"Bull","signal_contract_eligible":true,"ohlc_complete":true,"reference_ready":false,"shock_triggered":false,"true_range_filter_passed":true,"regime_applicable_evidence":true}}}`)
	evidence, err := agentpaper.NewNightSignalEvidence(raw, agentpaper.NightSignalBinding{StrategyID: "night", StrategyVersion: "1", SignalDate: "2026-09-10"})
	if err != nil {
		t.Fatal(err)
	}
	signal := PortfolioNightSignalObservation{TradingDate: q.TradingDate, SignalDate: "2026-09-10", ReleaseID: q.Binding.ReleaseID, ProgramSHA256: q.Binding.ProgramSHA256, StrategyID: "night", StrategyVersion: "1", RawSignal: "flat", SourceSHA256: evidence.EnvelopeSHA256, ObservedAt: at}
	return store, q, signal, evidence
}

func TestPortfolioObservationNightEvidenceAndMidnight(t *testing.T) {
	store, q, signal, evidence := portfolioObservationFixture(t)
	ctx := context.Background()
	if err := store.RecordPortfolioNightSignalEvidence(ctx, signal, evidence); err != nil {
		t.Fatal(err)
	}
	if err := store.RecordPortfolioNightSignalEvidence(ctx, signal, evidence); err != nil {
		t.Fatal("idempotent retry", err)
	}
	sources, err := store.portfolioReviewSources(ctx, q.Now, q.Now, q.TradingDate)
	if err != nil || sources.NightSignal == nil || !bytes.Equal(sources.NightSignal.SignalEvidence.EnvelopeBytes, evidence.EnvelopeBytes) {
		t.Fatal("exact bytes not retained", err)
	}
	reader, err := OpenReadOnly(ctx, store.path)
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	for _, at := range []time.Time{q.Now, q.Now.Add(9 * time.Hour)} {
		q.Now = at
		before, _ := store.Recover(ctx)
		observed, err := reader.ObservePortfolioSession(ctx, q)
		after, _ := store.Recover(ctx)
		if err != nil || observed.TradingDate != "2026-09-11" || observed.CashCategory != "data_insufficient_cash" || observed.DecisionReason != "reference_warmup_cash" || observed.SessionClosed || len(observed.Unknowns) != 0 || before.EventCount != after.EventCount {
			t.Fatalf("read model %+v %v", observed, err)
		}
		raw, _ := json.Marshal(observed)
		if strings.Contains(string(raw), "PRIVATE_SECRET_SENTINEL") || strings.Contains(string(raw), "envelope_bytes") {
			t.Fatal("private envelope projected")
		}
	}
	changed := evidence
	changed.EnvelopeBytes = append(append([]byte(nil), evidence.EnvelopeBytes...), ' ')
	if store.RecordPortfolioNightSignalEvidence(ctx, signal, changed) == nil {
		t.Fatal("changed envelope accepted")
	}
}

func TestPortfolioObservationLegacyNightReasonRemainsUnknown(t *testing.T) {
	store, q, signal, _ := portfolioObservationFixture(t)
	if err := store.RecordPortfolioNightSignal(context.Background(), signal); err != nil {
		t.Fatal(err)
	}
	value, err := store.ObservePortfolioSession(context.Background(), q)
	if err != nil || value.DecisionReason != "legacy_reason_unavailable" || value.CashCategory != "unknown" || len(value.Unknowns) == 0 {
		t.Fatalf("invented legacy reason %+v %v", value, err)
	}
}

func TestPortfolioObservationInputFailureIsSeparateFromSignal(t *testing.T) {
	store, q, _, _ := portfolioObservationFixture(t)
	ctx := context.Background()
	value := PortfolioNightInputCash{TradingDate: q.TradingDate, ReleaseID: q.Binding.ReleaseID, ProgramSHA256: q.Binding.ProgramSHA256, LedgerRevision: 1, FailureStage: "night_signal", ErrorCode: "tool_failed", ObservedAt: q.Now}
	if store.RecordPortfolioNightInputCash(ctx, value) == nil {
		t.Fatal("local empty ledger was accepted without Broker reconciliation")
	}
	account := multidaypaper.AccountSnapshot{SnapshotID: "flat-proof", CapturedAt: q.Now, VerifiedEquityTWD: 200000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	ledger, err := store.RecordPortfolioLedger(ctx, PortfolioLedgerUpdate{ReleaseID: q.Binding.ReleaseID, CycleID: "agent-paper-20260911", ExpectedRevision: 1, Reason: "verified_account_snapshot", SourceSHA256: testSHA256, At: q.Now, Account: &account})
	if err != nil {
		t.Fatal(err)
	}
	value.LedgerRevision = ledger.Revision
	if err := store.RecordPortfolioNightInputCash(ctx, value); err != nil {
		t.Fatal(err)
	}
	// A repeated recovery may append a newer verified snapshot; it must not
	// rewrite or duplicate the original failure observation.
	recorded, _ := store.Recover(ctx)
	ledger, err = store.RecordPortfolioLedger(ctx, PortfolioLedgerUpdate{ReleaseID: q.Binding.ReleaseID, CycleID: "agent-paper-20260911", ExpectedRevision: ledger.Revision, Reason: "verified_account_snapshot", SourceSHA256: testSHA256, At: q.Now, Account: &account})
	if err != nil {
		t.Fatal(err)
	}
	value.LedgerRevision = ledger.Revision
	if err = store.RecordPortfolioNightInputCash(ctx, value); err != nil {
		t.Fatal("repeated recovery", err)
	}
	afterRetry, _ := store.Recover(ctx)
	if afterRetry.EventCount != recorded.EventCount+1 {
		t.Fatal("retry appended a duplicate failure observation")
	}
	observed, err := store.ObservePortfolioSession(ctx, q)
	if err != nil || observed.CashCategory != "tool_failure_cash" || observed.NightSignal != nil || observed.DecisionReason != "night_input_failed" {
		t.Fatalf("%+v %v", observed, err)
	}
	value.ErrorCode = "PRIVATE_SECRET_SENTINEL"
	if store.RecordPortfolioNightInputCash(ctx, value) == nil {
		t.Fatal("arbitrary error forwarded")
	}
	value.ErrorCode = "tool_failed"
	value.ObservedAt = value.ObservedAt.Add(2 * time.Minute)
	if store.RecordPortfolioNightInputCash(ctx, value) == nil {
		t.Fatal("stale Broker proof accepted")
	}
	value.ObservedAt = q.Now
	value.LedgerRevision = 999
	if store.RecordPortfolioNightInputCash(ctx, value) == nil {
		t.Fatal("unverified revision accepted")
	}
}

func TestPortfolioObservationFridayNightAndLegacyUnknownData(t *testing.T) {
	store, q, signal, evidence := portfolioObservationFixture(t)
	ctx := context.Background()
	q.TradingDate = "2026-10-19"
	q.Now = time.Date(2026, 10, 16, 15, 1, 0, 0, q.Now.Location())
	signal.TradingDate = q.TradingDate
	signal.SignalDate = "2026-10-16"
	signal.ObservedAt = q.Now
	raw := bytes.ReplaceAll(evidence.EnvelopeBytes, []byte("2026-09-10"), []byte(signal.SignalDate))
	evidence, err := agentpaper.NewNightSignalEvidence(raw, agentpaper.NightSignalBinding{StrategyID: signal.StrategyID, StrategyVersion: signal.StrategyVersion, SignalDate: signal.SignalDate})
	if err != nil {
		t.Fatal(err)
	}
	signal.SourceSHA256 = evidence.EnvelopeSHA256
	if err = store.RecordPortfolioNightSignalEvidence(ctx, signal, evidence); err != nil {
		t.Fatal(err)
	}
	closed := q.Now.Add(13*time.Hour + 54*time.Minute)
	if err = store.RecordPortfolioNightSession(ctx, PortfolioNightSessionObservation{TradingDate: q.TradingDate, ReleaseID: q.Binding.ReleaseID, ProgramSHA256: q.Binding.ProgramSHA256, LedgerRevision: 1, ResultSHA256: testSHA256, CompletedAt: closed}); err != nil {
		t.Fatal(err)
	}
	q.Now = closed.Add(5 * time.Minute).UTC()
	value, err := store.ObservePortfolioSession(ctx, q)
	if err != nil || !value.SessionClosed || value.TradingDate != "2026-10-19" || value.OpenAt.In(time.FixedZone("Taipei", 8*3600)).Format(time.DateOnly) != "2026-10-16" || len(value.Unknowns) != 0 {
		t.Fatalf("%+v %v", value, err)
	}
	q.Binding.ProgramSHA256 = strings.Repeat("b", 64)
	value, err = store.ObservePortfolioSession(ctx, q)
	if err != nil || len(value.Unknowns) == 0 || value.SessionClosed {
		t.Fatalf("binding mismatch hidden %+v %v", value, err)
	}
}

func TestPortfolioObservationNewProducerRequiresOHLCAndHonorsInvalidation(t *testing.T) {
	store, q, signal, evidence := portfolioObservationFixture(t)
	ctx := context.Background()
	missing := bytes.ReplaceAll(evidence.EnvelopeBytes, []byte(`"ohlc_complete":true,`), nil)
	old, err := agentpaper.NewNightSignalEvidence(missing, agentpaper.NightSignalBinding{StrategyID: "night", StrategyVersion: "1", SignalDate: signal.SignalDate})
	if err != nil {
		t.Fatal(err)
	}
	legacy := signal
	legacy.SourceSHA256 = old.EnvelopeSHA256
	if store.RecordPortfolioNightSignalEvidence(ctx, legacy, old) == nil {
		t.Fatal("new producer omitted OHLC quality flag")
	}
	if err = store.RecordPortfolioNightSignalEvidence(ctx, signal, evidence); err != nil {
		t.Fatal(err)
	}
	sources, err := store.portfolioReviewSources(ctx, q.Now, q.Now, q.TradingDate)
	if err != nil {
		t.Fatal(err)
	}
	if err = store.InvalidatePortfolioReviewSource(ctx, sources.NightSignalHash, "signal_source_invalid", q.Now.Add(time.Second)); err != nil {
		t.Fatal(err)
	}
	q.Now = q.Now.Add(2 * time.Second)
	value, err := store.ObservePortfolioSession(ctx, q)
	if err != nil || value.NightSignal != nil || value.SelectionAction == "cash" || len(value.Unknowns) == 0 {
		t.Fatalf("invalidated evidence reused %+v %v", value, err)
	}
}

func TestPortfolioObservationDayCashAndCloseUsePublicStore(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	decision, accepted := dailyAcceptedFixture(t, now)
	accepted.ProposalBytes = []byte(`{"schema_version":1,"action":"cash","rationale":"PRIVATE_SECRET_SENTINEL"}`)
	if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, accepted, now); err != nil {
		t.Fatal(err)
	}
	initial := multidaypaper.Ledger{}
	ledger, err := store.RecordPortfolioLedger(ctx, PortfolioLedgerUpdate{ReleaseID: "daily-release", CycleID: decision.CycleID, InitialState: &initial, Reason: "initial_reconciliation", SourceSHA256: testSHA256, At: now})
	if err != nil {
		t.Fatal(err)
	}
	closed := time.Date(2026, 9, 10, 13, 45, 0, 0, now.Location())
	if _, err = store.RecordPortfolioLedger(ctx, PortfolioLedgerUpdate{ReleaseID: "daily-release", CycleID: decision.CycleID, ExpectedRevision: ledger.Revision, TradingDate: decision.TradingDate, SessionClosedAt: closed, Reason: "completed_trading_date", SourceSHA256: testSHA256, At: closed.Add(time.Minute)}); err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	q := PortfolioSessionQuery{TradingDate: decision.TradingDate, Session: "day", Now: closed.Add(time.Minute), Calendar: calendar, Binding: PortfolioReviewBinding{ReleaseID: "daily-release", ProgramSHA256: testSHA256, Strategies: map[string]bool{"day@1": true}}}
	result, err := store.ObservePortfolioSession(ctx, q)
	if err != nil || !result.SessionClosed || !result.SessionLaneFlat || result.CashCategory != "normal_cash" || result.DecisionReason != "selector_cash" || result.MatchedRoundTrip {
		t.Fatalf("%+v %v", result, err)
	}
	encoded, _ := json.Marshal(result)
	if strings.Contains(string(encoded), "PRIVATE_SECRET_SENTINEL") {
		t.Fatal("rationale leaked")
	}
}

func TestPortfolioObservationPendingOrderCannotBecomeFlat(t *testing.T) {
	store, q, _, _ := portfolioObservationFixture(t)
	ctx := context.Background()
	before := multidaypaper.AccountSnapshot{SnapshotID: "before", CapturedAt: q.Now, VerifiedEquityTWD: 250000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	ledger, err := store.RecordPortfolioLedger(ctx, PortfolioLedgerUpdate{ReleaseID: q.Binding.ReleaseID, CycleID: "agent-paper-20260911", ExpectedRevision: 1, Reason: "verified_account_snapshot", SourceSHA256: testSHA256, At: q.Now, Account: &before})
	if err != nil {
		t.Fatal(err)
	}
	opening := multidaypaper.OpenRequest{PositionID: "pending-night", Lane: multidaypaper.DayLane, StrategyID: "night", StrategyVersion: "1", ContractID: "TMF202610", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 4000, OpenedAt: q.Now, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7}
	intent := PortfolioOrderIntent{ClientOrderID: "cycle-entry", CycleID: "cycle", TaskID: "task", PositionEffect: "Open", Lane: multidaypaper.DayLane, AuthorizedAt: q.Now, Before: before, Opening: opening, RuleSHA256: testSHA256, AuthorizationSHA256: testSHA256, StopPricePoints: 44608, CostsTWD: 80}
	ledger, err = store.RecordPortfolioLedger(ctx, PortfolioLedgerUpdate{ReleaseID: q.Binding.ReleaseID, CycleID: "agent-paper-20260911", ExpectedRevision: ledger.Revision, Reason: "authorized_order_intent", SourceSHA256: testSHA256, At: q.Now, Intent: &intent})
	if err != nil {
		t.Fatal(err)
	}
	value, err := store.ObservePortfolioSession(ctx, q)
	if err != nil || !value.PendingOrder || value.SessionLaneFlat || len(value.Unknowns) == 0 {
		t.Fatalf("%+v %v", value, err)
	}
	if store.RecordPortfolioNightInputCash(ctx, PortfolioNightInputCash{TradingDate: q.TradingDate, ReleaseID: q.Binding.ReleaseID, ProgramSHA256: q.Binding.ProgramSHA256, LedgerRevision: ledger.Revision, FailureStage: "night_signal", ErrorCode: "tool_failed", ObservedAt: q.Now}) == nil {
		t.Fatal("pending execution was labeled safe cash")
	}
}

func TestPortfolioObservationPreservesDayCashReasonWithoutPrivateFields(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	decision, value := dailyAcceptedFixture(t, now)
	artifact := []byte(`{"schema_version":"1","signal_id":"sig-01234567890123456789","strategy_id":"daily-a","strategy_version":"1.0.0","purpose":"paper","as_of":"2026-09-10","data_product":"TMF","raw_signal":"flat","effective_signal":"flat","signal_detail":{"as_of":"2026-09-10","raw_signal":"flat","decision_reason":"foreign_signal_not_confirmed","private":"PRIVATE_SECRET_SENTINEL"},"regime_gate":{"passed":true,"reason":"PRIVATE_SECRET_SENTINEL"},"portfolio_eligible":true,"portfolio_decision":false,"risk_approved":false,"execution_authorized":false,"lifecycle_effect":"none"}`)
	hash := sha256.Sum256(artifact)
	value.ProposalBytes = []byte(`{"daily_proposal_schema_version":1,"trading_date":"2026-09-10","phase":"premarket","action":"select","strategy_id":"daily-a","strategy_version":"1.0.0"}`)
	value.SignalEvaluation = &agentpaper.SignalEvaluationEvidence{Status: "observed", ArtifactBytes: artifact, ArtifactSHA256: hex.EncodeToString(hash[:])}
	if _, err := store.AcceptDailyDecision(ctx, "daily-release", decision, value, now); err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	query := PortfolioSessionQuery{TradingDate: decision.TradingDate, Session: "day", Now: now, Calendar: calendar, Binding: PortfolioReviewBinding{ReleaseID: "daily-release", ProgramSHA256: testSHA256, Strategies: map[string]bool{"daily-a@1.0.0": true}}}
	observed, err := store.ObservePortfolioSession(ctx, query)
	if err != nil || observed.DecisionReason != "foreign_signal_not_confirmed" || observed.CashCategory != "normal_cash" {
		t.Fatalf("%+v %v", observed, err)
	}
	raw, _ := json.Marshal(observed)
	if strings.Contains(string(raw), "PRIVATE_SECRET_SENTINEL") {
		t.Fatal("private raw detail projected")
	}
	query.Now = now.Add(-time.Second)
	observed, err = store.ObservePortfolioSession(ctx, query)
	if err != nil || observed.SelectionAction != "not_observed" {
		t.Fatal("future acceptance used", observed, err)
	}
}

func TestPortfolioObservationUsesConfirmedLedgerLotAfterPublicRoundTrip(t *testing.T) {
	for _, short := range []bool{false, true} {
		t.Run(map[bool]string{false: "long", true: "short"}[short], func(t *testing.T) { portfolioObservationRoundTrip(t, short) })
	}
}
func portfolioObservationRoundTrip(t *testing.T, short bool) {
	side, signalSide, reason, sign, stop := multidaypaper.Long, "long", "negative_shock_intraday_long_next_session", 1, 44608.0
	if short {
		side, signalSide, reason, sign, stop = multidaypaper.Short, "short", "positive_shock_intraday_short_next_session", -1, 45392.0
	}

	store, q, signal, evidence := portfolioObservationFixture(t)
	ctx := context.Background()
	raw := bytes.ReplaceAll(evidence.EnvelopeBytes, []byte(`"raw_signal":"flat"`), []byte(`"raw_signal":"`+signalSide+`"`))
	raw = bytes.ReplaceAll(raw, []byte(`"reference_warmup_cash"`), []byte(`"`+reason+`"`))
	raw = bytes.ReplaceAll(raw, []byte(`"reference_ready":false`), []byte(`"reference_ready":true`))
	raw = bytes.ReplaceAll(raw, []byte(`"shock_triggered":false`), []byte(`"shock_triggered":true`))
	evidence, err := agentpaper.NewNightSignalEvidence(raw, agentpaper.NightSignalBinding{StrategyID: "night", StrategyVersion: "1", SignalDate: signal.SignalDate})
	if err != nil {
		t.Fatal(err)
	}
	signal.RawSignal = signalSide
	signal.SourceSHA256 = evidence.EnvelopeSHA256
	if err = store.RecordPortfolioNightSignalEvidence(ctx, signal, evidence); err != nil {
		t.Fatal(err)
	}
	ledger, _, err := store.PortfolioLedger(ctx)
	if err != nil {
		t.Fatal(err)
	}
	record := func(update PortfolioLedgerUpdate) {
		t.Helper()
		update.ReleaseID = q.Binding.ReleaseID
		update.CycleID = "agent-paper-20260911"
		update.SourceSHA256 = testSHA256
		update.ExpectedRevision = ledger.Revision
		update.At = q.Now
		var err error
		ledger, err = store.RecordPortfolioLedger(ctx, update)
		if err != nil {
			t.Fatal(err)
		}
	}
	before := multidaypaper.AccountSnapshot{SnapshotID: "before", CapturedAt: q.Now, VerifiedEquityTWD: 250000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	record(PortfolioLedgerUpdate{Reason: "verified_account_snapshot", Account: &before})
	opening := multidaypaper.OpenRequest{PositionID: "night-position", Lane: multidaypaper.DayLane, StrategyID: "night", StrategyVersion: "1", ContractID: "TMF202610", Side: side, Contracts: 1, PlannedLossTWD: 4000, OpenedAt: q.Now, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7}
	intent := PortfolioOrderIntent{ClientOrderID: "night-entry", CycleID: "cycle", TaskID: "task", PositionEffect: "Open", Lane: multidaypaper.DayLane, AuthorizedAt: q.Now, Before: before, Opening: opening, RuleSHA256: testSHA256, AuthorizationSHA256: testSHA256, StopPricePoints: stop, CostsTWD: 80}
	record(PortfolioLedgerUpdate{Reason: "authorized_order_intent", Intent: &intent})
	q.Now = q.Now.Add(time.Second)
	after := multidaypaper.AccountSnapshot{SnapshotID: "after", CapturedAt: q.Now, VerifiedEquityTWD: 249920, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{"TMF202610": sign}}
	// Match the production caller: Fill.Risk is populated by the ledger, not
	// supplied in PortfolioOpenConfirmation's input envelope.
	fill := multidaypaper.FilledPosition{OwnerTaskID: "task", EntryCycleID: "cycle", EntryOrderID: "night-entry", FillEvidenceSHA: testSHA256, RuleSHA: testSHA256, EntryPricePoints: 45000, StopPricePoints: stop, CostsTWD: 80}
	record(PortfolioLedgerUpdate{Reason: "confirmed_open", Open: &PortfolioOpenConfirmation{Before: before, Request: opening, After: after, Fill: fill}})
	held, err := store.ObservePortfolioSession(ctx, q)
	if err != nil || held.EntryFillCount != 1 || held.PortfolioGrossContracts != 1 || held.SessionLaneFlat {
		t.Fatalf("confirmed caller lot lost: %+v %v", held, err)
	}
	q.Now = time.Date(2026, 9, 11, 4, 50, 0, 0, q.Now.Location())
	after.CapturedAt = q.Now
	intent = PortfolioOrderIntent{ClientOrderID: "night-exit", CycleID: "cycle", TaskID: "task", PositionEffect: "Close", Lane: multidaypaper.DayLane, PositionID: "night-position", AuthorizedAt: q.Now, Before: after, RuleSHA256: testSHA256, AuthorizationSHA256: testSHA256, CloseReason: "session_end", CostsTWD: 80}
	record(PortfolioLedgerUpdate{Reason: "authorized_order_intent", Intent: &intent})
	flat := multidaypaper.AccountSnapshot{SnapshotID: "closed", CapturedAt: q.Now, VerifiedEquityTWD: 250000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	close := multidaypaper.CloseConfirmation{Lane: multidaypaper.DayLane, PositionID: "night-position", EntryOrderID: "night-entry", CloseOrderID: "night-exit", FillEvidenceSHA: testSHA256, FilledQuantity: 1, FilledAt: q.Now, ExitPricePoints: 45000, Reason: "session_end", After: flat}
	record(PortfolioLedgerUpdate{Reason: "confirmed_close", Close: &close})
	q.Now = q.Now.Add(5 * time.Minute)
	if err = store.RecordPortfolioNightSession(ctx, PortfolioNightSessionObservation{TradingDate: q.TradingDate, ReleaseID: q.Binding.ReleaseID, ProgramSHA256: q.Binding.ProgramSHA256, LedgerRevision: ledger.Revision, ResultSHA256: testSHA256, CompletedAt: q.Now}); err != nil {
		t.Fatal(err)
	}
	completed, err := store.ObservePortfolioSession(ctx, q)
	if err != nil || completed.PortfolioGrossContracts != 0 || completed.EntryFillCount != 1 || completed.ExitFillCount != 1 || !completed.MatchedRoundTrip || !completed.SessionClosed || !completed.SessionLaneFlat || len(completed.Unknowns) != 0 {
		t.Fatalf("public round trip lost: %+v %v", completed, err)
	}
}
