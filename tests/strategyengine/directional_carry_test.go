package strategyengine_test

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
)

type directionalCarryCorpus struct {
	EngineID            string                                    `json:"engine_id"`
	EvaluationStartDate string                                    `json:"evaluation_start_date"`
	Parameters          strategyengine.DirectionalCarryParameters `json:"parameters"`
	Cases               []directionalCarryCase                    `json:"cases"`
}

type directionalCarryCase struct {
	Name                    string                    `json:"name"`
	Slopes                  []float64                 `json:"slopes"`
	FutureSlopes            []float64                 `json:"future_slopes"`
	AsOf                    string                    `json:"as_of"`
	PairChangeAt            *int                      `json:"pair_change_at"`
	MissingNearSettlementAt *int                      `json:"missing_near_settlement_at"`
	RegimeDirection         string                    `json:"regime_direction"`
	Expected                *directionalCarryExpected `json:"expected"`
	ExpectedErrorCode       string                    `json:"expected_error_code"`
}

type directionalCarryExpected struct {
	Action                    string   `json:"action"`
	FromPosition              int      `json:"from_position"`
	TargetPosition            int      `json:"target_position"`
	TargetContract            *string  `json:"target_contract"`
	RawSignal                 string   `json:"raw_signal"`
	DecisionReason            string   `json:"decision_reason"`
	HoldingPeriodsAfterSignal int      `json:"holding_periods_after_signal"`
	ReferenceCount            int      `json:"reference_count"`
	LowerEntryBoundary        *float64 `json:"lower_entry_boundary"`
	UpperEntryBoundary        *float64 `json:"upper_entry_boundary"`
	LowerExitBoundary         *float64 `json:"lower_exit_boundary"`
	UpperExitBoundary         *float64 `json:"upper_exit_boundary"`
	ExpirySafe                bool     `json:"expiry_safe"`
	RegimeApplicable          bool     `json:"regime_applicable"`
	EffectiveSession          string   `json:"effective_session"`
}

