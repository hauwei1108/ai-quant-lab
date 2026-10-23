package dashboard

import (
	"context"
	"errors"
	"sort"
	"time"
)

// /api/portfolio/equity is the 200k model account's equity line over a
// window of cycle trading days, from the trusted ledger's equity series
// (equity_series.go), with drawdown and the unobserved stretches.
//
//   - The window's time bounds are its cycles: from the night session open
//     (15:00 of the trading day before its first trading day) to 15:00 of its
//     last trading day. "all" runs from the ledger start to the later of the
//     tail's cycle day and the current one.
//   - While the book is exposed, points more than three risk polls apart are
//     a gap, and so is the stretch from the window start to its first point
//     when the book was exposed across it (the last point before the window
//     or the first point says so). A gap is missed when it overlaps the inner
//     poll windows (day 08:50-13:40, night 15:03-04:47, inside the plan's
//     08:48-13:42 and 15:01-04:49 polls) by more than three polls; only a
//     missed gap breaks the line (a null gap point) and makes the drawdown a
//     lower bound. Exposed time outside those windows is
//     scheduled_unobserved_seconds. Without a calendar every gap is missed.
//   - An exposed book after the last point is a trailing gap up to the
//     earlier of now and the window's last day session close: the end is stale
//     when it is missed, last_session_mark otherwise, and the current drawdown
//     is unknown. An untrusted ledger always ends in a missed gap.
//   - The high-water mark runs since the ledger start; the window drawdown
//     restarts it at the window's first point.
//
// The summary is computed at full resolution; only the returned points are
// downsampled (downsample.go).

const (
	defaultEquityPoints = 500
	minEquityPoints     = 50
	maxEquityPoints     = 2000
	// equityGap is three risk polls (mark_status.go uses the same freshness).
	equityGap             = markFreshness
	equitySamplingSeconds = 60

	equityBasisSnapshot = "verified_snapshot"
	equityBasisFlat     = "flat_realized"
	equityKindPoint     = "observation"
	equityKindGap       = "gap"

	equityEndCurrent         = "current"
	equityEndStale           = "stale"
	equityEndLastSessionMark = "last_session_mark"
	equityEndUnknown         = "unknown"

	drawdownObservedComplete = "observed_complete"
	drawdownLowerBound       = "lower_bound"
	drawdownUnknown          = "unknown"
)

// Inner poll windows: the day session from OpenAt+5m to CloseAt-5m and the
// night session from OpenAt+3m to CloseAt-13m (TestEquityInnerWindowsInsidePlanPolls
// pins them inside the plan's poll minutes).
const (
	dayInnerOpenMargin    = 5 * time.Minute
	dayInnerCloseMargin   = 5 * time.Minute
	nightInnerOpenMargin  = 3 * time.Minute
	nightInnerCloseMargin = 13 * time.Minute
)

// PortfolioEquity reads the equity line of a window.
func (r *Reader) PortfolioEquity(ctx context.Context, request PortfolioEquityRequest) (PortfolioEquityResponse, error) {
	if ctx == nil {
		return PortfolioEquityResponse{}, ErrInvalidConfig
	}
	if request.MaxPoints == 0 {
		request.MaxPoints = defaultEquityPoints
	}
	if request.MaxPoints < minEquityPoints || request.MaxPoints > maxEquityPoints {
		return PortfolioEquityResponse{}, ErrInvalidHistoryRequest
	}
	snapshot, release, err := r.evidence(ctx, "")
	if err != nil {
		return PortfolioEquityResponse{}, err
	}
	defer release()
	response, err := r.portfolioEquity(snapshot, request)
	if err != nil {
		return PortfolioEquityResponse{}, err
	}
	return response, ctx.Err()
}

// equityWindow is a resolved window: its days and its time bounds.
type equityWindow struct {
	rangeValue HistoryRange
	from, to   string
	empty      bool
	start, end time.Time
	// lastClose is the day session close of the window's last trading day.
	lastClose time.Time
	// calendarUnavailable: the bounds are civil (D-1 15:00 to D 15:00).
	calendarUnavailable bool
}

