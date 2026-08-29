package paperday

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

type ProposalMode string

const (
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
	Now                func() time.Time
	Log                io.Writer
	RunCodex           func(context.Context, CodexRequest) error
}

type CodexRequest struct {
	RepositoryRoot string
	PromptPath     string
	SchemaPath     string
	LastMessage    string
	CodexHome      string
	Log            io.Writer
}

type ProposalResult struct {
	Phase      agentpaper.Phase  `json:"phase"`
	Action     agentpaper.Action `json:"action"`
	Mode       ProposalMode      `json:"mode"`
	SHA256     string            `json:"sha256"`
	Simulation bool              `json:"simulation"`
	LiveEffect string            `json:"live_effect"`
}

func RunDecisionWorker(ctx context.Context, config WorkerConfig) (ProposalResult, error) {
	if config.Now == nil {
		config.Now = time.Now
	}
	if config.Log == nil {
		config.Log = io.Discard
	}
	if config.RepositoryRoot == "" || config.TaskContextPath == "" || config.RunningImageDigest == "" || config.InputPath == "" || config.OutputPath == "" || config.Phase != agentpaper.PhasePremarket && config.Phase != agentpaper.PhaseIntraday || config.Mode != ProposalModeCodex && config.Mode != ProposalModeFallback {
		return ProposalResult{}, fmt.Errorf("%w: decision worker configuration", ErrPlanInvalid)
	}
	now := config.Now()
	runtimeContext, contextSHA, err := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil {
		return ProposalResult{}, agentpaper.ErrInvalidDecision
	}
	plan, _, err := Load(config.RepositoryRoot)
	if runtimeContext.IsTrial() {
		plan, _, err = LoadTrial(config.RepositoryRoot)
	}
	if err != nil {
		return ProposalResult{}, err
	}
	snapshot, inputSHA, err := agentpaper.LoadInputSnapshot(config.InputPath)
	if err != nil || snapshot.Phase != config.Phase || agentpaper.ValidateInputSnapshotForContext(config.RepositoryRoot, snapshot, runtimeContext, now) != nil {
		return ProposalResult{}, agentpaper.ErrInvalidDecision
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
		promptVersion := "agent-paper-" + string(config.Phase) + "-1.2.0.md"
		if runtimeContext.IsTrial() {
			promptVersion = "agent-paper-trial-" + string(config.Phase) + "-1.0.0.md"
		}
		request := CodexRequest{
			RepositoryRoot: config.RepositoryRoot,
			PromptPath:     filepath.Join(config.RepositoryRoot, "workspace", "automation", "prompts", promptVersion),
			SchemaPath:     filepath.Join(config.RepositoryRoot, "workspace", "automation", "schemas", "agent-paper-codex-result-1.0.0.json"),
			LastMessage:    lastMessage,
			CodexHome:      filepath.Join(codexHome, ".codex"),
			Log:            config.Log,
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
	if config.Phase == agentpaper.PhaseIntraday {
		action = agentpaper.ActionFlatten
		automationID = agentpaper.IntradayAutomationID
		rationale = "Official Codex did not return one valid intraday decision before the deadline; flatten."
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
	prompt, err := os.ReadFile(request.PromptPath)
	if err != nil {
		return err
	}
	if err = os.MkdirAll(request.CodexHome, 0o700); err != nil {
		return err
	}
	config := `model_provider = "aws_paper_responses_proxy"

[model_providers.aws_paper_responses_proxy]
name = "AWS Paper Responses Proxy"
base_url = "http://127.0.0.1:8080/v1"
wire_api = "responses"

[shell_environment_policy]
inherit = "core"
exclude = ["OPENAI_API_KEY", "CODEX_HOME", "AWS_.*", "SHIOAJI_.*", "FINMIND_TOKEN"]
set = { PATH = "/opt/venv/bin:/opt/aiql/bin:/usr/local/bin:/usr/bin:/bin" }
`
	if err = os.WriteFile(filepath.Join(request.CodexHome, "config.toml"), []byte(config), 0o600); err != nil {
		return err
	}
	command := exec.CommandContext(ctx, "codex", "--ask-for-approval", "never", "exec", "--ephemeral", "--strict-config", "--skip-git-repo-check", "--model", "gpt-5.6-sol", "--sandbox", "danger-full-access", "--cd", request.RepositoryRoot, "--output-schema", request.SchemaPath, "--output-last-message", request.LastMessage, "--config", `model_reasoning_effort="high"`, "-")
	command.Stdin = bytes.NewReader(prompt)
	command.Stdout, command.Stderr = request.Log, request.Log
	command.Env = append(os.Environ(), "CODEX_HOME="+request.CodexHome)
	return command.Run()
}

func validateCodexLastMessage(path, decisionPath string, phase agentpaper.Phase) error {
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > 64*1024 {
		return agentpaper.ErrInvalidDecision
	}
	var result struct {
		Status      string `json:"status"`
		Phase       string `json:"phase"`
		EnvelopeB64 string `json:"envelope_b64"`
		SHA256      string `json:"sha256"`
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
	envelope, err := base64.StdEncoding.Strict().DecodeString(result.EnvelopeB64)
	if err != nil || len(envelope) == 0 || len(envelope) > 32*1024 {
		return agentpaper.ErrInvalidDecision
	}
	decision, err := os.ReadFile(decisionPath)
	if err != nil || len(decision) == 0 || len(decision) > 32*1024 {
		return agentpaper.ErrInvalidDecision
	}
	digest := sha256.Sum256(decision)
	if hex.EncodeToString(digest[:]) != result.SHA256 {
		return agentpaper.ErrInvalidDecision
	}
	var envelopeValue, decisionValue any
	if json.Unmarshal(envelope, &envelopeValue) != nil || json.Unmarshal(decision, &decisionValue) != nil || !valuesEqual(envelopeValue, decisionValue) {
		return agentpaper.ErrInvalidDecision
	}
	return nil
}

func valuesEqual(left, right any) bool {
	leftJSON, leftErr := json.Marshal(left)
	rightJSON, rightErr := json.Marshal(right)
	return leftErr == nil && rightErr == nil && bytes.Equal(leftJSON, rightJSON)
}
