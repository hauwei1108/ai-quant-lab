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

func TestBrokerRecoverySlotIsOneAttemptPerIdentity(t *testing.T) {
	const cycle = "agent-paper-20261013"
	for _, test := range []struct {
		lane                      multidaypaper.Lane
		session, suffix, recovery string
	}{
		{multidaypaper.DayLane, "day", "-day-exit-3", "-recovery-exit-3"}, {multidaypaper.DayLane, "night", "-exit", "-recovery-exit"},
		{multidaypaper.MultiDayLane, "day", "-multi-day-exit-2", "-recovery-exit-2"}, {multidaypaper.MultiDayLane, "night", "-multi-day-exit-1", "-recovery-exit-1"},
	} {
		t.Run(string(test.lane)+"_"+test.session, func(t *testing.T) {
			primary := cycle + test.suffix
			recovery := cycle + test.recovery
			book := multidaypaper.Book{}
			held := multidaypaper.Position{PositionID: "held", Lane: test.lane}
			if test.lane == multidaypaper.DayLane {
				book.Day = []multidaypaper.Position{held}
			} else {
				book.MultiDay = []multidaypaper.Position{held}
			}
			for _, occupied := range []bool{false, true} {
				b := &recoverySlotBroker{known: map[string]bool{primary: true, recovery: occupied}}
				c := &PortfolioCaller{config: PortfolioCallerConfig{CycleID: cycle, Broker: b}}
				request := paperrisk.TMFPortfolioRequest{ClosePositionID: "held"}
				request.Risk.Order.Session = paperrisk.TMFTradingSession(test.session)
				request.Risk.Order.Side = "Sell"
				id, err := c.closeClientOrderID(context.Background(), primary, request, book)
				if occupied {
					if err == nil || id != "" || b.verified != 0 {
						t.Fatal("occupied recovery identity was adopted or reverified")
					}
				} else if err != nil || id != recovery || b.verified != 1 {
					t.Fatal("did not use the recovery identity after proof")
				}
				// A colliding primary from another lane/session cannot grant recovery.
				wrong := cycle + "-exit"
				if wrong == primary {
					wrong = cycle + "-multi-day-exit-1"
				}
				b.known[wrong] = true
				b.verified = 0
				if _, err = c.closeClientOrderID(context.Background(), wrong, request, book); err == nil || b.verified != 0 {
					t.Fatal("wrong primary identity granted recovery")
				}
			}
		})
	}
}

func TestDayLotRecoveryNeverConsumesAnotherStrategysSlot(t *testing.T) {
	const cycle = "agent-paper-20261013"
	book := multidaypaper.Book{Day: []multidaypaper.Position{{PositionID: "held", Lane: multidaypaper.DayLane}}}
	b := &recoverySlotBroker{known: map[string]bool{cycle + "-day-exit-2": true, cycle + "-recovery-exit-1": true}}
	c := &PortfolioCaller{config: PortfolioCallerConfig{CycleID: cycle, Broker: b}}
	request := paperrisk.TMFPortfolioRequest{ClosePositionID: "held"}
	request.Risk.Order.Session = paperrisk.TMFTradingSessionDay
	request.Risk.Order.Side = "Sell"
	if id, err := c.closeClientOrderID(context.Background(), cycle+"-day-exit-2", request, book); err != nil || id != cycle+"-recovery-exit-2" {
		t.Fatalf("slot 2 recovery = %q err=%v", id, err)
	}
	b.known[cycle+"-day-exit-10"] = true
	if _, err := c.closeClientOrderID(context.Background(), cycle+"-day-exit-10", request, book); err == nil {
		t.Fatal("an identity outside the program slots granted recovery")
	}
}
