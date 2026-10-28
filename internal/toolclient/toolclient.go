// Package toolclient 提供既有 Strategy 與 Market 唯讀 CLI 的受限相容 Adapter。
package toolclient

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/hauwei1108/ai-quant-lab/internal/contract"
)

const (
	// MaxStdoutBytes 防止外部 CLI 非預期輸出耗盡 Runtime 記憶體。
	MaxStdoutBytes int64 = 1 << 20
	// MaxStderrBytes 保留受限診斷訊息而不讓錯誤輸出無界成長。
	MaxStderrBytes int64 = 64 << 10
	// TXRegimeShadowIndicators is the only indicator set exposed to the passive
	// TMF v2 shadow observer.
	TXRegimeShadowIndicators = "sma120,return60,volatility20,volatility20_p30_252,volatility20_p70_252"
)

var (
	// ErrConfiguration 表示呼叫者要求不在凍結相容範圍內的工具或命令。
	ErrConfiguration = errors.New("toolclient 設定無效")
	// ErrContract 表示外部 CLI 沒有回傳唯一且身分一致的 JSON envelope。
	ErrContract = errors.New("toolclient CLI 契約失敗")
	// ErrProcess 表示程序無法安全啟動或無法取得受限輸出。
	ErrProcess = errors.New("toolclient 程序執行失敗")
)

// Tool 是目前可相容的既有 CLI 身分。
type Tool string

const (
	Strategy Tool = "strategy"
	Market   Tool = "market"
)

// Result 保留通過嚴格驗證的外殼、實際退出碼與受限 stderr。
// 非零退出碼搭配有效 envelope 不是 Go 層的錯誤，交由上層依自身領域政策判斷。
type Result struct {
	Envelope contract.Envelope
	ExitCode int
	Stderr   string
}

// Runner 是既有唯讀 CLI 的唯一公開執行 seam。
type Runner interface {
	Run(ctx context.Context, tool Tool, args ...string) (Result, error)
}

// StrategyEvaluateRequest 是固定 research dry-run evaluate 的唯一可變輸入。
// Strategy 身分由 id/version 表示；CLI 會在既有 Repository 內定位其凍結定義。
type StrategyEvaluateRequest struct {
	StrategyID      string
	StrategyVersion string
	Product         string
	ConfigPath      string
	AsOf            string
}

// StrategyEvaluateRunner 是後續 Strategy evaluate adapter 使用的窄 seam。
type StrategyEvaluateRunner interface {
	Evaluate(context.Context, StrategyEvaluateRequest) (Result, error)
}

// StrategyPaperEvaluateRequest is the prospective, read-only Paper signal
// contract.  It is intentionally separate from StrategyEvaluateRequest so a
// daily Paper cycle cannot accidentally fall back to research dry-run.
type StrategyPaperEvaluateRequest struct {
	StrategyID          string
	StrategyVersion     string
	Product             string
	ConfigPath          string
	AsOf                string
	MarketRegimePath    string
	SessionEvidencePath string
}

type StrategyPaperEvaluateRunner interface {
	EvaluatePaper(context.Context, StrategyPaperEvaluateRequest) (Result, error)
}

// StrategyShadowFillRequest is the read-only shadow ledger fill contract: an
// existing purpose=paper Signal Artifact plus the day's operational Session
// Evidence.  The CLI writes nothing and has no order, Risk or Broker authority.
type StrategyShadowFillRequest struct {
	StrategyID          string
	StrategyVersion     string
	SignalArtifactPath  string
	SessionEvidencePath string
}

type StrategyShadowFillRunner interface {
	ShadowFill(context.Context, StrategyShadowFillRequest) (Result, error)
}

// ProductionAdapter 同時提供既有唯讀查詢及固定的 evaluate／shadow-fill 呼叫。
type ProductionAdapter interface {
	Runner
	StrategyEvaluateRunner
	StrategyPaperEvaluateRunner
	StrategyShadowFillRunner
}

type productionAdapter struct {
	repositoryRoot string
	python         string
	scripts        map[Tool]string
}

