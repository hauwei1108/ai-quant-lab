//go:build linux

package main

import (
	"context"
	"errors"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

// The day finalize wake repeats from 13:45 to 14:59. After the first wake has
// recorded the close and counted the trading date, every later wake is
// answered from the canonical ledger: no Broker process, no new events.
func TestDayFinalizeRepeatAnswersFromTheLedgerWithoutABroker(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	t.Setenv("AIQL_IMAGE_DIGEST", f.config.RunningImageDigest)
	f.clock(13, 45)
	first, err := closePortfolioSessionWithBroker(context.Background(), f.config, f.factory)
	if err != nil || first["status"] != "session_closed" || first["already_closed"] != nil {
		t.Fatalf("first finalize=%v err=%v", first, err)
	}
	revision := f.ledger(t).Revision
	if revision == 0 || first["ledger_revision"] != revision {
		t.Fatalf("first finalize did not record the close: %v revision=%d", first, revision)
	}
	brokers := 0
	failing := func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		brokers++
		return nil, errors.New("a recorded close must not create a Broker")
	}
	for _, minute := range []int{46, 47, 59} {
		f.clock(13, minute)
		repeated, err := closePortfolioSessionWithBroker(context.Background(), f.config, failing)
		if err != nil || repeated["status"] != "session_closed" || repeated["already_closed"] != true || repeated["ledger_revision"] != revision || repeated["day_lane_flat"] != true || repeated["pending_order"] != false {
			t.Fatalf("13:%02d finalize=%v err=%v", minute, repeated, err)
		}
	}
	if brokers != 0 || f.ledger(t).Revision != revision || f.submissions() != 0 {
		t.Fatalf("repeated finalize touched the Broker or the ledger: brokers=%d revision=%d submissions=%d", brokers, f.ledger(t).Revision, f.submissions())
	}
	// Nothing else polls the Broker between the day close and the night open,
	// so once the snapshot heartbeat has elapsed the repeat reconciles with the
	// Broker again and appends that reconciliation; the next repeat within the
	// heartbeat is answered from the ledger once more.
	f.clock(14, 1)
	again, err := closePortfolioSessionWithBroker(context.Background(), f.config, f.factory)
	if err != nil || again["status"] != "session_closed" || again["already_closed"] != nil || f.ledger(t).Revision <= revision || f.submissions() != 0 {
		t.Fatalf("14:01 finalize=%v err=%v revision=%d submissions=%d", again, err, f.ledger(t).Revision, f.submissions())
	}
	revision = f.ledger(t).Revision
	f.clock(14, 10)
	if repeated, err := closePortfolioSessionWithBroker(context.Background(), f.config, failing); err != nil || repeated["already_closed"] != true || f.ledger(t).Revision != revision || brokers != 0 {
		t.Fatalf("14:10 finalize=%v err=%v revision=%d brokers=%d", repeated, err, f.ledger(t).Revision, brokers)
	}
}
