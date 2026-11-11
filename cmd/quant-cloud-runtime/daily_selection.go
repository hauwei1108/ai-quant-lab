package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"gopkg.in/yaml.v3"
)

type activeRegimeObserver func(context.Context, string, string, *papercontract.MarketRegime) paperday.RegimeShadowObservation

func restoreDailyDecision(ctx context.Context, root, db, day string, phase agentpaper.Phase, execution agentpaper.ExecutionContext, contextSHA string) (bool, error) {
	if !execution.IsDailySelection() {
		return false, nil
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: db})
	if err != nil {
		return false, err
	}
	defer store.Close()
	accepted, found, err := store.AcceptedDailyDecision(ctx, day, phase)
	if err != nil || !found {
		return false, err
	}
	var decision agentpaper.Decision
	if json.Unmarshal(accepted.DecisionBytes, &decision) != nil || decision.Binding.TaskContextSHA256 != contextSHA || decision.Binding.OperationalReleaseID != execution.ReleaseID() {
		return false, agentpaper.ErrInvalidDecision
	}
	dir := filepath.Join(root, "workspace", "automation", "agent-paper-inbox", day)
	if err = os.MkdirAll(dir, 0o750); err != nil {
		return false, err
	}
	for path, raw := range map[string][]byte{filepath.Join(dir, string(phase)+".json"): accepted.DecisionBytes, filepath.Join(dir, string(phase)+".input.json"): accepted.InputBytes} {
		if existing, readErr := os.ReadFile(path); readErr == nil {
			if bytes.Equal(existing, raw) {
				continue
			}
		} else if !os.IsNotExist(readErr) {
			return false, readErr
		}
		if err = publishDailyTransport(path, raw); err != nil {
			return false, err
		}
	}
	return true, nil
}

func publishDailyTransport(path string, raw []byte) error {
	// Transport is a repairable cache of accepted SQLite bytes, never another
	// decision source. Replace a partial publication atomically.
	file, err := os.CreateTemp(filepath.Dir(path), ".daily-transport-*")
	if err != nil {
		return err
	}
	pending := file.Name()
	defer os.Remove(pending)
	if _, err = file.Write(raw); err != nil {
		file.Close()
		return err
	}
	if err = file.Sync(); err != nil {
		file.Close()
		return err
	}
	if err = file.Close(); err != nil {
		return err
	}
	if err = os.Chmod(pending, 0o440); err != nil {
		return err
	}
	if runtime.GOOS == "windows" {
		if info, statErr := os.Lstat(path); statErr == nil && info.Mode().IsRegular() {
			if err = os.Chmod(path, 0o600); err != nil {
				return err
			}
		}
	}
	return os.Rename(pending, path)
}

func acceptDailySelection(ctx context.Context, root, db, contextPath, inputPath, proposalPath string, now func() time.Time, observe activeRegimeObserver) (paperday.DecisionReceipt, bool, error) {
	stage := "load_context"
	receipt, replayed, err := acceptDailySelectionStages(ctx, root, db, contextPath, inputPath, proposalPath, now, observe, &stage)
	if err != nil {
		err = paperday.WrapSelectionFailure(stage, err)
	}
	return receipt, replayed, err
}

// dailySelectionCauses classifies a rejected selection for the operation log.
var dailySelectionCauses = []paperday.SelectionCause{
	{Err: agentpaper.ErrInvalidDecision, Cause: "invalid_decision"},
	{Err: opsruntime.ErrConflict, Cause: "conflict"},
	{Err: os.ErrNotExist, Cause: "not_found"},
	{Err: context.DeadlineExceeded, Cause: "timeout"},
	{Err: context.Canceled, Cause: "canceled"},
}

