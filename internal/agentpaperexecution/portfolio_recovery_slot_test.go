package agentpaperexecution

import (
	"context"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

type recoverySlotBroker struct {
	portfolioBrokerFixture
	known    map[string]bool
	verified int
}

func (b *recoverySlotBroker) KnownOrder(id string) bool { return b.known[id] }
func (b *recoverySlotBroker) VerifyCancelledClose(context.Context, string, Side) error {
	b.verified++
	return nil
}

func TestBrokerRecoverySlotIsSharedAcrossLanesAndSessions(t *testing.T) {
	const cycle = "agent-paper-20261013"
	for _, test := range []struct {
		lane            multidaypaper.Lane
		session, suffix string
	}{
		{multidaypaper.DayLane, "day", "-day-exit"}, {multidaypaper.DayLane, "night", "-exit"}, {multidaypaper.MultiDayLane, "day", "-multi-day-exit"}, {multidaypaper.MultiDayLane, "night", "-multi-day-exit"},
	} {
		t.Run(string(test.lane)+"_"+test.session, func(t *testing.T) {
			primary := cycle + test.suffix
			recovery := cycle + "-recovery-exit"
			for _, occupied := range []bool{false, true} {
				b := &recoverySlotBroker{known: map[string]bool{primary: true, recovery: occupied}}
				c := &PortfolioCaller{config: PortfolioCallerConfig{CycleID: cycle, Broker: b}}
				request := paperrisk.TMFPortfolioRequest{CloseLane: test.lane}
				request.Risk.Order.Session = paperrisk.TMFTradingSession(test.session)
				request.Risk.Order.Side = "Sell"
				id, err := c.closeClientOrderID(context.Background(), primary, request)
				if occupied {
					if err == nil || id != "" || b.verified != 0 {
						t.Fatal("occupied cycle slot was adopted or reverified")
					}
				} else if err != nil || id != recovery || b.verified != 1 {
					t.Fatal("did not use shared recovery slot after proof")
				}
				// A colliding primary from another lane/session cannot grant recovery.
				wrong := cycle + "-day-exit"
				if wrong == primary {
					wrong = cycle + "-multi-day-exit"
				}
				b.known[wrong] = true
				b.verified = 0
				if _, err = c.closeClientOrderID(context.Background(), wrong, request); err == nil || b.verified != 0 {
					t.Fatal("wrong primary identity granted recovery")
				}
			}
		})
	}
}
