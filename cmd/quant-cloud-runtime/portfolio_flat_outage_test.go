package main

import (
	"context"
	"errors"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

// Owner decision 2026-11-12 (section 5 rule 1): a flat account whose Broker
// does not answer skips the step at every time point. These are the shapes of
// 10/30, 11/4, 11/10 and 11/11: 0 lots, the snapshot read never comes back,
// and before this change the close, the reconciliation, the finalize or the
// entry failed and ended behind the Recovery Gate.
func TestFlatAccountSkipsEveryStepWhileTheBrokerIsSilent(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	t.Setenv("AIQL_IMAGE_DIGEST", f.config.RunningImageDigest)
	if _, err := reconcilePortfolioWithBroker(context.Background(), f.config, f.factory); err != nil {
		t.Fatal(err)
	}
	revision := f.ledger(t).Revision
	skipped := func(name string, output map[string]any, err error) {
		t.Helper()
		if err != nil || output["status"] != agentpaperexecution.FlatBrokerUnavailable || output["day_lane_flat"] != true || output["multi_day_held"] != false || output["pending_order"] != false || output["simulation"] != true || output["live_effect"] != "none" {
			t.Fatalf("%s: output=%v err=%v", name, output, err)
		}
		if ledger := f.ledger(t); ledger.Revision != revision || ledger.Pending != nil || f.submissions() != 0 {
			t.Fatalf("%s wrote the ledger or reached the order book: revision=%d submissions=%d", name, ledger.Revision, f.submissions())
		}
	}
	f.brokerSilent = true

	// The entry minute: a proven pre-submission terminal, never an unknown
	// command. No intent, no order identity at the Broker.
	_, err := openPortfolioWithBroker(context.Background(), f.config, f.factory)
	var notSubmitted *portfolioNotSubmittedError
	if !errors.As(err, &notSubmitted) || notSubmitted.code != agentpaperexecution.FlatBrokerUnavailable || !errors.Is(err, agentpaperexecution.ErrFlatBrokerUnavailable) {
		t.Fatalf("entry during the outage: err=%v", err)
	}
	if ledger := f.ledger(t); ledger.Revision != revision || ledger.Pending != nil || f.submissions() != 0 {
		t.Fatalf("entry during the outage left an intent or an order: revision=%d submissions=%d", ledger.Revision, f.submissions())
	}

	// The risk poll, past the flat heartbeat so it does read.
	f.clock(11, 0)
	output, err := pollPortfolioRiskWithBroker(context.Background(), f.config, f.factory)
	skipped("poll", output, err)
	if output["risk_action"] != agentpaperexecution.FlatBrokerUnavailable {
		t.Fatalf("poll risk action=%v", output["risk_action"])
	}

	// 13:43 session-end close, 13:44 safety retry, failure-safety reconcile.
	f.clock(13, 43)
	f.config.CloseReason = "session_end"
	output, err = closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	skipped("13:43 close", output, err)
	f.clock(13, 44)
	f.config.CloseReason = "safety_flatten"
	output, err = closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	skipped("13:44 close", output, err)
	output, err = reconcilePortfolioWithBroker(context.Background(), f.config, f.factory)
	skipped("reconcile", output, err)

	// The finalize wake does not record the close while the Broker is silent,
	// and records it on the first wake after the Broker answers.
	f.clock(13, 45)
	output, err = closePortfolioSessionWithBroker(context.Background(), f.config, f.factory)
	skipped("finalize", output, err)
	f.brokerSilent = false
	f.clock(13, 46)
	output, err = closePortfolioSessionWithBroker(context.Background(), f.config, f.factory)
	if err != nil || output["status"] != "session_closed" || f.ledger(t).Revision <= revision {
		t.Fatalf("finalize after the Broker answered: output=%v err=%v", output, err)
	}
}

// With a lot held the same silence is not skipped: the close and the
// reconciliation fail as before and the Host's safety path takes over.
func TestHeldAccountStillFailsWhileTheBrokerIsSilent(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	t.Setenv("AIQL_IMAGE_DIGEST", f.config.RunningImageDigest)
	f.open(t, false)
	if len(f.ledger(t).State.Book().Day) != 1 {
		t.Fatal("fixture did not open a day lot")
	}
	f.brokerSilent = true
	f.clock(11, 0)
	if output, err := pollPortfolioRiskWithBroker(context.Background(), f.config, f.factory); err == nil {
		t.Fatalf("held poll was skipped: %v", output)
	}
	f.clock(13, 43)
	f.config.CloseReason = "session_end"
	if output, err := closePortfolioDayWithBroker(context.Background(), f.config, f.factory); err == nil {
		t.Fatalf("held close was skipped: %v", output)
	}
	if output, err := reconcilePortfolioWithBroker(context.Background(), f.config, f.factory); err == nil {
		t.Fatalf("held reconcile was skipped: %v", output)
	}
	f.clock(13, 45)
	if output, err := closePortfolioSessionWithBroker(context.Background(), f.config, f.factory); err == nil {
		t.Fatalf("held finalize was skipped: %v", output)
	}
	if len(f.ledger(t).State.Book().Day) != 1 {
		t.Fatal("the held lot disappeared from the ledger")
	}
}

// The safety path runs because something already failed. When that something
// was a read that answered and disagreed with the ledger, the ledger still
// says 0 lots; a Broker that then goes silent must not be skipped, or the
// Host would end its safety run clean over an account nobody reconciled.
func TestSilenceAfterADisagreeingReadIsNotSkipped(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	t.Setenv("AIQL_IMAGE_DIGEST", f.config.RunningImageDigest)
	if _, err := reconcilePortfolioWithBroker(context.Background(), f.config, f.factory); err != nil {
		t.Fatal(err)
	}
	// The Broker reports a lot the ledger does not own.
	f.update(map[string]any{"net": 1, "entry": 45000})
	f.clock(11, 0)
	if output, err := pollPortfolioRiskWithBroker(context.Background(), f.config, f.factory); err == nil {
		t.Fatalf("a disagreeing read passed the poll: %v", output)
	}
	if ledger := f.ledger(t); len(ledger.State.Book().Day) != 0 || len(ledger.State.Book().MultiDay) != 0 || ledger.Pending != nil {
		t.Fatal("fixture: the ledger should still look flat")
	}

	// failure-safety: the Broker stops answering.
	f.brokerSilent = true
	f.clock(11, 1)
	f.config.CloseReason = "safety_flatten"
	if output, err := closePortfolioDayWithBroker(context.Background(), f.config, f.factory); err == nil {
		t.Fatalf("safety close was skipped over a disputed account: %v", output)
	}
	if output, err := reconcilePortfolioWithBroker(context.Background(), f.config, f.factory); err == nil {
		t.Fatalf("safety reconcile was skipped over a disputed account: %v", output)
	}
	if _, err := openPortfolioWithBroker(context.Background(), f.config, f.factory); errors.Is(err, agentpaperexecution.ErrFlatBrokerUnavailable) {
		t.Fatalf("entry over a disputed account was reported as a flat outage: %v", err)
	}
	if f.submissions() != 0 {
		t.Fatal("an order was sent")
	}

	// Only a read that answers and agrees restores the flat rule.
	f.brokerSilent = false
	f.update(map[string]any{"net": 0, "entry": 0})
	if _, err := reconcilePortfolioWithBroker(context.Background(), f.config, f.factory); err != nil {
		t.Fatalf("reconcile after the account agreed: %v", err)
	}
	f.brokerSilent = true
	output, err := reconcilePortfolioWithBroker(context.Background(), f.config, f.factory)
	if err != nil || output["status"] != agentpaperexecution.FlatBrokerUnavailable {
		t.Fatalf("flat outage after the account agreed: output=%v err=%v", output, err)
	}
}
