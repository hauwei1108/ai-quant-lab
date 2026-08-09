package strategyrepository

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
)

func TestBuildUsesLatestDeduplicatedRowsAndCutsOffFutureDates(t *testing.T) {
	root, input, futurePath := repositoryTestFixture(t)
	repository, err := New(root)
	if err != nil {
		t.Fatal(err)
	}
	first, err := repository.Build(context.Background(), input)
	if err != nil {
		t.Fatal(err)
	}
	asOf := first.Request.Inputs.TermStructure.Observations[len(first.Request.Inputs.TermStructure.Observations)-1]
	if asOf.Date != input.AsOf || asOf.NearContract == nil || *asOf.NearContract != "202607" || asOf.CloseByContract["202607"] != 140 {
		t.Fatalf("latest duplicate did not win: %#v", asOf)
	}
	if asOf.TradingDaysToLastTradingDay == nil || *asOf.TradingDaysToLastTradingDay != 1 || asOf.ExpiryCalendarStatus == nil || *asOf.ExpiryCalendarStatus != "official_schedule_nominal" {
		t.Fatalf("official expiry calendar missing: %#v", asOf)
	}
	if err := os.WriteFile(futurePath, []byte("{\"date\":\"2026-07-16\",\"futures_id\":\"TMF\",\"contract_date\":\"202607\",\"trading_session\":\"position\",\"close\":999999}"), 0o600); err != nil {
		t.Fatal(err)
	}
	future, err := os.ReadFile(futurePath)
	if err != nil {
		t.Fatal(err)
	}
	manifest, _ := json.Marshal(map[string]any{"product": "TMF", "data_path": futurePath, "sha256": digest(future), "fetched_at": "2026-07-14T03:00:00+08:00"})
	if err := os.WriteFile(filepath.Join(filepath.Dir(futurePath), "future.manifest.json"), manifest, 0o600); err != nil {
		t.Fatal(err)
	}
	second, err := repository.Build(context.Background(), input)
	if err != nil {
		t.Fatal(err)
	}
	got := second.Request.Inputs.TermStructure.Observations[len(second.Request.Inputs.TermStructure.Observations)-1]
	if got.CloseByContract["202607"] != asOf.CloseByContract["202607"] || got.RegimeDirection != asOf.RegimeDirection || got.RegimeVolatility != asOf.RegimeVolatility {
		t.Fatal("future rows changed an as-of request")
	}
}

