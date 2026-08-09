package strategyengine_test

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
)

type goldenCorpus struct {
	Oracle   string       `json:"oracle"`
	EngineID string       `json:"engine_id"`
	Cases    []goldenCase `json:"cases"`
}

type goldenCase struct {
	Name               string         `json:"name"`
	PriorSlopes        []float64      `json:"prior_slopes"`
	CurrentSlope       float64        `json:"current_slope"`
	CurrentVolumeRatio *float64       `json:"current_volume_ratio"`
	Direction          string         `json:"direction"`
	Volatility         string         `json:"volatility"`
	Expected           goldenExpected `json:"expected"`
}

type goldenExpected struct {
	RawSignal        string   `json:"raw_signal"`
	Position         int      `json:"position"`
	Reason           string   `json:"reason"`
	ReferenceCount   int      `json:"reference_count"`
	LowerBoundary    *float64 `json:"lower_boundary"`
	UpperBoundary    *float64 `json:"upper_boundary"`
	CurveEligible    bool     `json:"curve_eligible"`
	RegimeApplicable bool     `json:"regime_applicable"`
}

func TestPriorDayCarryIntradayMatchesPythonGoldenCorpus(t *testing.T) {
	corpus := loadGoldenCorpus(t)
	if corpus.Oracle == "" {
		t.Fatal("golden oracle must be recorded")
	}
	engine := strategyengine.New()
	for _, tc := range corpus.Cases {
		t.Run(tc.Name, func(t *testing.T) {
			request := validRequest(corpus.EngineID, tc)
			got, err := engine.Evaluate(context.Background(), request)
			if err != nil {
				t.Fatal(err)
			}
			if got.Signal.RawSignal != tc.Expected.RawSignal || got.Position.DuringSession != tc.Expected.Position || got.Signal.Reason != tc.Expected.Reason {
				t.Fatalf("signal/position/reason = %q/%d/%q", got.Signal.RawSignal, got.Position.DuringSession, got.Signal.Reason)
			}
			if got.TermStructure.ReferenceCount != tc.Expected.ReferenceCount || !sameFloat(got.TermStructure.Boundaries.LowerEntry, tc.Expected.LowerBoundary) || !sameFloat(got.TermStructure.Boundaries.UpperEntry, tc.Expected.UpperBoundary) {
				t.Fatalf("reference = %d/%v/%v", got.TermStructure.ReferenceCount, got.TermStructure.Boundaries.LowerEntry, got.TermStructure.Boundaries.UpperEntry)
			}
			if got.TermStructure.CurveEligible != tc.Expected.CurveEligible || got.Regime.Applicable != tc.Expected.RegimeApplicable {
				t.Fatalf("eligibility = %t/%t", got.TermStructure.CurveEligible, got.Regime.Applicable)
			}
			if got.AsOf != "2026-08-08" || got.Signal.EffectiveSession != "next_complete_day_session_open_to_close" || got.Position.AfterSessionClose != 0 || got.Session.OvernightPositionAllowed {
				t.Fatalf("session invariants = %#v", got)
			}
		})
	}
}

func TestPriorDayCarryReferenceExcludesCurrentAndFutureObservations(t *testing.T) {
	tc := goldenCase{PriorSlopes: []float64{0.01, 0.02, 0.03}, CurrentSlope: 0.005, Direction: "Sideway", Volatility: "Normal"}
	request := validRequest("tx-prior-day-carry-intraday", tc)
	request.Inputs.TermStructure.Observations = append(request.Inputs.TermStructure.Observations, eligibleObservation("2026-08-09", -99, "Sideway", "Normal"))

	got, err := strategyengine.New().Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if got.TermStructure.ReferenceCount != 3 || got.TermStructure.Boundaries.LowerEntry == nil || *got.TermStructure.Boundaries.LowerEntry != 0.012 {
		t.Fatalf("future/current data leaked into reference distribution: %#v", got)
	}
}

func TestPriorDayCarryFailsClosedOnInvalidConfigurationAndMissingAsOf(t *testing.T) {
	tc := goldenCase{PriorSlopes: []float64{0.01, 0.02, 0.03}, CurrentSlope: 0.005, Direction: "Sideway", Volatility: "Normal"}
	request := validRequest("tx-prior-day-carry-intraday", tc)
	request.Inputs.Details.PriorDayCarry.MinimumNextToNearVolumeRatio = 0
	if _, err := strategyengine.New().Evaluate(context.Background(), request); !errors.Is(err, strategyengine.ErrConfigInvalid) {
		t.Fatalf("invalid config error = %v", err)
	}

	request = validRequest("tx-prior-day-carry-intraday", tc)
	request.AsOf = "2026-08-10"
	if _, err := strategyengine.New().Evaluate(context.Background(), request); !errors.Is(err, strategyengine.ErrSignalDateUnavailable) {
		t.Fatalf("missing as-of error = %v", err)
	}
}

