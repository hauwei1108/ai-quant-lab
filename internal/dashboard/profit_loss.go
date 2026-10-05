package dashboard

import (
	"encoding/json"
	"math"
	"time"
)

const brokerProfitLossObservedState = "broker_profit_loss_observed"

type brokerProfitLossObservation struct {
	tradingDate string
	at          time.Time
	sequence    int64
	ledger      bool
	ambiguous   bool
	fills       []json.RawMessage
	records     []json.RawMessage
	roundTrip   *brokerRoundTrip
}

type brokerRoundTrip struct {
	GrossPNLTWD *float64 `json:"gross_pnl_twd"`
	FeesTWD     *float64 `json:"fees_twd"`
	TaxTWD      *float64 `json:"tax_twd"`
	NetPNLTWD   *float64 `json:"net_pnl_twd"`
}

func brokerProfitLossFromEvent(event runtimeEvent) (brokerProfitLossObservation, bool) {
	if event.projection != nil {
		if event.projection.profitLoss != nil {
			return *event.projection.profitLoss, true
		}
		return brokerProfitLossObservation{}, false
	}
	if event.eventType != "paper.agent_session.state" || event.createdAt.IsZero() {
		return brokerProfitLossObservation{}, false
	}
	var payload struct {
		SchemaVersion int             `json:"agent_paper_state_schema_version"`
		State         string          `json:"state"`
		Details       json.RawMessage `json:"details"`
	}
	if json.Unmarshal([]byte(event.payload), &payload) != nil || payload.SchemaVersion != 1 || payload.State != brokerProfitLossObservedState || len(payload.Details) == 0 {
		return brokerProfitLossObservation{}, false
	}
	var details struct {
		TradingDate         string            `json:"trading_date"`
		LedgerAvailable     bool              `json:"ledger_available"`
		AmbiguousCycleTags  bool              `json:"ambiguous_cycle_tags"`
		Simulation          bool              `json:"simulation"`
		ProductionAccessed  bool              `json:"production_accessed"`
		ReadOnly            bool              `json:"read_only"`
		SourceOperation     string            `json:"source_operation"`
		StrategyAttribution string            `json:"strategy_attribution"`
		Fills               []json.RawMessage `json:"fills"`
		Records             []json.RawMessage `json:"records"`
		RoundTrip           *brokerRoundTrip  `json:"round_trip"`
	}
	if json.Unmarshal(payload.Details, &details) != nil || !validDate(details.TradingDate) || !details.Simulation || details.ProductionAccessed || !details.ReadOnly || details.SourceOperation != "list_profit_loss_and_list_trades" || details.StrategyAttribution != "not_inferred" {
		return brokerProfitLossObservation{}, false
	}
	return brokerProfitLossObservation{
		tradingDate: details.TradingDate,
		at:          event.createdAt, sequence: event.sequence,
		ledger: details.LedgerAvailable, ambiguous: details.AmbiguousCycleTags,
		fills: details.Fills, records: details.Records, roundTrip: details.RoundTrip,
	}, true
}

func latestBrokerProfitLoss(events []runtimeEvent) map[string]brokerProfitLossObservation {
	result := map[string]brokerProfitLossObservation{}
	for _, event := range events {
		observation, ok := brokerProfitLossFromEvent(event)
		if !ok {
			continue
		}
		prior, found := result[observation.tradingDate]
		if !found || observation.sequence > prior.sequence || observation.sequence == prior.sequence && observation.at.After(prior.at) {
			result[observation.tradingDate] = observation
		}
	}
	return result
}

func (o brokerProfitLossObservation) knownZero() bool {
	return o.ledger && !o.ambiguous && o.roundTrip == nil && o.fills != nil && len(o.fills) == 0 && o.records != nil && len(o.records) == 0
}

func (o brokerProfitLossObservation) completeRoundTrip() (realized, fees float64, ok bool) {
	if !o.ledger || o.ambiguous || o.roundTrip == nil || o.roundTrip.GrossPNLTWD == nil || o.roundTrip.FeesTWD == nil || o.roundTrip.TaxTWD == nil || o.roundTrip.NetPNLTWD == nil {
		return 0, 0, false
	}
	realized = *o.roundTrip.GrossPNLTWD
	fees = *o.roundTrip.FeesTWD + *o.roundTrip.TaxTWD
	if !finiteDashboard(realized) || !finiteDashboard(fees) || fees < 0 || !finiteDashboard(*o.roundTrip.NetPNLTWD) || math.Abs(realized-fees-*o.roundTrip.NetPNLTWD) > 0.01 {
		return 0, 0, false
	}
	return realized, fees, true
}

func (o brokerProfitLossObservation) partialRealized() *float64 {
	if !o.ledger || o.ambiguous || o.roundTrip == nil || o.roundTrip.GrossPNLTWD == nil || !finiteDashboard(*o.roundTrip.GrossPNLTWD) {
		return nil
	}
	return float64Ptr(*o.roundTrip.GrossPNLTWD)
}

func finiteDashboard(value float64) bool {
	return !math.IsNaN(value) && !math.IsInf(value, 0)
}

func validDate(value string) bool {
	parsed, err := time.Parse(time.DateOnly, value)
	return err == nil && parsed.Format(time.DateOnly) == value
}