func (r *Reader) portfolioEquity(s evidenceSnapshot, request PortfolioEquityRequest) (PortfolioEquityResponse, error) {
	response := PortfolioEquityResponse{Basis: accountBasisModel, ModelCapitalTWD: modelCapitalTWD, Points: []EquityPoint{},
		Window:       EquityWindow{Range: request.Range, DateBasis: "cycle_trading_day"},
		Summary:      EquitySummary{EndStatus: equityEndUnknown, DrawdownReference: "since_ledger_start", MaxDrawdownStatus: drawdownUnknown, SamplingIntervalSecs: equitySamplingSeconds},
		Downsampling: DownsamplingInfo{Method: downsampleM4, Status: downsampleWithinBudget, MaxPoints: request.MaxPoints}}
	unknown := []string{}
	fold := s.fold
	if fold != nil && fold.rev1 != nil {
		response.Window.LedgerStartTradingDate = stringPtr(fold.rev1.cycleDay)
	}
	finish := func(status APIDataStatus, asOf *time.Time) (PortfolioEquityResponse, error) {
		response.APIMeta = s.apiMeta(status, asOf, append(unknown, equitySummaryUnknown(response.Summary)...))
		return response, nil
	}
	switch {
	case s.mode == ModeLive:
		unknown = append(unknown, "equity."+reasonModeHasNoLedger)
		return finish(APIDataUnavailable, nil)
	case fold == nil || fold.latest == nil:
		if fold != nil && fold.cut != nil {
			unknown = append(unknown, "portfolio.ledger_integrity")
			return finish(APIDataUnknown, nil)
		}
		unknown = append(unknown, "equity."+reasonLedgerUnavailable)
		return finish(APIDataUnavailable, nil)
	case fold.equity.exceeded != "":
		unknown = append(unknown, "equity."+fold.equity.exceeded)
		return finish(APIDataUnavailable, nil)
	}
	window, err := r.resolveEquityWindow(s, request)
	if err != nil {
		return PortfolioEquityResponse{}, err
	}
	if !window.empty {
		response.Window.From, response.Window.To = stringPtr(window.from), stringPtr(window.to)
	}
	if window.calendarUnavailable {
		unknown = append(unknown, "equity.calendar_unavailable")
	}
	series := &fold.equity
	points := sortedEquityPoints(series)
	lo := sort.Search(len(points), func(i int) bool { return points[i].at >= window.start.UnixMilli() })
	hi := sort.Search(len(points), func(i int) bool { return points[i].at >= window.end.UnixMilli() })
	if window.empty {
		lo, hi = 0, 0
	}
	highWater := int64(0)
	hasHighWater := false
	for _, point := range points[:lo] {
		if !hasHighWater || int64(point.value) > highWater {
			highWater, hasHighWater = int64(point.value), true
		}
	}
	inWindow := points[lo:hi]
	untrustedTail := fold.cut != nil && !window.empty && fold.untrustedOn(window.to)
	exposedBefore := lo > 0 && lo < hi && points[lo-1].exposed()
	trace := equityTrace(s, series, inWindow, highWater, hasHighWater, window, exposedBefore, untrustedTail, equityExposedAfter(series, points, hi))
	response.Summary = trace.summary
	response.Points, response.Downsampling = downsampleEquity(trace.points, trace.reserved, trace.anchors, request.MaxPoints)
	partial := false
	if untrustedTail {
		unknown = append(unknown, "portfolio.ledger_integrity")
		partial = true
	}
	if trace.summary.MissedGapCount > 0 {
		unknown = append(unknown, "equity.missed_observation_gap")
		partial = true
	}
	if trace.endAfterNow {
		unknown = append(unknown, "equity.end_after_now")
		partial = true
	}
	if window.calendarUnavailable || trace.calendarUnavailable {
		unknown = append(unknown, "equity.calendar_unavailable")
		partial = true
	}
	if !window.empty {
		ledgerStart := ""
		if fold.rev1 != nil {
			ledgerStart = fold.rev1.cycleDay
		}
		for _, day := range s.calendars.tradingDays(window.from, window.to) {
			if s.canceled() {
				break
			}
			if ledgerStart != "" && day.date < ledgerStart {
				if s.hasObservedDate(day.date) {
					unknown = appendUnique(unknown, "equity.pre_ledger_days_excluded")
					partial = true
				}
				continue
			}
			if day.date > s.currentDay && s.currentDay != "" {
				break
			}
			if s.nonPortfolioEvidence(day.date) {
				unknown = appendUnique(unknown, "equity.non_portfolio_activity")
				partial = true
			}
		}
	}
	asOf := timePtr(fold.latest.createdAt)
	switch {
	case trace.summary.ObservationCount == 0:
		return finish(APIDataUnknown, asOf)
	case partial:
		return finish(APIDataPartial, asOf)
	}
	return finish(APIDataComplete, asOf)
}

