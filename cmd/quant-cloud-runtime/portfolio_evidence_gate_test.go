package main

import (
	"context"
	"errors"
	"os"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func wantEvidenceRefusal(t *testing.T, name string, result map[string]any, err error) {
	t.Helper()
	var failure *portfolioNotSubmittedError
	if !errors.As(err, &failure) || failure.code != "runtime_evidence_invalid" || !errors.Is(err, opsruntime.ErrEventChainInvalid) || result != nil {
		t.Fatalf("%s: result=%v err=%v", name, result, err)
	}
}

// While the Runtime's record of a definitive evidence failure exists beside the
// canonical SQLite, both entry paths refuse before any Broker call with a proven
// pre-submission terminal. Risk polling, the close and the reconciliation keep
// working on the same store so an existing exposure can still be reduced, and
// removing the record (the operator's repair step) lets an accepted entry
// proceed.
func TestOpenRefusesNewRiskWhileTheEvidenceIsRecordedInvalid(t *testing.T) {
	t.Run("signal open", func(t *testing.T) {
		f := newLifecycleFixture(t, agentpaperexecution.Buy)
		if err := opsruntime.InvalidateChainMark(f.config.DBPath, "fixture: integrity_check reported a damaged index"); err != nil {
			t.Fatal(err)
		}
		result, err := openPortfolioWithBroker(context.Background(), f.config, f.factory)
		wantEvidenceRefusal(t, "open", result, err)
		if f.submissions() != 0 {
			t.Fatal("a refused entry must not reach the Broker")
		}
	})
	t.Run("accepted daily open", func(t *testing.T) {
		f := newLifecycleFixture(t, agentpaperexecution.Buy)
		f.acceptEntry(t, agentpaperexecution.Buy)
		if err := opsruntime.InvalidateChainMark(f.config.DBPath, "fixture: integrity_check reported a damaged index"); err != nil {
			t.Fatal(err)
		}
		result, err := openDailyPortfolioWithBroker(context.Background(), f.config, f.factory)
		wantEvidenceRefusal(t, "open-daily", result, err)
		if f.submissions() != 0 {
			t.Fatal("a refused entry must not reach the Broker")
		}
		if err = os.Remove(opsruntime.ChainInvalidPath(f.config.DBPath)); err != nil {
			t.Fatal(err)
		}
		f.openAccepted(t)
		// The exposure now exists; a failure recorded afterwards must leave every
		// risk-reducing path working.
		if err = opsruntime.InvalidateChainMark(f.config.DBPath, "fixture: event chain row 3 rewritten"); err != nil {
			t.Fatal(err)
		}
		f.poll(t, false)
		f.clock(13, 43)
		f.step(t, "close_with_invalid_evidence", func() (map[string]any, error) {
			return closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
		}, false)
		f.step(t, "reconcile_with_invalid_evidence", func() (map[string]any, error) {
			return reconcilePortfolioWithBroker(context.Background(), f.config, f.factory)
		}, false)
		if len(f.ledger(t).State.Book().Day) > 0 {
			t.Fatal("the close must flatten the day lane with the record present")
		}
	})
}

// An offset exit by order adds an account contract, so a recorded evidence
// failure turns it back into the virtual pair close.
func TestOffsetExitByOrderNeedsVerifiedEvidence(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	program, err := loadPortfolioConfig(f.config, false)
	if err != nil {
		t.Fatal(err)
	}
	if !portfolioOffsetExitByOrder(context.Background(), program, f.config.DBPath) {
		t.Fatal("a verified chain refused the offset exit")
	}
	if err = opsruntime.InvalidateChainMark(f.config.DBPath, "fixture: event chain row 3 rewritten"); err != nil {
		t.Fatal(err)
	}
	if portfolioOffsetExitByOrder(context.Background(), program, f.config.DBPath) {
		t.Fatal("an invalid chain allowed an offset exit by order")
	}
	reducing, err := loadPortfolioConfig(f.config, true)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.Remove(opsruntime.ChainInvalidPath(f.config.DBPath)); err != nil {
		t.Fatal(err)
	}
	if portfolioOffsetExitByOrder(context.Background(), reducing, f.config.DBPath) {
		t.Fatal("the risk-reducing scope allowed an offset exit by order")
	}
}
