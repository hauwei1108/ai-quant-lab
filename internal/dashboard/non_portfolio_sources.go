package dashboard

import (
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
)

// The Portfolio ledger is not the only program that trades in the Paper
// account. The legacy single-day Paper wrote tmf.audit records and agent
// session states, and the Operation Log records each Paper day session. A trading day with
// any of that evidence can never be proven idle from the ledger alone.

// paperDaySessionStage is the Operation Log stage of a Paper day session run
// (cmd/quant-cloud-runtime main.go).
const paperDaySessionStage = "paper-day.session"

// nonPortfolioEvidence reports trading evidence on a cycle day from a program
// other than the Portfolio ledger: audited trades, agent observations (trades
// or fills outside the ledger), or a Paper day session in the Operation Log.
// Without the Operation Log the absence of a day
// session cannot be shown, so the day counts as having such evidence.
func (s evidenceSnapshot) nonPortfolioEvidence(date string) bool {
	if s.cache != nil {
		if value, found := s.cache.nonPortfolio[date]; found {
			return value
		}
	}
	value := s.computeNonPortfolioEvidence(date)
	if s.cache != nil {
		if s.cache.nonPortfolio == nil {
			s.cache.nonPortfolio = map[string]bool{}
		}
		s.cache.nonPortfolio[date] = value
	}
	return value
}

func (s evidenceSnapshot) computeNonPortfolioEvidence(date string) bool {
	if !s.operationAvailable {
		return true
	}
	if rows, known := s.source.sessionRows(date); !known || rows > 0 {
		return true
	}
	for _, cycle := range s.audits.cycles {
		for _, event := range cycle.events {
			if event.TradingDate() != date {
				continue
			}
			switch event.Kind() {
			case paperbroker.TMFAuditFilled, paperbroker.TMFAuditStopFilled, paperbroker.TMFAuditForceFlat:
				return true
			}
		}
	}
	agent := s.forDate(date).agent
	if agent.agentFill {
		return true
	}
	for _, trade := range agent.trades {
		if !trade.portfolio {
			return true
		}
	}
	return false
}
