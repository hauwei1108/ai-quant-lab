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

type priceShockGoldenCorpus struct {
	Oracle string                 `json:"oracle"`
	Cases  []priceShockGoldenCase `json:"cases"`
}

type priceShockGoldenCase struct {
	Name             string    `json:"name"`
	EngineID         string    `json:"engine_id"`
	Returns          []float64 `json:"returns"`
	RawSignal        string    `json:"raw_signal"`
	Position         int       `json:"position"`
	Reason           string    `json:"reason"`
	EffectiveSession string    `json:"effective_session"`
	Action           string    `json:"action"`
	ShockCount       int       `json:"shock_count"`
	ShockBoundary    float64   `json:"shock_boundary"`
	ATRCount         int       `json:"atr_count"`
	PriorATR         float64   `json:"prior_atr"`
	TrueRange        float64   `json:"true_range"`
	RangeRatio       float64   `json:"range_ratio"`
	AfterNight       int       `json:"after_night"`
	DuringClosed     int       `json:"during_closed"`
	DuringNextDay    int       `json:"during_next_day"`
	Overnight        bool      `json:"overnight"`
	CalendarMidnight bool      `json:"calendar_midnight"`
	PostSession      bool      `json:"post_session"`
}

func TestPriceShockThreeEnginesMatchPythonGoldenCorpus(t *testing.T) {
	content, err := os.ReadFile(filepath.Join("testdata", "price_shock_golden.json"))
	if err != nil {
		t.Fatal(err)
	}
	var corpus priceShockGoldenCorpus
	if err := json.Unmarshal(content, &corpus); err != nil {
		t.Fatal(err)
	}
	if corpus.Oracle == "" {
		t.Fatal("golden oracle must be recorded")
	}
	for _, tc := range corpus.Cases {
		t.Run(tc.Name, func(t *testing.T) {
			request := priceShockRequest(tc.EngineID, tc.Returns)
			if tc.EngineID == strategyengine.DayPriceShockCrossSessionEngineID {
				nextDayTrading := true
				request.NextCalendarDayTrading = &nextDayTrading
			}
			got, err := strategyengine.New().Evaluate(context.Background(), request)
			if err != nil {
				t.Fatal(err)
			}
			if got.RawSignal != tc.RawSignal || got.TargetPositionDuringSession != tc.Position || got.DecisionReason != tc.Reason || got.EffectiveSession != tc.EffectiveSession || got.Action != tc.Action {
				t.Fatalf("signal/session = %#v", got)
			}
			if got.TargetPositionAfterNightClose != tc.AfterNight || got.TargetPositionDuringClosedInterval != tc.DuringClosed || got.TargetPositionDuringNextDaySession != tc.DuringNextDay || got.TargetPositionAfterNextDayClose != 0 {
				t.Fatalf("position path = %#v", got)
			}
			if got.OvernightPositionAllowed != tc.Overnight || got.CalendarMidnightWithinSession != tc.CalendarMidnight || got.PostSessionPositionAllowed != tc.PostSession || got.WeekendOrHolidayPositionAllowed || got.FutureExecutionPricesRead {
				t.Fatalf("session evidence = %#v", got)
			}
			assertPriceShockMetrics(t, got, tc.Returns[len(tc.Returns)-1], tc.TrueRange, tc.ShockCount, tc.ShockBoundary, tc.ATRCount, tc.PriorATR, tc.RangeRatio)
		})
	}
}

func TestPriceShockDayPositiveShockMatchesPythonGolden(t *testing.T) {
	request := priceShockRequest(strategyengine.PriorDayPriceShockIntradayEngineID, []float64{0.001, -0.001, 0.002, -0.002, 0.001, 0.050})

	got, err := strategyengine.New().Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if got.RawSignal != "short" || got.TargetPositionDuringSession != -1 || got.DecisionReason != "positive_shock_intraday_short_next_session" {
		t.Fatalf("signal = %q/%d/%q", got.RawSignal, got.TargetPositionDuringSession, got.DecisionReason)
	}
	if got.EffectiveSession != "next_complete_day_session_open_to_close" || got.Action != "open_at_next_day_session_then_force_close" || got.TargetPositionAfterSessionClose != 0 || got.OvernightPositionAllowed {
		t.Fatalf("day session contract = %#v", got)
	}
	assertPriceShockMetrics(t, got, 0.050000000000000044, 54, 4, 0.0020000000000000018, 3, 5.666666666666629, 9.529411764705946)
}