// NewProductionAdapter 建立只允許固定 Strategy／Market Python 腳本的無 shell Adapter。
// Repository root、Python executable 與兩個腳本都在建立時驗證，後續不得由呼叫者替換。
func NewProductionAdapter(repositoryRoot string) (ProductionAdapter, error) {
	root, err := canonicalDirectory(repositoryRoot)
	if err != nil {
		return nil, fmt.Errorf("%w: Repository root 無法驗證", ErrConfiguration)
	}
	python, err := canonicalPython()
	if err != nil {
		return nil, err
	}
	scripts := make(map[Tool]string, 2)
	for tool, parts := range map[Tool][]string{
		Strategy: {"tools", "strategy", "bin", "strategy.py"},
		Market:   {"tools", "market", "bin", "market.py"},
	} {
		script, scriptErr := canonicalScript(root, parts...)
		if scriptErr != nil {
			return nil, scriptErr
		}
		scripts[tool] = script
	}
	return &productionAdapter{repositoryRoot: root, python: python, scripts: scripts}, nil
}

// Run 只執行凍結的唯讀命令，並嚴格驗證其 stdout envelope。
func (adapter *productionAdapter) Run(ctx context.Context, tool Tool, args ...string) (Result, error) {
	if ctx == nil {
		return Result{}, fmt.Errorf("%w: context 不可為 nil", ErrConfiguration)
	}
	command, err := permittedCommand(tool, args)
	if err != nil {
		return Result{}, err
	}
	script, exists := adapter.scripts[tool]
	if !exists {
		return Result{}, fmt.Errorf("%w: 不支援的工具", ErrConfiguration)
	}
	if command == "evaluate" {
		if _, err := adapter.validateEvaluateArgs(args); err != nil {
			return Result{}, err
		}
	}
	if command == "shadow-fill" {
		if err := adapter.validateShadowFillArgs(args); err != nil {
			return Result{}, err
		}
	}

	runContext, cancel := context.WithCancel(ctx)
	defer cancel()
	process := fixedUTF8Process(runContext, adapter.python, script, args)
	process.Dir = adapter.repositoryRoot
	stdout, err := process.StdoutPipe()
	if err != nil {
		return Result{}, fmt.Errorf("%w: 無法建立 stdout pipe", ErrProcess)
	}
	stderr, err := process.StderrPipe()
	if err != nil {
		return Result{}, fmt.Errorf("%w: 無法建立 stderr pipe", ErrProcess)
	}
	if err := process.Start(); err != nil {
		return Result{}, fmt.Errorf("%w: 無法啟動固定 CLI", ErrProcess)
	}

	stdoutResult := make(chan boundedOutput, 1)
	stderrResult := make(chan boundedOutput, 1)
	go readBounded(stdout, MaxStdoutBytes, cancel, stdoutResult)
	go readBounded(stderr, MaxStderrBytes, cancel, stderrResult)
	output := <-stdoutResult
	diagnostics := <-stderrResult
	// Wait closes StdoutPipe/StderrPipe. Both readers must reach EOF first,
	// otherwise a fast CLI can lose valid output to a closed-pipe race.
	waitErr := process.Wait()
	if output.tooLarge || diagnostics.tooLarge {
		return Result{}, fmt.Errorf("%w: stdout 或 stderr 超過上限", ErrContract)
	}
	if output.err != nil || diagnostics.err != nil {
		return Result{}, fmt.Errorf("%w: 無法讀取 CLI 輸出", ErrProcess)
	}
	if !utf8.Valid(output.data) || !utf8.Valid(diagnostics.data) {
		return Result{}, fmt.Errorf("%w: stdout 或 stderr 不是有效 UTF-8", ErrContract)
	}
	if ctx.Err() != nil {
		return Result{}, ctx.Err()
	}
	if waitErr != nil {
		var exitError *exec.ExitError
		if !errors.As(waitErr, &exitError) {
			return Result{}, fmt.Errorf("%w: 固定 CLI 未正常結束", ErrProcess)
		}
	}

	envelope, err := Decode(output.data, tool, command)
	if err != nil {
		return Result{}, err
	}
	return Result{
		Envelope: envelope,
		ExitCode: process.ProcessState.ExitCode(),
		Stderr:   string(diagnostics.data),
	}, nil
}

// Evaluate 只允許既有 Strategy CLI 的 research dry-run evaluate 形狀。
// 呼叫者不能選擇 purpose、寫入 artifact 或附加任意命令列參數。
func (adapter *productionAdapter) Evaluate(ctx context.Context, request StrategyEvaluateRequest) (Result, error) {
	configPath, err := adapter.repositoryRelativeFile(request.ConfigPath)
	if err != nil {
		return Result{}, err
	}
	args := []string{
		"evaluate", "--id", request.StrategyID,
		"--version", request.StrategyVersion,
		"--data", request.Product,
		"--config", configPath,
		"--as-of", request.AsOf,
		"--purpose", "research",
		"--dry-run",
	}
	return adapter.Run(ctx, Strategy, args...)
}

