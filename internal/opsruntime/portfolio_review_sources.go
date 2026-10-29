package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

type PortfolioReviewBinding struct {
	ReleaseID     string
	ProgramSHA256 string
	Strategies    map[string]bool // exact strategy ID and version in the active Program
}

type portfolioReviewTransition struct {
	Ledger     PortfolioLedger
	Reason     string
	Update     PortfolioLedgerUpdate
	ReleaseID  string
	CycleID    string
	CreatedAt  time.Time
	SourceHash string
}

type reviewedPortfolioClose struct {
	Held multidaypaper.FilledPosition
	Net  float64
}

func sameReviewedLot(open multidaypaper.FilledPosition, closed reviewedPortfolioClose) bool {
	return open.Risk.PositionID == closed.Held.Risk.PositionID && open.EntryOrderID == closed.Held.EntryOrderID && open.Risk.StrategyID == closed.Held.Risk.StrategyID && open.Risk.StrategyVersion == closed.Held.Risk.StrategyVersion
}

type portfolioReviewSources struct {
	Transitions            []portfolioReviewTransition
	Latest                 PortfolioLedger
	FoundLedger            bool
	NightSignal            *PortfolioNightSignalObservation
	NightClosed            *PortfolioNightSessionObservation
	NightSignalHash        string
	NightClosedHash        string
	NightSignalInvalidated bool
	NightClosedInvalidated bool
	Hashes                 []string
}

func (s *Store) portfolioReviewSources(ctx context.Context, cutoff, reviewedAt time.Time, nightDay string) (portfolioReviewSources, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT event_type,release_id,cycle_id,payload_json,event_hash,created_at FROM runtime_events WHERE event_type IN (?,?,?) AND created_at<=? ORDER BY event_sequence`, portfolioLedgerEvent, portfolioNightSignalEvent, portfolioNightSessionEvent, stamp(cutoff))
	if err != nil {
		return portfolioReviewSources{}, err
	}
	defer rows.Close()
	result := portfolioReviewSources{Transitions: []portfolioReviewTransition{}, Hashes: []string{}}
	for rows.Next() {
		var eventType, payload, hash, created string
		var release, cycle sql.NullString
		if err := rows.Scan(&eventType, &release, &cycle, &payload, &hash, &created); err != nil {
			return result, err
		}
		createdAt, err := time.Parse(time.RFC3339Nano, created)
		if err != nil {
			return result, ErrConflict
		}
		result.Hashes = append(result.Hashes, hash)
		var envelope struct {
			Schema      int                   `json:"portfolio_ledger_schema_version"`
			Ledger      PortfolioLedger       `json:"ledger"`
			Reason      string                `json:"reason"`
			Transition  PortfolioLedgerUpdate `json:"transition"`
			Observation json.RawMessage       `json:"observation"`
		}
		if json.Unmarshal([]byte(payload), &envelope) != nil {
			return result, ErrConflict
		}
		switch eventType {
		case portfolioLedgerEvent:
			if envelope.Schema != 1 || envelope.Ledger.Revision == 0 || envelope.Ledger.State.Validate() != nil || !validPortfolioPending(envelope.Ledger) || result.FoundLedger && envelope.Ledger.Revision != result.Latest.Revision+1 {
				return result, ErrConflict
			}
			result.Latest, result.FoundLedger = envelope.Ledger, true
			result.Transitions = append(result.Transitions, portfolioReviewTransition{Ledger: envelope.Ledger, Reason: envelope.Reason, Update: envelope.Transition, ReleaseID: release.String, CycleID: cycle.String, CreatedAt: createdAt, SourceHash: hash})
		case portfolioNightSignalEvent:
			var observed PortfolioNightSignalObservation
			if json.Unmarshal(envelope.Observation, &observed) != nil || observed.SchemaVersion != 1 {
				return result, ErrConflict
			}
			if observed.TradingDate == nightDay {
				result.NightSignal = &observed
				result.NightSignalHash = hash
			}
		case portfolioNightSessionEvent:
			var observed PortfolioNightSessionObservation
			if json.Unmarshal(envelope.Observation, &observed) != nil || observed.SchemaVersion != 1 {
				return result, ErrConflict
			}
			if observed.TradingDate == nightDay {
				result.NightClosed = &observed
				result.NightClosedHash = hash
			}
		}
	}
	if err := rows.Err(); err != nil {
		return result, err
	}
	if err := rows.Close(); err != nil {
		return result, err
	}
	corrections, err := s.db.QueryContext(ctx, `SELECT payload_json,event_hash FROM runtime_events WHERE event_type=? AND created_at<=? ORDER BY event_sequence`, portfolioReviewSourceInvalidatedEvent, stamp(reviewedAt))
	if err != nil {
		return result, err
	}
	defer corrections.Close()
	for corrections.Next() {
		var payload, correctionHash string
		if err := corrections.Scan(&payload, &correctionHash); err != nil {
			return result, err
		}
		var invalidation struct {
			SchemaVersion int    `json:"portfolio_review_source_invalidation_schema_version"`
			TargetHash    string `json:"target_event_hash"`
			TradingDate   string `json:"trading_date"`
		}
		if json.Unmarshal([]byte(payload), &invalidation) != nil || invalidation.SchemaVersion != 1 || !sha256Pattern.MatchString(invalidation.TargetHash) {
			return result, ErrConflict
		}
		if invalidation.TradingDate != nightDay {
			continue
		}
		if invalidation.TargetHash == result.NightSignalHash {
			result.NightSignal, result.NightSignalInvalidated = nil, true
			result.Hashes = append(result.Hashes, correctionHash)
		}
		if invalidation.TargetHash == result.NightClosedHash {
			result.NightClosed, result.NightClosedInvalidated = nil, true
			result.Hashes = append(result.Hashes, correctionHash)
		}
	}
	return result, corrections.Err()
}

// The confirmed ledger is the source of bound Risk. Input Fill bytes may
// legitimately omit Risk; every consumer uses this same identity join.
func portfolioOpenedLot(event portfolioReviewTransition) (multidaypaper.FilledPosition, bool) {
	if event.Reason != "confirmed_open" || event.Update.Open == nil {
		return multidaypaper.FilledPosition{}, false
	}
	open := event.Update.Open
	var matched multidaypaper.FilledPosition
	count := 0
	for _, held := range event.Ledger.State.Positions {
		if held.Risk.PositionID == open.Request.PositionID && held.EntryOrderID == open.Fill.EntryOrderID && held.Risk.Lane == open.Request.Lane {
			matched = held
			count++
		}
	}
	return matched, count == 1
}

func reviewClosedLot(previous PortfolioLedger, close *multidaypaper.CloseConfirmation) (multidaypaper.FilledPosition, bool) {
	if close == nil {
		return multidaypaper.FilledPosition{}, false
	}
	for _, held := range previous.State.Positions {
		if held.Risk.PositionID == close.PositionID && held.EntryOrderID == close.EntryOrderID && held.Risk.Lane == close.Lane {
			return held, true
		}
	}
	return multidaypaper.FilledPosition{}, false
}