func acceptDailySelectionStages(ctx context.Context, root, db, contextPath, inputPath, proposalPath string, now func() time.Time, observe activeRegimeObserver, stage *string) (paperday.DecisionReceipt, bool, error) {
	if db == "" || root == "" {
		return paperday.DecisionReceipt{}, false, agentpaper.ErrInvalidDecision
	}
	execution, contextSHA, err := agentpaper.LoadExecutionContext(contextPath, root, os.Getenv("AIQL_IMAGE_DIGEST"), now())
	if err != nil || !execution.IsDailySelection() {
		return paperday.DecisionReceipt{}, false, agentpaper.ErrInvalidDecision
	}
	*stage = "load_proposal"
	proposal, proposalRaw, err := agentpaper.LoadDailyProposal(proposalPath)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	*stage = "load_input"
	input, inputSHA, err := agentpaper.LoadInputSnapshot(inputPath)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	inputRaw, err := os.ReadFile(inputPath)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	inputDigest := sha256.Sum256(inputRaw)
	if hex.EncodeToString(inputDigest[:]) != inputSHA {
		return paperday.DecisionReceipt{}, false, agentpaper.ErrInvalidDecision
	}
	*stage = "open_store"
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: db})
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	defer store.Close()
	*stage = "prior_decision"
	prior, found, err := store.AcceptedDailyDecision(ctx, input.TradingDate, input.Phase)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	if found {
		var accepted agentpaper.Decision
		if !bytes.Equal(prior.ProposalBytes, proposalRaw) || !bytes.Equal(prior.InputBytes, inputRaw) || json.Unmarshal(prior.DecisionBytes, &accepted) != nil || accepted.Binding.TaskContextSHA256 != contextSHA {
			return paperday.DecisionReceipt{}, false, opsruntime.ErrConflict
		}
		sha := sha256.Sum256(prior.DecisionBytes)
		return paperday.DecisionReceipt{TradingDate: accepted.TradingDate, Phase: accepted.Phase, Action: accepted.Action, InputSHA256: inputSHA, DecisionSHA256: hex.EncodeToString(sha[:]), OperationalReleaseID: execution.ReleaseID(), Simulation: true, LiveEffect: "none"}, true, nil
	}
	*stage = "regime_validation"
	// Every Regime the decision carries is re-derived here, on a cash day
	// too: the Host's E1/T1/B1/D1 entry rules read it from this decision.
	if input.Phase == agentpaper.PhasePremarket && proposal.Regime != nil {
		if observe == nil {
			observe = func(ctx context.Context, root, day string, active *papercontract.MarketRegime) paperday.RegimeShadowObservation {
				return paperday.ObserveRegimeShadow(ctx, root, day, active, nil)
			}
		}
		regimeCtx, cancel := context.WithTimeout(ctx, 15*time.Second)
		observation := observe(regimeCtx, root, input.TradingDate, proposal.Regime)
		cancel()
		if !observation.ValidatesActiveSelector() {
			return paperday.DecisionReceipt{}, false, agentpaper.ErrInvalidDecision
		}
	}
	*stage = "build_selection"
	selector, err := paperday.NewDailySelection(root, now)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	decision, signalEvaluation, err := selector.BuildWithEvidence(ctx, execution, contextSHA, input, inputSHA, proposal)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	*stage = "strategy_eligibility"
	for _, leg := range decision.Legs {
		for _, profile := range execution.DailyStrategies() {
			if profile.Strategy == leg.Strategy {
				if err = store.VerifyDailyStrategyEligibility(ctx, root, profile, decision.TradingDate); err != nil {
					return paperday.DecisionReceipt{}, false, err
				}
			}
		}
	}
	*stage = "write_decision"
	raw, err := json.Marshal(decision)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	raw = append(raw, '\n')
	file, err := os.CreateTemp(filepath.Dir(db), "daily-decision-*.json")
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	defer os.Remove(file.Name())
	if _, err = file.Write(raw); err != nil {
		file.Close()
		return paperday.DecisionReceipt{}, false, err
	}
	if err = file.Close(); err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	*stage = "handoff"
	profile, err := paperday.LoadExecutionProfile(root, execution)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	handoff, err := paperday.NewHandoff(profile.Plan(), execution, contextSHA, root, os.Getenv("AIQL_IMAGE_DIGEST"), now)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	receipt, err := handoff.Accept(inputPath, file.Name(), contextPath)
	if err != nil {
		return paperday.DecisionReceipt{}, false, err
	}
	*stage = "store_accept"
	replayed, err := store.AcceptDailyDecision(ctx, execution.ReleaseID(), decision, opsruntime.AcceptedDailyDecision{DecisionBytes: raw, InputBytes: inputRaw, ProposalBytes: proposalRaw, ReviewPlan: agentpaper.BuildDailyReviewPlan(proposal, decision), SignalEvaluation: signalEvaluation}, now())
	if signalEvaluation != nil {
		receipt.SignalEvaluation = signalEvaluation.Summary(proposal)
	}
	return receipt, replayed, err
}