// EvaluatePaper uses purpose=paper, prospective as-of and same-day Regime.
// It does not pass --dry-run: the Strategy Tool must produce a verifiable
// Paper signal artifact/evidence, while it still has no Portfolio, Risk, or
// Broker authority.
func (adapter *productionAdapter) EvaluatePaper(ctx context.Context, request StrategyPaperEvaluateRequest) (Result, error) {
	configPath, err := adapter.repositoryRelativeFile(request.ConfigPath)
	if err != nil {
		return Result{}, err
	}
	regimePath, err := adapter.repositoryRelativeFile(request.MarketRegimePath)
	if err != nil {
		return Result{}, err
	}
	args := []string{
		"evaluate", "--id", request.StrategyID,
		"--version", request.StrategyVersion,
		"--data", request.Product,
		"--config", configPath,
		"--as-of", request.AsOf,
		"--purpose", "paper",
		"--market-regime", regimePath,
	}
	if strings.TrimSpace(request.SessionEvidencePath) != "" {
		sessionPath, pathErr := adapter.repositoryRelativeFile(request.SessionEvidencePath)
		if pathErr != nil {
			return Result{}, pathErr
		}
		args = append(args, "--session-evidence", sessionPath)
	}
	return adapter.Run(ctx, Strategy, args...)
}

// ShadowFill runs the fixed shadow-fill shape: one registered strategy, one
// existing Signal Artifact and one Session Evidence file, both repository
// relative.  The caller cannot add arguments, choose a purpose or write output.
func (adapter *productionAdapter) ShadowFill(ctx context.Context, request StrategyShadowFillRequest) (Result, error) {
	artifactPath, err := adapter.repositoryRelativeFile(request.SignalArtifactPath)
	if err != nil {
		return Result{}, err
	}
	evidencePath, err := adapter.repositoryRelativeFile(request.SessionEvidencePath)
	if err != nil {
		return Result{}, err
	}
	return adapter.Run(ctx, Strategy, "shadow-fill", "--id", request.StrategyID, "--version", request.StrategyVersion, "--signal-artifact", artifactPath, "--session-evidence", evidencePath)
}

// fixedUTF8Process 建立固定 Python `-B` 腳本的無 shell 程序，並覆寫大小寫不分的
// Python UTF-8 環境鍵，讓既有 CLI 維持固定 UTF-8 JSON／stderr 契約。
func fixedUTF8Process(ctx context.Context, python, script string, args []string) *exec.Cmd {
	process := exec.CommandContext(ctx, python, append([]string{"-B", script}, args...)...)
	process.Env = fixedUTF8Environment(os.Environ())
	return process
}

func fixedUTF8Environment(environment []string) []string {
	filtered := make([]string, 0, len(environment)+2)
	for _, entry := range environment {
		key, _, hasValue := strings.Cut(entry, "=")
		if hasValue && (strings.EqualFold(key, "PYTHONUTF8") || strings.EqualFold(key, "PYTHONIOENCODING")) {
			continue
		}
		filtered = append(filtered, entry)
	}
	return append(filtered, "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8")
}