func equitySummaryUnknown(summary EquitySummary) []string {
	unknown := []string{}
	if summary.EndEquityTWD == nil {
		unknown = append(unknown, "equity.end_equity_twd")
	}
	if summary.CurrentDrawdownTWD == nil {
		unknown = append(unknown, "equity.current_drawdown_twd")
	}
	if summary.ScheduledUnobservedSec == nil {
		unknown = append(unknown, "equity.scheduled_unobserved_seconds")
	}
	return unknown
}

// resolveEquityWindow resolves the request's days and their cycles' times.
func (r *Reader) resolveEquityWindow(s evidenceSnapshot, request PortfolioEquityRequest) (equityWindow, error) {
	window := equityWindow{rangeValue: request.Range}
	if request.Range == HistoryRangeAll || request.Range == "" {
		window.rangeValue = HistoryRangeAll
		fold := s.fold
		if fold == nil || fold.rev1 == nil {
			window.empty = true
			return window, nil
		}
		window.from, window.to = fold.rev1.cycleDay, fold.maxCycleDay
		if s.currentDay > window.to {
			window.to = s.currentDay
		}
		if to, err := parseHistoryDate(window.to); err == nil {
			if earliest := to.AddDate(0, 0, -(maxHistoryDates - 1)).Format(time.DateOnly); window.from < earliest {
				window.from = earliest
			}
		}
	} else {
		resolved, err := r.resolveHistoryWindow(s, HistoryRequest{Range: request.Range, From: request.From, To: request.To})
		if err != nil {
			return equityWindow{}, err
		}
		window.rangeValue, window.from, window.to, window.empty = resolved.rangeValue, resolved.from, resolved.to, resolved.empty
		window.calendarUnavailable = resolved.calendarUnavailable
	}
	if window.empty || window.from == "" || window.to == "" {
		window.empty = true
		return window, nil
	}
	start, end, lastClose, err := s.calendars.cycleBounds(window.from, window.to)
	switch {
	case err == nil:
		window.start, window.end, window.lastClose = start, end, lastClose
	case errors.Is(err, errNoTradingDay):
		window.empty = true
	default:
		from, _ := parseHistoryDate(window.from)
		to, _ := parseHistoryDate(window.to)
		window.start, window.end = from.AddDate(0, 0, -1).Add(15*time.Hour), to.Add(15*time.Hour)
		window.lastClose = to.Add(13*time.Hour + 45*time.Minute)
		window.calendarUnavailable = true
	}
	return window, nil
}

var errNoTradingDay = errors.New("window has no trading day")

// cycleBounds are the times of the cycles of the trading days from from to
// to: the night open before the first one, 15:00 of the last one, and the
// last one's day session close.
func (c calendarSet) cycleBounds(from, to string) (time.Time, time.Time, time.Time, error) {
	first, err := parseHistoryDate(from)
	if err != nil {
		return time.Time{}, time.Time{}, time.Time{}, err
	}
	last, err := parseHistoryDate(to)
	if err != nil {
		return time.Time{}, time.Time{}, time.Time{}, err
	}
	if open, err := c.isTradingDay(first); err != nil {
		return time.Time{}, time.Time{}, time.Time{}, err
	} else if !open {
		if first, err = c.next(first); err != nil {
			return time.Time{}, time.Time{}, time.Time{}, err
		}
	}
	if open, err := c.isTradingDay(last); err != nil {
		return time.Time{}, time.Time{}, time.Time{}, err
	} else if !open {
		if last, err = c.previous(last); err != nil {
			return time.Time{}, time.Time{}, time.Time{}, err
		}
	}
	if last.Before(first) {
		return time.Time{}, time.Time{}, time.Time{}, errNoTradingDay
	}
	night, err := c.window(first, "night")
	if err != nil {
		return time.Time{}, time.Time{}, time.Time{}, err
	}
	day, err := c.window(last, "day")
	if err != nil {
		return time.Time{}, time.Time{}, time.Time{}, err
	}
	return night.OpenAt, civilDay(last).Add(15 * time.Hour), day.CloseAt, nil
}