func TestDirectionalCarryMatchesPythonGoldenCorpus(t *testing.T) {
	corpus := loadDirectionalCarryCorpus(t)
	if corpus.EngineID != strategyengine.DirectionalCarryEngineID {
		t.Fatalf("engine id = %q", corpus.EngineID)
	}
	engine := strategyengine.New()
	for _, tc := range corpus.Cases {
		t.Run(tc.Name, func(t *testing.T) {
			request := directionalCarryRequest(corpus, tc)
			got, err := engine.Evaluate(context.Background(), request)
			if tc.ExpectedErrorCode != "" {
				if err == nil {
					t.Fatalf("expected fail-closed error %q", tc.ExpectedErrorCode)
				}
				if tc.ExpectedErrorCode == "held_contract_price_missing" && !errors.Is(err, strategyengine.ErrHeldContractPriceMissing) {
					t.Fatalf("error = %v, want held contract price missing", err)
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			assertDirectionalCarryResult(t, got, *tc.Expected)
		})
	}
}

func TestDirectionalCarryRequiresRegimeAlignmentThroughAsOf(t *testing.T) {
	corpus := loadDirectionalCarryCorpus(t)
	request := directionalCarryRequest(corpus, corpus.Cases[0])
	request.Inputs.TermStructure.Observations[0].RegimeDirection = ""

	if _, err := strategyengine.New().Evaluate(context.Background(), request); !errors.Is(err, strategyengine.ErrRegimeAlignment) {
		t.Fatalf("regime alignment error = %v", err)
	}
}

func TestDirectionalCarryAsOfDoesNotReadFutureData(t *testing.T) {
	corpus := loadDirectionalCarryCorpus(t)
	tc := corpus.Cases[len(corpus.Cases)-1]
	request := directionalCarryRequest(corpus, tc)
	got, err := strategyengine.New().Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if got.TermStructure.ReferenceCount != 4 || got.Position.Target != 1 || got.Signal.Reason != "long_calendar_spread_entry" {
		t.Fatalf("as-of result leaked future data: %#v", got)
	}
}

func loadDirectionalCarryCorpus(t *testing.T) directionalCarryCorpus {
	t.Helper()
	content, err := os.ReadFile(filepath.Join("testdata", "directional_carry_golden.json"))
	if err != nil {
		t.Fatal(err)
	}
	var corpus directionalCarryCorpus
	if err := json.Unmarshal(content, &corpus); err != nil {
		t.Fatal(err)
	}
	return corpus
}

func directionalCarryRequest(corpus directionalCarryCorpus, tc directionalCarryCase) strategyengine.Request {
	slopes := append([]float64(nil), tc.Slopes...)
	slopes = append(slopes, tc.FutureSlopes...)
	observations := make([]strategyengine.Observation, 0, len(slopes))
	for index, slope := range slopes {
		near := "202001"
		next := "202002"
		if tc.PairChangeAt != nil && index >= *tc.PairChangeAt {
			near = "202002"
			next = "202003"
		}
		volumeRatio := 0.1
		nearOI := 5000.0
		nextOI := 1000.0
		tradingDays := 20 - index
		lastTradingDay := "2020-02-15"
		expiryCalendarStatus := "verified_nominal"
		settlements := map[string]float64{near: 1000, next: 1000 * (1 + slope)}
		if tc.PairChangeAt != nil && index >= *tc.PairChangeAt {
			settlements["202001"] = 1000
		}
		if tc.MissingNearSettlementAt != nil && index == *tc.MissingNearSettlementAt {
			missingContract := near
			if tc.PairChangeAt != nil && index >= *tc.PairChangeAt {
				missingContract = "202001"
			}
			delete(settlements, missingContract)
		}
		regimeDirection := tc.RegimeDirection
		observations = append(observations, strategyengine.Observation{
			Date:                        dateAt(index),
			Complete:                    true,
			NearOpenInterest:            &nearOI,
			NextOpenInterest:            &nextOI,
			VolumeRatio:                 &volumeRatio,
			MonthlySlope:                &slope,
			Pair:                        &strategyengine.ContractPair{Near: near, Next: next},
			NearContract:                &near,
			NextContract:                &next,
			SettlementByContract:        settlements,
			ExpiryCalendarStatus:        &expiryCalendarStatus,
			VerifiedLastTradingDay:      &lastTradingDay,
			TradingDaysToLastTradingDay: &tradingDays,
			RegimeDirection:             regimeDirection,
			RegimeVolatility:            "Normal",
		})
	}
	return strategyengine.Request{
		EngineID: corpus.EngineID,
		AsOf:     tc.AsOf,
		Inputs: strategyengine.StrategyInputs{
			EvaluationWindow: strategyengine.EvaluationWindow{StartDate: corpus.EvaluationStartDate},
			TermStructure:    strategyengine.TermStructureEvidence{Observations: observations},
			Regime:           strategyengine.RegimeEvidence{Eligibility: []strategyengine.RegimeRule{{Direction: "Sideway", Volatility: []string{"Normal"}, AllowedPositions: []string{"long", "short"}}}},
			Details:          strategyengine.StrategyDetails{DirectionalCarry: &corpus.Parameters},
		},
	}
}

func assertDirectionalCarryResult(t *testing.T, got strategyengine.Result, want directionalCarryExpected) {
	t.Helper()
	if got.Signal.Action != want.Action || got.Position.From != want.FromPosition || got.Position.Target != want.TargetPosition || got.Signal.RawSignal != want.RawSignal || got.Signal.Reason != want.DecisionReason {
		t.Fatalf("state = %q/%d/%d/%q/%q", got.Signal.Action, got.Position.From, got.Position.Target, got.Signal.RawSignal, got.Signal.Reason)
	}
	if !sameStringPtr(got.Contracts.TargetContract, want.TargetContract) || got.Position.HoldingPeriodsAfterSignal != want.HoldingPeriodsAfterSignal || got.TermStructure.ReferenceCount != want.ReferenceCount {
		t.Fatalf("contract/holding/reference = %v/%d/%d", got.Contracts.TargetContract, got.Position.HoldingPeriodsAfterSignal, got.TermStructure.ReferenceCount)
	}
	if !sameFloatPtr(got.TermStructure.Boundaries.LowerEntry, want.LowerEntryBoundary) || !sameFloatPtr(got.TermStructure.Boundaries.UpperEntry, want.UpperEntryBoundary) || !sameFloatPtr(got.TermStructure.Boundaries.LowerExit, want.LowerExitBoundary) || !sameFloatPtr(got.TermStructure.Boundaries.UpperExit, want.UpperExitBoundary) {
		t.Fatalf("boundaries = %v/%v/%v/%v", got.TermStructure.Boundaries.LowerEntry, got.TermStructure.Boundaries.UpperEntry, got.TermStructure.Boundaries.LowerExit, got.TermStructure.Boundaries.UpperExit)
	}
	if got.Contracts.ExpirySafe != want.ExpirySafe || got.Regime.Applicable != want.RegimeApplicable {
		t.Fatalf("gates = %t/%t", got.Contracts.ExpirySafe, got.Regime.Applicable)
	}
	if got.Signal.EffectiveSession != want.EffectiveSession {
		t.Fatalf("effective session = %q, want %q", got.Signal.EffectiveSession, want.EffectiveSession)
	}
}

func dateAt(index int) string { return fmt.Sprintf("2020-01-%02d", index+1) }

func sameStringPtr(got, want *string) bool {
	if got == nil || want == nil {
		return got == nil && want == nil
	}
	return *got == *want
}

func sameFloatPtr(got, want *float64) bool {
	if got == nil || want == nil {
		return got == nil && want == nil
	}
	return math.Abs(*got-*want) <= 1e-12
}
