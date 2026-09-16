package agentpaper

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func TestNightSessionMonitorsAcrossFridayMidnightAndClosesBeforeMarketEnd(t *testing.T) {
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	for _, stop := range []bool{false, true} {
		at := taipeiTime(t, "2026-09-18T14:40:00+08:00")
		openAt := taipeiTime(t, "2026-09-18T15:02:00+08:00")
		reviewAt := taipeiTime(t, "2026-09-19T00:05:00+08:00")
		closeAt := taipeiTime(t, "2026-09-19T04:58:00+08:00")
		premarket := sessionDecision(at, PhasePremarket, ActionEnter, "night")
		premarket.TradingDate = "2026-09-21"
		review := sessionDecision(reviewAt, PhaseIntraday, ActionHold, "night")
		review.TradingDate, review.CycleID = premarket.TradingDate, premarket.CycleID
		executor := &recordingExecutor{lossExceeded: stop}
		clock := &sessionClock{now: at}
		session, _ := NewSession(SessionDependencies{Executor: executor, Review: fixedReview{decision: review}, Clock: clock, Observer: &recordingSessionObserver{}})
		request := SessionRequest{Premarket: premarket, OpenAt: openAt, ReviewAt: reviewAt, CloseAt: closeAt, PollInterval: time.Minute, IntradayAdviceOnly: true, ExecutionSession: "night", Calendar: &calendar}
		result, err := session.Run(context.Background(), request)
		if err != nil || !result.EndOfDayFlat || !result.Reconciled || !clock.now.Equal(closeAt) || result.TradingDate != "2026-09-21" {
			t.Fatalf("night session did not complete: %+v %v", result, err)
		}
		closeReason := "end_of_day"
		if stop {
			closeReason = "protective_stop"
		}
		if !equalStrings(executor.operations, []string{"open:night", "close:" + closeReason, "reconcile"}) {
			t.Fatal(executor.operations)
		}
		for _, bad := range []SessionRequest{
			{Premarket: premarket, OpenAt: openAt, ReviewAt: reviewAt, CloseAt: closeAt, ExecutionSession: "night"},
			{Premarket: premarket, OpenAt: openAt, ReviewAt: reviewAt, CloseAt: closeAt.Add(3 * time.Minute), ExecutionSession: "night", Calendar: &calendar},
			{Premarket: premarket, OpenAt: openAt, ReviewAt: reviewAt, CloseAt: closeAt, ExecutionSession: "day", Calendar: &calendar},
		} {
			if validSessionTimes(bad) {
				t.Fatal("unverified/out-of-session window was accepted")
			}
		}
	}
}

func TestNightSessionCannotOpenLateButStillClosesAnExistingPosition(t *testing.T) {
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	openAt := taipeiTime(t, "2026-09-18T15:02:00+08:00")
	premarket := sessionDecision(openAt.Add(-20*time.Minute), PhasePremarket, ActionEnter, "night")
	premarket.TradingDate = "2026-09-21"
	for _, late := range []time.Time{openAt.Add(time.Minute), taipeiTime(t, "2026-09-21T08:45:00+08:00")} {
		for _, held := range []bool{false, true} {
			executor := &recordingExecutor{}
			if held {
				executor.position = &premarket.Strategy
			}
			session, _ := NewSession(SessionDependencies{Executor: executor, Review: fixedReview{}, Clock: &sessionClock{now: late}, Observer: &recordingSessionObserver{}})
			result, err := session.Run(context.Background(), SessionRequest{Premarket: premarket, OpenAt: openAt, ReviewAt: taipeiTime(t, "2026-09-19T00:05:00+08:00"), CloseAt: taipeiTime(t, "2026-09-19T04:58:00+08:00"), PollInterval: time.Minute, ExecutionSession: "night", Calendar: &calendar})
			if err == nil || !result.Reconciled || !result.EndOfDayFlat || result.ExitReason != "entry_window_expired" {
				t.Fatalf("late entry result: %+v %v", result, err)
			}
			want := []string{"reconcile"}
			if held {
				want = []string{"close:entry_window_expired", "reconcile"}
			}
			if !equalStrings(executor.operations, want) {
				t.Fatalf("late entry increased risk or omitted cleanup: %v", executor.operations)
			}
		}
	}
}

type delayedOpeningObserver struct {
	recordingSessionObserver
	clock *sessionClock
	delay time.Duration
	fail  bool
}

func (o *delayedOpeningObserver) Record(ctx context.Context, state string, details map[string]any, at time.Time) error {
	if state == "opening_window_reached" {
		o.clock.now = o.clock.now.Add(o.delay)
		if o.fail {
			return errors.New("opening journal failed")
		}
	}
	return o.recordingSessionObserver.Record(ctx, state, details, at)
}