// ensureDailyDecision closes an unavailable chooser to cash at the session
// deadline. It never retries an AI, invents an entry, or changes tomorrow's mode.
func ensureDailyDecision(ctx context.Context, root, db, contextPath string, now func() time.Time) error {
	execution, contextSHA, err := agentpaper.LoadExecutionContext(contextPath, root, os.Getenv("AIQL_IMAGE_DIGEST"), now())
	if err != nil {
		return err
	}
	if !execution.IsDailySelection() {
		return nil
	}
	day := now().In(paperday.Taipei()).Format(time.DateOnly)
	if restored, err := restoreDailyDecision(ctx, root, db, day, agentpaper.PhasePremarket, execution, contextSHA); err != nil || restored {
		return err
	}
	profile, err := paperday.LoadExecutionProfile(root, execution)
	if err != nil {
		return err
	}
	if now().Before(profile.Plan().Phases.Signal.DeadlineAt.On(now(), paperday.Taipei())) {
		return agentpaper.ErrInvalidDecision
	}
	directory := filepath.Join(root, "workspace", "automation", "agent-paper-inbox", day)
	inputPath := filepath.Join(directory, "premarket.input.json")
	input, inputSHA, err := agentpaper.LoadInputSnapshot(inputPath)
	if err != nil || agentpaper.ValidateInputSnapshotForContext(root, input, execution, now()) != nil {
		// An unusable transport snapshot is disposable; the accepted decision is
		// authoritative in SQLite and was checked above before replacing it.
		if err = os.Remove(inputPath); err != nil && !os.IsNotExist(err) {
			return err
		}
		empty := sha256.Sum256(nil)
		input, inputSHA, err = agentpaperexecution.CaptureAgentPaperInput(ctx, agentpaperexecution.AgentInputConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), DBPath: db, TaskContextPath: contextPath, RunningImageDigest: os.Getenv("AIQL_IMAGE_DIGEST"), Phase: agentpaper.PhasePremarket, MarketBundleSHA256: hex.EncodeToString(empty[:]), Output: inputPath, Now: now, CashOnlyReason: "market_data_unavailable"})
		if err != nil {
			return err
		}
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "No accepted daily selection at the deadline; remain cash for this day.", InputSHA256: inputSHA, FallbackReason: "deadline"}
	raw, err := json.Marshal(proposal)
	if err != nil {
		return err
	}
	proposalPath := filepath.Join(directory, "premarket.fallback-proposal.json")
	if err = os.WriteFile(proposalPath, raw, 0o640); err != nil {
		return err
	}
	if _, _, err = acceptDailySelection(ctx, root, db, contextPath, inputPath, proposalPath, now, nil); err != nil {
		// Another valid decision may have won the canonical once-only commit.
		if restored, restoreErr := restoreDailyDecision(ctx, root, db, day, agentpaper.PhasePremarket, execution, contextSHA); restoreErr == nil && restored {
			return nil
		}
		return err
	}
	_, err = restoreDailyDecision(ctx, root, db, day, agentpaper.PhasePremarket, execution, contextSHA)
	return err
}

// strategyDefinitionLane reads the frozen definition's declared market lane.
func strategyDefinitionLane(path string) (string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	var definition struct {
		Candidate struct {
			Market struct {
				Lane string `yaml:"lane"`
			} `yaml:"market"`
		} `yaml:"candidate"`
	}
	if err = yaml.Unmarshal(raw, &definition); err != nil {
		return "", err
	}
	return definition.Candidate.Market.Lane, nil
}