// Decode 只接受單一 schema_version=1 的 JSON envelope，且要求工具與命令身分完全相符。
func Decode(data []byte, expectedTool Tool, expectedCommand string) (contract.Envelope, error) {
	if !isPermittedIdentity(expectedTool, expectedCommand) {
		return contract.Envelope{}, fmt.Errorf("%w: 預期工具或命令不在相容範圍", ErrConfiguration)
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	decoder.UseNumber()
	var raw rawEnvelope
	if err := decoder.Decode(&raw); err != nil {
		return contract.Envelope{}, fmt.Errorf("%w: stdout 不是嚴格 JSON envelope", ErrContract)
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return contract.Envelope{}, fmt.Errorf("%w: stdout 含有 trailing JSON", ErrContract)
	}
	if err := raw.validate(expectedTool, expectedCommand); err != nil {
		return contract.Envelope{}, err
	}
	dataValue, err := decodeValue(raw.Data)
	if err != nil {
		return contract.Envelope{}, err
	}
	errorValue, err := decodeValue(raw.Error)
	if err != nil {
		return contract.Envelope{}, err
	}
	return contract.Envelope{
		SchemaVersion: *raw.SchemaVersion,
		Tool:          *raw.Tool,
		ToolVersion:   raw.ToolVersion,
		Command:       *raw.Command,
		RunID:         *raw.RunID,
		Timestamp:     *raw.Timestamp,
		Status:        *raw.Status,
		Data:          dataValue,
		Evidence:      *raw.Evidence,
		Warnings:      *raw.Warnings,
		Error:         errorValue,
	}, nil
}

type rawEnvelope struct {
	SchemaVersion *string           `json:"schema_version"`
	Tool          *string           `json:"tool"`
	ToolVersion   *string           `json:"tool_version,omitempty"`
	Command       *string           `json:"command"`
	RunID         *string           `json:"run_id"`
	Timestamp     *string           `json:"timestamp"`
	Status        *string           `json:"status"`
	Data          json.RawMessage   `json:"data"`
	Evidence      *[]map[string]any `json:"evidence"`
	Warnings      *[]any            `json:"warnings"`
	Error         json.RawMessage   `json:"error"`
}

func (raw rawEnvelope) validate(expectedTool Tool, expectedCommand string) error {
	if raw.SchemaVersion == nil || raw.Tool == nil || raw.Command == nil || raw.RunID == nil || raw.Timestamp == nil || raw.Status == nil || len(raw.Data) == 0 || raw.Evidence == nil || raw.Warnings == nil || len(raw.Error) == 0 {
		return fmt.Errorf("%w: envelope 缺少必要欄位", ErrContract)
	}
	if *raw.SchemaVersion != "1" || *raw.Tool != string(expectedTool) || *raw.Command != expectedCommand {
		return fmt.Errorf("%w: envelope 工具、命令或版本身分不符", ErrContract)
	}
	return nil
}

func decodeValue(raw json.RawMessage) (any, error) {
	var value any
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	if err := decoder.Decode(&value); err != nil {
		return nil, fmt.Errorf("%w: envelope 值無法解析", ErrContract)
	}
	return value, nil
}

type boundedOutput struct {
	data     []byte
	tooLarge bool
	err      error
}

func readBounded(reader io.Reader, maximum int64, cancel context.CancelFunc, result chan<- boundedOutput) {
	data, err := io.ReadAll(io.LimitReader(reader, maximum+1))
	if err != nil {
		result <- boundedOutput{err: err}
		return
	}
	if int64(len(data)) > maximum {
		cancel()
		result <- boundedOutput{tooLarge: true}
		return
	}
	result <- boundedOutput{data: data}
}

func canonicalDirectory(path string) (string, error) {
	if strings.TrimSpace(path) == "" {
		return "", errors.New("空路徑")
	}
	abs, err := filepath.Abs(path)
	if err != nil {
		return "", err
	}
	resolved, err := filepath.EvalSymlinks(abs)
	if err != nil {
		return "", err
	}
	info, err := os.Stat(resolved)
	if err != nil || !info.IsDir() {
		return "", errors.New("不是目錄")
	}
	return resolved, nil
}

func canonicalPython() (string, error) {
	python, err := exec.LookPath("python")
	if err != nil {
		return "", fmt.Errorf("%w: 找不到 python executable", ErrConfiguration)
	}
	abs, err := filepath.Abs(python)
	if err != nil {
		return "", fmt.Errorf("%w: Python executable 路徑無效", ErrConfiguration)
	}
	resolved, err := filepath.EvalSymlinks(abs)
	if err != nil {
		return "", fmt.Errorf("%w: Python executable 無法解析", ErrConfiguration)
	}
	info, err := os.Stat(resolved)
	if err != nil || info.IsDir() || !info.Mode().IsRegular() {
		return "", fmt.Errorf("%w: Python executable 不可驗證", ErrConfiguration)
	}
	// Validate the underlying executable but invoke its original absolute path.
	// Python locates pyvenv.cfg relative to that path; resolving the symlink
	// before exec silently bypasses the Runtime's /opt/venv dependencies.
	return abs, nil
}

func canonicalScript(root string, parts ...string) (string, error) {
	candidate := filepath.Join(append([]string{root}, parts...)...)
	resolved, err := filepath.EvalSymlinks(candidate)
	if err != nil {
		return "", fmt.Errorf("%w: 固定腳本無法解析", ErrConfiguration)
	}
	relative, err := filepath.Rel(root, resolved)
	if err != nil || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) || filepath.IsAbs(relative) {
		return "", fmt.Errorf("%w: 固定腳本離開 Repository root", ErrConfiguration)
	}
	info, err := os.Stat(resolved)
	if err != nil || info.IsDir() || !info.Mode().IsRegular() {
		return "", fmt.Errorf("%w: 固定腳本不可驗證", ErrConfiguration)
	}
	return resolved, nil
}