func TestNightEntryChecksTheActualClockAfterRecordingAndBeforeClose(t *testing.T) {
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	openAt := taipeiTime(t, "2026-09-18T15:02:00+08:00")
	premarket := sessionDecision(openAt, PhasePremarket, ActionEnter, "night")
	premarket.TradingDate = "2026-09-21"
	for _, delay := range []time.Duration{30 * time.Second, time.Minute} {
		clock := &sessionClock{now: openAt}
		executor := &recordingExecutor{}
		session, _ := NewSession(SessionDependencies{Executor: executor, Review: fixedReview{}, Clock: clock, Observer: &delayedOpeningObserver{clock: clock, delay: delay}})
		_, err := session.Run(context.Background(), SessionRequest{Premarket: premarket, OpenAt: openAt, ReviewAt: openAt.Add(10 * time.Second), CloseAt: openAt.Add(20 * time.Second), PollInterval: time.Second, ExecutionSession: "night", Calendar: &calendar})
		if err == nil || !equalStrings(executor.operations, []string{"reconcile"}) {
			t.Fatal("logging delay admitted an expired entry", err, executor.operations)
		}
	}
	clock := &sessionClock{now: openAt}
	executor := &recordingExecutor{position: &premarket.Strategy}
	session, _ := NewSession(SessionDependencies{Executor: executor, Review: fixedReview{}, Clock: clock, Observer: &delayedOpeningObserver{clock: clock, delay: time.Minute, fail: true}})
	result, err := session.Run(context.Background(), SessionRequest{Premarket: premarket, OpenAt: openAt, ReviewAt: openAt.Add(10 * time.Second), CloseAt: openAt.Add(20 * time.Second), PollInterval: time.Second, ExecutionSession: "night", Calendar: &calendar})
	if err == nil || !result.EndOfDayFlat || !equalStrings(executor.operations, []string{"close:opening_observation_unavailable", "reconcile"}) {
		t.Fatal("failed journal prevented safety cleanup", result, err, executor.operations)
	}
}

func TestAdvisoryIntradayDoesNotChangeFixedExit(t *testing.T) {
	at := taipeiTime(t, "2026-08-14T08:30:00+08:00")
	fallback := sessionDecision(at.Add(150*time.Minute), PhaseIntraday, ActionFlatten, "first")
	fallback.Origin = "fallback"
	for name, advice := range map[string]fixedReview{
		"flatten":         {decision: sessionDecision(at.Add(150*time.Minute), PhaseIntraday, ActionFlatten, "first")},
		"missing":         {err: errors.New("AI unavailable")},
		"fallback":        {decision: fallback},
		"journal_failure": {decision: sessionDecision(at.Add(150*time.Minute), PhaseIntraday, ActionFlatten, "first")},
	} {
		t.Run(name, func(t *testing.T) {
			executor := &recordingExecutor{}
			observer := &recordingSessionObserver{failAdvice: name == "journal_failure"}
			session, err := NewSession(SessionDependencies{Executor: executor, Review: advice, Clock: &sessionClock{now: at}, Observer: observer})
			if err != nil {
				t.Fatal(err)
			}
			request := SessionRequest{Premarket: sessionDecision(at, PhasePremarket, ActionEnter, "first"), OpenAt: at.Add(17 * time.Minute), ReviewAt: at.Add(150 * time.Minute), CloseAt: at.Add(5 * time.Hour), PollInterval: time.Minute}
			request.IntradayAdviceOnly = true
			result, err := session.Run(context.Background(), request)
			if err != nil || !equalStrings(executor.operations, []string{"open:first", "close:end_of_day", "reconcile"}) || !result.IntradayRechecked {
				t.Fatalf("AI advice changed the fixed strategy: operations=%v result=%+v err=%v", executor.operations, result, err)
			}
			if result.AdviceObserved != (name == "flatten" || name == "journal_failure") || result.AdviceRecorded != (name != "journal_failure") {
				t.Fatalf("advice status=%+v", result)
			}
		})
	}
}