func TestBuildFailsClosedForDatasetHashOrPathEscape(t *testing.T) {
	root, input, dataPath := repositoryTestFixture(t)
	repository, err := New(root)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(dataPath, []byte("tampered"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := repository.Build(context.Background(), input); err == nil {
		t.Fatal("expected dataset SHA rejection")
	}
	input.ConfigPath = "../outside.yaml"
	if _, err := repository.Build(context.Background(), input); err == nil {
		t.Fatal("expected repository traversal rejection")
	}
}

func TestBuildLoadsIdentityBoundStateAndIncludesItsEvidence(t *testing.T) {
	root, input, _ := repositoryTestFixture(t)
	repository, err := New(root)
	if err != nil {
		t.Fatal(err)
	}
	built, err := repository.Build(context.Background(), input)
	if err != nil {
		t.Fatal(err)
	}
	if built.LifecycleStage != "experimental_paper" || !hasEvidence(built.Evidence, "strategy_state") {
		t.Fatalf("state was not preserved as evidence: %#v", built)
	}
	statePath := filepath.Join(root, "strategies/state/tmf-prior-day-price-shock-intraday-reversal/0.1.0.json")
	for _, state := range []string{
		`{"strategy_id":"other","version":"0.1.0","stage":"experimental_paper"}`,
		`{"strategy_id":"tmf-prior-day-price-shock-intraday-reversal","version":"0.1.0","stage":"unknown"}`,
		`not-json`,
	} {
		if err := os.WriteFile(statePath, []byte(state), 0o600); err != nil {
			t.Fatal(err)
		}
		if _, err := repository.Build(context.Background(), input); err == nil {
			t.Fatalf("state %q was accepted", state)
		}
	}
	if err := os.Remove(statePath); err != nil {
		t.Fatal(err)
	}
	if _, err := repository.Build(context.Background(), input); err == nil {
		t.Fatal("missing identity-bound state was accepted")
	}
}

func TestCurveObservationPreservesMissingSettlementAsIncompleteNearContract(t *testing.T) {
	nearClose, nextSettlement, farSettlement, volume, openInterest := 100.0, 101.0, 102.0, 10.0, 20.0
	zeroOpenInterest := 0.0
	observation := curveObservation("2026-06-15", []marketRow{
		{Date: "2026-06-15", Product: "TMF", Contract: "202606", Session: "position", Close: &nearClose, Volume: &volume, OpenInterest: &zeroOpenInterest},
		{Date: "2026-06-15", Product: "TMF", Contract: "202607", Session: "position", Settlement: &nextSettlement, Close: &nextSettlement, Volume: &volume, OpenInterest: &openInterest},
		{Date: "2026-06-15", Product: "TMF", Contract: "202608", Session: "position", Settlement: &farSettlement, Close: &farSettlement, Volume: &volume, OpenInterest: &openInterest},
	})
	if observation.NearContract == nil || *observation.NearContract != "202606" || observation.NextContract == nil || *observation.NextContract != "202607" || observation.Complete || observation.MonthlySlope != nil {
		t.Fatalf("missing settlement contract was skipped instead of failing closed: %#v", observation)
	}
	if observation.NearOpenInterest != nil {
		t.Fatal("non-positive open interest was treated as eligible evidence")
	}
}

func TestApplyExpiryUsesObservedTradingDaysForHistoricalContract(t *testing.T) {
	contract := "202606"
	observations := []strategyengine.Observation{
		{Date: "2026-06-15", NearContract: &contract},
		{Date: "2026-06-17", NearContract: &contract},
		{Date: "2026-06-18", NearContract: &contract},
	}
	applyExpiry(observations, map[time.Time]bool{})
	if observations[0].TradingDaysToLastTradingDay == nil || *observations[0].TradingDaysToLastTradingDay != 1 {
		t.Fatalf("historical expiry distance did not use observed trading dates: %#v", observations[0])
	}
}

func repositoryTestFixture(t *testing.T) (string, BuildInput, string) {
	t.Helper()
	root := t.TempDir()
	write := func(path, content string) {
		t.Helper()
		if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	write(filepath.Join(root, "strategies/library/tmf-prior-day-price-shock-intraday-reversal/0.1.0.yaml"), `candidate:
  strategy_id: tmf-prior-day-price-shock-intraday-reversal
  engine_id: tx-prior-day-price-shock-intraday-reversal
  version: 0.1.0
  stage: idea
  market:
    product: TMF
  product_spec:
    id: taifex-tmf-monthly-contract
    version: 1.0.0
    path: rules/product-specs/tmf-1.0.0.json
  regime_spec:
    id: tmf-daily-two-dimensional
    version: 1.0.0
    path: rules/market-regime/tmf-daily-1.0.0.yaml
  regime_eligibility:
    applicable:
    - direction: Bull
      volatility:
      - Normal
      - High
      allowed_positions:
      - long
      - short
  parameters:
    reference_observations: 3
    minimum_reference_observations: 2
    shock_percentile: 0.85
    atr_lookback: 2
    minimum_true_range_atr_ratio: 1.0
    minimum_trading_days_to_expiry: 0
`)
	write(filepath.Join(root, "workspace/research/config.yaml"), "start_date: 2026-07-10\nend_date: 2026-07-14\nevaluation_start_date: 2026-07-10\nreference_observations: 3\nshock_percentile: 0.85\natr_lookback: 2\nminimum_true_range_atr_ratio: 1.0\nminimum_trading_days_to_expiry: 0\n")
	write(filepath.Join(root, "rules/market-regime/tmf-daily-1.0.0.yaml"), `dimensions:
  direction:
    close_sma_window: 2
    return_lookback: 1
    bull:
      minimum_return: 0.01
    bear:
      maximum_return: -0.01
  volatility:
    realized_window: 2
    annualization_periods: 252
    trailing_reference_window: 2
    reference_includes_current: false
    low_percentile: 0.3
    high_percentile: 0.7
`)
	write(filepath.Join(root, "rules/product-specs/tmf-1.0.0.json"), `{"product_spec_id":"taifex-tmf-monthly-contract","version":"1.0.0","product":"TMF"}`)
	write(filepath.Join(root, "rules/calendars/taifex-2026.json"), `{"calendar_id":"taifex-futures-market-calendar","year":2026,"market":"TAIFEX","scheduled_non_trading_dates":[],"extraordinary_non_trading_dates":[]}`)
	write(filepath.Join(root, "strategies/state/tmf-prior-day-price-shock-intraday-reversal/0.1.0.json"), `{"strategy_id":"tmf-prior-day-price-shock-intraday-reversal","version":"0.1.0","stage":"experimental_paper"}`)
	dataPath := filepath.Join(root, "workspace/data/market/finmind/TaiwanFuturesDaily/TMF/base.jsonl")
	rows := ""
	for _, day := range []string{"2026-07-10", "2026-07-11", "2026-07-12", "2026-07-13", "2026-07-14"} {
		rows += rowJSON(day, "202607", 100, 110, 90, 105, 105, 100, 10) + "\n"
		rows += rowJSON(day, "202608", 110, 120, 100, 115, 115, 50, 20) + "\n"
	}
	write(dataPath, rows)
	latePath := filepath.Join(root, "workspace/data/market/finmind/TaiwanFuturesDaily/TMF/late.jsonl")
	write(latePath, rowJSON("2026-07-14", "202607", 100, 145, 95, 140, 140, 100, 10)+"\n")
	futurePath := filepath.Join(root, "workspace/data/market/finmind/TaiwanFuturesDaily/TMF/future.jsonl")
	write(futurePath, rowJSON("2026-07-16", "202607", 100, 101, 99, 100, 100, 100, 10)+"\n"+rowJSON("2026-07-16", "202608", 110, 111, 109, 110, 110, 50, 20)+"\n")
	manifest := func(path, fetched string) string {
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		value := map[string]any{"product": "TMF", "data_path": path, "sha256": digest(raw), "fetched_at": fetched}
		encoded, _ := json.Marshal(value)
		return string(encoded)
	}
	manifestRoot := filepath.Join(root, "workspace/data/market/finmind/TaiwanFuturesDaily/TMF")
	write(filepath.Join(manifestRoot, "base.manifest.json"), manifest(dataPath, "2026-07-14T01:00:00+08:00"))
	write(filepath.Join(manifestRoot, "late.manifest.json"), manifest(latePath, "2026-07-14T02:00:00+08:00"))
	write(filepath.Join(manifestRoot, "future.manifest.json"), manifest(futurePath, "2026-07-14T03:00:00+08:00"))
	return root, BuildInput{StrategyID: "tmf-prior-day-price-shock-intraday-reversal", StrategyVersion: "0.1.0", DefinitionPath: "strategies/library/tmf-prior-day-price-shock-intraday-reversal/0.1.0.yaml", ConfigPath: "workspace/research/config.yaml", Product: "TMF", Session: "day", AsOf: "2026-07-14"}, futurePath
}

func rowJSON(date, contract string, open, high, low, close, settlement, volume, openInterest float64) string {
	value := map[string]any{"date": date, "futures_id": "TMF", "contract_date": contract, "trading_session": "position", "open": open, "max": high, "min": low, "close": close, "settlement_price": settlement, "volume": volume, "open_interest": openInterest}
	encoded, _ := json.Marshal(value)
	return string(encoded)
}
func digest(value []byte) string { sum := sha256.Sum256(value); return hex.EncodeToString(sum[:]) }
func hasEvidence(items []Evidence, typ string) bool {
	for _, item := range items {
		if item.Type == typ && item.Path != "" && item.SHA256 != "" {
			return true
		}
	}
	return false
}
