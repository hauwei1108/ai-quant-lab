// Package cloudtool is the development-only container execution seam for the
// deterministic Python Tools and the registered read-only daily Paper entry.
// It never invokes a shell and cannot run in the operational container.
package cloudtool

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/paperentry"
)

const MaxRequestBytes = 64 << 10

var ErrRequest = errors.New("cloud tool request is invalid")
var ErrEnvironment = errors.New("cloud tools may run only in development")

type Request struct {
	SchemaVersion int      `json:"schema_version"`
	Tool          string   `json:"tool"`
	Arguments     []string `json:"arguments"`
}

type Runner struct {
	root    string
	python  string
	scripts map[string]string
}

func New(repositoryRoot, python string) (*Runner, error) {
	root, err := filepath.Abs(repositoryRoot)
	if err != nil {
		return nil, fmt.Errorf("%w: repository root", ErrRequest)
	}
	root, err = filepath.EvalSymlinks(root)
	if err != nil {
		return nil, fmt.Errorf("%w: repository root", ErrRequest)
	}
	info, err := os.Stat(root)
	if err != nil || !info.IsDir() {
		return nil, fmt.Errorf("%w: repository root", ErrRequest)
	}
	pythonPath, err := exec.LookPath(python)
	if err != nil {
		return nil, fmt.Errorf("%w: python executable", ErrRequest)
	}
	scripts := make(map[string]string, len(toolScripts))
	for tool, relative := range toolScripts {
		path := filepath.Join(root, filepath.FromSlash(relative))
		resolved, resolveErr := filepath.EvalSymlinks(path)
		if resolveErr != nil {
			return nil, fmt.Errorf("%w: %s tool", ErrRequest, tool)
		}
		relativeToRoot, relErr := filepath.Rel(root, resolved)
		if relErr != nil || relativeToRoot == ".." || strings.HasPrefix(relativeToRoot, ".."+string(filepath.Separator)) {
			return nil, fmt.Errorf("%w: %s tool leaves repository", ErrRequest, tool)
		}
		scripts[tool] = resolved
	}
	return &Runner{root: root, python: pythonPath, scripts: scripts}, nil
}

var toolScripts = map[string]string{
	"market":    "tools/market/bin/market.py",
	"strategy":  "tools/strategy/bin/strategy.py",
	"backtest":  "tools/backtest/bin/backtest.py",
	"portfolio": "tools/portfolio/bin/portfolio.py",
	"risk":      "tools/risk/bin/risk.py",
	"broker":    "tools/broker/bin/broker.py",
	"report":    "tools/report/bin/report.py",
	"memory":    "tools/memory/bin/memory.py",
	"ops":       "tools/ops/bin/ops.py",
}

var registeredTools = map[string]struct{}{
	"market": {}, "strategy": {}, "backtest": {}, "portfolio": {}, "risk": {}, "broker": {}, "report": {}, "memory": {}, "ops": {}, "paper": {},
}

func Decode(encoded string) (Request, error) {
	if encoded == "" || len(encoded) > base64.RawURLEncoding.EncodedLen(MaxRequestBytes) {
		return Request{}, ErrRequest
	}
	content, err := base64.RawURLEncoding.DecodeString(encoded)
	if err != nil || len(content) > MaxRequestBytes {
		return Request{}, ErrRequest
	}
	decoder := json.NewDecoder(strings.NewReader(string(content)))
	decoder.DisallowUnknownFields()
	var request Request
	if err = decoder.Decode(&request); err != nil {
		return Request{}, ErrRequest
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Request{}, ErrRequest
	}
	if request.SchemaVersion != 1 {
		return Request{}, ErrRequest
	}
	if _, exists := registeredTools[request.Tool]; !exists {
		return Request{}, ErrRequest
	}
	if len(request.Arguments) == 0 || len(request.Arguments) > 64 {
		return Request{}, ErrRequest
	}
	for _, argument := range request.Arguments {
		if len(argument) > 4096 || strings.ContainsRune(argument, '\x00') {
			return Request{}, ErrRequest
		}
	}
	return request, nil
}

func (r *Runner) Run(ctx context.Context, environment string, request Request, stdout, stderr io.Writer) (int, error) {
	if environment != "development" {
		return 1, ErrEnvironment
	}
	if request.Tool == "paper" {
		inputPath, dbPath, ok := paperArguments(request.Arguments)
		if !ok || request.SchemaVersion != 1 {
			return 2, ErrRequest
		}
		return paperentry.RunFile(ctx, r.root, dbPath, inputPath, stdout, stderr), nil
	}
	script, exists := r.scripts[request.Tool]
	if !exists || request.SchemaVersion != 1 {
		return 2, ErrRequest
	}
	command := exec.CommandContext(ctx, r.python, append([]string{"-B", script}, request.Arguments...)...)
	command.Dir = r.root
	command.Env = fixedUTF8Environment(os.Environ())
	command.Stdout = stdout
	command.Stderr = stderr
	err := command.Run()
	if err == nil {
		return 0, nil
	}
	var exitError *exec.ExitError
	if errors.As(err, &exitError) {
		return exitError.ExitCode(), nil
	}
	if ctx.Err() != nil {
		return 1, ctx.Err()
	}
	return 1, fmt.Errorf("run deterministic tool: %w", err)
}

func paperArguments(arguments []string) (string, string, bool) {
	if len(arguments) == 5 && arguments[0] == "daily" && arguments[1] == "--input" && arguments[2] != "" && arguments[3] == "--db" && arguments[4] != "" {
		return arguments[2], arguments[4], true
	}
	if len(arguments) == 3 && arguments[0] == "daily" && arguments[1] == "--input" && arguments[2] != "" {
		return arguments[2], "workspace/runtime/ai-quant-lab.sqlite3", true
	}
	return "", "", false
}

func fixedUTF8Environment(environment []string) []string {
	filtered := make([]string, 0, len(environment)+2)
	for _, entry := range environment {
		key, _, found := strings.Cut(entry, "=")
		if found && (strings.EqualFold(key, "PYTHONUTF8") || strings.EqualFold(key, "PYTHONIOENCODING")) {
			continue
		}
		filtered = append(filtered, entry)
	}
	return append(filtered, "PYTHONUTF8=1", "PYTHONIOENCODING=utf-8")
}