func TestEngineFailsClosedOnUnsupportedEngineCancellationAlignmentAndInvalidReference(t *testing.T) {
	tc := goldenCase{PriorSlopes: []float64{0.01, 0.02, 0.03}, CurrentSlope: 0.005, Direction: "Sideway", Volatility: "Normal"}
	request := validRequest("unknown", tc)
	if _, err := strategyengine.New().Evaluate(context.Background(), request); !errors.Is(err, strategyengine.ErrEngineUnsupported) {
		t.Fatalf("unsupported engine error = %v", err)
	}

	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	request = validRequest("tx-prior-day-carry-intraday", tc)
	if _, err := strategyengine.New().Evaluate(ctx, request); !errors.Is(err, context.Canceled) {
		t.Fatalf("cancellation error = %v", err)
	}

	request = validRequest("tx-prior-day-carry-intraday", tc)
	request.Inputs.TermStructure.Observations[len(request.Inputs.TermStructure.Observations)-1].RegimeDirection = ""
	if _, err := strategyengine.New().Evaluate(context.Background(), request); !errors.Is(err, strategyengine.ErrRegimeAlignment) {
		t.Fatalf("regime alignment error = %v", err)
	}

	request = validRequest("tx-prior-day-carry-intraday", tc)
	request.Inputs.TermStructure.Observations[0].MonthlySlope = nil
	if _, err := strategyengine.New().Evaluate(context.Background(), request); !errors.Is(err, strategyengine.ErrObservationInvalid) {
		t.Fatalf("invalid reference error = %v", err)
	}
}

func validRequest(engineID string, tc goldenCase) strategyengine.Request {
	observations := make([]strategyengine.Observation, 0, len(tc.PriorSlopes)+1)
	for index, slope := range tc.PriorSlopes {
		date := "2026-08-0" + string(rune('1'+index))
		observations = append(observations, eligibleObservation(date, slope, "Sideway", "Normal"))
	}
	current := eligibleObservation("2026-08-08", tc.CurrentSlope, tc.Direction, tc.Volatility)
	if tc.CurrentVolumeRatio != nil {
		current.VolumeRatio = tc.CurrentVolumeRatio
	}
	observations = append(observations, current)
	return strategyengine.Request{
		EngineID: engineID,
		AsOf:     "2026-08-08",
		Inputs: strategyengine.StrategyInputs{
			TermStructure: strategyengine.TermStructureEvidence{Observations: observations},
			Regime:        strategyengine.RegimeEvidence{Eligibility: []strategyengine.RegimeRule{{Direction: "Sideway", Volatility: []string{"Normal"}, AllowedPositions: []string{"long", "short"}}}},
			Details: strategyengine.StrategyDetails{PriorDayCarry: &strategyengine.PriorDayCarryParameters{
				ReferenceObservations:              5,
				MinimumReferenceObservations:       3,
				LowerEntryPercentile:               0.1,
				UpperEntryPercentile:               0.9,
				MinimumNextToNearVolumeRatio:       0.01,
				MaximumNextToNearVolumeRatio:       1.0,
				MinimumTradingDaysToLastTradingDay: 1,
			}},
		},
	}
}

func eligibleObservation(date string, slope float64, direction, volatility string) strategyengine.Observation {
	openInterest := 100.0
	volumeRatio := 0.5
	expiry := 20
	lastTradingDay := "2026-09-16"
	nearContract := "202609"
	return strategyengine.Observation{
		Date:                        date,
		Complete:                    true,
		NearOpenInterest:            &openInterest,
		NextOpenInterest:            &openInterest,
		VolumeRatio:                 &volumeRatio,
		VerifiedLastTradingDay:      &lastTradingDay,
		TradingDaysToLastTradingDay: &expiry,
		MonthlySlope:                &slope,
		NearContract:                &nearContract,
		RegimeDirection:             direction,
		RegimeVolatility:            volatility,
	}
}

func loadGoldenCorpus(t *testing.T) goldenCorpus {
	t.Helper()
	content, err := os.ReadFile(filepath.Join("testdata", "prior_day_carry_intraday_golden.json"))
	if err != nil {
		t.Fatal(err)
	}
	var corpus goldenCorpus
	if err := json.Unmarshal(content, &corpus); err != nil {
		t.Fatal(err)
	}
	return corpus
}

func sameFloat(got, want *float64) bool {
	if got == nil || want == nil {
		return got == nil && want == nil
	}
	return math.Abs(*got-*want) <= 1e-12
}
