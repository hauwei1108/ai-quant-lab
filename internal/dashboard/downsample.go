package dashboard

// Equity downsampling is deterministic, linear in the points, and returns an
// ordered subset of the source points with their exact values; nothing is
// averaged.
//
//  1. At most max points: everything.
//  2. Otherwise the reserved points (every missed gap, the first and last point
//     of each segment between missed gaps, and the anchors: the peak, the
//     trough, the deepest drawdown since the ledger start and in the window,
//     and their high waters) are kept, and floor((max-reserved)/5)
//     equal-count buckets are spread over the segments in proportion to their
//     length; each bucket keeps its first, last, lowest, highest and deepest
//     drawdown point.
//  3. More reserved points than max but at most maxEquityPoints: only the
//     reserved points (budget_raised; returned_points exceeds max_points).
//  4. More reserved points than that: per trading day the first, last,
//     lowest, highest and deepest drawdown point and a missed-gap marker,
//     and the anchors (daily_m4, daily_fallback).

const (
	downsampleM4           = "m4_with_drawdown"
	downsampleDaily        = "daily_m4"
	downsampleWithinBudget = "within_budget"
	downsampleRaised       = "budget_raised"
	downsampleDailyStatus  = "daily_fallback"
)

func downsampleEquity(points []tracePoint, reserved []bool, anchors []int, max int) ([]EquityPoint, DownsamplingInfo) {
	info := DownsamplingInfo{Method: downsampleM4, Status: downsampleWithinBudget, SourcePoints: len(points), MaxPoints: max}
	keep := make([]bool, len(points))
	switch {
	case len(points) <= max:
		for index := range keep {
			keep[index] = true
		}
	default:
		reservedCount := 0
		for index, value := range reserved {
			if value {
				keep[index] = true
				reservedCount++
			}
		}
		switch {
		case reservedCount <= max:
			spreadBuckets(points, keep, (max-reservedCount)/5)
		case reservedCount <= maxEquityPoints:
			info.Status = downsampleRaised
		default:
			info.Method, info.Status = downsampleDaily, downsampleDailyStatus
			keep = dailyM4(points)
			for _, index := range anchors {
				keep[index] = true
			}
		}
	}
	result := make([]EquityPoint, 0, max)
	for index, kept := range keep {
		if kept {
			result = append(result, points[index].point)
		}
	}
	info.ReturnedPoints = len(result)
	info.Applied = info.ReturnedPoints < info.SourcePoints
	return result, info
}

// segment is a run of observations between missed gaps, [start, end).
type segment struct{ start, end int }

func equitySegments(points []tracePoint) []segment {
	segments := []segment{}
	start := -1
	for index, point := range points {
		if point.gap {
			if start >= 0 {
				segments = append(segments, segment{start: start, end: index})
				start = -1
			}
			continue
		}
		if start < 0 {
			start = index
		}
	}
	if start >= 0 {
		segments = append(segments, segment{start: start, end: len(points)})
	}
	return segments
}

// spreadBuckets marks the M4-with-drawdown points of buckets equal-count
// buckets spread over the segments in proportion to their length; the
// remainder goes to the largest fractional shares, earlier segments first.
func spreadBuckets(points []tracePoint, keep []bool, buckets int) {
	segments := equitySegments(points)
	total := 0
	for _, part := range segments {
		total += part.end - part.start
	}
	if buckets <= 0 || total == 0 {
		return
	}
	shares := make([]int, len(segments))
	remainders := make([]int, len(segments))
	assigned := 0
	for index, part := range segments {
		length := part.end - part.start
		shares[index] = buckets * length / total
		remainders[index] = buckets * length % total
		assigned += shares[index]
	}
	for assigned < buckets {
		best := -1
		for index := range segments {
			if shares[index] >= segments[index].end-segments[index].start {
				continue
			}
			if best < 0 || remainders[index] > remainders[best] {
				best = index
			}
		}
		if best < 0 {
			break
		}
		shares[best]++
		remainders[best] = -1
		assigned++
	}
	for index, part := range segments {
		count := shares[index]
		length := part.end - part.start
		if count > length {
			count = length
		}
		for bucket := 0; bucket < count; bucket++ {
			from := part.start + bucket*length/count
			to := part.start + (bucket+1)*length/count
			markM4(points, keep, from, to)
		}
	}
}

// markM4 keeps a range's first, last, lowest, highest and deepest drawdown
// observation (the first of equals).
func markM4(points []tracePoint, keep []bool, from, to int) {
	if from >= to {
		return
	}
	low, high, deep := from, from, from
	for index := from; index < to; index++ {
		if points[index].value < points[low].value {
			low = index
		}
		if points[index].value > points[high].value {
			high = index
		}
		if points[index].drawdown > points[deep].drawdown {
			deep = index
		}
	}
	for _, index := range []int{from, to - 1, low, high, deep} {
		keep[index] = true
	}
}

// dailyM4 keeps per trading day the M4-with-drawdown observations and the
// first missed-gap marker.
func dailyM4(points []tracePoint) []bool {
	keep := make([]bool, len(points))
	start := 0
	for start < len(points) {
		end := start
		for end < len(points) && points[end].day == points[start].day {
			end++
		}
		gapKept := false
		observationStart := -1
		for index := start; index <= end; index++ {
			if index < end && !points[index].gap {
				if observationStart < 0 {
					observationStart = index
				}
				continue
			}
			if observationStart >= 0 {
				markM4(points, keep, observationStart, index)
				observationStart = -1
			}
			if index < end && points[index].gap && !gapKept {
				keep[index], gapKept = true, true
			}
		}
		start = end
	}
	return keep
}
