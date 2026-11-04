package paperday

import (
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func TestPortfolioScheduleNeverReplaysAnExpiredEntry(t *testing.T) {
	p := validTestPlan(t)
	calendar, err := tradingcalendar.Load(filepath.Join(repositoryRoot(t), "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct{ at, kind, session, day string }{
		{"2026-10-16T08:15:00+08:00", "signal", "day", "2026-10-16"},
		{"2026-10-16T08:48:00+08:00", "poll-risk", "day", "2026-10-16"},
		{"2026-10-16T12:38:00+08:00", "poll-risk", "day", "2026-10-16"},
		{"2026-10-16T13:43:00+08:00", "close", "day", "2026-10-16"},
		{"2026-10-16T13:45:00+08:00", "finalize", "day", "2026-10-16"},
		{"2026-10-16T15:00:00+08:00", "open", "night", "2026-10-19"},
		{"2026-10-16T15:01:00+08:00", "poll-risk", "night", "2026-10-19"},
		{"2026-10-17T00:01:00+08:00", "poll-risk", "night", "2026-10-19"},
		{"2026-10-17T04:50:00+08:00", "close", "night", "2026-10-19"},
		{"2026-10-17T04:55:00+08:00", "finalize", "night", "2026-10-19"},
		{"2026-10-17T04:56:00+08:00", "finalize", "night", "2026-10-19"},
		{"2026-10-17T04:59:00+08:00", "finalize", "night", "2026-10-19"},
	} {
		t.Run(tc.at, func(t *testing.T) {
			at, _ := time.Parse(time.RFC3339, tc.at)
			work, err := p.PortfolioWork(calendar, at)
			if err != nil || len(work) != 1 || work[0].Kind != tc.kind || work[0].Session != tc.session || work[0].TradingDate != tc.day {
				t.Fatalf("work=%+v err=%v", work, err)
			}
		})
	}
	// Fifteen minutes after the day close B1's basis capture runs once, after
	// the day's finalize; the minutes around it stay finalize only.
	capture, _ := time.Parse(time.RFC3339, "2026-10-16T14:00:00+08:00")
	work, err := p.PortfolioWork(calendar, capture)
	if err != nil || len(work) != 2 || work[0].Kind != "finalize" || work[1].Kind != BasisEvidenceKind || work[1].Session != "day" || work[1].TradingDate != "2026-10-16" || !work[1].ScheduledAt.Equal(capture) || !work[1].DeadlineAt.Equal(capture.Add(PortfolioTickTimeout)) || work[1].Independent {
		t.Fatalf("basis capture work=%+v err=%v", work, err)
	}
	for _, stamp := range []string{"2026-10-16T13:59:00+08:00", "2026-10-16T14:01:00+08:00"} {
		at, _ := time.Parse(time.RFC3339, stamp)
		if work, err := p.PortfolioWork(calendar, at); err != nil || len(work) != 1 || work[0].Kind != "finalize" {
			t.Fatalf("basis capture outside its minute: %s %+v %v", stamp, work, err)
		}
	}
	// Every trading date's entry minute runs T1's then B1's multi-day entry
	// before the day entry; the last trading date of a month adds E1's entry first.
	entry, _ := time.Parse(time.RFC3339, "2026-10-16T08:47:00+08:00")
	work, err = p.PortfolioWork(calendar, entry)
	if err != nil || len(work) != 3 || work[0].Kind != ChannelBreakoutOpenKind || work[1].Kind != BasisDeviationOpenKind || work[2].Kind != "open" || work[0].Session != "day" || work[0].TradingDate != "2026-10-16" || !work[0].ScheduledAt.Equal(work[2].ScheduledAt) || !work[0].DeadlineAt.Equal(work[2].DeadlineAt) || !work[1].ScheduledAt.Equal(work[2].ScheduledAt) || work[0].Independent {
		t.Fatalf("entry work=%+v err=%v", work, err)
	}
	monthEnd, _ := time.Parse(time.RFC3339, "2026-11-30T08:47:00+08:00")
	work, err = p.PortfolioWork(calendar, monthEnd)
	if err != nil || len(work) != 4 || work[0].Kind != MultiDayOpenKind || work[1].Kind != ChannelBreakoutOpenKind || work[2].Kind != BasisDeviationOpenKind || work[3].Kind != "open" || work[0].Session != "day" || work[0].TradingDate != "2026-11-30" || !work[0].ScheduledAt.Equal(work[3].ScheduledAt) || !work[0].DeadlineAt.Equal(work[3].DeadlineAt) || work[0].Independent {
		t.Fatalf("month-end work=%+v err=%v", work, err)
	}
	for _, stamp := range []string{"2026-11-30T08:48:00+08:00", "2026-11-27T08:47:00+08:00", "2026-12-30T08:47:00+08:00"} {
		at, _ := time.Parse(time.RFC3339, stamp)
		work, err := p.PortfolioWork(calendar, at)
		if err != nil || len(work) == 0 || work[0].Kind == MultiDayOpenKind {
			t.Fatalf("multi-day entry outside the month-end entry minute: %s %+v %v", stamp, work, err)
		}
	}
	yearEnd, _ := time.Parse(time.RFC3339, "2026-12-31T08:47:00+08:00")
	if work, err := p.PortfolioWork(calendar, yearEnd); err != nil || len(work) != 4 || work[0].Kind != MultiDayOpenKind {
		t.Fatalf("December month end needs no next-year calendar: %+v %v", work, err)
	}
	for _, stamp := range []string{"2026-10-17T05:00:00+08:00", "2026-10-17T08:47:00+08:00", "2026-10-18T15:00:00+08:00"} {
		at, _ := time.Parse(time.RFC3339, stamp)
		work, err := p.PortfolioWork(calendar, at)
		if err != nil || len(work) != 0 {
			t.Fatalf("closed session produced work: %s %+v %v", stamp, work, err)
		}
	}
}

func TestPortfolioNightIntoAnUnloadedYearIsNoWork(t *testing.T) {
	p := validTestPlan(t)
	calendar, err := tradingcalendar.Load(filepath.Join(repositoryRoot(t), "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	for _, stamp := range []string{"2026-12-31T15:00:00+08:00", "2027-01-01T00:30:00+08:00"} {
		at, _ := time.Parse(time.RFC3339, stamp)
		if got := PortfolioCalendarDate(at).Year(); got != 2026 {
			t.Fatalf("%s needs calendar year %d", stamp, got)
		}
		work, err := p.PortfolioWork(calendar, at)
		if err != nil || len(work) != 0 {
			t.Fatalf("%s: work=%+v err=%v", stamp, work, err)
		}
	}
}

func TestPortfolioDecisionWorkDoesNotOwnTheRiskWorker(t *testing.T) {
	p := validTestPlan(t)
	calendar, err := tradingcalendar.Load(filepath.Join(repositoryRoot(t), "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	at, _ := time.Parse(time.RFC3339, "2026-10-16T08:15:00+08:00")
	work, err := p.PortfolioWork(calendar, at)
	if err != nil || len(work) != 1 || work[0].Kind != string(ActionSignal) || !work[0].Independent {
		t.Fatalf("signal must be independently dispatched: %+v %v", work, err)
	}
	// The retired 11:00 intraday step dispatches nothing; only the Risk
	// worker runs mid-session.
	at, _ = time.Parse(time.RFC3339, "2026-10-16T11:00:00+08:00")
	work, err = p.PortfolioWork(calendar, at)
	if err != nil || len(work) != 1 || work[0].Kind != "poll-risk" {
		t.Fatalf("11:00 must dispatch only the Risk worker: %+v %v", work, err)
	}
	timers, err := p.PortfolioTimers()
	if err != nil || len(timers) != 1 || timers[0].Persistent || timers[0].Unit != "aiql-portfolio-paper-tick" {
		t.Fatalf("unexpected normal timer set: %+v %v", timers, err)
	}
}

// D1's entry runs once in its 09:01 minute, before that minute's poll; its own
// exit is due from 13:40 (13:25 on the monthly settlement date) until the
// shared 13:43 close, again before each poll.
func TestPortfolioOpeningWeaknessScheduleIsItsOwn(t *testing.T) {
	p := validTestPlan(t)
	calendar, err := tradingcalendar.Load(filepath.Join(repositoryRoot(t), "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	kinds := func(stamp string) []PortfolioWork {
		at, _ := time.Parse(time.RFC3339, stamp)
		work, err := p.PortfolioWork(calendar, at)
		if err != nil {
			t.Fatalf("%s: %v", stamp, err)
		}
		return work
	}
	entry := kinds("2026-10-16T09:01:00+08:00")
	if len(entry) != 2 || entry[0].Kind != "poll-risk" || entry[1].Kind != OpeningWeaknessOpenKind || entry[1].Session != "day" || entry[1].TradingDate != "2026-10-16" || !entry[1].DeadlineAt.Equal(entry[1].ScheduledAt.Add(PortfolioTickTimeout)) || entry[1].Independent {
		t.Fatalf("09:01 work=%+v", entry)
	}
	for _, stamp := range []string{"2026-10-16T09:00:00+08:00", "2026-10-16T09:02:00+08:00", "2026-10-16T13:39:00+08:00", "2026-10-21T13:24:00+08:00"} {
		if work := kinds(stamp); len(work) != 1 || work[0].Kind != "poll-risk" {
			t.Fatalf("%s work=%+v", stamp, work)
		}
	}
	for _, stamp := range []string{"2026-10-16T13:40:00+08:00", "2026-10-16T13:42:00+08:00", "2026-10-21T13:25:00+08:00", "2026-10-21T13:41:00+08:00"} {
		work := kinds(stamp)
		if len(work) != 2 || work[0].Kind != "poll-risk" || work[1].Kind != OpeningWeaknessCloseKind || work[1].CloseReason != "strategy_exit" {
			t.Fatalf("%s work=%+v", stamp, work)
		}
	}
	if work := kinds("2026-10-16T13:43:00+08:00"); len(work) != 1 || work[0].Kind != "close" {
		t.Fatalf("13:43 work=%+v", work)
	}
	// A settlement Wednesday that is a holiday moves to the next trading date.
	for _, tc := range []struct {
		day        string
		settlement bool
	}{{"2026-10-21", true}, {"2026-10-20", false}, {"2026-11-18", true}, {"2026-12-16", true}, {"2026-10-22", false}, {"2026-02-23", true}, {"2026-02-24", false}, {"2026-02-11", false}} {
		day, _ := time.ParseInLocation(time.DateOnly, tc.day, Taipei())
		exit, err := OpeningWeaknessExitAt(calendar, day)
		want := 13*60 + 40
		if tc.settlement {
			want = 13*60 + 25
		}
		if err != nil || exit.Hour()*60+exit.Minute() != want {
			t.Fatalf("%s exit=%v err=%v", tc.day, exit, err)
		}
	}
}
