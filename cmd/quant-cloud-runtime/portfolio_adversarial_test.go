package main

import (
	"context"
	"fmt"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

func (f *lifecycleFixture) rejectUnownedExposure(t *testing.T, initialized bool, exposure string) {
	if initialized {
		if _, err := reconcilePortfolioWithBroker(context.Background(), f.config, f.factory); err != nil {
			t.Fatal(err)
		}
	}
	if exposure == "position" {
		f.update(map[string]any{"net": 1, "entry": 45000})
	} else {
		status := "Submitted"
		if exposure == "unknown_order" {
			status = "Unrecognised"
		}
		f.update(map[string]any{"trades": []map[string]any{{"id": "external", "custom_field": "unowned", "action": "Buy", "price": 45000, "filled_at": f.at.Format("2006-01-02T15:04:05Z07:00"), "status": status}}})
	}
	f.clock(13, 43)
	f.step(t, "unowned_"+exposure+"_rejected", func() (map[string]any, error) {
		return closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	}, true)
	if f.submissions() != 0 {
		t.Fatal("unowned exposure caused a new order")
	}
}

func TestAdversarialCloseRequiresBrokerReconciliation(t *testing.T) {
	for _, initialized := range []bool{false, true} {
		for _, exposure := range []string{"position", "active_order", "unknown_order"} {
			t.Run(fmt.Sprintf("initialized_%t_%s", initialized, exposure), func(t *testing.T) {
				newLifecycleFixture(t, agentpaperexecution.Buy).rejectUnownedExposure(t, initialized, exposure)
			})
		}
	}
}

func (f *lifecycleFixture) cancelledCloseRecovery(t *testing.T, blocked string) {
	f.open(t, false)
	count := 1
	if blocked == "recovery_cancelled" {
		count = 2
	}
	f.update(map[string]any{"cancel_close_count": count})
	f.clock(13, 43)
	f.step(t, "primary_cancelled", func() (map[string]any, error) {
		return closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	}, true)
	if f.submissions() != 2 || f.state()["net"] != float64(1) {
		t.Fatal("primary cancellation fixture failed")
	}
	if blocked == "account_mismatch" {
		f.update(map[string]any{"net": 2})
	}
	if blocked == "active_order" {
		state := f.state()
		trades := state["trades"].([]any)
		trades = append(trades, map[string]any{"id": "external", "custom_field": "unowned", "action": "Buy", "price": 45000, "filled_at": f.at.Format("2006-01-02T15:04:05Z07:00"), "status": "Submitted"})
		f.update(map[string]any{"trades": trades})
	}
	f.clock(13, 44)
	f.config.CloseReason = "safety_flatten"
	f.step(t, "bounded_recovery", func() (map[string]any, error) {
		return closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
	}, blocked != "")
	if blocked != "" {
		want := 2
		if blocked == "recovery_cancelled" {
			want = 3
		}
		f.step(t, "repeat_recovery_blocked", func() (map[string]any, error) {
			return closePortfolioDayWithBroker(context.Background(), f.config, f.factory)
		}, true)
		if f.submissions() != want || len(f.ledger(t).State.Book().Day) == 0 {
			t.Fatal("unsafe recovery resent or lost ownership")
		}
		return
	}
	if f.submissions() != 3 || f.state()["net"] != float64(0) {
		t.Fatal("backup did not flatten exactly once")
	}
	f.backupAndFinalize(t)
	if f.submissions() != 3 {
		t.Fatal("duplicate backup/EOD repeated recovery")
	}
}

func TestAdversarialCancelledExitCanRecover(t *testing.T) {
	for _, blocked := range []string{"", "recovery_cancelled", "account_mismatch", "active_order"} {
		t.Run("guard_"+blocked, func(t *testing.T) { newLifecycleFixture(t, agentpaperexecution.Buy).cancelledCloseRecovery(t, blocked) })
	}
}

func (f *lifecycleFixture) contradictoryFillRecovery(t *testing.T) {
	f.update(map[string]any{"contradictory_fill": true})
	f.open(t, true)
	if f.ledger(t).Pending == nil || f.submissions() != 1 {
		t.Fatal("contradictory SDK status erased pending ownership")
	}
	f.update(map[string]any{"contradictory_fill": false})
	f.clock(8, 48)
	f.step(t, "consistent_original_fill_recovered", func() (map[string]any, error) {
		return recoverPortfolioWithBroker(context.Background(), f.config, f.factory)
	}, false)
	if f.submissions() != 1 || f.ledger(t).Pending != nil || len(f.ledger(t).State.Book().Day) == 0 {
		t.Fatal("recovery resent or lost original fill")
	}
	f.finish(t)
	if f.submissions() != 2 {
		t.Fatal("recovered fill did not close exactly once")
	}
}
func TestAdversarialCancelledStatusWithFillCannotErasePending(t *testing.T) {
	newLifecycleFixture(t, agentpaperexecution.Buy).contradictoryFillRecovery(t)
}