func permittedCommand(tool Tool, args []string) (string, error) {
	switch tool {
	case Strategy:
		if len(args) == 1 && args[0] == "list" {
			return "list", nil
		}
		if matchesOptions(args, "show", []string{"--id", "--version"}, nil) {
			return "show", nil
		}
		if matchesStrategyPaperEvaluate(args) || matchesStrategyEvaluate(args) {
			return "evaluate", nil
		}
		if matchesStrategyShadowFill(args) {
			return "shadow-fill", nil
		}
	case Market:
		if matchesOptions(args, "data", []string{"--product"}, map[string][]string{"--product": {"TX", "TMF"}}) {
			return "data status", nil
		}
		if matchesOptions(args, "summary", []string{"--product", "--session"}, map[string][]string{"--product": {"TX", "TMF"}, "--session": {"day", "night", "all"}}) {
			return "summary", nil
		}
		if matchesOptions(args, "indicators", []string{"--product", "--indicators"}, map[string][]string{
			"--product":    {"TX"},
			"--indicators": {TXRegimeShadowIndicators},
		}) {
			return "indicators", nil
		}
	}
	return "", fmt.Errorf("%w: 僅允許固定的 Strategy／Market 唯讀引數與 research dry-run evaluate", ErrConfiguration)
}

func isPermittedIdentity(tool Tool, command string) bool {
	switch tool {
	case Strategy:
		return command == "list" || command == "show" || command == "evaluate" || command == "shadow-fill"
	case Market:
		return command == "data status" || command == "summary" || command == "indicators"
	default:
		return false
	}
}

func matchesStrategyEvaluate(args []string) bool {
	if len(args) != 14 || args[0] != "evaluate" || args[1] != "--id" || args[3] != "--version" || args[5] != "--data" || args[7] != "--config" || args[9] != "--as-of" || args[11] != "--purpose" || args[12] != "research" || args[13] != "--dry-run" {
		return false
	}
	if !safeIdentityPart(args[2]) || !safeIdentityPart(args[4]) || !contains([]string{"TX", "TMF"}, args[6]) {
		return false
	}
	if strings.TrimSpace(args[8]) == "" || strings.ContainsRune(args[8], '\x00') || strings.TrimSpace(args[10]) != args[10] {
		return false
	}
	_, err := time.Parse("2006-01-02", args[10])
	return err == nil
}

func matchesStrategyPaperEvaluate(args []string) bool {
	if len(args) != 15 && len(args) != 17 {
		return false
	}
	if args[0] != "evaluate" || args[1] != "--id" || args[3] != "--version" || args[5] != "--data" || args[7] != "--config" || args[9] != "--as-of" || args[11] != "--purpose" || args[12] != "paper" || args[13] != "--market-regime" {
		return false
	}
	if !safeIdentityPart(args[2]) || !safeIdentityPart(args[4]) || !contains([]string{"TX", "TMF"}, args[6]) || strings.TrimSpace(args[8]) == "" || strings.ContainsRune(args[8], '\x00') || strings.TrimSpace(args[10]) != args[10] {
		return false
	}
	if _, err := time.Parse("2006-01-02", args[10]); err != nil || strings.TrimSpace(args[14]) == "" || strings.ContainsRune(args[14], '\x00') {
		return false
	}
	if len(args) == 17 && (args[15] != "--session-evidence" || strings.TrimSpace(args[16]) == "") {
		return false
	}
	return len(args) == 15 || (args[15] == "--session-evidence" && len(args) == 17)
}

func matchesStrategyShadowFill(args []string) bool {
	if len(args) != 9 || args[0] != "shadow-fill" || args[1] != "--id" || args[3] != "--version" || args[5] != "--signal-artifact" || args[7] != "--session-evidence" {
		return false
	}
	if !safeIdentityPart(args[2]) || !safeIdentityPart(args[4]) {
		return false
	}
	for _, path := range []string{args[6], args[8]} {
		if strings.TrimSpace(path) == "" || strings.TrimSpace(path) != path || strings.ContainsRune(path, '\x00') {
			return false
		}
	}
	return true
}

func safeIdentityPart(value string) bool {
	return strings.TrimSpace(value) == value && value != "" && value != "." && value != ".." && !strings.ContainsAny(value, `/\\`) && !strings.ContainsRune(value, '\x00')
}

