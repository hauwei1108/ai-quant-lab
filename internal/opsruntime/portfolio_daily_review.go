package opsruntime

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

const dailyResearchReviewEvent = "paper.daily_research_review.recorded"

var ErrDailyReviewNotApplicable = errors.New("no Portfolio activity in a safely inactive review period")

type PortfolioReviewBinding struct {
	ReleaseID     string
	ProgramSHA256 string
	Strategies    map[string]bool // exact strategy ID and version in the active Program
}

func boundReviewBinding(binding PortfolioReviewBinding) bool { return binding.ReleaseID != "" }

type DailyResearchCheckResult struct {
	Code        string `json:"code"`
	Question    string `json:"question"`
	Outcome     string `json:"outcome"`
	Observation string `json:"observation"`
}

type DailyResearchQuestion struct {
	StrategyID      string `json:"strategy_id"`
	StrategyVersion string `json:"strategy_version"`
	Lane            string `json:"lane"`
	Code            string `json:"code"`
	Question        string `json:"question"`
	Outcome         string `json:"outcome"`
	Occurrences     int    `json:"occurrences"`
	Repeated        bool   `json:"repeated"`
}

type PortfolioReviewSubject struct {
	Kind                string                     `json:"kind"`
	Session             string                     `json:"session"`
	ExchangeTradingDate string                     `json:"exchange_trading_date"`
	StrategyID          string                     `json:"strategy_id,omitempty"`
	StrategyVersion     string                     `json:"strategy_version,omitempty"`
	PositionID          string                     `json:"position_id,omitempty"`
	Action              string                     `json:"action"`
	Result              string                     `json:"result"`
	RealizedNetPNLTWD   *float64                   `json:"realized_net_pnl_twd"`
	Checks              []DailyResearchCheckResult `json:"checks"`
}

