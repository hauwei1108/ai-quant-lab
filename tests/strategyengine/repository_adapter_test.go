package strategyengine_test

import (
	"context"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/strategyrepository"
)

func TestRepositoryBuildFailsClosedWithoutManifestBoundDataset(t *testing.T) {
	root := repositoryFixture(t)
	repository, err := strategyrepository.New(root)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := repository.Build(context.Background(), strategyrepository.BuildInput{
		StrategyID:      "tmf-prior-day-price-shock-intraday-reversal",
		StrategyVersion: "0.1.0",
		DefinitionPath:  "strategies/library/tmf-prior-day-price-shock-intraday-reversal/0.1.0.yaml",
		ConfigPath:      "workspace/research/config.yaml",
		Product:         "TMF",
		Session:         "day",
		AsOf:            "2026-07-30",
	}); err == nil {
		t.Fatal("expected missing manifest-bound dataset rejection")
	}
}

func TestRepositoryBuildsTrailingOnlyRequestFromFrozenTMFInputs(t *testing.T) {
	repository, err := strategyrepository.New(repositoryRoot(t))
	if err != nil {
		t.Fatal(err)
	}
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
	if built.Request.AsOf != "2026-07-30" || len(built.Request.Inputs.TermStructure.Observations) == 0 {
		t.Fatalf("unexpected request: %#v", built.Request)
	}
	if built.Request.Inputs.Details.PriceShock == nil || built.ConfigStartDate != "2024-07-29" || built.ConfigEndDate != "2026-07-30" {
		t.Fatalf("frozen mapping missing: %#v", built)
	}
	last := built.Request.Inputs.TermStructure.Observations[len(built.Request.Inputs.TermStructure.Observations)-1]
	if last.Date != built.Request.AsOf || last.RegimeDirection == "" || last.RegimeVolatility == "" {
		t.Fatalf("as-of regime is not aligned: %#v", last)
	}
}

func TestRepositoryMapsEachGoEngineFromFrozenTMFStrategyAndConfig(t *testing.T) {
	repository, err := strategyrepository.New(repositoryRoot(t))
	if err != nil {
		t.Fatal(err)
	}
	for _, scenario := range []struct{ id, session, config, asOf string }{
		{"tmf-directional-carry", "day", "workspace/research/cycles/research-20260730-nightly/tmf-sideway-high-price-shock-baseline.yaml", "2026-07-30"},
		{"tmf-prior-day-carry-intraday", "day", "workspace/research/cycles/research-20260725-prior-day-carry-intraday/tmf-prior-day-carry-intraday-exploratory.yaml", "2026-07-24"},
		{"tmf-prior-day-price-shock-intraday-reversal", "day", "workspace/research/cycles/research-20260730-nightly/tmf-sideway-high-price-shock-baseline.yaml", "2026-07-30"},
		{"tmf-day-price-shock-night-reversal", "night", "workspace/research/cycles/research-20260730-nightly/tmf-sideway-high-price-shock-baseline.yaml", "2026-07-30"},
		{"tmf-day-price-shock-cross-session-reversal", "cross_midnight", "workspace/research/cycles/research-20260727-tmf-cross-session-candidate/baseline.yaml", "2026-07-24"},
	} {
		t.Run(scenario.id, func(t *testing.T) {
			built, err := repository.Build(context.Background(), strategyrepository.BuildInput{StrategyID: scenario.id, StrategyVersion: "0.1.0", DefinitionPath: "strategies/library/" + scenario.id + "/0.1.0.yaml", ConfigPath: scenario.config, Product: "TMF", Session: scenario.session, AsOf: scenario.asOf})
			if err != nil {
				t.Fatal(err)
			}
			if built.Request.EngineID == "" || built.Request.AsOf != scenario.asOf {
				t.Fatalf("mapping incomplete: %#v", built.Request)
			}
			if scenario.session == "cross_midnight" && built.Request.Inputs.Session.NextCalendarDayTrading == nil {
				t.Fatal("cross-session request lacks official next-calendar-day evidence")
			}
		})
	}
}

func TestRepositoryRejectsStrategySessionMismatch(t *testing.T) {
	repository, err := strategyrepository.New(repositoryRoot(t))
	if err != nil {
		t.Fatal(err)
	}
	_, err = repository.Build(context.Background(), strategyrepository.BuildInput{
		StrategyID:      "tmf-prior-day-carry-intraday",
		StrategyVersion: "0.1.0",
		DefinitionPath:  "strategies/library/tmf-prior-day-carry-intraday/0.1.0.yaml",
		ConfigPath:      "workspace/research/cycles/research-20260725-prior-day-carry-intraday/tmf-prior-day-carry-intraday-exploratory.yaml",
		Product:         "TMF",
		Session:         "night",
		AsOf:            "2026-07-24",
	})
	if err == nil {
		t.Fatal("day strategy was accepted for the night session")
	}
}

func repositoryFixture(t *testing.T) string {
	t.Helper()
	return t.TempDir()
}

func repositoryRoot(t *testing.T) string {
	t.Helper()
	directory, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for {
		if _, err := os.Stat(filepath.Join(directory, "go.mod")); err == nil {
			return directory
		}
		parent := filepath.Dir(directory)
		if parent == directory {
			t.Fatal("repository root not found")
		}
		directory = parent
	}
}
