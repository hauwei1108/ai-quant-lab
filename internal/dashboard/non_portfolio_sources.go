package dashboard

import (
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
)

// The Portfolio ledger is not the only program that trades in the Paper
// account. A Trial runs paper-day session against the same Runtime store, the
// legacy single-day Paper wrote tmf.audit records and agent session states,
// and the Operation Log records each Paper day session. A trading day with
// any of that evidence can never be proven idle from the ledger alone.

// paperDaySessionStage is the Operation Log stage of a Paper day session run
// (cmd/quant-cloud-runtime main.go).
const paperDaySessionStage = "paper-day.session"

// trialContextName is the Trial's runtime context, written next to the
// Runtime store (internal/papercontrol/trial.go).
const trialContextName = "qualified-single-day-paper-trial-runtime-context.json"

// runtimeContextLimit bounds a runtime context file read.
const runtimeContextLimit = 128 * 1024

// trialContextState is what the Trial context file says, read once per
// request. A file that exists but cannot be read or decoded is active for the
// current cycle day.
type trialContextState struct {
	present     bool
	undecodable bool
	trialDate   string
	expiresAt   time.Time
}

func readTrialContext(runtimeDBPath string) trialContextState {
	if runtimeDBPath == "" {
		return trialContextState{}
	}
	path := filepath.Join(filepath.Dir(runtimeDBPath), trialContextName)
	info, err := os.Lstat(path)
	if err != nil {
		if os.IsNotExist(err) {
			return trialContextState{}
		}
		return trialContextState{present: true, undecodable: true}
	}
	if !info.Mode().IsRegular() || info.Size() > runtimeContextLimit {
		return trialContextState{present: true, undecodable: true}
	}
	file, err := os.Open(path)
	if err != nil {
		return trialContextState{present: true, undecodable: true}
	}
	raw, err := io.ReadAll(io.LimitReader(file, runtimeContextLimit+1))
	_ = file.Close()
	if err != nil || len(raw) > runtimeContextLimit {
		return trialContextState{present: true, undecodable: true}
	}
	var value agentpaper.TrialRuntimeContext
	if json.Unmarshal(raw, &value) != nil || !validDate(value.TrialDate) {
		return trialContextState{present: true, undecodable: true}
	}
	return trialContextState{present: true, trialDate: value.TrialDate, expiresAt: value.ExpiresAt}
}

// activeOn reports whether the Trial context covers a cycle day at now.
func (t trialContextState) activeOn(date, currentDay string, now time.Time) bool {
	if !t.present {
		return false
	}
	if t.undecodable {
		return date == currentDay
	}
	return t.trialDate == date && (t.expiresAt.IsZero() || now.Before(t.expiresAt))
}

// trialContext reads the Trial context once per request.
func (s evidenceSnapshot) trialContext() trialContextState {
	if s.cache == nil {
		return readTrialContext(s.runtimeDBPath)
	}
	if s.cache.trial == nil {
		state := readTrialContext(s.runtimeDBPath)
		s.cache.trial = &state
	}
	return *s.cache.trial
}

// nonPortfolioEvidence reports trading evidence on a cycle day from a program
// other than the Portfolio ledger: audited trades, agent observations (trades
// or fills outside the ledger), a Paper day session in the Operation Log, or
// an active Trial context. Without the Operation Log the absence of a day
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
	if s.trialContext().activeOn(date, s.currentDay, s.now) {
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