// innerPollOverlap is how much of (from, to) lies in the inner poll windows.
func (c calendarSet) innerPollOverlap(from, to time.Time) (time.Duration, error) {
	if !to.After(from) {
		return 0, nil
	}
	current, err := c.currentCycleDay(from)
	if err != nil {
		return 0, err
	}
	day, err := parseHistoryDate(current)
	if err != nil {
		return 0, err
	}
	total := time.Duration(0)
	for range maxHistoryDates + 1 {
		night, err := c.window(day, "night")
		if err != nil {
			return 0, err
		}
		if !night.OpenAt.Before(to) {
			return total, nil
		}
		session, err := c.window(day, "day")
		if err != nil {
			return 0, err
		}
		total += overlapDuration(from, to, night.OpenAt.Add(nightInnerOpenMargin), night.CloseAt.Add(-nightInnerCloseMargin))
		total += overlapDuration(from, to, session.OpenAt.Add(dayInnerOpenMargin), session.CloseAt.Add(-dayInnerCloseMargin))
		if day, err = c.next(day); err != nil {
			return 0, err
		}
	}
	return total, nil
}

func overlapDuration(from, to, start, end time.Time) time.Duration {
	if start.Before(from) {
		start = from
	}
	if end.After(to) {
		end = to
	}
	if !end.After(start) {
		return 0
	}
	return end.Sub(start)
}

// sortedEquityPoints is the series in time order (arrival order breaks ties).
func sortedEquityPoints(series *equitySeries) []equityPoint {
	points := make([]equityPoint, series.count())
	for index := range points {
		points[index] = series.point(index)
	}
	if series.unsorted {
		sort.SliceStable(points, func(i, j int) bool { return points[i].at < points[j].at })
	}
	return points
}

// traceResult is a window's full-resolution summary and its points: the
// observations with their drawdown and the missed-gap markers, in time order.
// anchors are the points the summary names (peak, trough, the deepest
// drawdown since the ledger start and in the window, and their high waters),
// which every downsampling keeps. endAfterNow: the book was exposed after a
// last point recorded after now, which prices nothing yet.
type traceResult struct {
	summary             EquitySummary
	points              []tracePoint
	reserved            []bool
	anchors             []int
	calendarUnavailable bool
	endAfterNow         bool
}

// tracePoint is one output point and what downsampling needs to know of it.
type tracePoint struct {
	point    EquityPoint
	gap      bool
	value    int64
	drawdown int64
	day      string
}