func TestPriceShockNightUsesSameTradingDateAndFlattensAt0500(t *testing.T) {
	request := priceShockRequest(strategyengine.DayPriceShockNightEngineID, []float64{0.001, -0.001, 0.002, -0.002, 0.001, 0.050})

	got, err := strategyengine.New().Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if got.RawSignal != "short" || got.TargetPositionDuringSession != -1 || got.DecisionReason != "positive_shock_intraday_short_next_session" {
		t.Fatalf("signal = %q/%d/%q", got.RawSignal, got.TargetPositionDuringSession, got.DecisionReason)
	}
	if got.EffectiveSession != "same_trading_date_night_session_1500_to_0500" || got.Action != "open_at_same_trading_date_night_session_then_force_close_0500" || got.TargetPositionAfterNightClose != 0 || !got.CalendarMidnightWithinSession || got.OvernightPositionAllowed || got.PostSessionPositionAllowed {
		t.Fatalf("night session contract = %#v", got)
	}
	assertPriceShockMetrics(t, got, 0.050000000000000044, 54, 4, 0.0020000000000000018, 3, 5.666666666666629, 9.529411764705946)
}

func TestPriceShockCrossSessionHoldsThroughCloseAndRequiresTradingCalendar(t *testing.T) {
	request := priceShockRequest(strategyengine.DayPriceShockCrossSessionEngineID, []float64{0.001, -0.001, 0.002, -0.002, 0.001, 0.050})
	nextDayTrading := true
	request.NextCalendarDayTrading = &nextDayTrading

	got, err := strategyengine.New().Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if got.RawSignal != "short" || got.TargetPositionDuringSession != -1 || got.DecisionReason != "positive_shock_cross_session_short" {
		t.Fatalf("signal = %q/%d/%q", got.RawSignal, got.TargetPositionDuringSession, got.DecisionReason)
	}
	if got.EffectiveSession != "same_trading_date_night_1500_through_next_complete_day_1345" || got.Action != "open_at_same_trading_date_night_then_hold_to_next_day_close" || got.TargetPositionAfterNightClose != -1 || got.TargetPositionDuringClosedInterval != -1 || got.TargetPositionDuringNextDaySession != -1 || got.TargetPositionAfterNextDayClose != 0 || !got.OvernightPositionAllowed || !got.CalendarMidnightWithinSession || !got.PostSessionPositionAllowed {
		t.Fatalf("cross-session contract = %#v", got)
	}
	assertPriceShockMetrics(t, got, 0.050000000000000044, 54, 4, 0.0020000000000000018, 3, 5.666666666666629, 9.529411764705946)

	nextDayTrading = false
	request.NextCalendarDayTrading = &nextDayTrading
	got, err = strategyengine.New().Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if got.RawSignal != "flat" || got.DecisionReason != "next_calendar_day_non_trading_cash" {
		t.Fatalf("non-trading day = %q/%q", got.RawSignal, got.DecisionReason)
	}

	request.NextCalendarDayTrading = nil
	if _, err := strategyengine.New().Evaluate(context.Background(), request); !errors.Is(err, strategyengine.ErrOfficialCalendarRequired) {
		t.Fatalf("missing calendar error = %v", err)
	}
}

func TestPriceShockCrossSessionRequiresCalendarBeforeZeroReturnDecision(t *testing.T) {
	request := priceShockRequest(strategyengine.DayPriceShockCrossSessionEngineID, []float64{0, 0, 0, 0, 0, 0})

	if _, err := strategyengine.New().Evaluate(context.Background(), request); !errors.Is(err, strategyengine.ErrOfficialCalendarRequired) {
		t.Fatalf("missing calendar error = %v", err)
	}
}

func TestPriceShockReferenceDistributionExcludesCurrentAndFuture(t *testing.T) {
	request := priceShockRequest(strategyengine.PriorDayPriceShockIntradayEngineID, []float64{0.001, -0.001, 0.002, -0.002, 0.001, 0.050, 0.99})
	request.AsOf = request.Observations[5].Date

	got, err := strategyengine.New().Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if got.ShockReferenceCount != 4 || got.ShockBoundary == nil || math.Abs(*got.ShockBoundary-0.0020000000000000018) > 1e-12 {
		t.Fatalf("current/future data leaked into shock distribution: %#v", got)
	}
}

