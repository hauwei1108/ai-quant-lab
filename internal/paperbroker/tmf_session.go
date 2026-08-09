package paperbroker

import (
	"fmt"
	"math"
	"time"
)

var taipeiLocation = time.FixedZone("Asia/Taipei", 8*60*60)

// TMFTradingDate validates an explicit broker-policy session and maps a night
// observation after midnight to the preceding calendar trading date.
func TMFTradingDate(session TMFSession, observedAt time.Time) (time.Time, error) {
	if observedAt.IsZero() {
		return time.Time{}, ErrInvalidLifecycleRequest
	}
	local := observedAt.In(taipeiLocation)
	minutes := local.Hour()*60 + local.Minute()
	switch session {
	case TMFSessionDay:
		if minutes < 8*60+45 || minutes > 13*60+45 {
			return time.Time{}, ErrInvalidLifecycleRequest
		}
	case TMFSessionNight:
		if !(minutes >= 15*60 || minutes <= 5*60) {
			return time.Time{}, ErrInvalidLifecycleRequest
		}
		if minutes <= 5*60 {
			local = local.AddDate(0, 0, -1)
		}
	default:
		return time.Time{}, ErrInvalidLifecycleRequest
	}
	return time.Date(local.Year(), local.Month(), local.Day(), 0, 0, 0, 0, taipeiLocation), nil
}

func validTMFMarketAt(m TMFMarketSummary, at time.Time) bool {
	if !validID(m.EvidenceID) || m.ObservedAt.IsZero() || at.Before(m.ObservedAt) {
		return false
	}
	_, err := TMFTradingDate(m.Session, m.ObservedAt)
	return err == nil && finitePrice(m.Low) && finitePrice(m.High) && finitePrice(m.Close) && m.Low <= m.High
}
func finitePrice(value float64) bool { return !math.IsNaN(value) && !math.IsInf(value, 0) && value > 0 }
func tmfTradingDateString(session TMFSession, observedAt time.Time) string {
	d, err := TMFTradingDate(session, observedAt)
	if err != nil {
		return ""
	}
	return d.Format("2006-01-02")
}
func requireSameTMFMarketEvidence(expected, actual string) error {
	if expected == "" || expected != actual {
		return fmt.Errorf("%w: market evidence", ErrInvalidLifecycleRequest)
	}
	return nil
}
