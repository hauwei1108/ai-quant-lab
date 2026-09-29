package opsruntime

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

const dailyResearchReviewEvent = "paper.daily_research_review.recorded"

var ErrDailyReviewNotApplicable = errors.New("no accepted daily selection to review")

type DailyResearchCheckResult struct {
	Code        string `json:"code"`
	Question    string `json:"question"`
	Outcome     string `json:"outcome"`
	Observation string `json:"observation"`
}

type DailyResearchQuestion struct {
	Code        string `json:"code"`
	Question    string `json:"question"`
	Outcome     string `json:"outcome"`
	Occurrences int    `json:"occurrences"`
	Repeated    bool   `json:"repeated"`
}

// DailyResearchReview is an append-only observation of one accepted Paper
// choice. Neither this record nor its notifications grant trading authority.
type DailyResearchReview struct {
	SchemaVersion      int                        `json:"daily_research_review_schema_version"`
	ReviewID           string                     `json:"review_id"`
	TradingDate        string                     `json:"trading_date"`
	ReleaseID          string                     `json:"release_id"`
	StrategyID         string                     `json:"strategy_id,omitempty"`
	StrategyVersion    string                     `json:"strategy_version,omitempty"`
	SelectionAction    string                     `json:"selection_action"`
	DecisionAction     string                     `json:"decision_action"`
	Rationale          string                     `json:"rationale"`
	Plan               agentpaper.DailyReviewPlan `json:"plan"`
	Checks             []DailyResearchCheckResult `json:"checks"`
	Questions          []DailyResearchQuestion    `json:"questions"`
	MissingEvidence    []string                   `json:"missing_evidence"`
	FillCount          *int                       `json:"fill_count"`
	CycleNetPNLTWD     *float64                   `json:"cycle_net_pnl_twd"`
	Status             string                     `json:"status"`
	NotificationDue    bool                       `json:"notification_due"`
	SourceFingerprint  string                     `json:"source_fingerprint"`
	Revision           int                        `json:"revision"`
	SupersedesReviewID string                     `json:"supersedes_review_id,omitempty"`
	ReviewedAt         time.Time                  `json:"reviewed_at"`
}

type reviewedBrokerPNL struct {
	Net             *float64
	TaggedFillCount *int
	Source          string
	EvidenceSHA256  string
}

var reviewTMFContract = regexp.MustCompile(`^TMF[A-Za-z0-9]{1,18}$`)

