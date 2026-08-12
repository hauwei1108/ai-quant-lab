package runtime

import (
	"math"
	"strings"
	"time"
)

const openingObservationMaximumAge = 15 * time.Minute

// OpeningGapGuard is produced by a deterministic Strategy evaluation before
// the execution session. Runtime owns the final check against the first
// completed 08:46 minute observation and can only reduce exposure to cash.
type OpeningGapGuard struct {
	ExecutionDate               string  `json:"execution_date"`
	Contract                    string  `json:"contract"`
	PriorClose                  float64 `json:"prior_close"`
	MaximumDirectionalGapReturn float64 `json:"maximum_directional_gap_return"`
}

type OpeningObservation struct {
	Contract    string
	ObservedAt  time.Time
	Open        float64
	Completed   bool
	EvaluatedAt time.Time
}

type EntryGuardResult struct {
	Passed               bool    `json:"passed"`
	ReasonCode           string  `json:"reason_code"`
	DirectionalGapReturn float64 `json:"directional_gap_return,omitempty"`
}

// ApplyOpeningGapGuards preserves a valid directional signal or reduces it to
// cash. It never creates or reverses exposure.
func ApplyOpeningGapGuards(signals []StrategySignal, observation OpeningObservation) []StrategySignal {
	result := append([]StrategySignal(nil), signals...)
	for index := range result {
		guard := result[index].OpeningGapGuard
		if guard == nil || result[index].Direction == 0 {
			continue
		}
		passed, reason, directionalGap := openingGapAllowed(result[index].Direction, *guard, observation)
		result[index].EntryGuardResult = &EntryGuardResult{Passed: passed, ReasonCode: reason, DirectionalGapReturn: directionalGap}
		if !passed {
			result[index].Direction = 0
			result[index].EffectiveSignal = "flat"
		}
	}
	return result
}

func openingGapAllowed(direction int, guard OpeningGapGuard, observation OpeningObservation) (bool, string, float64) {
	if direction != -1 && direction != 1 ||
		strings.TrimSpace(guard.ExecutionDate) == "" ||
		strings.TrimSpace(guard.Contract) == "" ||
		!finiteOpeningValue(guard.PriorClose) ||
		!finiteOpeningThreshold(guard.MaximumDirectionalGapReturn) ||
		guard.MaximumDirectionalGapReturn >= 1 {
		return false, "opening_gap_guard_invalid", 0
	}
	if !observation.Completed || strings.TrimSpace(observation.Contract) == "" || !finiteOpeningValue(observation.Open) || observation.ObservedAt.IsZero() || observation.EvaluatedAt.IsZero() {
		return false, "opening_observation_missing", 0
	}
	if observation.Contract != guard.Contract {
		return false, "opening_contract_mismatch", 0
	}
	location := time.FixedZone("Asia/Taipei", 8*60*60)
	observed := observation.ObservedAt.In(location)
	if observed.Format("2006-01-02") != guard.ExecutionDate || observed.Hour() != 8 || observed.Minute() != 46 || observation.EvaluatedAt.Before(observation.ObservedAt) || observation.EvaluatedAt.Sub(observation.ObservedAt) > openingObservationMaximumAge {
		return false, "opening_observation_stale", 0
	}
	gap := observation.Open/guard.PriorClose - 1
	directionalGap := float64(direction) * gap
	if directionalGap > guard.MaximumDirectionalGapReturn {
		return false, "opening_gap_exceeded", directionalGap
	}
	return true, "opening_gap_allowed", directionalGap
}

func finiteOpeningValue(value float64) bool {
	return value > 0 && !math.IsNaN(value) && !math.IsInf(value, 0)
}

func finiteOpeningThreshold(value float64) bool {
	return value >= 0 && !math.IsNaN(value) && !math.IsInf(value, 0)
}