// equityTrace walks a window's points. exposedBeforeFirst is whether the book
// was exposed after the last point before the window, exposedAfterLast
// whether it was exposed after the window's last point (equityExposedAfter).
func equityTrace(s evidenceSnapshot, series *equitySeries, points []equityPoint, highWater int64, hasHighWater bool, window equityWindow, exposedBeforeFirst, untrustedTail, exposedAfterLast bool) traceResult {
	result := traceResult{summary: EquitySummary{EndStatus: equityEndUnknown, DrawdownReference: "since_ledger_start", MaxDrawdownStatus: drawdownUnknown, SamplingIntervalSecs: equitySamplingSeconds}}
	if len(points) == 0 {
		return result
	}
	summary := &result.summary
	scheduled := time.Duration(0)
	scheduledKnown := true
	missed := 0
	var maxDrawdown, windowMaxDrawdown int64
	var maxDrawdownHigh, windowMaxDrawdownHigh int64
	maxDrawdownIndex, maxDrawdownHighIndex, highIndex := -1, -1, -1
	windowHigh := int64(points[0].value)
	windowHighIndex, windowTroughIndex, windowTroughHighIndex := -1, -1, -1
	peakIndex, troughIndex := -1, -1
	gapAt := func(from time.Time, day string) {
		at := from.Add(equityGap)
		result.points = append(result.points, tracePoint{gap: true, day: day, point: EquityPoint{At: at.In(taipei), TradingDate: optionalString(day), Kind: equityKindGap}})
		missed++
	}
	classify := func(from, to time.Time) bool {
		duration := to.Sub(from)
		overlap, err := s.calendars.innerPollOverlap(from, to)
		if err != nil {
			scheduledKnown = false
			result.calendarUnavailable = true
			return true
		}
		if overlap > equityGap {
			scheduled += duration - overlap
			return true
		}
		scheduled += duration
		return false
	}
	// The stretch from the window start to the first point: exposed when the
	// point before the window left the book exposed or the first point
	// records exposure since the previous one. A gap that began before the
	// window is classified from the window start.
	if first := points[0]; (exposedBeforeFirst || first.exposedBefore()) && !window.start.IsZero() {
		at := time.UnixMilli(first.at).In(taipei)
		if from := window.start.In(taipei); at.Sub(from) > equityGap && classify(from, at) {
			day, err := s.calendars.currentCycleDay(from)
			if err != nil {
				day = series.dayName(first)
			}
			gapAt(from, day)
		}
	}
	for index, point := range points {
		value := int64(point.value)
		at := time.UnixMilli(point.at).In(taipei)
		day := series.dayName(point)
		if index > 0 {
			previous := points[index-1]
			if (previous.exposed() || point.exposedBefore()) && point.at-previous.at > equityGap.Milliseconds() {
				from := time.UnixMilli(previous.at).In(taipei)
				if classify(from, at) {
					gapAt(from, series.dayName(previous))
				}
			}
		}
		if !hasHighWater || value > highWater {
			highWater, hasHighWater, highIndex = value, true, len(result.points)
		}
		if index == 0 || value > windowHigh {
			windowHigh, windowHighIndex = value, len(result.points)
		}
		drawdown := highWater - value
		if drawdown > maxDrawdown || maxDrawdownIndex < 0 {
			maxDrawdown, maxDrawdownHigh, maxDrawdownIndex, maxDrawdownHighIndex = drawdown, highWater, len(result.points), highIndex
		}
		if windowDrawdown := windowHigh - value; windowDrawdown > windowMaxDrawdown {
			windowMaxDrawdown, windowMaxDrawdownHigh, windowTroughIndex, windowTroughHighIndex = windowDrawdown, windowHigh, len(result.points), windowHighIndex
		}
		basis := equityBasisSnapshot
		if point.flags&equityFlatRealized != 0 {
			basis = equityBasisFlat
		}
		output := EquityPoint{At: at, TradingDate: optionalString(day), Kind: equityKindPoint, Basis: stringPtr(basis), EquityTWD: int64Ptr(value), DrawdownTWD: int64Ptr(drawdown), DrawdownPct: percentOf(drawdown, highWater)}
		if peakIndex < 0 || value > result.points[peakIndex].value {
			peakIndex = len(result.points)
		}
		if troughIndex < 0 || value < result.points[troughIndex].value {
			troughIndex = len(result.points)
		}
		result.points = append(result.points, tracePoint{point: output, value: value, drawdown: drawdown, day: day})
	}
	last := points[len(points)-1]
	lastAt := time.UnixMilli(last.at).In(taipei)
	end := window.lastClose
	if now := s.now; !now.IsZero() && now.Before(end) {
		end = now
	}
	trailing, trailingMissed := false, false
	switch {
	case untrustedTail:
		trailing, trailingMissed = true, true
		gapAt(lastAt, series.dayName(last))
	case exposedAfterLast && !s.now.IsZero() && lastAt.After(s.now):
		// As markClassify: an exposed book's point after now (a clock ahead
		// of the reader's) measures no poll gap up to now.
		result.endAfterNow = true
	case exposedAfterLast && end.Sub(lastAt) > equityGap:
		trailing = true
		if trailingMissed = classify(lastAt, end); trailingMissed {
			gapAt(lastAt, series.dayName(last))
		}
	}
	first := points[0]
	start := int64(first.value)
	finalValue := int64(last.value)
	summary.StartEquityTWD, summary.StartAt = int64Ptr(start), timePtr(time.UnixMilli(first.at).In(taipei))
	summary.EndEquityTWD, summary.EndAt = int64Ptr(finalValue), timePtr(lastAt)
	summary.ChangeTWD = int64Ptr(finalValue - start)
	summary.ReturnPct = percentOf(finalValue-start, start)
	summary.PeakEquityTWD, summary.PeakAt = int64Ptr(result.points[peakIndex].value), timePtr(result.points[peakIndex].point.At)
	summary.TroughEquityTWD, summary.TroughAt = int64Ptr(result.points[troughIndex].value), timePtr(result.points[troughIndex].point.At)
	summary.HighWaterTWD = int64Ptr(highWater)
	summary.MaxDrawdownTWD, summary.MaxDrawdownPct = int64Ptr(maxDrawdown), percentOf(maxDrawdown, maxDrawdownHigh)
	summary.MaxDrawdownAt = timePtr(result.points[maxDrawdownIndex].point.At)
	summary.WindowMaxDrawdownTWD, summary.WindowMaxDrawdownPct = int64Ptr(windowMaxDrawdown), percentOf(windowMaxDrawdown, windowMaxDrawdownHigh)
	summary.ObservationCount = len(points)
	summary.MissedGapCount = missed
	summary.MaxDrawdownStatus = drawdownObservedComplete
	if missed > 0 {
		summary.MaxDrawdownStatus = drawdownLowerBound
	}
	switch {
	case result.endAfterNow:
		summary.EndStatus = equityEndUnknown
		summary.ChangeTWD, summary.ReturnPct = nil, nil
	case trailingMissed:
		summary.EndStatus = equityEndStale
	case trailing:
		summary.EndStatus = equityEndLastSessionMark
	default:
		summary.EndStatus = equityEndCurrent
		summary.CurrentDrawdownTWD = int64Ptr(highWater - finalValue)
	}
	if scheduledKnown {
		seconds := int64(scheduled / time.Second)
		summary.ScheduledUnobservedSec = &seconds
	}
	// Reserved for downsampling: the missed gaps, each segment's first and
	// last point, and the anchors (the peak, the trough, the deepest drawdown
	// since the ledger start and in the window, and their high waters).
	result.reserved = make([]bool, len(result.points))
	segmentStart := true
	for index := range result.points {
		if result.points[index].gap {
			result.reserved[index] = true
			if index > 0 && !result.points[index-1].gap {
				result.reserved[index-1] = true
			}
			segmentStart = true
			continue
		}
		if segmentStart {
			result.reserved[index] = true
			segmentStart = false
		}
	}
	for index := len(result.points) - 1; index >= 0; index-- {
		if !result.points[index].gap {
			result.reserved[index] = true
			break
		}
	}
	for _, index := range []int{peakIndex, troughIndex, maxDrawdownIndex, maxDrawdownHighIndex, windowTroughIndex, windowTroughHighIndex} {
		if index >= 0 {
			result.reserved[index] = true
			result.anchors = append(result.anchors, index)
		}
	}
	return result
}

// equityExposedAfter is whether the book was exposed after points[hi-1]:
// that point says so, or the next point (or, at the series' end, a row after
// the last point) records exposure in between.
func equityExposedAfter(series *equitySeries, points []equityPoint, hi int) bool {
	if hi == 0 {
		return false
	}
	if points[hi-1].exposed() {
		return true
	}
	if hi < len(points) {
		return points[hi].exposedBefore()
	}
	return series.exposedSince
}

func int64Ptr(value int64) *int64 { return &value }

func optionalString(value string) *string {
	if value == "" {
		return nil
	}
	return &value
}

// percentOf is part/whole in percent, or nil without a positive whole.
func percentOf(part, whole int64) *float64 {
	if whole <= 0 {
		return nil
	}
	return float64Ptr(float64(part) / float64(whole) * 100)
}
