package paperday

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
)

type ProposalMode string

const (
	// ProposalModeRuntime lets the Runtime judge the day itself: the
	// deterministic regime plus every frozen roster strategy's own signal.
	// It exists only for the daily roster Context.
	ProposalModeRuntime ProposalMode = "runtime"
	// ProposalModeCodex remains for the single-strategy Trial worker only.
	ProposalModeCodex    ProposalMode = "codex"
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
	RunCodex           func(context.Context, CodexRequest) error
	ObserveUsage       func(ProviderUsage)
	// Evaluate and ObserveRegime are the runtime mode's two read-only seams;
	// nil selects the production Strategy and Market Tool adapters.
	Evaluate      runtimeintegration.PaperEvaluationSource
	ObserveRegime func(context.Context, string, string) RegimeShadowObservation
}

type CodexRequest struct {
	RepositoryRoot string
	PromptPath     string
	SchemaPath     string
	LastMessage    string
	CodexHome      string
	Log            io.Writer
	ObserveUsage   func(ProviderUsage)
	PromptContent  []byte
	Model          string
	Reasoning      string
	ImageDigest    string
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
	if config.RepositoryRoot == "" || config.TaskContextPath == "" || config.RunningImageDigest == "" || config.InputPath == "" || config.OutputPath == "" || config.Phase != agentpaper.PhasePremarket && config.Phase != agentpaper.PhaseIntraday || config.Mode != ProposalModeRuntime && config.Mode != ProposalModeCodex && config.Mode != ProposalModeFallback {
		return ProposalResult{}, fmt.Errorf("%w: decision worker configuration", ErrPlanInvalid)
	}
	now := config.Now()
	runtimeContext, contextSHA, err := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil {
		return ProposalResult{}, agentpaper.ErrInvalidDecision
	}
	profile, err := LoadExecutionProfile(config.RepositoryRoot, runtimeContext)
	if err != nil {
		return ProposalResult{}, err
	}
	plan := profile.Plan()
	snapshot, inputSHA, err := agentpaper.LoadInputSnapshot(config.InputPath)
	if err != nil || snapshot.Phase != config.Phase || agentpaper.ValidateInputSnapshotForContext(config.RepositoryRoot, snapshot, runtimeContext, now) != nil {
		return ProposalResult{}, agentpaper.ErrInvalidDecision
	}
	if runtimeContext.IsDailySelection() && config.Mode == ProposalModeCodex {
		return ProposalResult{}, fmt.Errorf("%w: the daily roster has no AI chooser", ErrPlanInvalid)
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
	if runtimeContext.IsDailySelection() {
		return runDailySelectionWorker(ctx, config, snapshot, inputSHA)
	}
	if config.Mode == ProposalModeRuntime {
		return ProposalResult{}, fmt.Errorf("%w: runtime intents require the daily roster Context", ErrPlanInvalid)
	}
	if err = os.MkdirAll(filepath.Dir(config.OutputPath), 0o700); err != nil {
		return ProposalResult{}, err
	}
	_ = os.Remove(config.OutputPath)
	lastMessage := filepath.Join(filepath.Dir(config.OutputPath), "codex-result.json")
	_ = os.Remove(lastMessage)
	if config.Mode == ProposalModeFallback {
		if err = writeFallbackProposal(config, plan, runtimeContext.MaximumPlannedLossTWD(), snapshot, inputSHA); err != nil {
			return ProposalResult{}, err
		}
	} else {
		if config.RunCodex == nil {
			config.RunCodex = runOfficialCodex
		}
		codexHome, homeErr := os.UserHomeDir()
		if homeErr != nil || codexHome == "" {
			return ProposalResult{}, fmt.Errorf("Codex home is unavailable")
		}
		prompt, promptErr := profile.Prompt(config.Phase)
		if promptErr != nil {
			return ProposalResult{}, promptErr
		}
		request := CodexRequest{
			RepositoryRoot: config.RepositoryRoot,
			PromptPath:     filepath.Join(config.RepositoryRoot, "workspace", "automation", "prompts", prompt.Name),
			SchemaPath:     filepath.Join(config.RepositoryRoot, "workspace", "automation", "schemas", "agent-paper-codex-result-2.0.0.json"),
			LastMessage:    lastMessage,
			CodexHome:      filepath.Join(codexHome, ".codex"),
			Log:            config.Log,
			ObserveUsage:   config.ObserveUsage,
			ImageDigest:    config.RunningImageDigest,
		}
		if err = config.RunCodex(ctx, request); err != nil {
			return ProposalResult{}, err
		}
		if err = validateCodexLastMessage(lastMessage, config.OutputPath, config.Phase); err != nil {
			return ProposalResult{}, err
		}
	}
	decision, err := agentpaper.LoadDecision(config.OutputPath)
	if err != nil || runtimeContext.ValidateDecision(config.RepositoryRoot, contextSHA, decision, config.Now()) != nil || agentpaper.ValidateDecisionInput(snapshot, inputSHA, decision) != nil {
		return ProposalResult{}, agentpaper.ErrInvalidDecision
	}
	raw, err := os.ReadFile(config.OutputPath)
	if err != nil {
		return ProposalResult{}, err
	}
	digest := sha256.Sum256(raw)
	if err = os.Chmod(config.OutputPath, 0o440); err != nil {
		return ProposalResult{}, err
	}
	return ProposalResult{Phase: decision.Phase, Action: decision.Action, Mode: config.Mode, SHA256: hex.EncodeToString(digest[:]), Simulation: true, LiveEffect: "none"}, nil
}

func writeFallbackProposal(config WorkerConfig, plan Plan, maximumPlannedLossTWD float64, snapshot agentpaper.InputSnapshot, inputSHA string) error {
	if maximumPlannedLossTWD <= 0 || maximumPlannedLossTWD > 6000 {
		return agentpaper.ErrInvalidDecision
	}
	now := config.Now().In(Taipei())
	action := agentpaper.ActionCash
	automationID := agentpaper.PremarketAutomationID
	rationale := "Official Codex did not return one valid decision before the deadline; remain cash."
	if snapshot.CashOnlyReason != "" {
		rationale = "Daily input does not permit new risk: " + snapshot.CashOnlyReason + "."
	}
	if config.Phase == agentpaper.PhaseIntraday {
		action = agentpaper.ActionFlatten
		automationID = agentpaper.IntradayAutomationID
		rationale = "Official Codex did not return one valid intraday decision before the deadline; flatten."
		if plan.Phases.IntradayDecision.AdviceOnly {
			rationale = "Intraday AI advice is unavailable; this advisory has no position effect and the Runtime keeps enforcing the frozen strategy."
		}
	}
	decision := agentpaper.Decision{
		SchemaVersion: 2,
		CycleID:       "agent-paper-" + snapshot.TradingDate[0:4] + snapshot.TradingDate[5:7] + snapshot.TradingDate[8:10],
		TradingDate:   snapshot.TradingDate,
		Phase:         config.Phase,
		IssuedAt:      now,
		ExpiresAt:     snapshot.ExpiresAt,
		AutomationID:  automationID,
		Action:        action,
		Rationale:     rationale,
		Origin:        "fallback",
		Limits:        agentpaper.Limits{MaximumContracts: plan.Limits.MaximumTotalContracts, MaximumPlannedLossTWD: maximumPlannedLossTWD},
		Simulation:    true,
		LiveEffect:    "none",
		Binding: agentpaper.InputBinding{
			OperationalReleaseID:    snapshot.OperationalReleaseID,
			TaskContextSHA256:       snapshot.TaskContextSHA256,
			InputSnapshotSHA256:     inputSHA,
			PremarketDecisionSHA256: snapshot.PremarketDecisionSHA256,
		},
	}
	raw, err := json.Marshal(decision)
	if err != nil {
		return err
	}
	file, err := os.OpenFile(config.OutputPath, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o440)
	if err != nil {
		return err
	}
	if _, err = file.Write(append(raw, '\n')); err != nil {
		_ = file.Close()
		return err
	}
	return file.Close()
}

func runOfficialCodex(ctx context.Context, request CodexRequest) error {
	if os.Getenv("CODEX_PROXY_PORT") != "8080" {
		return fmt.Errorf("Codex Responses proxy is unavailable")
	}
	prompt := request.PromptContent
	var err error
	if len(prompt) == 0 {
		prompt, err = os.ReadFile(request.PromptPath)
		if err != nil {
			return err
		}
	}
	if err = os.MkdirAll(request.CodexHome, 0o700); err != nil {
		return err
	}
	config := `model_provider = "aws_paper_responses_proxy"
project_doc_max_bytes = 0

[model_providers.aws_paper_responses_proxy]
name = "AWS Paper Responses Proxy"
base_url = "http://127.0.0.1:8080/v1"
wire_api = "responses"

[shell_environment_policy]
inherit = "core"
exclude = ["OPENAI_API_KEY", "CODEX_HOME", "AWS_*", "SHIOAJI_*", "FINMIND_TOKEN"]
set = { PATH = "/opt/venv/bin:/opt/aiql/bin:/usr/local/bin:/usr/bin:/bin" }
`
	if request.ImageDigest != "" {
		config = strings.Replace(config, `set = { PATH = "/opt/venv/bin:/opt/aiql/bin:/usr/local/bin:/usr/bin:/bin" }`, fmt.Sprintf(`set = { PATH = "/opt/venv/bin:/opt/aiql/bin:/usr/local/bin:/usr/bin:/bin", AIQL_IMAGE_DIGEST = %q }`, request.ImageDigest), 1)
	}
	if err = os.WriteFile(filepath.Join(request.CodexHome, "config.toml"), []byte(config), 0o600); err != nil {
		return err
	}
	model, reasoning := request.Model, request.Reasoning
	if model == "" {
		model = "gpt-5.6-sol"
	}
	if reasoning == "" {
		reasoning = "high"
	}
	command := exec.CommandContext(ctx, "codex", "--ask-for-approval", "never", "exec", "--json", "--ephemeral", "--strict-config", "--skip-git-repo-check", "--model", model, "--sandbox", "danger-full-access", "--cd", request.RepositoryRoot, "--output-schema", request.SchemaPath, "--output-last-message", request.LastMessage, "--config", fmt.Sprintf("model_reasoning_effort=%q", reasoning), "-")
	command.Stdin = bytes.NewReader(prompt)
	usage := &usageWriter{observe: request.ObserveUsage}
	command.Stdout, command.Stderr = io.MultiWriter(request.Log, usage), request.Log
	command.Env = append(os.Environ(), "CODEX_HOME="+request.CodexHome)
	return command.Run()
}

func validateCodexLastMessage(path, decisionPath string, phase agentpaper.Phase) error {
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > 64*1024 {
		return agentpaper.ErrInvalidDecision
	}
	var result struct {
		Status string `json:"status"`
		Phase  string `json:"phase"`
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&result) != nil {
		return agentpaper.ErrInvalidDecision
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) || result.Status != "decision_ready" || result.Phase != string(phase) {
		return agentpaper.ErrInvalidDecision
	}
	decision, err := agentpaper.LoadDecision(decisionPath)
	if err != nil || decision.Phase != phase {
		return agentpaper.ErrInvalidDecision
	}
	return nil
}