func TestPriceShockFailClosedCashReasonsPreserveGateOrder(t *testing.T) {
	baseReturns := []float64{0.001, -0.001, 0.002, -0.002, 0.001, 0.050}
	cases := []struct {
		name   string
		edit   func(*strategyengine.Request)
		reason string
	}{
		{"contract ineligible", func(request *strategyengine.Request) {
			request.Observations[len(request.Observations)-1].NearOpenInterest = nil
		}, "signal_contract_ineligible_cash"},
		{"OHLC incomplete", func(request *strategyengine.Request) {
			request.Observations[len(request.Observations)-1].HighByContract = nil
		}, "signal_ohlc_incomplete_cash"},
		{"regime cash", func(request *strategyengine.Request) {
			request.Observations[len(request.Observations)-1].RegimeVolatility = "Low"
		}, "regime_cash"},
		{"reference warmup", func(request *strategyengine.Request) { request.PriceShock.MinimumReferenceObservations = 5 }, "reference_warmup_cash"},
		{"range filter", func(request *strategyengine.Request) { request.PriceShock.MinimumTrueRangeATRRatio = 10 }, "true_range_filter_cash"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			request := priceShockRequest(strategyengine.PriorDayPriceShockIntradayEngineID, baseReturns)
			tc.edit(&request)
			got, err := strategyengine.New().Evaluate(context.Background(), request)
			if err != nil {
				t.Fatal(err)
			}
			if got.RawSignal != "flat" || got.DecisionReason != tc.reason {
				t.Fatalf("cash reason = %q/%q", got.RawSignal, got.DecisionReason)
			}
		})
	}
}

func priceShockRequest(engineID string, returns []float64) strategyengine.Request {
	observations := make([]strategyengine.Observation, 0, len(returns))
	for index, dailyReturn := range returns {
		openPrice := 1000.0
		closePrice := openPrice * (1 + dailyReturn)
		highPrice := math.Max(openPrice, closePrice) + 2
		lowPrice := math.Min(openPrice, closePrice) - 2
		nearContract := "202001"
		openInterest := 5000.0
		expiry := 20
		lastTradingDay := "2020-02-20"
		observations = append(observations, strategyengine.Observation{
			Date:                        fmt.Sprintf("2020-01-%02d", index+1),
			Complete:                    true,
			NearContract:                &nearContract,
			NearOpenInterest:            &openInterest,
			VerifiedLastTradingDay:      &lastTradingDay,
			TradingDaysToLastTradingDay: &expiry,
			OpenByContract:              map[string]float64{nearContract: openPrice},
			HighByContract:              map[string]float64{nearContract: highPrice},
			LowByContract:               map[string]float64{nearContract: lowPrice},
			CloseByContract:             map[string]float64{nearContract: closePrice},
			RegimeDirection:             "Sideway",
			RegimeVolatility:            "Normal",
		})
	}
	return strategyengine.Request{
		EngineID: engineID,
		AsOf:     observations[len(observations)-1].Date,
		PriceShock: &strategyengine.PriceShockParameters{
			ReferenceObservations:              5,
			MinimumReferenceObservations:       3,
			ShockPercentile:                    0.8,
			ATRLookback:                        3,
			MinimumTrueRangeATRRatio:           0.5,
			MinimumTradingDaysToLastTradingDay: 1,
		},
		RegimeEligibility: []strategyengine.RegimeRule{{Direction: "Sideway", Volatility: []string{"Normal"}, AllowedPositions: []string{"long", "short"}}},
		Observations:      observations,
	}
}

func assertPriceShockMetrics(t *testing.T, got strategyengine.Result, intradayReturn, trueRange float64, shockCount int, shockBoundary float64, atrCount int, priorATR, rangeRatio float64) {
	t.Helper()
	checks := []struct {
		name string
		got  *float64
		want float64
	}{
		{"intraday return", got.IntradayReturn, intradayReturn},
		{"true range", got.TrueRange, trueRange},
		{"shock boundary", got.ShockBoundary, shockBoundary},
		{"prior ATR", got.PriorATR, priorATR},
		{"true range ATR ratio", got.TrueRangeATRRatio, rangeRatio},
	}
	for _, check := range checks {
		if check.got == nil || math.Abs(*check.got-check.want) > 1e-12 {
			t.Fatalf("%s = %v, want %.15f", check.name, check.got, check.want)
		}
	}
	if got.ShockReferenceCount != shockCount || got.ATRReferenceCount != atrCount || !got.SignalContractEligible || !got.ReferenceReady || !got.ShockTriggered || !got.TrueRangeFilterPassed || got.FutureExecutionPricesRead {
		t.Fatalf("price shock evidence = %#v", got)
	}
}
