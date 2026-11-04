package paperday

import (
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// PortfolioWork is a due operation, never an authorization to submit an order.
// The Runtime still validates the exact Program, Signal, Risk and Broker state.
type PortfolioWork struct {
	Kind        string    `json:"kind"`
	Session     string    `json:"session"`
	TradingDate string    `json:"trading_date"`
	ScheduledAt time.Time `json:"scheduled_at"`
	DeadlineAt  time.Time `json:"deadline_at"`
	Independent bool      `json:"independent"`
	CloseReason string    `json:"close_reason,omitempty"`
}

const PortfolioTickTimeout = 10 * time.Minute

// SignalUnit is the systemd service the tick starts for the 08:15 signal.
const SignalUnit = "aiql-agent-paper-signal"

// MultiDayOpenKind is the month-end multi-day lane entry work. It is due only
// in the day entry minute of a month's last trading date and, like "open",
// never replays later.
const MultiDayOpenKind = "open-multi-day"

// ChannelBreakoutOpenKind is T1's multi-day lane entry work: due in the day
// entry minute of every trading date, after the month-end entry and before
// the day lots, and like "open" never replayed later.
const ChannelBreakoutOpenKind = "open-channel-breakout"

// BasisDeviationOpenKind is B1's multi-day lane entry work, due in the same
// minute right after T1's and before the day lots, never replayed later.
const BasisDeviationOpenKind = "open-basis-deviation"

// OpeningWeaknessOpenKind is D1's own day-lane entry: due only in its frozen
// entry minute (OpeningWeaknessEntry, the bar after the 09:00 observation)
// and, like "open", never replayed later.
const OpeningWeaknessOpenKind = "open-opening-weakness"

// OpeningWeaknessCloseKind closes D1's own day lot at its frozen exit: from
// 13:40 (13:25 on the monthly settlement date) through the minute before the
// day lane's primary flatten, so a wake missed by a long tick is retried
// until the shared 13:43 close takes over. It closes nothing else.
const OpeningWeaknessCloseKind = "close-opening-weakness"

// D1's frozen schedule (workspace/research/cycles/research-20261104-batch-8/
// d1-paper-contract-0.1.0.yaml): the signal reads the bars through 09:00, the
// entry is the 09:01 minute, and the exit is 13:40, or 13:25 on the monthly
// settlement date.
var (
	OpeningWeaknessEntry          = ClockTime{Hour: 9, Minute: 1}
	OpeningWeaknessExit           = ClockTime{Hour: 13, Minute: 40}
	OpeningWeaknessSettlementExit = ClockTime{Hour: 13, Minute: 25}
)

// OpeningWeaknessExitAt is D1's exit minute on a trading date.
func OpeningWeaknessExitAt(calendar tradingcalendar.Calendar, day time.Time) (time.Time, error) {
	settlement, err := calendar.IsMonthlySettlementDate(day)
	if err != nil {
		return time.Time{}, err
	}
	if settlement {
		return OpeningWeaknessSettlementExit.On(day, Taipei()), nil
	}
	return OpeningWeaknessExit.On(day, Taipei()), nil
}

// BasisEvidenceKind captures B1's own TX 13:30 price after the day session
// closed: the completed session's Shioaji minute bars, read only, for the next
// trading date's basis. It never opens or closes a lot; a failure only leaves
// that date without a basis.
const BasisEvidenceKind = "capture-basis-evidence"

// BasisEvidenceDelay is how long after the day close the capture is due, so
// the provider has the whole session.
const BasisEvidenceDelay = 15 * time.Minute

// PortfolioCalendarDate is the physical session date whose calendar year a
// Portfolio tick needs: 00:00-04:59 belongs to the previous day's night.
func PortfolioCalendarDate(now time.Time) time.Time {
	now = now.In(Taipei())
	if now.Hour() < 5 {
		return now.AddDate(0, 0, -1)
	}
	return now
}

// PortfolioWork is the sole executable schedule policy for the Portfolio.
// A normal timer is only a wake-up. It cannot make a missed entry valid.
func (p Plan) PortfolioWork(calendar tradingcalendar.Calendar, now time.Time) ([]PortfolioWork, error) {
	if err := p.Validate(); err != nil {
		return nil, err
	}
	now = now.In(Taipei())
	if PortfolioCalendarDate(now).Year() != calendar.Year() {
		return nil, fmt.Errorf("Portfolio calendar year unavailable")
	}
	minute := now.Truncate(time.Minute)
	hour := now.Hour()
	work := []PortfolioWork{}
	add := func(kind, session, day string, at, deadline time.Time, independent bool, reason string) {
		work = append(work, PortfolioWork{Kind: kind, Session: session, TradingDate: day, ScheduledAt: at, DeadlineAt: deadline, Independent: independent, CloseReason: reason})
	}
	if hour >= 8 && hour < 15 {
		open, err := calendar.IsTradingDate(now)
		if err != nil {
			return nil, err
		}
		if !open {
			return work, nil
		}
		day := now.Format(time.DateOnly)
		if directive, err := p.Resolve(ActionSignal, now); err == nil {
			add(string(ActionSignal), "day", day, directive.DueAt, directive.DeadlineAt, true, "")
		}
		entry := p.Phases.Session.EarliestEntryAt.On(now, Taipei())
		primary := p.Phases.Close.PrimaryFlattenAt.On(now, Taipei())
		secondary := p.Phases.Close.IndependentSafetyAt.On(now, Taipei())
		window, err := calendar.Window(now, "day")
		if err != nil {
			return nil, err
		}
		switch {
		case minute.Equal(entry):
			// Dispatch only in this minute; legitimate in-flight input work keeps
			// the existing bounded tick budget. A later wake never gets an open.
			// On the last trading date of a calendar month the multi-day lane's
			// turn-of-month entry runs first, so its lot is on the book before
			// the day lots are judged against it; the Runtime re-derives the
			// month end and every other entry condition itself.
			monthEnd, err := calendar.IsLastTradingDateOfMonth(now)
			if err != nil {
				return nil, err
			}
			if monthEnd {
				add(MultiDayOpenKind, "day", day, entry, entry.Add(PortfolioTickTimeout), false, "")
			}
			add(ChannelBreakoutOpenKind, "day", day, entry, entry.Add(PortfolioTickTimeout), false, "")
			add(BasisDeviationOpenKind, "day", day, entry, entry.Add(PortfolioTickTimeout), false, "")
			add("open", "day", day, entry, entry.Add(PortfolioTickTimeout), false, "")
		case minute.After(entry) && minute.Before(primary):
			// The minute's poll runs first, so a slow or failed D1 entry never
			// delays or skips the protective stops. D1's exit also runs after
			// the poll. An unresolvable D1 exit time schedules no D1 close and
			// leaves the lot to the 13:43 safety flatten instead of failing the
			// whole minute, which would also drop the poll.
			add("poll-risk", "day", day, minute, minute.Add(time.Minute), false, "")
			if d1Entry := OpeningWeaknessEntry.On(now, Taipei()); minute.Equal(d1Entry) {
				add(OpeningWeaknessOpenKind, "day", day, d1Entry, d1Entry.Add(PortfolioTickTimeout), false, "")
			}
			if d1Exit, err := OpeningWeaknessExitAt(calendar, now); err == nil && !minute.Before(d1Exit) {
				add(OpeningWeaknessCloseKind, "day", day, minute, minute.Add(time.Minute), false, "strategy_exit")
			}
		case minute.Equal(primary):
			add("close", "day", day, primary, window.CloseAt, false, "session_end")
		case minute.Equal(secondary):
			add("close", "day", day, secondary, window.CloseAt, false, "safety_flatten")
		case !minute.Before(window.CloseAt):
			add("finalize", "day", day, window.CloseAt, window.CloseAt.Add(75*time.Minute), false, "")
			// B1's basis capture is market data only; it runs after the
			// finalize so it never delays a Reconcile-bearing retry.
			if capture := window.CloseAt.Add(BasisEvidenceDelay); minute.Equal(capture) {
				add(BasisEvidenceKind, "day", day, capture, capture.Add(PortfolioTickTimeout), false, "")
			}
		}
		return work, nil
	}
	if hour >= 5 && hour < 15 {
		return work, nil
	}
	physical := now
	if hour < 5 {
		physical = physical.AddDate(0, 0, -1)
	}
	open, err := calendar.IsTradingDate(physical)
	if err != nil {
		return nil, err
	}
	if !open {
		return work, nil
	}
	day, err := calendar.ExchangeTradingDateAt(now, "night")
	if err != nil {
		// A closed night or a trading date beyond the loaded calendar year
		// (Dec 31 into an unloaded year) is no night work, never a failed tick.
		return work, nil
	}
	window, err := calendar.Window(day, "night")
	if err != nil {
		return nil, err
	}
	primary, secondary, finish := window.CloseAt.Add(-10*time.Minute), window.CloseAt.Add(-8*time.Minute), window.CloseAt.Add(-5*time.Minute)
	switch {
	case minute.Equal(window.OpenAt):
		add("open", "night", window.TradingDate, window.OpenAt, window.OpenAt.Add(PortfolioTickTimeout), false, "")
	case minute.After(window.OpenAt) && minute.Before(primary):
		add("poll-risk", "night", window.TradingDate, minute, minute.Add(time.Minute), false, "")
	case minute.Equal(primary):
		add("close", "night", window.TradingDate, primary, window.CloseAt, false, "session_end")
	case minute.Equal(secondary):
		add("close", "night", window.TradingDate, secondary, window.CloseAt, false, "session_end")
	case !minute.Before(finish) && minute.Before(window.CloseAt):
		add("finalize", "night", window.TradingDate, finish, window.CloseAt, false, "")
	}
	return work, nil
}

// PortfolioTimers owns the complete normal timer set. The signal worker is an
// independent service dispatched by the tick; it has no catch-up timer.
func (p Plan) PortfolioTimers() ([]TimerSpec, error) {
	if err := p.Validate(); err != nil {
		return nil, err
	}
	start := p.Phases.Signal.DueAt
	cal := fmt.Sprintf("Mon..Fri *-*-* %02d:%02d..59:00 Asia/Taipei\nMon..Fri *-*-* 09..14:*:00 Asia/Taipei\nMon..Fri *-*-* 15..23:*:00 Asia/Taipei\nTue..Sat *-*-* 00..04:*:00 Asia/Taipei", start.Hour, start.Minute)
	return []TimerSpec{{Action: Action("portfolio-tick"), Unit: "aiql-portfolio-paper-tick", Calendar: cal, Persistent: false, TimeoutSeconds: int(PortfolioTickTimeout / time.Second)}}, nil
}