func (adapter *productionAdapter) validateEvaluateArgs(args []string) (string, error) {
	if !matchesStrategyEvaluate(args) && !matchesStrategyPaperEvaluate(args) {
		return "", fmt.Errorf("%w: evaluate 必須是固定 research 或 Paper 契約", ErrConfiguration)
	}
	strategyPath := filepath.ToSlash(filepath.Join("strategies", "library", args[2], args[4]+".yaml"))
	if _, err := adapter.repositoryRelativeFile(strategyPath); err != nil {
		return "", fmt.Errorf("%w: strategy 定義不可驗證", ErrConfiguration)
	}
	return adapter.repositoryRelativeFile(args[8])
}

func (adapter *productionAdapter) validateShadowFillArgs(args []string) error {
	if !matchesStrategyShadowFill(args) {
		return fmt.Errorf("%w: shadow-fill 必須是固定的影子成交契約", ErrConfiguration)
	}
	strategyPath := filepath.ToSlash(filepath.Join("strategies", "library", args[2], args[4]+".yaml"))
	if _, err := adapter.repositoryRelativeFile(strategyPath); err != nil {
		return fmt.Errorf("%w: strategy 定義不可驗證", ErrConfiguration)
	}
	if !strings.HasPrefix(filepath.ToSlash(filepath.Clean(args[6])), "workspace/signals/") || !strings.HasPrefix(filepath.ToSlash(filepath.Clean(args[8])), "workspace/data/market/session-evidence/") {
		return fmt.Errorf("%w: shadow-fill 只接受 workspace/signals 與 session-evidence 內的檔案", ErrConfiguration)
	}
	for _, path := range []string{args[6], args[8]} {
		if _, err := adapter.repositoryRelativeFile(path); err != nil {
			return err
		}
	}
	return nil
}

func (adapter *productionAdapter) repositoryRelativeFile(value string) (string, error) {
	if strings.TrimSpace(value) == "" || strings.TrimSpace(value) != value || strings.ContainsRune(value, '\x00') || filepath.IsAbs(value) || filepath.VolumeName(value) != "" {
		return "", fmt.Errorf("%w: config 必須是安全的 repository-relative path", ErrConfiguration)
	}
	cleaned := filepath.Clean(value)
	if cleaned == "." || cleaned == ".." || strings.HasPrefix(cleaned, ".."+string(filepath.Separator)) {
		return "", fmt.Errorf("%w: config 必須留在 Repository root", ErrConfiguration)
	}
	candidate := filepath.Join(adapter.repositoryRoot, cleaned)
	resolved, err := filepath.EvalSymlinks(candidate)
	if err != nil {
		return "", fmt.Errorf("%w: config 無法解析", ErrConfiguration)
	}
	relative, err := filepath.Rel(adapter.repositoryRoot, resolved)
	if err != nil || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) || filepath.IsAbs(relative) {
		return "", fmt.Errorf("%w: config 離開 Repository root", ErrConfiguration)
	}
	info, err := os.Stat(resolved)
	if err != nil || info.IsDir() || !info.Mode().IsRegular() {
		return "", fmt.Errorf("%w: config 不可驗證", ErrConfiguration)
	}
	return filepath.ToSlash(cleaned), nil
}

func matchesOptions(args []string, command string, required []string, values map[string][]string) bool {
	if len(args) < 1 || args[0] != command {
		return false
	}
	index := 1
	if command == "data" {
		if len(args) < 2 || args[1] != "status" {
			return false
		}
		index = 2
	}
	seen := make(map[string]string, len(required))
	for index < len(args) {
		if index+1 >= len(args) || strings.HasPrefix(args[index+1], "--") {
			return false
		}
		flag, value := args[index], args[index+1]
		if _, allowed := optionSet(required)[flag]; !allowed || strings.TrimSpace(value) == "" || strings.ContainsRune(value, '\x00') {
			return false
		}
		if _, duplicate := seen[flag]; duplicate {
			return false
		}
		if allowedValues, restricted := values[flag]; restricted && !contains(allowedValues, value) {
			return false
		}
		seen[flag] = value
		index += 2
	}
	for _, flag := range required {
		if _, present := seen[flag]; !present {
			return false
		}
	}
	return true
}

func optionSet(options []string) map[string]struct{} {
	set := make(map[string]struct{}, len(options))
	for _, option := range options {
		set[option] = struct{}{}
	}
	return set
}

func contains(values []string, expected string) bool {
	for _, value := range values {
		if value == expected {
			return true
		}
	}
	return false
}