// DailyResearchReview is a read-only Portfolio research observation. A held
// multi-day lot deliberately has no realized exit result.
type DailyResearchReview struct {
	SchemaVersion      int                      `json:"daily_research_review_schema_version"`
	ReviewID           string                   `json:"review_id"`
	TradingDate        string                   `json:"trading_date"`
	DayTradingDate     string                   `json:"day_trading_date"`
	NightTradingDate   string                   `json:"night_trading_date"`
	ReleaseID          string                   `json:"release_id"`
	ProgramSHA256      string                   `json:"program_sha256"`
	StrategyKeys       []string                 `json:"strategy_keys,omitempty"`
	Subjects           []PortfolioReviewSubject `json:"subjects"`
	Questions          []DailyResearchQuestion  `json:"questions"`
	MissingEvidence    []string                 `json:"missing_evidence"`
	Status             string                   `json:"status"`
	NotificationDue    bool                     `json:"notification_due"`
	SourceFingerprint  string                   `json:"source_fingerprint"`
	Revision           int                      `json:"revision"`
	SupersedesReviewID string                   `json:"supersedes_review_id,omitempty"`
	ReviewedAt         time.Time                `json:"reviewed_at"`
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

func (s *Store) RunPortfolioDailyResearchReview(ctx context.Context, day, priorDay string, at time.Time, calendar tradingcalendar.Calendar, binding PortfolioReviewBinding) (DailyResearchReview, error) {
	bound := validIdentifier(binding.ReleaseID) && sha256Pattern.MatchString(binding.ProgramSHA256) && len(binding.Strategies) > 0
	unbound := binding.ReleaseID == "" && binding.ProgramSHA256 == "" && len(binding.Strategies) == 0
	if s == nil || s.db == nil || !validReviewDate(day) || !validReviewDate(priorDay) || priorDay >= day || at.IsZero() || !bound && !unbound {
		return DailyResearchReview{}, ErrConflict
	}
	parsed, _ := time.ParseInLocation(time.DateOnly, day, time.FixedZone("Asia/Taipei", 8*3600))
	cutoff := parsed.Add(7*time.Hour + 45*time.Minute)
	if at.Before(cutoff) {
		return DailyResearchReview{}, ErrConflict
	}
	open, err := calendar.IsTradingDate(parsed)
	if err != nil || !open {
		return DailyResearchReview{}, ErrConflict
	}
	prior, _ := time.ParseInLocation(time.DateOnly, priorDay, time.FixedZone("Asia/Taipei", 8*3600))
	previous, err := calendar.PreviousTradingDate(parsed)
	if err == nil && previous.Format(time.DateOnly) != priorDay || err != nil && parsed.Year() == prior.Year() {
		return DailyResearchReview{}, ErrConflict
	}
	if parsed.Sub(prior) > 10*24*time.Hour {
		return DailyResearchReview{}, ErrConflict
	}
	dayWindow := tradingcalendar.SessionWindow{TradingDate: priorDay, Session: "day", OpenAt: prior.Add(8*time.Hour + 45*time.Minute), CloseAt: prior.Add(13*time.Hour + 45*time.Minute)}
	nightWindow := tradingcalendar.SessionWindow{TradingDate: day, Session: "night", OpenAt: prior.Add(15 * time.Hour), CloseAt: prior.AddDate(0, 0, 1).Add(5 * time.Hour)}
	if at.Before(nightWindow.CloseAt) {
		return DailyResearchReview{}, ErrConflict
	}
	chain, err := s.verifyEventChain(ctx, false)
	if err != nil || !chain.Valid {
		return DailyResearchReview{}, fmt.Errorf("%w: runtime event chain", ErrConflict)
	}
	sources, err := s.portfolioReviewSources(ctx, cutoff, at, day)
	if err != nil {
		return DailyResearchReview{}, err
	}
	if unbound {
		_, accepted, acceptedErr := s.AcceptedDailyDecision(ctx, priorDay, agentpaper.PhasePremarket)
		if acceptedErr != nil {
			return DailyResearchReview{}, acceptedErr
		}
		relevant := accepted || sources.NightSignalHash != "" || sources.NightClosedHash != "" || len(sources.Latest.State.Positions) > 0
		for _, event := range sources.Transitions {
			relevant = relevant || event.CycleID == "agent-paper-"+timeDateCompact(priorDay) && inDayReviewPeriod(event.CreatedAt, dayWindow) || event.CycleID == "agent-paper-"+timeDateCompact(day) && inReviewWindow(event.CreatedAt, nightWindow)
		}
		if !relevant {
			return DailyResearchReview{}, ErrDailyReviewNotApplicable
		}
	}
	priorReviews, err := s.priorPortfolioReviews(ctx, day)
	if err != nil {
		return DailyResearchReview{}, err
	}
	review := DailyResearchReview{SchemaVersion: 2, TradingDate: day, DayTradingDate: priorDay, NightTradingDate: day, ReleaseID: binding.ReleaseID, ProgramSHA256: binding.ProgramSHA256, Subjects: []PortfolioReviewSubject{}, Questions: []DailyResearchQuestion{}, MissingEvidence: []string{}, ReviewedAt: at}
	if bound {
		for key := range binding.Strategies {
			review.StrategyKeys = append(review.StrategyKeys, key)
		}
		sort.Strings(review.StrategyKeys)
	}
	if unbound {
		review.addMissing("portfolio_program_binding")
	}
	if !sources.FoundLedger {
		review.addMissing("portfolio_ledger")
	}
	daySubject, dayFingerprint, err := s.reviewPortfolioDay(ctx, priorDay, dayWindow, sources, binding, &review)
	if err != nil {
		return DailyResearchReview{}, err
	}
	review.Subjects = append(review.Subjects, daySubject)
	nightSubject := reviewPortfolioNight(day, nightWindow, sources, binding, &review)
	review.Subjects = append(review.Subjects, nightSubject)
	reviewPortfolioMultiDay(day, dayWindow, nightWindow, sources, binding, &review)
	for subjectIndex := range review.Subjects {
		subject := &review.Subjects[subjectIndex]
		for _, check := range subject.Checks {
			if check.Outcome != "questioned" && check.Outcome != "unknown" {
				continue
			}
			question := DailyResearchQuestion{StrategyID: subject.StrategyID, StrategyVersion: subject.StrategyVersion, Lane: subject.Session, Code: check.Code, Question: check.Question, Outcome: check.Outcome, Occurrences: 1}
			for _, earlier := range priorReviews {
				for _, previous := range earlier.Questions {
					if previous.StrategyID == question.StrategyID && previous.StrategyVersion == question.StrategyVersion && previous.Lane == question.Lane && previous.Code == question.Code && previous.Outcome == question.Outcome {
						question.Occurrences++
						break
					}
				}
			}
			question.Repeated = question.Occurrences >= 2
			review.Questions = append(review.Questions, question)
		}
	}
	review.Status = "complete"
	if len(review.MissingEvidence) > 0 {
		review.Status = "partial"
	}
	review.NotificationDue = len(review.MissingEvidence) > 0
	for _, question := range review.Questions {
		review.NotificationDue = review.NotificationDue || question.Repeated
	}
	priorIDs := make([]string, 0, len(priorReviews))
	for _, previous := range priorReviews {
		priorIDs = append(priorIDs, previous.ReviewID)
	}
	fingerprintJSON, err := canonicalJSON(map[string]any{"day": day, "prior_day": priorDay, "binding": binding.ProgramSHA256, "strategy_keys": review.StrategyKeys, "event_hashes": sources.Hashes, "day_decision": dayFingerprint, "subjects": review.Subjects, "missing": review.MissingEvidence, "prior_review_ids": priorIDs})
	if err != nil {
		return DailyResearchReview{}, err
	}
	hash := sha256.Sum256([]byte(fingerprintJSON))
	review.SourceFingerprint = hex.EncodeToString(hash[:])
	review.ReviewID = "portfolio-daily-review-" + timeDateCompact(day) + "-" + review.SourceFingerprint[:12]
	return s.recordPortfolioReview(ctx, review)
}

func (r *DailyResearchReview) addMissing(code string) {
	for _, previous := range r.MissingEvidence {
		if previous == code {
			return
		}
	}
	r.MissingEvidence = append(r.MissingEvidence, code)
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

func inReviewWindow(at time.Time, window tradingcalendar.SessionWindow) bool {
	return !at.Before(window.OpenAt) && !at.After(window.CloseAt)
}

func inDayReviewPeriod(at time.Time, window tradingcalendar.SessionWindow) bool {
	return !at.Before(window.OpenAt) && at.Before(window.CloseAt.Add(75*time.Minute))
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

func lotNetPNL(held multidaypaper.FilledPosition, close multidaypaper.CloseConfirmation) float64 {
	sign := 1.0
	if held.Risk.Side == multidaypaper.Short {
		sign = -1
	}
	return sign*(close.ExitPricePoints-held.EntryPricePoints)*10 - held.CostsTWD
}

func (s *Store) reviewPortfolioDay(ctx context.Context, day string, window tradingcalendar.SessionWindow, sources portfolioReviewSources, binding PortfolioReviewBinding, review *DailyResearchReview) (PortfolioReviewSubject, any, error) {
	subject := PortfolioReviewSubject{Kind: "day_choice", Session: "day", ExchangeTradingDate: day, Action: "unknown", Result: "unknown", Checks: []DailyResearchCheckResult{}}
	accepted, found, err := s.AcceptedDailyDecision(ctx, day, agentpaper.PhasePremarket)
	if err != nil {
		return subject, nil, err
	}
	if !found {
		review.addMissing("day_accepted_decision")
		var previous PortfolioLedger
		openedID, closedID := "", ""
		for _, event := range sources.Transitions {
			if event.CycleID == "agent-paper-"+timeDateCompact(day) && inDayReviewPeriod(event.CreatedAt, window) {
				if held, ok := portfolioOpenedLot(event); event.Reason == "confirmed_open" && ok && held.Risk.Lane == multidaypaper.DayLane {
					openedID = held.Risk.PositionID
					subject.StrategyID, subject.StrategyVersion, subject.PositionID, subject.Action, subject.Result = held.Risk.StrategyID, held.Risk.StrategyVersion, held.Risk.PositionID, "observed_entry", "not_observed"
				}
				if event.Reason == "confirmed_close" && event.Update.Close != nil && event.Update.Close.Lane == multidaypaper.DayLane {
					if held, ok := reviewClosedLot(previous, event.Update.Close); ok {
						closedID = held.Risk.PositionID
						value := lotNetPNL(held, *event.Update.Close)
						subject.StrategyID, subject.StrategyVersion, subject.PositionID, subject.Action, subject.Result, subject.RealizedNetPNLTWD = held.Risk.StrategyID, held.Risk.StrategyVersion, held.Risk.PositionID, "observed_close", "realized", &value
					} else {
						review.addMissing("day_lot_identity")
					}
				}
			}
			previous = event.Ledger
		}
		if openedID != "" && closedID != "" && openedID != closedID {
			review.addMissing("day_lot_pairing")
			subject.Result, subject.RealizedNetPNLTWD, subject.Action = "unknown", nil, "observed_multiple_lots"
		}
		if subject.StrategyID != "" && boundReviewBinding(binding) && !binding.Strategies[subject.StrategyID+"@"+subject.StrategyVersion] {
			review.addMissing("day_program_identity")
		}
		subject.Checks = append(subject.Checks, DailyResearchCheckResult{Code: "day_choice_missing", Question: "日盤實際選擇與事前核對條件是否可驗證？", Outcome: "unknown", Observation: "沒有 canonical accepted Decision；已確認部位仍單獨列示"})
		return subject, nil, nil
	}
	var decision agentpaper.Decision
	var proposal agentpaper.DailyProposal
	if json.Unmarshal(accepted.DecisionBytes, &decision) != nil || json.Unmarshal(accepted.ProposalBytes, &proposal) != nil || decision.TradingDate != day || proposal.TradingDate != day {
		return subject, nil, ErrConflict
	}
	if boundReviewBinding(binding) && decision.Binding.OperationalReleaseID != binding.ReleaseID {
		review.addMissing("day_source_release_mismatch")
	}
	subject.StrategyID, subject.StrategyVersion = proposal.StrategyID, proposal.StrategyVersion
	subject.Action = string(decision.Action)
	if proposal.Action == "select" && (decision.Action == agentpaper.ActionEnter && !decisionHasLeg(decision, proposal.StrategyID, proposal.StrategyVersion) || boundReviewBinding(binding) && decision.Binding.OperationalReleaseID == binding.ReleaseID && !binding.Strategies[proposal.StrategyID+"@"+proposal.StrategyVersion]) {
		review.addMissing("day_program_identity")
	}
	var opens []multidaypaper.FilledPosition
	var closes []reviewedPortfolioClose
	completed := false
	sourceReleaseConsistent := true
	var previous PortfolioLedger
	for _, event := range sources.Transitions {
		if event.CycleID != "agent-paper-"+timeDateCompact(day) || !inDayReviewPeriod(event.CreatedAt, window) {
			previous = event.Ledger
			continue
		}
		if boundReviewBinding(binding) && event.ReleaseID != binding.ReleaseID {
			review.addMissing("day_ledger_release_mismatch")
		}
		if event.ReleaseID != decision.Binding.OperationalReleaseID {
			review.addMissing("day_decision_ledger_release_mismatch")
			sourceReleaseConsistent = false
		}
		switch event.Reason {
		case "confirmed_open":
			if held, ok := portfolioOpenedLot(event); ok && held.Risk.Lane == multidaypaper.DayLane {
				opens = append(opens, held)
			}
		case "confirmed_close":
			if event.Update.Close != nil && event.Update.Close.Lane == multidaypaper.DayLane {
				held, ok := reviewClosedLot(previous, event.Update.Close)
				if !ok {
					return subject, nil, ErrConflict
				}
				closes = append(closes, reviewedPortfolioClose{Held: held, Net: lotNetPNL(held, *event.Update.Close)})
			}
		case "completed_trading_date":
			completed = event.Update.TradingDate == day && event.Ledger.Pending == nil && len(event.Ledger.State.Book().Day) == 0
		}
		previous = event.Ledger
	}
	if !completed {
		review.addMissing("day_session_completion")
	}
	if len(opens) > 1 || len(closes) > 1 || len(closes) > len(opens) {
		review.addMissing("day_lot_conflict")
	}
	paired := len(opens) == 1 && len(closes) == 1 && sameReviewedLot(opens[0], closes[0])
	if len(closes) == 1 && !paired {
		review.addMissing("day_lot_pairing")
	}
	identityMatches := len(opens) == 0 || opens[0].Risk.StrategyID == proposal.StrategyID && opens[0].Risk.StrategyVersion == proposal.StrategyVersion && decision.Action == agentpaper.ActionEnter
	if len(opens) == 1 {
		if !identityMatches {
			review.addMissing("day_lot_identity")
		} else {
			subject.PositionID = opens[0].Risk.PositionID
		}
	}
	if paired && identityMatches && completed && sourceReleaseConsistent {
		value := closes[0].Net
		subject.RealizedNetPNLTWD, subject.Result = &value, "realized"
	} else if len(opens) == 0 && len(closes) == 0 && completed && sourceReleaseConsistent {
		subject.Result = "cash"
	} else if len(opens) > 0 {
		subject.Result = "unknown"
		if len(closes) == 0 {
			subject.Result = "not_observed"
			review.addMissing("day_confirmed_exit")
		}
	}
	shadow, hasShadow, err := s.DailyRegimeShadow(ctx, day, accepted.ProposalBytes)
	if err != nil {
		return subject, nil, err
	}
	if accepted.ReviewPlan.SchemaVersion != 1 || len(accepted.ReviewPlan.Checks) < 1 || len(accepted.ReviewPlan.Checks) > 2 {
		review.addMissing("day_review_plan")
	}
	for _, check := range accepted.ReviewPlan.Checks {
		result := DailyResearchCheckResult{Code: check.Code, Question: check.Question, Outcome: "unknown", Observation: "必要證據尚未核對"}
		switch check.Code {
		case "market_regime_verified":
			if hasShadow && shadow.Status == "observed" && shadow.ActiveRegimeObserved && shadow.DirectionMatch != nil && shadow.VolatilityMatch != nil {
				result.Outcome, result.Observation = "supported", "盤前市場狀態通過固定重算"
				if !*shadow.DirectionMatch || !*shadow.VolatilityMatch {
					result.Outcome, result.Observation = "questioned", "盤前市場判斷與固定重算不一致"
				}
			} else {
				review.addMissing("day_market_regime_audit")
			}
		case "cash_no_fill":
			if completed {
				result.Outcome, result.Observation = "supported", "日盤完成且無確認成交"
				if len(opens) > 0 || len(closes) > 0 {
					result.Outcome, result.Observation = "questioned", "Cash 選擇後仍出現日盤成交"
				}
			}
		case "trade_filled":
			if completed {
				result.Outcome, result.Observation = "questioned", "日盤未確認成交"
				if len(opens) > 0 {
					result.Outcome, result.Observation = "supported", "日盤確認成交"
				}
			}
		case "net_pnl_nonnegative":
			if subject.RealizedNetPNLTWD != nil {
				result.Outcome, result.Observation = "supported", "精確策略部位的成本後已實現結果為非負"
				if *subject.RealizedNetPNLTWD < 0 {
					result.Outcome, result.Observation = "questioned", "精確策略部位的成本後已實現結果為負"
				}
			} else if completed && len(opens) == 0 && len(closes) == 0 {
				result.Outcome, result.Observation = "questioned", "當日沒有成交，無法用損益檢查進場判斷"
			}
		default:
			review.addMissing("day_review_condition")
		}
		subject.Checks = append(subject.Checks, result)
	}
	return subject, map[string]any{"decision": accepted.DecisionBytes, "proposal": accepted.ProposalBytes, "plan": accepted.ReviewPlan, "shadow": shadow, "has_shadow": hasShadow}, nil
}

func reviewPortfolioNight(day string, window tradingcalendar.SessionWindow, sources portfolioReviewSources, binding PortfolioReviewBinding, review *DailyResearchReview) PortfolioReviewSubject {
	subject := PortfolioReviewSubject{Kind: "night_choice", Session: "night", ExchangeTradingDate: day, Action: "unknown", Result: "unknown", Checks: []DailyResearchCheckResult{}}
	signal := sources.NightSignal
	if signal != nil {
		subject.StrategyID, subject.StrategyVersion, subject.Action = signal.StrategyID, signal.StrategyVersion, signal.RawSignal
	}
	validSignal := signal != nil && inReviewWindow(signal.ObservedAt, window) && (!boundReviewBinding(binding) || signal.ReleaseID == binding.ReleaseID && signal.ProgramSHA256 == binding.ProgramSHA256 && binding.Strategies[signal.StrategyID+"@"+signal.StrategyVersion])
	if !validSignal {
		review.addMissing("night_validated_signal")
		if sources.NightSignalInvalidated {
			review.addMissing("night_signal_invalidated")
		}
		if signal != nil && boundReviewBinding(binding) && (signal.ReleaseID != binding.ReleaseID || signal.ProgramSHA256 != binding.ProgramSHA256) {
			review.addMissing("night_source_release_mismatch")
		}
	} else {
		subject.StrategyID, subject.StrategyVersion, subject.Action = signal.StrategyID, signal.StrategyVersion, signal.RawSignal
	}
	closed := sources.NightClosed != nil && sources.NightClosed.LedgerRevision <= sources.Latest.Revision && inReviewWindow(sources.NightClosed.CompletedAt, window) && (!boundReviewBinding(binding) || sources.NightClosed.ReleaseID == binding.ReleaseID && sources.NightClosed.ProgramSHA256 == binding.ProgramSHA256) && (signal == nil || sources.NightClosed.ReleaseID == signal.ReleaseID && sources.NightClosed.ProgramSHA256 == signal.ProgramSHA256)
	if !closed {
		review.addMissing("night_session_completion")
		if sources.NightClosedInvalidated {
			review.addMissing("night_session_invalidated")
		}
		if sources.NightClosed != nil && boundReviewBinding(binding) && (sources.NightClosed.ReleaseID != binding.ReleaseID || sources.NightClosed.ProgramSHA256 != binding.ProgramSHA256) {
			review.addMissing("night_session_release_mismatch")
		}
	}
	var opens []multidaypaper.FilledPosition
	var closes []reviewedPortfolioClose
	sourceReleaseConsistent := true
	var previous PortfolioLedger
	for _, event := range sources.Transitions {
		if event.CycleID != "agent-paper-"+timeDateCompact(day) || !inReviewWindow(event.CreatedAt, window) {
			previous = event.Ledger
			continue
		}
		if boundReviewBinding(binding) && event.ReleaseID != binding.ReleaseID {
			review.addMissing("night_ledger_release_mismatch")
		}
		if signal != nil && event.ReleaseID != signal.ReleaseID {
			review.addMissing("night_signal_ledger_release_mismatch")
			sourceReleaseConsistent = false
		}
		if held, ok := portfolioOpenedLot(event); event.Reason == "confirmed_open" && ok && held.Risk.Lane == multidaypaper.DayLane {
			opens = append(opens, held)
		}
		if event.Reason == "confirmed_close" && event.Update.Close != nil && event.Update.Close.Lane == multidaypaper.DayLane {
			held, ok := reviewClosedLot(previous, event.Update.Close)
			if ok {
				closes = append(closes, reviewedPortfolioClose{Held: held, Net: lotNetPNL(held, *event.Update.Close)})
			} else {
				review.addMissing("night_lot_identity")
			}
		}
		previous = event.Ledger
	}
	if len(opens) > 1 || len(closes) > 1 || len(closes) > len(opens) {
		review.addMissing("night_lot_conflict")
	}
	paired := len(opens) == 1 && len(closes) == 1 && sameReviewedLot(opens[0], closes[0])
	if len(closes) == 1 && !paired {
		review.addMissing("night_lot_pairing")
	}
	matched := validSignal && len(opens) == 1 && opens[0].Risk.StrategyID == signal.StrategyID && opens[0].Risk.StrategyVersion == signal.StrategyVersion && (signal.RawSignal == "long" && opens[0].Risk.Side == multidaypaper.Long || signal.RawSignal == "short" && opens[0].Risk.Side == multidaypaper.Short)
	if len(opens) == 1 && validSignal && !matched {
		review.addMissing("night_lot_identity")
	}
	if len(opens) == 1 {
		subject.PositionID = opens[0].Risk.PositionID
		if !validSignal {
			subject.StrategyID, subject.StrategyVersion, subject.Action = opens[0].Risk.StrategyID, opens[0].Risk.StrategyVersion, "observed_entry"
		}
		if boundReviewBinding(binding) && !binding.Strategies[opens[0].Risk.StrategyID+"@"+opens[0].Risk.StrategyVersion] {
			review.addMissing("night_program_identity")
		}
	}
	condition := DailyResearchCheckResult{Code: "night_signal_respected", Question: "夜盤已驗證訊號與實際成交是否一致？", Outcome: "unknown", Observation: "夜盤完成或成交證據不足"}
	if closed && validSignal && sourceReleaseConsistent && signal.RawSignal == "flat" {
		condition.Outcome, condition.Observation = "supported", "夜盤訊號為空手且無確認成交"
		if len(opens) > 0 || len(closes) > 0 {
			condition.Outcome, condition.Observation = "questioned", "空手訊號後仍出現夜盤成交"
		} else {
			subject.Result = "cash"
		}
	} else if closed && validSignal && sourceReleaseConsistent && signal.RawSignal != "flat" {
		condition.Outcome, condition.Observation = "questioned", "夜盤訊號未對應確認進場，需核對 Risk 或 Broker 拒絕"
		if matched {
			condition.Outcome, condition.Observation = "supported", "夜盤訊號與確認進場一致"
		}
	}
	subject.Checks = append(subject.Checks, condition)
	if len(opens) == 1 && sourceReleaseConsistent && (!validSignal || matched) {
		result := DailyResearchCheckResult{Code: "night_net_pnl_nonnegative", Question: "夜盤精確部位的成本後結果是否為非負？", Outcome: "unknown", Observation: "退出結果尚未觀察"}
		if paired {
			value := closes[0].Net
			subject.RealizedNetPNLTWD, subject.Result = &value, "realized"
			result.Outcome, result.Observation = "supported", "夜盤成本後已實現結果為非負"
			if value < 0 {
				result.Outcome, result.Observation = "questioned", "夜盤成本後已實現結果為負"
			}
		} else if closed {
			review.addMissing("night_confirmed_exit")
			subject.Result = "not_observed"
		}
		subject.Checks = append(subject.Checks, result)
	}
	return subject
}

func reviewPortfolioMultiDay(day string, dayWindow, nightWindow tradingcalendar.SessionWindow, sources portfolioReviewSources, binding PortfolioReviewBinding, review *DailyResearchReview) {
	closedIDs := map[string]bool{}
	var previous PortfolioLedger
	for _, event := range sources.Transitions {
		if event.Reason != "confirmed_close" || event.Update.Close == nil || event.Update.Close.Lane != multidaypaper.MultiDayLane || !inDayReviewPeriod(event.CreatedAt, dayWindow) && !inReviewWindow(event.CreatedAt, nightWindow) {
			previous = event.Ledger
			continue
		}
		held, ok := reviewClosedLot(previous, event.Update.Close)
		if !ok || closedIDs[event.Update.Close.PositionID] {
			review.addMissing("multiday_close_identity")
			previous = event.Ledger
			continue
		}
		closedIDs[held.Risk.PositionID] = true
		if boundReviewBinding(binding) && event.ReleaseID != binding.ReleaseID {
			review.addMissing("multiday_close_release_mismatch")
		}
		value := lotNetPNL(held, *event.Update.Close)
		session := "day"
		exchangeDate := dayWindow.TradingDate
		if inReviewWindow(event.CreatedAt, nightWindow) {
			session = "night"
			exchangeDate = nightWindow.TradingDate
		}
		subject := PortfolioReviewSubject{Kind: "multiday_position", Session: "multiday", ExchangeTradingDate: exchangeDate, StrategyID: held.Risk.StrategyID, StrategyVersion: held.Risk.StrategyVersion, PositionID: held.Risk.PositionID, Action: "closed_" + session, Result: "realized", RealizedNetPNLTWD: &value, Checks: []DailyResearchCheckResult{}}
		if boundReviewBinding(binding) && !binding.Strategies[held.Risk.StrategyID+"@"+held.Risk.StrategyVersion] {
			review.addMissing("multiday_program_identity")
		}
		outcome, observation := "supported", "成本後結果為非負"
		if value < 0 {
			outcome, observation = "questioned", "成本後結果為負，需跨日研究相同條件"
		}
		subject.Checks = append(subject.Checks, DailyResearchCheckResult{Code: "multiday_net_pnl_nonnegative", Question: "跨日策略的精確部位平倉後，成本後結果是否為非負？", Outcome: outcome, Observation: observation})
		boundOutcome, boundObservation := "supported", "平倉損失沒有超過進場時固定風險"
		if value < -float64(held.Risk.PlannedLossTWD) {
			boundOutcome, boundObservation = "questioned", "平倉損失超過進場時固定風險，需核對退出與滑價"
		}
		subject.Checks = append(subject.Checks, DailyResearchCheckResult{Code: "multiday_loss_bound", Question: "精確部位的已實現損失是否落在進場時固定風險內？", Outcome: boundOutcome, Observation: boundObservation})
		review.Subjects = append(review.Subjects, subject)
		previous = event.Ledger
	}
	if !sources.FoundLedger {
		return
	}
	for _, held := range sources.Latest.State.Positions {
		if held.Risk.Lane != multidaypaper.MultiDayLane {
			continue
		}
		subject := PortfolioReviewSubject{Kind: "multiday_position", Session: "multiday", ExchangeTradingDate: day, StrategyID: held.Risk.StrategyID, StrategyVersion: held.Risk.StrategyVersion, PositionID: held.Risk.PositionID, Action: "held", Result: "not_observed", Checks: []DailyResearchCheckResult{{Code: "multiday_exit_result", Question: "跨日部位平倉後的成本後結果是否為非負？", Outcome: "not_observed", Observation: "部位仍持有；尚無平倉結果"}}}
		if boundReviewBinding(binding) && !binding.Strategies[held.Risk.StrategyID+"@"+held.Risk.StrategyVersion] {
			review.addMissing("multiday_program_identity")
		}
		review.Subjects = append(review.Subjects, subject)
	}
	sort.SliceStable(review.Subjects[2:], func(i, j int) bool {
		left, right := review.Subjects[i+2], review.Subjects[j+2]
		return left.PositionID < right.PositionID
	})
}

func (s *Store) priorPortfolioReviews(ctx context.Context, day string) ([]DailyResearchReview, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT e.payload_json FROM runtime_events e JOIN (SELECT schedule_id,MAX(event_sequence) AS sequence FROM runtime_events WHERE event_type=? AND schedule_id<? GROUP BY schedule_id ORDER BY schedule_id DESC LIMIT 4) latest ON e.event_sequence=latest.sequence ORDER BY e.schedule_id DESC`, dailyResearchReviewEvent, "daily-review:"+day)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []DailyResearchReview{}
	for rows.Next() {
		var raw string
		if err := rows.Scan(&raw); err != nil {
			return nil, err
		}
		var payload struct {
			Review DailyResearchReview `json:"review"`
		}
		if json.Unmarshal([]byte(raw), &payload) != nil || payload.Review.TradingDate >= day || payload.Review.ReviewID == "" {
			return nil, ErrConflict
		}
		if payload.Review.SchemaVersion == 2 {
			result = append(result, payload.Review)
		}
	}
	return result, rows.Err()
}

func (s *Store) recordPortfolioReview(ctx context.Context, review DailyResearchReview) (DailyResearchReview, error) {
	tx, err := s.begin(ctx)
	if err != nil {
		return DailyResearchReview{}, err
	}
	defer tx.Rollback()
	key := "daily-review:" + review.TradingDate
	var raw string
	err = tx.QueryRowContext(ctx, `SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1`, dailyResearchReviewEvent, key).Scan(&raw)
	if err == nil {
		var prior struct {
			Review DailyResearchReview `json:"review"`
		}
		if json.Unmarshal([]byte(raw), &prior) != nil || prior.Review.ReviewID == "" || prior.Review.Revision < 1 {
			return DailyResearchReview{}, ErrConflict
		}
		if prior.Review.SchemaVersion == 2 && prior.Review.SourceFingerprint == review.SourceFingerprint {
			return prior.Review, tx.Commit()
		}
		review.Revision = prior.Review.Revision + 1
		review.SupersedesReviewID = prior.Review.ReviewID
	} else if errors.Is(err, sql.ErrNoRows) {
		review.Revision = 1
	} else {
		return DailyResearchReview{}, err
	}
	if err = s.recordEvent(ctx, tx, dailyResearchReviewEvent, review.ReleaseID, "agent-paper-"+timeDateCompact(review.TradingDate), key, map[string]any{"review": review}, review.ReviewedAt); err != nil {
		return DailyResearchReview{}, err
	}
	return review, tx.Commit()
}

func decisionHasLeg(decision agentpaper.Decision, strategyID, strategyVersion string) bool {
	for _, leg := range decision.Legs {
		if leg.Strategy.ID == strategyID && leg.Strategy.Version == strategyVersion {
			return true
		}
	}
	return false
}
