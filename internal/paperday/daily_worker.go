package paperday

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func runDailySelectionWorker(ctx context.Context, config WorkerConfig, snapshot agentpaper.InputSnapshot, inputSHA string) (ProposalResult, error) {
	var err error
	if err = os.MkdirAll(filepath.Dir(config.OutputPath), 0o700); err != nil {
		return ProposalResult{}, err
	}
	if err = removeWorkerOutput(config.OutputPath); err != nil {
		return ProposalResult{}, err
	}
	reason := config.FallbackReason
	if reason == "" {
		reason = "chooser_unavailable"
	}
	if !agentpaper.ValidFallbackReason(reason) {
		return ProposalResult{}, agentpaper.ErrInvalidDecision
	}
	rationale := "Chooser did not produce a usable proposal; remain cash."
	if reason == "selection_rejected" {
		rationale = "Runtime failed to accept or evaluate the strategy selection; remain cash."
	}
	if reason == "deadline" {
		rationale = "No accepted selection at the daily deadline; remain cash."
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: snapshot.TradingDate, Phase: config.Phase, Action: "cash", Rationale: rationale, InputSHA256: inputSHA, FallbackReason: reason}
	if config.Phase == agentpaper.PhaseIntraday {
		proposal.Action = "flatten"
		proposal.Rationale = "Intraday advice unavailable; execution still follows the frozen strategy."
	}
	if snapshot.CashOnlyReason != "" {
		config.Mode = ProposalModeFallback
		proposal.Rationale = "No new risk: " + snapshot.CashOnlyReason + "."
		proposal.FallbackReason = "input_unavailable"
	}
	if snapshot.Selection.IsCash() && config.Phase == agentpaper.PhasePremarket {
		config.Mode = ProposalModeFallback
		proposal.Rationale = "Owner selected cash for this trading day."
		proposal.FallbackReason = ""
	}
	if config.Mode == ProposalModeCodex {
		selector, selectorSHA, loadErr := LoadSelectorConfig(config.RepositoryRoot)
		if loadErr != nil {
			return ProposalResult{}, loadErr
		}
		if snapshot.SelectorSHA256 != selectorSHA {
			return ProposalResult{}, fmt.Errorf("selector changed after the daily input was captured")
		}

		if config.RunCodex == nil {
			config.RunCodex = runOfficialCodex
		}
		home, err := os.UserHomeDir()
		if err != nil {
			return ProposalResult{}, err
		}
		prompt := selector.PremarketPrompt
		if config.Phase == agentpaper.PhaseIntraday {
			prompt = selector.IntradayPrompt
		}
		last := filepath.Join(filepath.Dir(config.OutputPath), "codex-result.json")
		if err = removeWorkerOutput(last); err != nil {
			return ProposalResult{}, err
		}
		request := CodexRequest{RepositoryRoot: config.RepositoryRoot, PromptContent: []byte(prompt), SchemaPath: filepath.Join(config.RepositoryRoot, "workspace", "automation", "schemas", "daily-paper-proposal-1.0.0.json"), LastMessage: last, CodexHome: filepath.Join(home, ".codex"), Log: config.Log, ObserveUsage: config.ObserveUsage, Model: selector.Model, Reasoning: selector.Reasoning, ImageDigest: config.RunningImageDigest}
		if err = config.RunCodex(ctx, request); err != nil {
			return ProposalResult{}, err
		}
		proposal, _, err = agentpaper.LoadDailyProposal(last)
		if err != nil {
			return ProposalResult{}, err
		}
	}
	if err = proposal.Validate(snapshot, inputSHA); err != nil {
		return ProposalResult{}, err
	}
	raw, err := json.Marshal(proposal)
	if err != nil {
		return ProposalResult{}, err
	}
	if err = os.WriteFile(config.OutputPath, append(raw, '\n'), 0o440); err != nil {
		return ProposalResult{}, err
	}
	sha, err := fileSHA256(config.OutputPath)
	if err != nil {
		return ProposalResult{}, err
	}
	return ProposalResult{Phase: config.Phase, Action: agentpaper.Action(proposal.Action), Mode: config.Mode, SHA256: sha, Simulation: true, LiveEffect: "none"}, nil
}
