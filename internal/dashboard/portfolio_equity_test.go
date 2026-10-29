package dashboard

import (
	"context"
	"fmt"
	"math"
	"math/rand/v2"
	"path/filepath"
	"reflect"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func equityOf(t *testing.T, reader *Reader, request PortfolioEquityRequest) PortfolioEquityResponse {
	t.Helper()
	value, err := reader.PortfolioEquity(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	return value
}

func foldOfReader(t *testing.T, reader *Reader) *ledgerFold {
	t.Helper()
	snapshot, release, err := reader.evidence(context.Background(), "")
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	return snapshot.fold
}

// TestEquitySeriesBasesFloorAndRuns: verified snapshots and flat realized
// points, the writer's floor, run compression of unexposed equal values, and
// no point for an intent's Before or a repeated snapshot.
func TestEquitySeriesBasesFloorAndRuns(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.w.snapshot("2026-09-14", septemberAt(14, 8, 46), 0)
	lot := f.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(14, 9, 0))
	f.w.snapshot("2026-09-14", septemberAt(14, 9, 1), -100)
	f.w.close("2026-09-14", lot, 23050.25, septemberAt(14, 13, 40))
	f.w.completed("2026-09-14", septemberAt(14, 13, 46))
	f.w.snapshot("2026-09-14", septemberAt(14, 13, 50), 0)
	fold := foldOfReader(t, f.reader(septemberAt(14, 14, 0), ModePaper))
	series := &fold.equity
	points := sortedEquityPoints(series)
	if series.exceeded != "" || series.unsorted || len(points) == 0 {
		t.Fatalf("series %+v", series)
	}
	first := points[0]
	if first.value != 320000 || first.flags&equityFlatRealized == 0 || first.exposed() || first.at != septemberAt(14, 8, 40).UnixMilli() {
		t.Fatalf("first point %+v", first)
	}
	if last := points[len(points)-1]; last.value != 320342 || last.flags&equityFlatRealized == 0 || last.at != septemberAt(14, 13, 50).UnixMilli() {
		t.Fatalf("last point %+v (the floor of 320342.5 is 320342)", last)
	}
	sawOpenAfter := false
	for index, point := range points {
		if point.value == 319840 && point.exposed() && point.at == septemberAt(14, 8, 59).Add(59*time.Second).UnixMilli() {
			sawOpenAfter = true
		}
		if index >= 2 && !point.exposed() && !points[index-1].exposed() && !points[index-2].exposed() && point.value == points[index-1].value && point.value == points[index-2].value {
			t.Fatalf("three unexposed equal points in a row at %d: %+v", index, points)
		}
		if point.value == 320343 {
			t.Fatalf("a flat point must floor the realized total: %+v", point)
		}
		if series.dayName(point) != "2026-09-14" {
			t.Fatalf("point day %q", series.dayName(point))
		}
	}
	if !sawOpenAfter {
		t.Fatalf("the open's After snapshot is missing: %+v", points)
	}
	// The flat run 08:40 to 08:59:30 keeps its two ends; the open's Before
	// is the sync snapshot already recorded, so it adds no point.
	flat := 0
	for _, point := range points {
		if point.value == 320000 && !point.exposed() {
			flat++
		}
	}
	if flat != 2 {
		t.Fatalf("the flat run kept %d points: %+v", flat, points)
	}
}

// equityHistory holds a multi-day long from 09-14 09:00: day polls with a
// missed stretch, a session break before the night, and night polls.
func equityHistory(t *testing.T) *ledgerFixture {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.w.open("2026-09-14", multidaypaper.MultiDayLane, multidaypaper.Long, 23000, septemberAt(14, 9, 0))
	offsets := []int64{500, 200, -300, -100, 0}
	for index, offset := range offsets {
		f.w.snapshot("2026-09-14", septemberAt(14, 9, 1+index), offset)
	}
	// 09:05 to 09:40 is missed (inside 08:50-13:40).
	f.w.snapshot("2026-09-14", septemberAt(14, 9, 40), 100)
	f.w.snapshot("2026-09-14", septemberAt(14, 9, 41), 50)
	f.w.snapshot("2026-09-14", septemberAt(14, 13, 39), 50)
	f.w.snapshot("2026-09-14", septemberAt(14, 13, 40), 40)
	// 13:40 to 15:01 is outside every inner window: scheduled, not missed.
	f.w.snapshot("2026-09-15", septemberAt(14, 15, 1), -100)
	f.w.snapshot("2026-09-15", septemberAt(14, 15, 2), -200)
	return f
}

// TestEquityGapsDrawdownAndTrailing: missed gaps break the line and make the
// drawdown a lower bound; a session break is scheduled time; a trailing gap
// inside a poll window makes the end stale; the window drawdown restarts at
// the window's first point.
func TestEquityGapsDrawdownAndTrailing(t *testing.T) {
	f := equityHistory(t)
	reader := f.reader(septemberAt(14, 15, 30), ModePaper)
	all := equityOf(t, reader, PortfolioEquityRequest{Range: HistoryRangeAll, MaxPoints: 500})
	summary := all.Summary
	// Missed: 09:05-09:40, 09:41-13:39 and the trailing 15:02-15:30.
	if all.DataStatus != APIDataPartial || summary.MissedGapCount != 3 || summary.MaxDrawdownStatus != drawdownLowerBound || summary.EndStatus != equityEndStale || summary.CurrentDrawdownTWD != nil {
		t.Fatalf("all: status %s %+v", all.DataStatus, summary)
	}
	if valueOrEmpty(all.Window.From) != "2026-09-14" || valueOrEmpty(all.Window.To) != "2026-09-15" || valueOrEmpty(all.Window.LedgerStartTradingDate) != "2026-09-14" {
		t.Fatalf("window %+v", all.Window)
	}
	// The session break 13:40:39 to 15:00:59 lies outside every inner window.
	if summary.ScheduledUnobservedSec == nil || *summary.ScheduledUnobservedSec < 80*60 || *summary.ScheduledUnobservedSec > 83*60 {
		t.Fatalf("scheduled %v", summary.ScheduledUnobservedSec)
	}
	// High water 320500 at 09:00:59, deepest 319700 at 09:02:59.
	if *summary.HighWaterTWD != 320500 || *summary.MaxDrawdownTWD != 800 || *summary.PeakEquityTWD != 320500 || *summary.TroughEquityTWD != 319700 || *summary.StartEquityTWD != 320000 || *summary.EndEquityTWD != 319800 {
		t.Fatalf("drawdown summary %+v", summary)
	}
	gaps := 0
	for index, point := range all.Points {
		if point.Kind == equityKindGap {
			gaps++
			if point.EquityTWD != nil || point.DrawdownTWD != nil || point.Basis != nil {
				t.Fatalf("a gap point carries values: %+v", point)
			}
			continue
		}
		if index > 0 && point.At.Before(all.Points[index-1].At) {
			t.Fatalf("points out of order at %d", index)
		}
		if *point.DrawdownTWD < 0 {
			t.Fatalf("negative drawdown %+v", point)
		}
	}
	if gaps != 3 || all.Downsampling.Status != downsampleWithinBudget || all.Downsampling.Applied {
		t.Fatalf("gaps %d downsampling %+v", gaps, all.Downsampling)
	}
	// The 09-15 window starts at 15:00 on 09-14: since-start drawdown keeps
	// the 320500 high water, the window's own restarts at 319900.
	window := equityOf(t, reader, PortfolioEquityRequest{Range: HistoryRangeCustom, From: "2026-09-15", To: "2026-09-15", MaxPoints: 500})
	if window.Summary.ObservationCount != 2 || *window.Summary.MaxDrawdownTWD != 700 || *window.Summary.WindowMaxDrawdownTWD != 100 || *window.Summary.StartEquityTWD != 319900 {
		t.Fatalf("window summary %+v", window.Summary)
	}
	for _, point := range window.Points {
		if point.Kind == equityKindPoint && *point.DrawdownTWD < 600 {
			t.Fatalf("window points keep the since-start high water: %+v", point)
		}
	}
	// 15:02 to 07:00 crosses the night inner window: still stale.
	night := equityOf(t, equityHistory(t).reader(septemberAt(15, 7, 0), ModePaper), PortfolioEquityRequest{Range: HistoryRangeCustom, From: "2026-09-15", To: "2026-09-15", MaxPoints: 500})
	if night.Summary.EndStatus != equityEndStale {
		t.Fatalf("night trailing %+v", night.Summary)
	}
	// Polled to the end of the night, then outside every session: the end is
	// the last session's mark, not a missed gap.
	g := newLedgerFixture(t)
	g.w.initial("2026-09-14", septemberAt(14, 8, 40))
	g.w.open("2026-09-15", multidaypaper.MultiDayLane, multidaypaper.Long, 23000, septemberAt(15, 4, 40))
	for minute := 41; minute <= 49; minute++ {
		g.w.snapshot("2026-09-15", septemberAt(15, 4, minute), int64(minute))
	}
	closed := equityOf(t, g.reader(septemberAt(15, 7, 0), ModePaper), PortfolioEquityRequest{Range: HistoryRangeToday, MaxPoints: 500})
	if closed.Summary.EndStatus != equityEndLastSessionMark || closed.Summary.CurrentDrawdownTWD != nil || closed.Summary.MissedGapCount != 0 || closed.DataStatus != APIDataComplete {
		t.Fatalf("last session mark %s %+v %v", closed.DataStatus, closed.Summary, closed.UnknownFields)
	}
}

// TestEquityPendingExposureAndFlatEnd: a pending order is exposure (its gap
// is missed); a flat book ends current, whatever the time since its last
// point.
func TestEquityPendingExposureAndFlatEnd(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.w.rows(f.w.ledger.intentOpen(fixtureCycle("2026-09-14"), lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, entry: 23000}, septemberAt(14, 9, 0))...)
	f.w.rows(f.w.ledger.cancel(fixtureCycle("2026-09-14"), septemberAt(14, 9, 30), false))
	value := equityOf(t, f.reader(septemberAt(14, 11, 0), ModePaper), PortfolioEquityRequest{Range: HistoryRangeToday, MaxPoints: 500})
	if value.Summary.MissedGapCount != 1 || value.Summary.EndStatus != equityEndCurrent || value.Summary.CurrentDrawdownTWD == nil || *value.Summary.CurrentDrawdownTWD != 0 || value.DataStatus != APIDataPartial {
		t.Fatalf("pending: %s %+v", value.DataStatus, value.Summary)
	}
	flat := newLedgerFixture(t)
	flat.w.initial("2026-09-14", septemberAt(14, 8, 40))
	lot := flat.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(14, 9, 0))
	flat.w.close("2026-09-14", lot, 23050, septemberAt(14, 9, 2))
	flat.w.completed("2026-09-14", septemberAt(14, 13, 46))
	done := equityOf(t, flat.reader(septemberAt(14, 14, 50), ModePaper), PortfolioEquityRequest{Range: HistoryRangeToday})
	if done.DataStatus != APIDataComplete || done.Summary.EndStatus != equityEndCurrent || done.Summary.MissedGapCount != 0 || *done.Summary.EndEquityTWD != 320340 || done.Summary.MaxDrawdownStatus != drawdownObservedComplete {
		t.Fatalf("flat end: %s %+v %v", done.DataStatus, done.Summary, done.UnknownFields)
	}
}

