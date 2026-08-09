package strategyengine_test

import (
	"context"
	"math"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyrepository"
)

// TestRepositoryRequestsMatchPythonSignalOracle binds the Go repository and
// engine seam to values produced by the retained Python Backtest Signal Oracle.
// Oracle commands and full output are recorded in the Phase 1e milestone report.
func TestRepositoryRequestsMatchPythonSignalOracle(t *testing.T) {
	repository, err := strategyrepository.New(repositoryRoot(t))
	if err != nil {
		t.Fatal(err)
	}
	engine := strategyengine.New()
	t.Run("prior day carry", func(t *testing.T) {
		built, err := repository.Build(context.Background(), strategyrepository.BuildInput{
			StrategyID:      "tmf-prior-day-carry-intraday",
			StrategyVersion: "0.1.0",
			DefinitionPath:  "strategies/library/tmf-prior-day-carry-intraday/0.1.0.yaml",
			ConfigPath:      "workspace/research/cycles/research-20260725-prior-day-carry-intraday/tmf-prior-day-carry-intraday-exploratory.yaml",
			Product:         "TMF",
			Session:         "day",
			AsOf:            "2026-07-24",
		})
		if err != nil {
			t.Fatal(err)
		}
		got, err := engine.Evaluate(context.Background(), built.Request)
		if err != nil {
			t.Fatal(err)
		}
		if got.Signal.RawSignal != "flat" || got.Signal.Reason != "cash" || got.TermStructure.ReferenceCount != 126 || got.Regime.Direction != "Bull" || got.Regime.Volatility != "High" || !got.Regime.Applicable {
			t.Fatalf("carry classification differs from Python oracle: %#v", got)
		}
		assertClose(t, got.TermStructure.MonthlySlope, 0.0030812069201624492)
		assertClose(t, got.TermStructure.VolumeRatio, 0.03743807408770155)
		assertClose(t, got.TermStructure.Boundaries.LowerEntry, 0.001051050014578614)
		assertClose(t, got.TermStructure.Boundaries.UpperEntry, 0.005076239806745431)
	})

	t.Run("prior day price shock", func(t *testing.T) {
		built, err := repository.Build(context.Background(), strategyrepository.BuildInput{
			StrategyID:      "tmf-prior-day-price-shock-intraday-reversal",
			StrategyVersion: "0.1.0",
			DefinitionPath:  "strategies/library/tmf-prior-day-price-shock-intraday-reversal/0.1.0.yaml",
			ConfigPath:      "workspace/research/cycles/research-20260730-nightly/tmf-sideway-high-price-shock-baseline.yaml",
			Product:         "TMF",
			Session:         "day",
			AsOf:            "2026-07-30",
		})
		if err != nil {
			t.Fatal(err)
		}
		got, err := engine.Evaluate(context.Background(), built.Request)
		if err != nil {
			t.Fatal(err)
		}
		if got.Signal.RawSignal != "flat" || got.Signal.Reason != "regime_cash" || got.PriceShock.ReferenceCount != 126 || got.PriceShock.ATRReferenceCount != 20 || got.Regime.Direction != "Sideway" || got.Regime.Volatility != "High" || got.Regime.Applicable {
			t.Fatalf("price-shock classification differs from Python oracle: %#v", got)
		}
		assertClose(t, got.PriceShock.IntradayReturn, 0.006875343767188458)
		assertClose(t, got.PriceShock.TrueRange, 1558)
		assertClose(t, got.PriceShock.PreviousContractClose, 40380)
		assertClose(t, got.PriceShock.ShockBoundary, 0.018866892008349845)
		assertClose(t, got.PriceShock.PriorATR, 1437.4)
		assertClose(t, got.PriceShock.TrueRangeATRRatio, 1.0839014887992207)
	})
}

func assertClose(t *testing.T, got *float64, want float64) {
	t.Helper()
	if got == nil || math.Abs(*got-want) > 1e-12 {
		if got == nil {
			t.Fatalf("value differs from Python oracle: got=nil want=%.16g", want)
		}
		t.Fatalf("value differs from Python oracle: got=%.16g want=%.16g", *got, want)
	}
}