// RunDailyResearchReview uses only the accepted decision and canonical Paper
// evidence. A repeated run with unchanged sources returns the same record.
func (s *Store) RunDailyResearchReview(ctx context.Context, day string, at time.Time) (DailyResearchReview, error) {
	parsed, parseErr := time.Parse(time.DateOnly, day)
	taipei := time.FixedZone("Asia/Taipei", 8*60*60)
	if s == nil || s.db == nil || parseErr != nil || parsed.Format(time.DateOnly) != day || at.IsZero() || at.In(taipei).Format(time.DateOnly) <= day {
		return DailyResearchReview{}, ErrConflict
	}
	chain, err := s.verifyEventChain(ctx)
	if err != nil || !chain.Valid {
		return DailyResearchReview{}, fmt.Errorf("%w: runtime event chain", ErrConflict)
	}
	accepted, found, err := s.AcceptedDailyDecision(ctx, day, agentpaper.PhasePremarket)
	if err != nil {
		return DailyResearchReview{}, err
	}
	if !found {
		return DailyResearchReview{}, ErrDailyReviewNotApplicable
	}
	var decision agentpaper.Decision
	var proposal agentpaper.DailyProposal
	if json.Unmarshal(accepted.DecisionBytes, &decision) != nil || decision.TradingDate != day || decision.CycleID != "agent-paper-"+parsed.Format("20060102") || decision.Binding.OperationalReleaseID == "" || json.Unmarshal(accepted.ProposalBytes, &proposal) != nil || proposal.TradingDate != day {
		return DailyResearchReview{}, ErrConflict
	}
	shadow, hasShadow, err := s.DailyRegimeShadow(ctx, day, accepted.ProposalBytes)
	if err != nil {
		return DailyResearchReview{}, err
	}
	cycleID := "agent-paper-" + parsed.Format("20060102")
	result, hasResult, err := s.reviewDayResult(ctx, decision.Binding.OperationalReleaseID, cycleID, day)
	if err != nil {
		return DailyResearchReview{}, err
	}
	brokerPNL, err := s.reviewNetPNL(ctx, decision.Binding.OperationalReleaseID, cycleID, day)
	if err != nil {
		return DailyResearchReview{}, err
	}
	prior, err := s.priorDailyResearchReviews(ctx, day)
	if err != nil {
		return DailyResearchReview{}, err
	}
	review := DailyResearchReview{SchemaVersion: 1, TradingDate: day, ReleaseID: decision.Binding.OperationalReleaseID, StrategyID: proposal.StrategyID, StrategyVersion: proposal.StrategyVersion, SelectionAction: proposal.Action, DecisionAction: string(decision.Action), Rationale: decision.Rationale, Plan: accepted.ReviewPlan, Checks: []DailyResearchCheckResult{}, Questions: []DailyResearchQuestion{}, MissingEvidence: []string{}, ReviewedAt: at}
	if review.Plan.SchemaVersion == 0 {
		review.Plan = agentpaper.DailyReviewPlan{SchemaVersion: 1, Source: "missing", Checks: []agentpaper.DailyReviewCheck{}}
	}
	verifiedResult := hasResult && result.IntradayRechecked && result.EndOfDayFlat && result.Reconciled
	fillConflict := hasResult && brokerPNL.TaggedFillCount != nil && result.FillCount != *brokerPNL.TaggedFillCount
	brokerFillsVerified := brokerPNL.TaggedFillCount != nil && (brokerPNL.Source == "known_zero" || brokerPNL.Source == "verified_round_trip")
	consistentResult := verifiedResult && brokerFillsVerified && !fillConflict
	if hasResult {
		fills := result.FillCount
		review.FillCount = &fills
		if !result.IntradayRechecked {
			review.MissingEvidence = append(review.MissingEvidence, "intraday_recheck")
		}
		if !result.EndOfDayFlat || !result.Reconciled {
			review.MissingEvidence = append(review.MissingEvidence, "flat_reconciled_terminal")
		}
		if fillConflict {
			review.MissingEvidence = append(review.MissingEvidence, "broker_day_result_conflict")
		}
		if !brokerFillsVerified {
			review.MissingEvidence = append(review.MissingEvidence, "broker_fill_observation")
		}
		if consistentResult && fills == 2 && brokerPNL.Net != nil && brokerPNL.Source == "verified_round_trip" && decision.Action == agentpaper.ActionEnter && decision.Strategy.ID != "" && decision.Strategy.ID == proposal.StrategyID && decision.Strategy.Version == proposal.StrategyVersion {
			review.CycleNetPNLTWD = brokerPNL.Net
		}
		if fills > 0 && review.CycleNetPNLTWD == nil {
			review.MissingEvidence = append(review.MissingEvidence, "broker_profit_loss")
		}
	} else {
		review.MissingEvidence = append(review.MissingEvidence, "day_result")
	}
	if accepted.ReviewPlan.SchemaVersion != 1 || len(accepted.ReviewPlan.Checks) < 1 || len(accepted.ReviewPlan.Checks) > 2 {
		review.MissingEvidence = append(review.MissingEvidence, "premarket_review_plan")
	}
	for _, check := range accepted.ReviewPlan.Checks {
		outcome, observation, missing := evaluateDailyReviewCheck(check.Code, result, hasResult, consistentResult, review.CycleNetPNLTWD, shadow, hasShadow, day)
		review.Checks = append(review.Checks, DailyResearchCheckResult{Code: check.Code, Question: check.Question, Outcome: outcome, Observation: observation})
		if missing != "" {
			review.MissingEvidence = appendUniqueReviewMissing(review.MissingEvidence, missing)
		}
		if outcome == "questioned" || outcome == "unknown" {
			question := DailyResearchQuestion{Code: check.Code, Question: check.Question, Outcome: outcome, Occurrences: 1}
			for _, earlier := range prior {
				if earlier.StrategyID != review.StrategyID || earlier.StrategyVersion != review.StrategyVersion {
					continue
				}
				for _, priorQuestion := range earlier.Questions {
					if priorQuestion.Code == check.Code && priorQuestion.Outcome == outcome {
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
		review.NotificationDue = review.NotificationDue || question.Repeated || question.Code == "cash_no_fill" && review.DecisionAction == string(agentpaper.ActionCash) && review.FillCount != nil && *review.FillCount > 0
	}
	previousIDs := make([]string, 0, len(prior))
	for _, item := range prior {
		previousIDs = append(previousIDs, item.ReviewID)
	}
	fingerprintInput := map[string]any{"decision": accepted.DecisionBytes, "proposal": accepted.ProposalBytes, "plan": accepted.ReviewPlan, "day_result": result, "has_day_result": hasResult, "cycle_net_pnl": review.CycleNetPNLTWD, "broker_pnl_source": brokerPNL.Source, "broker_evidence_sha256": brokerPNL.EvidenceSHA256, "broker_tagged_fill_count": brokerPNL.TaggedFillCount, "market": shadow, "has_market": hasShadow, "previous_review_ids": previousIDs}
	fingerprintJSON, err := canonicalJSON(fingerprintInput)
	if err != nil {
		return DailyResearchReview{}, err
	}
	hash := sha256.Sum256([]byte(fingerprintJSON))
	review.SourceFingerprint = hex.EncodeToString(hash[:])
	review.ReviewID = "daily-review-" + parsed.Format("20060102") + "-" + review.SourceFingerprint[:12]
	return s.recordDailyResearchReview(ctx, review, cycleID)
}

func evaluateDailyReviewCheck(code string, result agentpaper.DayResult, hasResult, consistentResult bool, net *float64, market DailyRegimeShadowObservation, hasMarket bool, day string) (outcome, observation, missing string) {
	switch code {
	case "market_regime_verified":
		if !hasMarket || market.Status != "observed" || market.TradingDate != day || !market.ActiveRegimeObserved || market.DirectionMatch == nil || market.VolatilityMatch == nil {
			return "unknown", "盤前市場狀態尚未完成確定性核對", "market_regime_audit"
		}
		if *market.DirectionMatch && *market.VolatilityMatch {
			return "supported", "固定重算與盤前方向、波動判斷一致", ""
		}
		return "questioned", "固定重算與盤前方向或波動判斷不一致；需核對決策輸入", ""
	case "trade_filled":
		if !hasResult {
			return "unknown", "沒有完整日盤結果", "day_result"
		}
		if !consistentResult {
			return "unknown", "日盤安全終態尚未完整核對", ""
		}
		if result.FillCount > 0 {
			return "supported", "已觀察到模擬成交", ""
		}
		return "questioned", "當日未觀察到成交；需核對訊號與進場條件", ""
	case "net_pnl_nonnegative":
		if !hasResult {
			return "unknown", "沒有完整日盤結果", "day_result"
		}
		if !consistentResult {
			return "unknown", "成交與對帳證據尚未一致", ""
		}
		if result.FillCount == 0 {
			return "questioned", "當日沒有成交；需檢查訊號與進場條件，無法用損益判斷策略", ""
		}
		if net == nil {
			return "unknown", "精確委託週期的費稅與損益尚未核對", "broker_profit_loss"
		}
		if *net >= 0 {
			return "supported", "精確委託週期的成本後結果為非負", ""
		}
		return "questioned", "精確委託週期的成本後結果為負；需跨日研究同條件下的表現", ""
	case "cash_no_fill":
		if !hasResult {
			return "unknown", "沒有完整日盤結果", "day_result"
		}
		if !consistentResult {
			return "unknown", "日盤安全終態尚未完整核對", ""
		}
		if result.FillCount == 0 {
			return "supported", "當日沒有模擬成交", ""
		}
		return "questioned", "cash 決定後仍有成交，需核對事件鏈", ""
	default:
		return "unknown", "事前核對條件不受目前版本支援", "review_condition"
	}
}

func appendUniqueReviewMissing(values []string, missing string) []string {
	for _, item := range values {
		if item == missing {
			return values
		}
	}
	return append(values, missing)
}

func (s *Store) reviewDayResult(ctx context.Context, releaseID, cycleID, day string) (agentpaper.DayResult, bool, error) {
	var raw string
	err := s.db.QueryRowContext(ctx, `SELECT payload_json FROM runtime_events WHERE event_type=? AND release_id=? AND cycle_id=? ORDER BY event_sequence DESC LIMIT 1`, agentPaperDayResultEventType, releaseID, cycleID).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return agentpaper.DayResult{}, false, nil
	}
	if err != nil {
		return agentpaper.DayResult{}, false, err
	}
	var payload struct {
		SchemaVersion int                  `json:"agent_paper_day_result_schema_version"`
		Result        agentpaper.DayResult `json:"result"`
	}
	if json.Unmarshal([]byte(raw), &payload) != nil || payload.SchemaVersion != 1 || payload.Result.TradingDate != day || payload.Result.FillCount < 0 {
		return agentpaper.DayResult{}, false, ErrConflict
	}
	return payload.Result, true, nil
}

func (s *Store) reviewNetPNL(ctx context.Context, releaseID, cycleID, day string) (reviewedBrokerPNL, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT payload_json FROM runtime_events WHERE event_type=? AND release_id=? AND cycle_id=? ORDER BY event_sequence DESC`, agentPaperStateEventType, releaseID, cycleID)
	if err != nil {
		return reviewedBrokerPNL{}, err
	}
	defer rows.Close()
	for rows.Next() {
		var raw string
		if err = rows.Scan(&raw); err != nil {
			return reviewedBrokerPNL{}, err
		}
		var payload struct {
			SchemaVersion int             `json:"agent_paper_state_schema_version"`
			State         string          `json:"state"`
			Details       json.RawMessage `json:"details"`
		}
		if json.Unmarshal([]byte(raw), &payload) != nil || payload.SchemaVersion != 1 {
			return reviewedBrokerPNL{}, ErrConflict
		}
		if payload.State != "broker_profit_loss_observed" {
			continue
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
			RoundTrip           *struct {
				Contract   string   `json:"contract"`
				Side       string   `json:"side"`
				Quantity   int      `json:"quantity"`
				EntryPrice *float64 `json:"entry_price_twd"`
				ExitPrice  *float64 `json:"exit_price_twd"`
				Gross      *float64 `json:"gross_pnl_twd"`
				Fees       *float64 `json:"fees_twd"`
				Tax        *float64 `json:"tax_twd"`
				Net        *float64 `json:"net_pnl_twd"`
			} `json:"round_trip"`
		}
		evidenceHash := sha256.Sum256([]byte(raw))
		observation := reviewedBrokerPNL{Source: "broker_profit_loss_report_incomplete", EvidenceSHA256: hex.EncodeToString(evidenceHash[:])}
		if json.Unmarshal(payload.Details, &details) != nil || details.TradingDate != day || details.AmbiguousCycleTags || !details.Simulation || details.ProductionAccessed || !details.ReadOnly || details.SourceOperation != "list_profit_loss_and_list_trades" || details.StrategyAttribution != "not_inferred" || details.Fills == nil {
			return observation, nil
		}
		fillCount := len(details.Fills)
		observation.TaggedFillCount = &fillCount
		if !details.LedgerAvailable || details.Records == nil {
			return observation, nil
		}
		if details.RoundTrip == nil && fillCount == 0 {
			if len(details.Records) != 0 {
				observation.Source = "unattributed_account_trades"
				return observation, nil
			}
			zero := 0.0
			observation.Net, observation.Source = &zero, "known_zero"
			return observation, nil
		}
		if fillCount != 2 || details.RoundTrip == nil || details.RoundTrip.Quantity != 1 || details.RoundTrip.EntryPrice == nil || details.RoundTrip.ExitPrice == nil || details.RoundTrip.Gross == nil || details.RoundTrip.Fees == nil || details.RoundTrip.Tax == nil || details.RoundTrip.Net == nil {
			return observation, nil
		}
		type fill struct {
			ClientOrderID string   `json:"client_order_id"`
			Effect        string   `json:"effect"`
			Contract      string   `json:"contract"`
			Side          string   `json:"side"`
			Quantity      int      `json:"quantity"`
			Price         *float64 `json:"fill_price_twd"`
			At            string   `json:"filled_at"`
		}
		var entry, exit fill
		for _, rawFill := range details.Fills {
			var item fill
			if json.Unmarshal(rawFill, &item) != nil || item.Quantity != 1 || item.Price == nil || !reviewFinite(*item.Price) || *item.Price <= 0 || !reviewTMFContract.MatchString(item.Contract) || item.Side != "Buy" && item.Side != "Sell" {
				return observation, nil
			}
			fillTime, timeErr := time.Parse(time.RFC3339, item.At)
			if timeErr != nil || fillTime.In(time.FixedZone("Asia/Taipei", 8*60*60)).Format(time.DateOnly) != day {
				return observation, nil
			}
			switch {
			case item.Effect == "entry" && item.ClientOrderID == cycleID+"-entry" && entry.ClientOrderID == "":
				entry = item
			case item.Effect == "exit" && (item.ClientOrderID == cycleID+"-exit" || item.ClientOrderID == cycleID+"-recovery-exit") && exit.ClientOrderID == "":
				exit = item
			default:
				return observation, nil
			}
		}
		entryAt, _ := time.Parse(time.RFC3339, entry.At)
		exitAt, _ := time.Parse(time.RFC3339, exit.At)
		if entry.ClientOrderID == "" || exit.ClientOrderID == "" || entry.Contract != exit.Contract || entry.Side == exit.Side || exitAt.Before(entryAt) || details.RoundTrip.Contract != entry.Contract || details.RoundTrip.Side != entry.Side || !reviewTMFContract.MatchString(details.RoundTrip.Contract) {
			return observation, nil
		}
		gross, fees, tax, net := *details.RoundTrip.Gross, *details.RoundTrip.Fees, *details.RoundTrip.Tax, *details.RoundTrip.Net
		entryPrice, exitPrice := *details.RoundTrip.EntryPrice, *details.RoundTrip.ExitPrice
		if !reviewFinite(gross) || !reviewFinite(fees) || !reviewFinite(tax) || !reviewFinite(net) || !reviewFinite(entryPrice) || !reviewFinite(exitPrice) || fees < 0 || tax < 0 || entryPrice != *entry.Price || exitPrice != *exit.Price || math.Abs(gross-fees-tax-net) > 0.01 {
			return observation, nil
		}
		sign := 1.0
		if entry.Side == "Sell" {
			sign = -1
		}
		if math.Abs((exitPrice-entryPrice)*10*sign-gross) > 0.01 {
			return observation, nil
		}
		matchedRows := 0
		for _, rawRecord := range details.Records {
			var record struct {
				Code       string   `json:"code"`
				Date       string   `json:"date"`
				Direction  string   `json:"direction"`
				Quantity   int      `json:"quantity"`
				EntryPrice *float64 `json:"entry_price"`
				CoverPrice *float64 `json:"cover_price"`
				Gross      *float64 `json:"gross_pnl_twd"`
				Net        *float64 `json:"net_pnl_twd"`
			}
			if json.Unmarshal(rawRecord, &record) == nil && record.Date == day && record.Code == entry.Contract && record.Direction == entry.Side && record.Quantity == 1 && record.EntryPrice != nil && record.CoverPrice != nil && record.Gross != nil && record.Net != nil && *record.EntryPrice == entryPrice && *record.CoverPrice == exitPrice && math.Abs(*record.Gross-gross) <= 0.01 && math.Abs(*record.Net-net) <= 0.01 {
				matchedRows++
			}
		}
		if matchedRows != 1 {
			return observation, nil
		}
		observation.Net, observation.Source = &net, "verified_round_trip"
		return observation, nil
	}
	return reviewedBrokerPNL{}, rows.Err()
}

func reviewFinite(value float64) bool { return !math.IsNaN(value) && !math.IsInf(value, 0) }

func (s *Store) priorDailyResearchReviews(ctx context.Context, day string) ([]DailyResearchReview, error) {
	rows, err := s.db.QueryContext(ctx, `SELECT e.payload_json FROM runtime_events e JOIN (SELECT schedule_id, MAX(event_sequence) AS sequence FROM runtime_events WHERE event_type=? AND schedule_id < ? GROUP BY schedule_id ORDER BY schedule_id DESC LIMIT 4) latest ON e.event_sequence=latest.sequence ORDER BY e.schedule_id DESC`, dailyResearchReviewEvent, "daily-review:"+day)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []DailyResearchReview{}
	for rows.Next() {
		var raw string
		if err = rows.Scan(&raw); err != nil {
			return nil, err
		}
		var payload struct {
			Review DailyResearchReview `json:"review"`
		}
		if json.Unmarshal([]byte(raw), &payload) != nil || payload.Review.SchemaVersion != 1 || payload.Review.TradingDate >= day {
			return nil, ErrConflict
		}
		result = append(result, payload.Review)
	}
	return result, rows.Err()
}

func (s *Store) recordDailyResearchReview(ctx context.Context, review DailyResearchReview, cycleID string) (DailyResearchReview, error) {
	tx, err := s.begin(ctx)
	if err != nil {
		return DailyResearchReview{}, err
	}
	defer rollback(tx)
	var raw string
	err = tx.QueryRowContext(ctx, `SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1`, dailyResearchReviewEvent, "daily-review:"+review.TradingDate).Scan(&raw)
	if err == nil {
		var prior struct {
			Review DailyResearchReview `json:"review"`
		}
		if json.Unmarshal([]byte(raw), &prior) != nil || prior.Review.SchemaVersion != 1 {
			return DailyResearchReview{}, ErrConflict
		}
		if prior.Review.SourceFingerprint == review.SourceFingerprint {
			return prior.Review, tx.Commit()
		}
		review.Revision = prior.Review.Revision + 1
		review.SupersedesReviewID = prior.Review.ReviewID
	} else if errors.Is(err, sql.ErrNoRows) {
		review.Revision = 1
	} else {
		return DailyResearchReview{}, err
	}
	if err = s.recordEvent(ctx, tx, dailyResearchReviewEvent, review.ReleaseID, cycleID, "daily-review:"+review.TradingDate, map[string]any{"review": review}, review.ReviewedAt); err != nil {
		return DailyResearchReview{}, err
	}
	return review, tx.Commit()
}
