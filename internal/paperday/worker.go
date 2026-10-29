package paperday

import (
	"context"
	"fmt"
	"io"
	"os"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
)

type ProposalMode string

const (
	// ProposalModeRuntime lets the Runtime judge the day itself: the
	// deterministic regime plus every frozen roster strategy's own signal.
	// It exists only for the daily roster Context.
	ProposalModeRuntime  ProposalMode = "runtime"
	ProposalModeFallback ProposalMode = "fallback"
)

type WorkerConfig struct {
	RepositoryRoot     string
	TaskContextPath    string
	RunningImageDigest string
	InputPath          string
	PremarketPath      string
	OutputPath         string
	Phase              agentpaper.Phase
	Mode               ProposalMode
	FallbackReason     string
	Now                func() time.Time
	Log                io.Writer
	// Evaluate and ObserveRegime are the runtime mode's two read-only seams;
	// nil selects the production Strategy and Market Tool adapters.
	Evaluate      runtimeintegration.PaperEvaluationSource
	ObserveRegime func(context.Context, string, string) RegimeShadowObservation
}

type ProposalResult struct {
	Phase       agentpaper.Phase  `json:"phase"`
	Action      agentpaper.Action `json:"action"`
	Mode        ProposalMode      `json:"mode"`
	SHA256      string            `json:"sha256"`
	Simulation  bool              `json:"simulation"`
	LiveEffect  string            `json:"live_effect"`
	IntentCount int               `json:"intent_count,omitempty"`
	NetTarget   int               `json:"net_target,omitempty"`
}

func removeWorkerOutput(path string) error {
	info, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil {
		return err
	}
	if info.Mode()&os.ModeSymlink == 0 {
		if !info.Mode().IsRegular() {
			return fmt.Errorf("worker output is not a regular file")
		}
		if err = os.Chmod(path, 0o600); err != nil {
			return err
		}
	}
	return os.Remove(path)
}

func RunDecisionWorker(ctx context.Context, config WorkerConfig) (ProposalResult, error) {
	if config.Now == nil {
		config.Now = time.Now
	}
	if config.Log == nil {
		config.Log = io.Discard
	}
	if config.RepositoryRoot == "" || config.TaskContextPath == "" || config.RunningImageDigest == "" || config.InputPath == "" || config.OutputPath == "" || config.Phase != agentpaper.PhasePremarket && config.Phase != agentpaper.PhaseIntraday || config.Mode != ProposalModeRuntime && config.Mode != ProposalModeFallback {
		return ProposalResult{}, fmt.Errorf("%w: decision worker configuration", ErrPlanInvalid)
	}
	now := config.Now()
	runtimeContext, contextSHA, err := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil {
		return ProposalResult{}, agentpaper.ErrInvalidDecision
	}
	// Only the daily roster Context decides; the single-strategy Contexts that
	// ran a model worker are retired.
	if !runtimeContext.IsDailySelection() {
		return ProposalResult{}, fmt.Errorf("%w: proposals require the daily roster Context", ErrPlanInvalid)
	}
	if _, err = LoadExecutionProfile(config.RepositoryRoot, runtimeContext); err != nil {
		return ProposalResult{}, err
	}
	snapshot, inputSHA, err := agentpaper.LoadInputSnapshot(config.InputPath)
	if err != nil || snapshot.Phase != config.Phase || agentpaper.ValidateInputSnapshotForContext(config.RepositoryRoot, snapshot, runtimeContext, now) != nil {
		return ProposalResult{}, agentpaper.ErrInvalidDecision
	}
	if snapshot.CashOnlyReason != "" {
		config.Mode = ProposalModeFallback
	}

	if config.Phase == agentpaper.PhaseIntraday {
		if config.PremarketPath == "" {
			return ProposalResult{}, agentpaper.ErrInvalidDecision
		}
		premarket, loadErr := agentpaper.LoadDecision(config.PremarketPath)
		premarketSHA, digestErr := fileSHA256(config.PremarketPath)
		if loadErr != nil || digestErr != nil || premarket.Phase != agentpaper.PhasePremarket || premarket.TradingDate != snapshot.TradingDate || runtimeContext.ValidateDecision(config.RepositoryRoot, contextSHA, premarket, premarket.IssuedAt) != nil || premarketSHA != snapshot.PremarketDecisionSHA256 {
			return ProposalResult{}, agentpaper.ErrInvalidDecision
		}
	}
	return runDailySelectionWorker(ctx, config, snapshot, inputSHA)
}