// TestEquityUnavailableAndUntrusted: no ledger, Live, the equity budget and
// an untrusted tail.
func TestEquityUnavailableAndUntrusted(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.agentState("agent-paper-20260915", "agent_waiting_entry", map[string]any{}, septemberAt(15, 9, 0))
	reader := f.reader(septemberAt(15, 9, 1), ModePaper)
	if value := equityOf(t, reader, PortfolioEquityRequest{}); value.DataStatus != APIDataUnavailable || len(value.Points) != 0 || value.Summary.EndEquityTWD != nil {
		t.Fatalf("no ledger %+v", value)
	}
	if value := equityOf(t, f.reader(septemberAt(15, 9, 1), ModeLive), PortfolioEquityRequest{}); value.DataStatus != APIDataUnavailable || !contains(value.UnknownFields, "equity."+reasonModeHasNoLedger) {
		t.Fatalf("live %+v", value)
	}
	h := equityHistory(t)
	reader = h.reader(septemberAt(14, 15, 30), ModePaper)
	snapshot, release, err := reader.evidence(context.Background(), "")
	if err != nil {
		t.Fatal(err)
	}
	over := *snapshot.fold
	over.equity = equitySeries{exceeded: equityCapacityExceeded}
	snapshot.fold = &over
	value, err := reader.portfolioEquity(snapshot, PortfolioEquityRequest{Range: HistoryRangeAll, MaxPoints: 500})
	release()
	if err != nil || value.DataStatus != APIDataUnavailable || !contains(value.UnknownFields, "equity."+equityCapacityExceeded) {
		t.Fatalf("over budget %+v %v", value, err)
	}
	cut := newLedgerFixture(t)
	cut.w.initial("2026-09-14", septemberAt(14, 8, 40))
	cut.dayRound(14, 23000, 23050, true)
	cut.w.snapshot("2026-09-15", septemberAt(15, 9, 0), 0)
	cut.w.forgeLedgerRow(septemberAt(15, 9, 0), eventForge{payload: forgeRealized})
	untrusted := equityOf(t, cut.reader(septemberAt(15, 9, 30), ModePaper), PortfolioEquityRequest{Range: HistoryRangeAll, MaxPoints: 500})
	if untrusted.DataStatus != APIDataPartial || untrusted.Summary.EndStatus != equityEndStale || untrusted.Summary.MaxDrawdownStatus != drawdownLowerBound || !contains(untrusted.UnknownFields, "portfolio.ledger_integrity") {
		t.Fatalf("untrusted tail %s %+v %v", untrusted.DataStatus, untrusted.Summary, untrusted.UnknownFields)
	}
	if last := untrusted.Points[len(untrusted.Points)-1]; last.Kind != equityKindGap {
		t.Fatalf("an untrusted tail must end in a missed gap: %+v", last)
	}
}