func TestSessionFlattensWhenIntradayDecisionIsMissing(t *testing.T) {
	at := taipeiTime(t, "2026-08-14T08:30:00+08:00")
	executor := &recordingExecutor{}
	session, err := NewSession(SessionDependencies{Executor: executor, Review: fixedReview{err: errors.New("missing")}, Clock: &sessionClock{now: at}, Observer: &recordingSessionObserver{}})
	if err != nil {
		t.Fatal(err)
	}
	result, err := session.Run(context.Background(), SessionRequest{Premarket: sessionDecision(at, PhasePremarket, ActionEnter, "first"), OpenAt: at.Add(17 * time.Minute), ReviewAt: at.Add(150 * time.Minute), CloseAt: at.Add(4*time.Hour + 55*time.Minute), PollInterval: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	want := []string{"open:first", "close:intraday_recheck_unavailable", "reconcile"}
	if !equalStrings(executor.operations, want) {
		t.Fatalf("operations=%v want=%v", executor.operations, want)
	}
	if result.IntradayRechecked || !result.EndOfDayFlat || !result.Reconciled || result.FillCount != 2 {
		t.Fatalf("unexpected result: %+v", result)
	}
}

func TestSessionCashNeverCreatesExposureButStillRechecksAndReconciles(t *testing.T) {
	at := taipeiTime(t, "2026-08-14T08:30:00+08:00")
	executor := &recordingExecutor{}
	session, err := NewSession(SessionDependencies{Executor: executor, Review: fixedReview{decision: sessionDecision(at.Add(150*time.Minute), PhaseIntraday, ActionFlatten, "")}, Clock: &sessionClock{now: at}, Observer: &recordingSessionObserver{}})
	if err != nil {
		t.Fatal(err)
	}
	result, err := session.Run(context.Background(), SessionRequest{Premarket: sessionDecision(at, PhasePremarket, ActionCash, ""), OpenAt: at.Add(17 * time.Minute), ReviewAt: at.Add(150 * time.Minute), CloseAt: at.Add(4*time.Hour + 55*time.Minute), PollInterval: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	if !equalStrings(executor.operations, []string{"reconcile"}) || result.FillCount != 0 || !result.IntradayRechecked || !result.EndOfDayFlat {
		t.Fatalf("cash path created exposure or skipped checks: operations=%v result=%+v", executor.operations, result)
	}
}

func TestSessionCashRemainsActiveForTheEntireDaySession(t *testing.T) {
	at := taipeiTime(t, "2026-08-14T08:30:00+08:00")
	executor := &recordingExecutor{}
	clock := &sessionClock{now: at}
	session, err := NewSession(SessionDependencies{
		Executor: executor,
		Review: fixedReview{decision: sessionDecision(
			taipeiTime(t, "2026-08-14T11:00:00+08:00"),
			PhaseIntraday,
			ActionFlatten,
			"",
		)},
		Clock:    clock,
		Observer: &recordingSessionObserver{},
	})
	if err != nil {
		t.Fatal(err)
	}

	result, err := session.Run(context.Background(), SessionRequest{
		Premarket:    sessionDecision(at, PhasePremarket, ActionCash, ""),
		OpenAt:       taipeiTime(t, "2026-08-14T08:47:00+08:00"),
		ReviewAt:     taipeiTime(t, "2026-08-14T11:06:00+08:00"),
		CloseAt:      taipeiTime(t, "2026-08-14T13:45:00+08:00"),
		PollInterval: time.Minute,
	})
	if err != nil {
		t.Fatal(err)
	}

	if got, want := len(clock.waits), 315; got != want {
		t.Fatalf("session ended early: minute waits=%d want=%d", got, want)
	}
	if got, want := executor.hasPositionChecks, 317; got != want {
		t.Fatalf("session skipped day-long position checks: checks=%d want=%d", got, want)
	}
	if !clock.now.Equal(taipeiTime(t, "2026-08-14T13:45:00+08:00")) {
		t.Fatalf("session ended at %s, want 13:45", clock.now.Format(time.RFC3339))
	}
	if !result.IntradayRechecked || !result.EndOfDayFlat || !result.Reconciled || result.FillCount != 0 {
		t.Fatalf("unexpected full-day cash result: %+v", result)
	}
}

func TestSessionFlattensWhenMaximumLossIsReachedAndStillPerformsIntradayReview(t *testing.T) {
	at := taipeiTime(t, "2026-08-14T08:30:00+08:00")
	executor := &recordingExecutor{lossExceeded: true}
	session, err := NewSession(SessionDependencies{
		Executor: executor,
		Review:   fixedReview{decision: sessionDecision(at.Add(150*time.Minute), PhaseIntraday, ActionHold, "first")},
		Clock:    &sessionClock{now: at},
		Observer: &recordingSessionObserver{},
	})
	if err != nil {
		t.Fatal(err)
	}
	result, err := session.Run(context.Background(), SessionRequest{Premarket: sessionDecision(at, PhasePremarket, ActionEnter, "first"), OpenAt: at.Add(17 * time.Minute), ReviewAt: at.Add(150 * time.Minute), CloseAt: at.Add(4*time.Hour + 55*time.Minute), PollInterval: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	if !equalStrings(executor.operations, []string{"open:first", "close:protective_stop", "reconcile"}) {
		t.Fatalf("operations=%v", executor.operations)
	}
	if result.ExitReason != "protective_stop" || !result.IntradayRechecked || !result.EndOfDayFlat || !result.Reconciled || result.FillCount != 2 {
		t.Fatalf("unexpected result: %+v", result)
	}
}

func TestIntradayReviewPreservesTrialFrozenLossLimit(t *testing.T) {
	at := taipeiTime(t, "2026-08-14T11:00:00+08:00")
	premarket := sessionDecision(at, PhasePremarket, ActionEnter, "trial")
	review := sessionDecision(at, PhaseIntraday, ActionHold, "trial")
	for _, maximumLoss := range []float64{3800, 6000} {
		premarket.Limits.MaximumPlannedLossTWD = maximumLoss
		review.Limits.MaximumPlannedLossTWD = maximumLoss
		if !validIntradayReview(review, premarket) {
			t.Fatalf("trial frozen loss %.0f should be preserved", maximumLoss)
		}
		review.Limits.MaximumPlannedLossTWD = maximumLoss - 1
		if validIntradayReview(review, premarket) {
			t.Fatalf("mismatched trial frozen loss %.0f accepted", maximumLoss)
		}
		review.Limits.MaximumPlannedLossTWD = maximumLoss
	}
}

type recordingExecutor struct {
	position          *StrategyBinding
	operations        []string
	lossExceeded      bool
	hasPositionChecks int
}

func (e *recordingExecutor) Open(_ context.Context, decision Decision) (int, error) {
	copy := decision.Strategy
	e.position = &copy
	e.operations = append(e.operations, "open:"+copy.ID)
	return 1, nil
}
func (e *recordingExecutor) Close(_ context.Context, reason string) (int, error) {
	if e.position == nil {
		return 0, nil
	}
	e.position = nil
	e.operations = append(e.operations, "close:"+reason)
	return 1, nil
}
func (e *recordingExecutor) HasPosition(context.Context) (bool, error) {
	e.hasPositionChecks++
	return e.position != nil, nil
}
func (e *recordingExecutor) CancelPending(context.Context, string) error { return nil }
func (e *recordingExecutor) LossExceeded(context.Context, float64) (bool, error) {
	return e.lossExceeded, nil
}
func (e *recordingExecutor) Reconcile(context.Context) (bool, error) {
	e.operations = append(e.operations, "reconcile")
	return e.position == nil, nil
}
func (e *recordingExecutor) ObservedFillCount() int                        { return 0 }
func (e *recordingExecutor) IntradayCheck(context.Context, Decision) error { return nil }

type fixedReview struct {
	decision Decision
	err      error
}

type recordingSessionObserver struct {
	states     []string
	failAdvice bool
}

func (o *recordingSessionObserver) Record(_ context.Context, state string, _ map[string]any, _ time.Time) error {
	if o.failAdvice && state == "intraday_advice_observed" {
		return errors.New("advice journal unavailable")
	}
	o.states = append(o.states, state)
	return nil
}

func (r fixedReview) Decision(context.Context, time.Time) (Decision, error) { return r.decision, r.err }

type sessionClock struct {
	now   time.Time
	waits []time.Time
}

func (c *sessionClock) Now() time.Time { return c.now }
func (c *sessionClock) Wait(_ context.Context, at time.Time) error {
	c.now = at
	c.waits = append(c.waits, at)
	return nil
}

func sessionDecision(at time.Time, phase Phase, action Action, strategy string) Decision {
	automation := PremarketAutomationID
	if phase == PhaseIntraday {
		automation = IntradayAutomationID
	}
	decision := Decision{SchemaVersion: 2, CycleID: "agent-paper-" + at.Format("20060102"), TradingDate: at.Format(time.DateOnly), Phase: phase, IssuedAt: at, ExpiresAt: at.Add(10 * time.Minute), AutomationID: automation, Action: action, Rationale: "session test", Limits: Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}
	if strategy != "" {
		decision.Strategy = StrategyBinding{ID: strategy, Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: testSHA, StateSHA256: testSHA}
		decision.Signal = SignalBinding{SignalID: "sig-test", ArtifactSHA256: testSHA, RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: OpeningGapGuard{ExecutionDate: at.Format(time.DateOnly), Contract: "202608", PriorClose: 100, MaximumDirectionalGapReturn: 0.02}, StrategyStopDistancePoints: 100, ProtectiveStopDistancePoints: 100}
		decision.Side = SideBuy
	}
	return decision
}

func equalStrings(left, right []string) bool {
	if len(left) != len(right) {
		return false
	}
	for index := range left {
		if left[index] != right[index] {
			return false
		}
	}
	return true
}
