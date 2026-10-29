package agentpaperexecution

import (
	"context"
	"encoding/json"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

type PortfolioEntryObservation struct {
	PricePoints   float64
	DeliveryMonth string
	ObservedAt    time.Time
}

// SHA256 binds a virtual opening to this exact observation: every offset pair
// opened from it records the same digest as its fill evidence.
func (o PortfolioEntryObservation) SHA256() string {
	raw, _ := json.Marshal(struct {
		Contract      string    `json:"contract"`
		DeliveryMonth string    `json:"delivery_month"`
		PricePoints   float64   `json:"price_points"`
		ObservedAt    time.Time `json:"observed_at"`
	}{"TMFR1", o.DeliveryMonth, o.PricePoints, o.ObservedAt.UTC()})
	return digestPortfolioBytes(raw)
}

type portfolioQuoteBroker interface {
	IntradayQuote(context.Context) (agentpaper.MarketQuote, error)
}

func ObservePortfolioEntry(ctx context.Context, broker Broker, session multidaypaper.Session, tradingDate, contractID string, now func() time.Time) (PortfolioEntryObservation, error) {
	if broker == nil || !validPortfolioContractID(contractID) || now == nil {
		return PortfolioEntryObservation{}, ErrInvalidRequest
	}
	month := contractID[3:]
	switch session {
	case multidaypaper.DaySession:
		observation, err := broker.OpeningObservation(ctx, "TMFR1", tradingDate)
		observedNow := now()
		if err != nil || observedNow.IsZero() || observation.Contract != "TMFR1" || observation.DeliveryMonth != month || !observation.Completed || observation.Close <= 0 || observation.ObservedAt.IsZero() || observation.EvaluatedAt.IsZero() || observation.ObservedAt.After(observation.EvaluatedAt) || observation.EvaluatedAt.After(observedNow) {
			return PortfolioEntryObservation{}, ErrBrokerStateUnknown
		}
		return PortfolioEntryObservation{PricePoints: observation.Close, DeliveryMonth: observation.DeliveryMonth, ObservedAt: observation.ObservedAt}, nil
	case multidaypaper.NightSession:
		quotes, ok := broker.(portfolioQuoteBroker)
		if !ok {
			return PortfolioEntryObservation{}, ErrInvalidRequest
		}
		quote, err := quotes.IntradayQuote(ctx)
		observedNow := now()
		if err != nil || observedNow.IsZero() || !quote.Verified || quote.Contract != "TMFR1" || quote.DeliveryMonth != month || quote.Last <= 0 || quote.ObservedAt.IsZero() || quote.ObservedAt.After(observedNow) || observedNow.Sub(quote.ObservedAt) > 5*time.Minute {
			return PortfolioEntryObservation{}, ErrBrokerStateUnknown
		}
		return PortfolioEntryObservation{PricePoints: quote.Last, DeliveryMonth: quote.DeliveryMonth, ObservedAt: quote.ObservedAt}, nil
	default:
		return PortfolioEntryObservation{}, ErrInvalidRequest
	}
}