// TestEquityBudgetStopsCollection: past its budget the series keeps nothing
// and says why.
func TestEquityBudgetStopsCollection(t *testing.T) {
	builder := newEquityBuilder(nil)
	at := septemberAt(14, 9, 0)
	for index := 0; builder.series.exceeded == ""; index++ {
		builder.add(at.Add(time.Duration(index)*time.Second), int64(320000+index%7), "2026-09-14", equityExposed)
		if index > equityBudget {
			t.Fatal("the budget never stopped the series")
		}
	}
	series := builder.publish()
	if series.exceeded != equityCapacityExceeded || series.count() != 0 {
		t.Fatalf("exceeded series %d points", series.count())
	}
	builder.add(at, 320000, "2026-09-14", 0)
	if again := builder.publish(); again.count() != 0 {
		t.Fatal("a stopped series must not collect again")
	}
	out := newEquityBuilder(nil)
	out.add(at, math.MaxInt32+1, "2026-09-14", 0)
	if out.series.exceeded != equityValueOutOfRange {
		t.Fatal("an equity outside int32 must stop the series")
	}
}

// TestEquityInnerWindowsInsidePlanPolls pins the inner poll windows inside
// the minutes the Paper plan polls (internal/paperday PortfolioWork), so a
// plan change fails here.
func TestEquityInnerWindowsInsidePlanPolls(t *testing.T) {
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	plan, _, err := paperday.LoadDaily(root)
	if err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(root, "rules", "calendars", "taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	calendars := loadCalendarSet(root)
	day, _ := parseHistoryDate("2026-09-16")
	check := func(session string, from, to time.Time) {
		for minute := from; !minute.After(to); minute = minute.Add(time.Minute) {
			work, err := plan.PortfolioWork(calendar, minute)
			if err != nil {
				t.Fatal(err)
			}
			polled := false
			for _, item := range work {
				polled = polled || item.Kind == "poll-risk" && item.Session == session
			}
			if !polled {
				t.Fatalf("%s inner window minute %s is not a planned poll: %+v", session, minute, work)
			}
		}
	}
	window, err := calendars.window(day, "day")
	if err != nil {
		t.Fatal(err)
	}
	check("day", window.OpenAt.Add(dayInnerOpenMargin), window.CloseAt.Add(-dayInnerCloseMargin))
	night, err := calendars.window(day, "night")
	if err != nil {
		t.Fatal(err)
	}
	check("night", night.OpenAt.Add(nightInnerOpenMargin), night.CloseAt.Add(-nightInnerCloseMargin))
	// The margins also leave three polls of slack at each end.
	for name, margin := range map[string]time.Duration{"day open": dayInnerOpenMargin, "day close": dayInnerCloseMargin, "night open": nightInnerOpenMargin} {
		if margin < 3*time.Minute {
			t.Fatalf("%s margin %s", name, margin)
		}
	}
}

// TestEquityFoldAppendEqualsSinglePass: folding rows in random chunks, each
// continuing the published fold, ends with the same series as one pass, and
// a published series never changes afterwards.
func TestEquityFoldAppendEqualsSinglePass(t *testing.T) {
	for seed := uint64(1); seed <= 12; seed++ {
		events, _ := fuzzLedgerHistory(t, seed)
		for index := range events {
			events[index].projection = prepareEventProjection(events[index])
		}
		_, whole := buildLedgerEvidence(context.Background(), events, false)
		rng := rand.New(rand.NewPCG(seed, 17))
		var base *ledgerFold
		type frozen struct {
			fold   *ledgerFold
			points []equityPoint
		}
		published := []frozen{}
		for start := 0; start < len(events); {
			end := start + 1 + rng.IntN(8)
			if end > len(events) {
				end = len(events)
			}
			builder := newLedgerFoldBuilder(base, nextBuilderStamp())
			for index := start; index < end; index++ {
				event := &events[index]
				if event.eventType != portfolioLedgerEventType {
					continue
				}
				payload, decoded := decodePortfolioLedgerPayload(event)
				builder.add(event, payload, decoded)
			}
			base = builder.publish()
			published = append(published, frozen{fold: base, points: sortedEquityPoints(&base.equity)})
			start = end
		}
		if !reflect.DeepEqual(equityDump(&whole.equity), equityDump(&base.equity)) || whole.bookSeq != base.bookSeq {
			t.Fatalf("seed %d: chunked series differs:\n%v\n%v", seed, equityDump(&whole.equity), equityDump(&base.equity))
		}
		for index, entry := range published {
			if !reflect.DeepEqual(entry.points, sortedEquityPoints(&entry.fold.equity)) {
				t.Fatalf("seed %d: published fold %d changed after later appends", seed, index)
			}
		}
	}
}

func equityDump(series *equitySeries) []string {
	result := []string{fmt.Sprintf("exceeded=%q unsorted=%v", series.exceeded, series.unsorted)}
	for _, point := range sortedEquityPoints(series) {
		result = append(result, fmt.Sprintf("%d %d %s %d", point.at, point.value, series.dayName(point), point.flags))
	}
	return result
}

// syntheticTrace builds a full-resolution trace from a random walk with
// exposure and missed gaps.
func syntheticTrace(t *testing.T, rng *rand.Rand, days, perDay int, holdShare float64) traceResult {
	t.Helper()
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	calendars := loadCalendarSet(root)
	builder := newEquityBuilder(nil)
	value := int64(320000)
	day, _ := parseHistoryDate("2026-01-05")
	for count := 0; count < days; {
		open, err := calendars.isTradingDay(day)
		if err != nil {
			t.Fatal(err)
		}
		if !open {
			day = day.AddDate(0, 0, 1)
			continue
		}
		count++
		date := day.Format(time.DateOnly)
		holding := rng.Float64() < holdShare
		at := day.Add(8*time.Hour + 48*time.Minute)
		if !holding {
			builder.add(at, value, date, equityFlatRealized)
			builder.add(at.Add(5*time.Hour), value, date, equityFlatRealized)
		} else {
			for index := 0; index < perDay; index++ {
				step := time.Minute
				if rng.Float64() < 0.002 {
					step = 20 * time.Minute
				}
				at = at.Add(step)
				value += int64(rng.IntN(201) - 100)
				builder.add(at, value, date, equityExposed)
			}
		}
		day = day.AddDate(0, 0, 1)
	}
	series := builder.publish()
	points := sortedEquityPoints(&series)
	window := equityWindow{lastClose: time.UnixMilli(points[len(points)-1].at)}
	return equityTrace(evidenceSnapshot{calendars: &calendars}, &series, points, 0, false, window, false, false, points[len(points)-1].exposed())
}

// TestEquityDrawdownProperties: drawdown is never negative, its maximum is the
// brute-force one, the window drawdown never exceeds the since-start one, and
// lower_bound means a missed gap.
func TestEquityDrawdownProperties(t *testing.T) {
	for seed := uint64(1); seed <= 6; seed++ {
		rng := rand.New(rand.NewPCG(seed, 3))
		trace := syntheticTrace(t, rng, 20, 60, 0.6)
		values := []int64{}
		for _, point := range trace.points {
			if point.gap {
				continue
			}
			if point.drawdown < 0 || point.point.DrawdownTWD == nil || *point.point.DrawdownTWD != point.drawdown {
				t.Fatalf("seed %d: drawdown %+v", seed, point)
			}
			values = append(values, point.value)
		}
		brute := int64(0)
		for i := range values {
			for j := i; j < len(values); j++ {
				if drawdown := values[i] - values[j]; drawdown > brute {
					brute = drawdown
				}
			}
		}
		summary := trace.summary
		if *summary.MaxDrawdownTWD != brute || *summary.WindowMaxDrawdownTWD > *summary.MaxDrawdownTWD {
			t.Fatalf("seed %d: max drawdown %d, brute force %d, window %d", seed, *summary.MaxDrawdownTWD, brute, *summary.WindowMaxDrawdownTWD)
		}
		if (summary.MaxDrawdownStatus == drawdownLowerBound) != (summary.MissedGapCount > 0) {
			t.Fatalf("seed %d: status %s with %d missed gaps", seed, summary.MaxDrawdownStatus, summary.MissedGapCount)
		}
	}
	// A high water before the window still counts since the ledger start.
	builder := newEquityBuilder(nil)
	at := septemberAt(16, 9, 0)
	for index, value := range []int64{320300, 320100, 320200} {
		builder.add(at.Add(time.Duration(index)*time.Minute), value, "2026-09-16", equityExposed)
	}
	series := builder.publish()
	points := sortedEquityPoints(&series)
	trace := equityTrace(evidenceSnapshot{calendars: &calendarSet{}}, &series, points, 321000, true, equityWindow{lastClose: at.Add(2 * time.Minute)}, false, false, true)
	if *trace.summary.MaxDrawdownTWD != 900 || *trace.summary.WindowMaxDrawdownTWD != 200 || *trace.summary.HighWaterTWD != 321000 {
		t.Fatalf("pre-window high water %+v", trace.summary)
	}
}

// TestEquityDownsamplingProperties: an ordered subset with exact values,
// within max_points unless the status says otherwise, every reserved point
// kept, deterministic; and a year of 50% holding.
func TestEquityDownsamplingProperties(t *testing.T) {
	check := func(name string, trace traceResult, max int) DownsamplingInfo {
		points, info := downsampleEquity(trace.points, trace.reserved, trace.anchors, max)
		again, _ := downsampleEquity(trace.points, trace.reserved, trace.anchors, max)
		if !reflect.DeepEqual(points, again) {
			t.Fatalf("%s: not deterministic", name)
		}
		if info.SourcePoints != len(trace.points) || info.ReturnedPoints != len(points) || info.Applied != (len(points) < len(trace.points)) {
			t.Fatalf("%s: info %+v", name, info)
		}
		if info.Status == downsampleWithinBudget && len(points) > max {
			t.Fatalf("%s: %d points over %d within budget", name, len(points), max)
		}
		if info.Status == downsampleRaised && (len(points) <= max || len(points) > maxEquityPoints) {
			t.Fatalf("%s: raised budget returned %d", name, len(points))
		}
		anchor := map[int]bool{}
		for _, index := range trace.anchors {
			anchor[index] = true
		}
		cursor := 0
		for _, point := range points {
			for cursor < len(trace.points) && !reflect.DeepEqual(trace.points[cursor].point, point) {
				if trace.reserved[cursor] && info.Method == downsampleM4 {
					t.Fatalf("%s: reserved point %d dropped", name, cursor)
				}
				if anchor[cursor] {
					t.Fatalf("%s: anchor %d dropped by %s", name, cursor, info.Method)
				}
				cursor++
			}
			if cursor == len(trace.points) {
				t.Fatalf("%s: a returned point is not an ordered source point", name)
			}
			cursor++
		}
		return info
	}
	for seed := uint64(1); seed <= 4; seed++ {
		rng := rand.New(rand.NewPCG(seed, 11))
		trace := syntheticTrace(t, rng, 30, 300, 0.5)
		for _, max := range []int{minEquityPoints, 200, defaultEquityPoints, maxEquityPoints} {
			check(fmt.Sprintf("seed %d max %d", seed, max), trace, max)
		}
	}
	// A year with 50% holding: 240 trading days, more than 500
	// overnight breaks across holding days and full day polls.
	year := syntheticTrace(t, rand.New(rand.NewPCG(99, 1)), 240, 295, 0.5)
	if len(year.points) < 30000 {
		t.Fatalf("year trace has %d points", len(year.points))
	}
	info := check("year", year, defaultEquityPoints)
	if info.Status == downsampleWithinBudget && info.ReturnedPoints > defaultEquityPoints {
		t.Fatalf("year %+v", info)
	}
	// Too many reserved points fall back to per-day M4.
	many := traceResult{}
	for index := 0; index < 2*maxEquityPoints+10; index++ {
		at := septemberAt(1, 9, 0).Add(time.Duration(index) * time.Hour)
		many.points = append(many.points, tracePoint{gap: index%2 == 1, value: int64(index), day: at.Format(time.DateOnly), point: EquityPoint{At: at, Kind: equityKindPoint}})
		many.reserved = append(many.reserved, true)
	}
	if fallback := check("fallback", many, defaultEquityPoints); fallback.Method != downsampleDaily || fallback.Status != downsampleDailyStatus {
		t.Fatalf("fallback %+v", fallback)
	}
}

// TestEquityLeadingGap: a lot held over a night and a morning nobody polled,
// and a window that starts after the last point: the stretch from the window
// start to its first point is a missed gap, as in range=all.
func TestEquityLeadingGap(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.w.open("2026-09-14", multidaypaper.MultiDayLane, multidaypaper.Long, 23000, septemberAt(14, 9, 0))
	for minute := 1; minute <= 4; minute++ {
		f.w.snapshot("2026-09-14", septemberAt(14, 9, minute), 0)
	}
	f.w.snapshot("2026-09-14", septemberAt(14, 13, 40), 0)
	// Nothing from 09-14 13:40 to 09-15 11:00: the night and the morning.
	f.w.snapshot("2026-09-15", septemberAt(15, 11, 0), -500)
	f.w.snapshot("2026-09-15", septemberAt(15, 11, 1), -400)
	reader := f.reader(septemberAt(15, 11, 2), ModePaper)
	all := equityOf(t, reader, PortfolioEquityRequest{Range: HistoryRangeAll, MaxPoints: 500})
	if all.Summary.MissedGapCount == 0 || all.DataStatus != APIDataPartial {
		t.Fatalf("all: %s %+v", all.DataStatus, all.Summary)
	}
	for name, request := range map[string]PortfolioEquityRequest{
		"today":  {Range: HistoryRangeToday, MaxPoints: 500},
		"custom": {Range: HistoryRangeCustom, From: "2026-09-15", To: "2026-09-15", MaxPoints: 500},
	} {
		value := equityOf(t, reader, request)
		summary := value.Summary
		if value.DataStatus != APIDataPartial || summary.MissedGapCount != 1 || summary.MaxDrawdownStatus != drawdownLowerBound || !contains(value.UnknownFields, "equity.missed_observation_gap") {
			t.Fatalf("%s: %s %+v", name, value.DataStatus, summary)
		}
		// The gap marker comes first, three polls after the window start
		// (15:00 on 09-14), dated to the window's trading day.
		first := value.Points[0]
		if first.Kind != equityKindGap || !first.At.Equal(septemberAt(14, 15, 3)) || valueOrEmpty(first.TradingDate) != "2026-09-15" || first.EquityTWD != nil {
			t.Fatalf("%s: first point %+v", name, first)
		}
		// The unpolled time outside the inner windows is scheduled:
		// 15:00-15:03 and 04:47-08:50, about four hours.
		if summary.ScheduledUnobservedSec == nil || *summary.ScheduledUnobservedSec < 4*3600 || *summary.ScheduledUnobservedSec > 4*3600+10*60 {
			t.Fatalf("%s: scheduled %v", name, summary.ScheduledUnobservedSec)
		}
	}
	// Polled across the window start: no leading gap.
	g := newLedgerFixture(t)
	g.w.initial("2026-09-14", septemberAt(14, 8, 40))
	g.w.open("2026-09-14", multidaypaper.MultiDayLane, multidaypaper.Long, 23000, septemberAt(14, 13, 30))
	for minute := 31; minute <= 39; minute++ {
		g.w.snapshot("2026-09-14", septemberAt(14, 13, minute), 0)
	}
	g.w.snapshot("2026-09-15", septemberAt(14, 15, 1), 10)
	g.w.snapshot("2026-09-15", septemberAt(14, 15, 2), 20)
	polled := equityOf(t, g.reader(septemberAt(14, 15, 3), ModePaper), PortfolioEquityRequest{Range: HistoryRangeToday, MaxPoints: 500})
	if polled.Summary.MissedGapCount != 0 || polled.Points[0].Kind != equityKindPoint || polled.DataStatus != APIDataComplete {
		t.Fatalf("polled across the start: %s %+v", polled.DataStatus, polled.Summary)
	}
	// Flat before the window: the time before the first point is no gap.
	h := newLedgerFixture(t)
	h.w.initial("2026-09-14", septemberAt(14, 8, 40))
	h.w.open("2026-09-15", multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(15, 11, 0))
	h.w.snapshot("2026-09-15", septemberAt(15, 11, 1), 0)
	flat := equityOf(t, h.reader(septemberAt(15, 11, 2), ModePaper), PortfolioEquityRequest{Range: HistoryRangeToday, MaxPoints: 500})
	if flat.Summary.MissedGapCount != 0 || flat.DataStatus != APIDataComplete {
		t.Fatalf("flat before the window: %s %+v", flat.DataStatus, flat.Summary)
	}
}

// TestEquityDownsamplingKeepsWindowDrawdown: the window's deepest drawdown
// after its peak and the high water of the deepest drawdown survive every
// downsampling, the per-day fallback included.
func TestEquityDownsamplingKeepsWindowDrawdown(t *testing.T) {
	builder := newEquityBuilder(nil)
	start := septemberAt(14, 9, 0)
	values := make([]int64, 1000)
	for index := range values {
		switch {
		case index <= 50:
			values[index] = 1000 - int64(index)*18 // down to 100 at 50
		case index < 490:
			values[index] = 1000
		case index <= 500:
			values[index] = 1000 + int64(index-490)*200 // the window peak 3000 at 500
		case index == 520:
			values[index] = 1500 // the window's deepest drawdown, after its peak
		default:
			values[index] = 2900
		}
		builder.add(start.Add(time.Duration(index)*time.Second), 320000+values[index], "2026-09-14", equityExposed)
	}
	series := builder.publish()
	points := sortedEquityPoints(&series)
	trace := equityTrace(evidenceSnapshot{calendars: &calendarSet{}}, &series, points, 325000, true, equityWindow{lastClose: start.Add(1000 * time.Second)}, false, false, true)
	if *trace.summary.WindowMaxDrawdownTWD != 1500 {
		t.Fatalf("window drawdown %+v", trace.summary)
	}
	kept, info := downsampleEquity(trace.points, trace.reserved, trace.anchors, minEquityPoints)
	found := false
	for _, point := range kept {
		found = found || *point.EquityTWD == 321500
	}
	if !found || info.Method != downsampleM4 {
		t.Fatalf("the window's deepest drawdown was dropped (%+v)", info)
	}
	// The per-day fallback keeps the deepest drawdown's high water although
	// a higher point follows on the same day.
	fallback := traceResult{}
	day := septemberAt(15, 9, 0)
	for index, value := range []int64{900, 1000, 500, 2000, 1900} {
		at := day.Add(time.Duration(index) * time.Minute)
		fallback.points = append(fallback.points, tracePoint{value: value, drawdown: max(0, 1000-value), day: "2026-09-15", point: EquityPoint{At: at, Kind: equityKindPoint, EquityTWD: int64Ptr(value)}})
		fallback.reserved = append(fallback.reserved, true)
	}
	fallback.anchors = []int{1, 2}
	for index := 0; index < 2*maxEquityPoints; index++ {
		at := septemberAt(16, 9, 0).Add(time.Duration(index) * time.Minute)
		fallback.points = append(fallback.points, tracePoint{gap: index%2 == 1, value: 1900, day: at.Format(time.DateOnly), point: EquityPoint{At: at, Kind: equityKindPoint, EquityTWD: int64Ptr(1900)}})
		fallback.reserved = append(fallback.reserved, true)
	}
	daily, dailyInfo := downsampleEquity(fallback.points, fallback.reserved, fallback.anchors, defaultEquityPoints)
	if dailyInfo.Method != downsampleDaily {
		t.Fatalf("fallback %+v", dailyInfo)
	}
	highWater := false
	for _, point := range daily {
		highWater = highWater || point.At.Equal(day.Add(time.Minute))
	}
	if !highWater {
		t.Fatal("the per-day fallback dropped the deepest drawdown's high water")
	}
}

// TestEquityEndAfterNowIsUnknown: an exposed book whose last point was
// captured after now (a clock ahead of the reader's) has no current end: its
// end is unknown with equity.end_after_now, its change, return and current
// drawdown are null, and the end point stays the recorded one. Positions read
// the same evidence as snapshot_after_now; a flat end is unaffected.
func TestEquityEndAfterNowIsUnknown(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(14, 9, 0))
	for minute := 1; minute <= 6; minute++ {
		f.w.snapshot("2026-09-14", septemberAt(14, 9, minute), int64(minute*10))
	}
	lastAt := septemberAt(14, 9, 6).Add(-time.Second)
	request := PortfolioEquityRequest{Range: HistoryRangeToday, MaxPoints: 500}
	reader := f.reader(septemberAt(14, 9, 5).Add(30*time.Second), ModePaper)
	ahead := equityOf(t, reader, request)
	summary := ahead.Summary
	if summary.EndStatus != equityEndUnknown || summary.CurrentDrawdownTWD != nil || summary.ChangeTWD != nil || summary.ReturnPct != nil || !contains(ahead.UnknownFields, "equity.end_after_now") || ahead.DataStatus != APIDataPartial {
		t.Fatalf("an end after now: %s %+v %v", ahead.DataStatus, summary, ahead.UnknownFields)
	}
	if summary.EndEquityTWD == nil || *summary.EndEquityTWD != 320060 || summary.EndAt == nil || !summary.EndAt.Equal(lastAt) {
		t.Fatalf("the end point is not the recorded one: %v at %v", summary.EndEquityTWD, summary.EndAt)
	}
	if account := positionsOf(t, reader).Account; account.UnrealizedStatus != string(markUnknown) || valueOrEmpty(account.UnrealizedReason) != string(markReasonAfterNow) {
		t.Fatalf("positions on the same evidence: %+v", account)
	}
	later := equityOf(t, f.reader(septemberAt(14, 9, 6).Add(30*time.Second), ModePaper), request)
	if later.Summary.EndStatus != equityEndCurrent || later.Summary.ChangeTWD == nil || later.Summary.ReturnPct == nil || later.Summary.CurrentDrawdownTWD == nil || contains(later.UnknownFields, "equity.end_after_now") {
		t.Fatalf("the same end read after it: %s %+v %v", later.DataStatus, later.Summary, later.UnknownFields)
	}
	flat := newLedgerFixture(t)
	flat.w.initial("2026-09-14", septemberAt(14, 8, 40))
	lot := flat.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(14, 9, 0))
	flat.w.close("2026-09-14", lot, 23050, septemberAt(14, 9, 10))
	done := equityOf(t, flat.reader(septemberAt(14, 9, 9).Add(30*time.Second), ModePaper), request)
	if done.Summary.EndStatus != equityEndCurrent || done.Summary.ChangeTWD == nil || done.Summary.CurrentDrawdownTWD == nil || contains(done.UnknownFields, "equity.end_after_now") {
		t.Fatalf("a flat end after now: %s %+v %v", done.DataStatus, done.Summary, done.UnknownFields)
	}
}