func previewDailyRoster(ctx context.Context, root, db, beforeDate string) (agentpaper.DailyRoster, []map[string]string, error) {
	if parsed, err := time.Parse(time.DateOnly, beforeDate); err != nil || parsed.Format(time.DateOnly) != beforeDate {
		return agentpaper.DailyRoster{}, nil, errors.New("invalid roster observation cutoff date")
	}
	store, err := opsruntime.OpenReadOnly(ctx, db)
	if err != nil {
		return agentpaper.DailyRoster{}, nil, err
	}
	defer store.Close()
	dirs, err := os.ReadDir(filepath.Join(root, "strategies", "state"))
	if err != nil {
		return agentpaper.DailyRoster{}, nil, err
	}
	roster := agentpaper.DailyRoster{SchemaVersion: 1}
	rejected := []map[string]string{}
	for _, dir := range dirs {
		if !dir.IsDir() {
			continue
		}
		versions, err := os.ReadDir(filepath.Join(root, "strategies", "state", dir.Name()))
		if err != nil {
			return roster, rejected, err
		}
		for _, version := range versions {
			if version.IsDir() || !strings.HasSuffix(version.Name(), ".json") {
				continue
			}
			id, v := dir.Name(), strings.TrimSuffix(version.Name(), ".json")
			statePath := filepath.Join(root, "strategies", "state", id, version.Name())
			raw, err := os.ReadFile(statePath)
			if err != nil {
				return roster, rejected, err
			}
			var state struct {
				Stage string `json:"stage"`
			}
			if err = json.Unmarshal(raw, &state); err != nil {
				return roster, rejected, err
			}
			if state.Stage != "experimental_paper" && state.Stage != "provisional_paper" && state.Stage != "paper" {
				continue
			}
			definitionSHA, err := runtimeFileSHA256(filepath.Join(root, "strategies", "library", id, v+".yaml"))
			if err != nil {
				continue
			}
			// A multi-day lane strategy is never a day roster member: its entry
			// is the Portfolio's own multi-day entry work, not the 08:15 selection.
			if lane, laneErr := strategyDefinitionLane(filepath.Join(root, "strategies", "library", id, v+".yaml")); laneErr == nil && lane == string(multidaypaper.MultiDayLane) {
				rejected = append(rejected, map[string]string{"strategy": id + "@" + v, "reason": "multi_day_lane_not_daily"})
				continue
			}
			stateSHA, err := runtimeFileSHA256(statePath)
			if err != nil {
				return roster, rejected, err
			}
			binding := agentpaper.StrategyBinding{ID: id, Version: v, Stage: state.Stage, DefinitionSHA256: definitionSHA, StateSHA256: stateSHA}
			profile, err := agentpaper.ResolveDailyStrategy(root, binding, agentpaper.PaperObservation{})
			if err != nil {
				rejected = append(rejected, map[string]string{"strategy": id + "@" + v, "reason": "frozen_execution_contract_unavailable"})
				continue
			}
			proof, err := store.FindDailyStrategyObservation(ctx, binding, beforeDate)
			if err != nil {
				if !errors.Is(err, opsruntime.ErrPaperObservationRequired) {
					return roster, rejected, err
				}
				if agentpaper.ValidateProvisionalDailyAdmission(root, profile) != nil {
					rejected = append(rejected, map[string]string{"strategy": id + "@" + v, "reason": "paper_admission_unavailable"})
					continue
				}
			}
			profile.PaperObservation = proof
			roster.Strategies = append(roster.Strategies, profile)
		}
	}
	sort.Slice(roster.Strategies, func(i, j int) bool {
		left, right := roster.Strategies[i].Strategy, roster.Strategies[j].Strategy
		if left.ID != right.ID {
			return left.ID < right.ID
		}
		return dailyVersionLess(left.Version, right.Version)
	})
	deduplicated := make([]agentpaper.DailyStrategy, 0, len(roster.Strategies))
	for _, profile := range roster.Strategies {
		if len(deduplicated) > 0 && deduplicated[len(deduplicated)-1].Strategy.ID == profile.Strategy.ID {
			rejected = append(rejected, map[string]string{"strategy": deduplicated[len(deduplicated)-1].Strategy.ID + "@" + deduplicated[len(deduplicated)-1].Strategy.Version, "reason": "superseded_by_newer_version"})
			deduplicated[len(deduplicated)-1] = profile
			continue
		}
		deduplicated = append(deduplicated, profile)
	}
	roster.Strategies = deduplicated
	return roster, rejected, nil
}

func dailyVersionLess(left, right string) bool {
	l, r := strings.Split(left, "."), strings.Split(right, ".")
	if len(l) != 3 || len(r) != 3 {
		return left < right
	}
	for index := range l {
		lv, le := strconv.Atoi(l[index])
		rv, re := strconv.Atoi(r[index])
		if le != nil || re != nil {
			return left < right
		}
		if lv != rv {
			return lv < rv
		}
	}
	return false
}
