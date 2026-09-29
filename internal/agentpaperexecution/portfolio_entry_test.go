package agentpaperexecution

import (
	"context"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

type quotePortfolioBroker struct {
	portfolioBrokerFixture
	quote agentpaper.MarketQuote
}

type delayedPortfolioBroker struct {
	portfolioBrokerFixture
	now *time.Time
}

func (b *delayedPortfolioBroker) OpeningObservation(context.Context, string, string) (OpeningObservation, error) {
	*b.now = b.now.Add(time.Second)
	return OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202610", ObservedAt: b.now.Add(-time.Minute), EvaluatedAt: *b.now, Open: 44_990, Close: 45_000, Completed: true}, nil
}

func (b *quotePortfolioBroker) IntradayQuote(context.Context) (agentpaper.MarketQuote, error) {
	return b.quote, nil
}

func TestPortfolioEntryPriceComesFromVerifiedSessionMarketObservation(t *testing.T) {
	now := time.Date(2026, 9, 23, 8, 47, 0, 0, taipei())
	day := &portfolioBrokerFixture{}
	day.opening = OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202610", ObservedAt: now.Add(-time.Minute), EvaluatedAt: now, Open: 44_990, Close: 45_000, Completed: true}
	observed, err := ObservePortfolioEntry(context.Background(), day, multidaypaper.DaySession, "2026-09-23", "TMF202610", func() time.Time { return now })
	if err != nil || observed.PricePoints != 45_000 || observed.DeliveryMonth != "202610" {
		t.Fatalf("day observation=%+v err=%v", observed, err)
	}
	delayedNow := now
	delayed := &delayedPortfolioBroker{now: &delayedNow}
	if _, err = ObservePortfolioEntry(context.Background(), delayed, multidaypaper.DaySession, "2026-09-23", "TMF202610", func() time.Time { return delayedNow }); err != nil {
		t.Fatalf("response evaluated after request start was rejected: %v", err)
	}

	nightNow := time.Date(2026, 9, 22, 15, 1, 0, 0, taipei())
	night := &quotePortfolioBroker{quote: agentpaper.MarketQuote{Verified: true, Contract: "TMFR1", DeliveryMonth: "202610", ObservedAt: nightNow.Add(-time.Second), Last: 45_020}}
	observed, err = ObservePortfolioEntry(context.Background(), night, multidaypaper.NightSession, "2026-09-23", "TMF202610", func() time.Time { return nightNow })
	if err != nil || observed.PricePoints != 45_020 {
		t.Fatalf("night observation=%+v err=%v", observed, err)
	}
	night.quote.DeliveryMonth = "202611"
	if _, err = ObservePortfolioEntry(context.Background(), night, multidaypaper.NightSession, "2026-09-23", "TMF202610", func() time.Time { return nightNow }); err == nil {
		t.Fatal("night entry accepted a different delivery month")
	}
}
