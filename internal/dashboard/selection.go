package dashboard

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io/fs"
	"os"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

const (
	dailyDecisionAcceptedEvent = "paper.daily_decision.accepted"
	dailyRegimeAuditEvent      = "paper.regime_shadow.observed"
)

func dailySelection(ctx context.Context, events []runtimeEvent, tradingDate, repositoryRoot string) *SelectionSummary {
	for _, event := range events {
		if ctx.Err() != nil {
			return nil
		}
		if event.eventType != dailyDecisionAcceptedEvent || event.createdAt.IsZero() {
			continue
		}
		if event.projection != nil && event.projection.selectionDate != tradingDate {
			continue
		}
		var accepted opsruntime.AcceptedDailyDecision
		if json.Unmarshal([]byte(event.payload), &accepted) != nil || len(accepted.InputBytes) == 0 || len(accepted.ProposalBytes) == 0 {
			continue
		}
		var input agentpaper.InputSnapshot
		var proposal agentpaper.DailyProposal
		if json.Unmarshal(accepted.InputBytes, &input) != nil || json.Unmarshal(accepted.ProposalBytes, &proposal) != nil || input.SchemaVersion != 3 || proposal.SchemaVersion != 1 || input.TradingDate != tradingDate || proposal.TradingDate != tradingDate || input.Phase != agentpaper.PhasePremarket || proposal.Phase != agentpaper.PhasePremarket {
			continue
		}
		result := &SelectionSummary{
			Source:               input.Selection.Mode,
			SelectorSHA256:       input.SelectorSHA256,
			SelectorVersion:      selectorVersion(repositoryRoot, input.SelectorSHA256),
			OperationalReleaseID: input.OperationalReleaseID,
			ProposalAction:       proposal.Action,
			Rationale:            proposal.Rationale,
			Candidates:           make([]SelectionCandidate, 0, len(input.Candidates)),
			AcceptedAt:           event.createdAt,
		}
		if result.Source == "" {
			result.Source = "unknown"
		}
		if proposal.StrategyID != "" {
			result.CandidateStrategyID = stringPtr(proposal.StrategyID)
		}
		if proposal.StrategyVersion != "" {
			result.CandidateStrategyVersion = stringPtr(proposal.StrategyVersion)
		}
		if proposal.FallbackReason != "" {
			result.Source = "fallback"
			result.FallbackReason = stringPtr(proposal.FallbackReason)
		}
		if input.CashOnlyReason != "" {
			result.CashOnlyReason = stringPtr(input.CashOnlyReason)
		}
		for _, candidate := range input.Candidates {
			item := SelectionCandidate{StrategyID: candidate.Strategy.ID, StrategyVersion: candidate.Strategy.Version, Stage: candidate.Strategy.Stage, Eligible: candidate.Eligible}
			if candidate.Reason != "" {
				item.Reason = stringPtr(candidate.Reason)
			}
			result.Candidates = append(result.Candidates, item)
		}
		if proposal.Regime != nil {
			result.Regime = &RegimeSummary{ID: proposal.Regime.RegimeID, AsOf: proposal.Regime.AsOf, Direction: proposal.Regime.Direction, Volatility: proposal.Regime.Volatility, Confidence: proposal.Regime.Confidence, FinalDecider: proposal.Regime.FinalDecider}
		}
		proposalDigest := sha256.Sum256(accepted.ProposalBytes)
		result.Audit = dailyRegimeAudit(ctx, events, tradingDate, hex.EncodeToString(proposalDigest[:]))
		return result
	}
	return nil
}

func dailyRegimeAudit(ctx context.Context, events []runtimeEvent, tradingDate, proposalSHA string) *RegimeAuditSummary {
	for _, event := range events {
		if ctx.Err() != nil {
			return nil
		}
		if event.eventType != dailyRegimeAuditEvent || event.createdAt.IsZero() {
			continue
		}
		var payload struct {
			ProposalSHA256 string                                  `json:"proposal_sha256"`
			Observation    opsruntime.DailyRegimeShadowObservation `json:"observation"`
		}
		if json.Unmarshal([]byte(event.payload), &payload) != nil || payload.ProposalSHA256 != proposalSHA || payload.Observation.TradingDate != tradingDate {
			continue
		}
		observation := payload.Observation
		result := &RegimeAuditSummary{Status: observation.Status, DirectionMatch: observation.DirectionMatch, VolatilityMatch: observation.VolatilityMatch, ObservedAt: event.createdAt}
		if observation.Reason != "" {
			result.Reason = stringPtr(observation.Reason)
		}
		if observation.SpecVersion != "" {
			result.SpecVersion = stringPtr(observation.SpecVersion)
		}
		if observation.SourceAsOf != "" {
			result.SourceAsOf = stringPtr(observation.SourceAsOf)
		}
		if observation.Direction != "" {
			result.Direction = stringPtr(observation.Direction)
		}
		if observation.Volatility != "" {
			result.Volatility = stringPtr(observation.Volatility)
		}
		return result
	}
	return nil
}

func dailySelectionEventDate(event runtimeEvent) string {
	if event.projection != nil {
		return event.projection.selectionDate
	}
	switch event.eventType {
	case dailyDecisionAcceptedEvent:
		var accepted opsruntime.AcceptedDailyDecision
		var input agentpaper.InputSnapshot
		if json.Unmarshal([]byte(event.payload), &accepted) == nil && json.Unmarshal(accepted.InputBytes, &input) == nil && input.SchemaVersion == 3 && validDate(input.TradingDate) {
			return input.TradingDate
		}
	case dailyRegimeAuditEvent:
		var payload struct {
			Observation opsruntime.DailyRegimeShadowObservation `json:"observation"`
		}
		if json.Unmarshal([]byte(event.payload), &payload) == nil && validDate(payload.Observation.TradingDate) {
			return payload.Observation.TradingDate
		}
	case "paper.daily_selection.requested":
		var payload struct {
			TradingDate string `json:"trading_date"`
		}
		if json.Unmarshal([]byte(event.payload), &payload) == nil && validDate(payload.TradingDate) {
			return payload.TradingDate
		}
	}
	return ""
}

func selectorVersion(repositoryRoot, expectedSHA string) *string {
	if strings.TrimSpace(repositoryRoot) == "" || len(expectedSHA) != 64 {
		return nil
	}
	root, err := os.OpenRoot(repositoryRoot)
	if err != nil {
		return nil
	}
	defer root.Close()
	paths, err := fs.Glob(root.FS(), "workspace/automation/selector/*.json")
	if err != nil {
		return nil
	}
	for _, path := range paths {
		raw, err := fs.ReadFile(root.FS(), path)
		if err != nil || len(raw) == 0 || len(raw) > 128*1024 {
			continue
		}
		digest := sha256.Sum256(raw)
		if hex.EncodeToString(digest[:]) != expectedSHA {
			continue
		}
		var value struct {
			SchemaVersion int    `json:"paper_selector_schema_version"`
			Version       string `json:"version"`
		}
		if json.Unmarshal(raw, &value) == nil && value.SchemaVersion == 1 && value.Version != "" {
			return stringPtr(value.Version)
		}
	}
	return nil
}
