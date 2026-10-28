package toolclient_test

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

func TestDecodeRequiresExactlyOneExpectedEnvelopeAndKeepsEmptyArrays(t *testing.T) {
	payload := envelope("strategy", "list", "ok", []any{}, []any{})
	decoded, err := toolclient.Decode([]byte(payload), toolclient.Strategy, "list")
	if err != nil {
		t.Fatalf("Decode() error = %v", err)
	}
	if decoded.Evidence == nil || decoded.Warnings == nil {
		t.Fatalf("空陣列被解成 nil：%#v", decoded)
	}

	for name, invalid := range map[string]string{
		"未知頂層欄位":          payload[:len(payload)-1] + `,"unknown":true}`,
		"trailing JSON":   payload + ` {}`,
		"錯誤工具身分":          envelope("market", "list", "ok", []any{}, []any{}),
		"錯誤命令身分":          envelope("strategy", "show", "ok", []any{}, []any{}),
		"evidence 為 null": envelope("strategy", "list", "ok", nil, []any{}),
		"warnings 為 null": envelope("strategy", "list", "ok", []any{}, nil),
	} {
		t.Run(name, func(t *testing.T) {
			_, err := toolclient.Decode([]byte(invalid), toolclient.Strategy, "list")
			if !errors.Is(err, toolclient.ErrContract) {
				t.Fatalf("Decode() error = %v，應為契約失敗", err)
			}
		})
	}
}

func TestProductionAdapterRunsOnlyFixedReadOnlyScriptsAndPreservesNonZeroEnvelope(t *testing.T) {
	repositoryRoot := fixtureRepository(t, `
import json, os, sys
arguments = sys.argv[1:]
if arguments == ["list"]:
    print(json.dumps({"schema_version":"1","tool":"strategy","command":"list","run_id":"r1","timestamp":"2026-08-09T00:00:00+08:00","status":"ok","data":{"cwd":os.getcwd()},"evidence":[],"warnings":[],"error":None}, separators=(",", ":")))
    raise SystemExit(0)
if arguments == ["show", "--id", "alpha", "--version", "1"]:
    print(json.dumps({"schema_version":"1","tool":"strategy","command":"show","run_id":"r2","timestamp":"2026-08-09T00:00:00+08:00","status":"error","data":{},"evidence":[],"warnings":["limited"],"error":{"code":"not_found"}}, separators=(",", ":")))
    print("受限stderr", file=sys.stderr)
    raise SystemExit(4)
print("unexpected", file=sys.stderr)
raise SystemExit(2)
`)
	runner, err := toolclient.NewProductionAdapter(repositoryRoot)
	if err != nil {
		t.Fatalf("NewProductionAdapter() error = %v", err)
	}

	list, err := runner.Run(context.Background(), toolclient.Strategy, "list")
	if err != nil {
		t.Fatalf("Run(list) error = %v", err)
	}
	if list.ExitCode != 0 {
		t.Fatalf("list exit code = %d", list.ExitCode)
	}
	data, ok := list.Envelope.Data.(map[string]any)
	if !ok || data["cwd"] != repositoryRoot {
		t.Fatalf("腳本未在 Repository root 執行：%#v", list.Envelope.Data)
	}

	show, err := runner.Run(context.Background(), toolclient.Strategy, "show", "--id", "alpha", "--version", "1")
	if err != nil {
		t.Fatalf("Run(show) error = %v", err)
	}
	if show.ExitCode != 4 || show.Envelope.Status != "error" || strings.TrimSpace(show.Stderr) == "" {
		t.Fatalf("非零 envelope 未保留：%#v", show)
	}

	for name, call := range map[string]func() error{
		"不支援工具": func() error {
			_, err := runner.Run(context.Background(), toolclient.Tool("broker"), "list")
			return err
		},
		"不支援策略命令": func() error {
			_, err := runner.Run(context.Background(), toolclient.Strategy, "transition", "--id", "alpha")
			return err
		},
		"禁止可寫 output": func() error {
			_, err := runner.Run(context.Background(), toolclient.Market, "summary", "--product", "TMF", "--output", "x.json")
			return err
		},
		"Market summary 缺少 session": func() error {
			_, err := runner.Run(context.Background(), toolclient.Market, "summary", "--product", "TMF")
			return err
		},
	} {
		t.Run(name, func(t *testing.T) {
			if err := call(); !errors.Is(err, toolclient.ErrConfiguration) {
				t.Fatalf("Run() error = %v，應拒絕固定 mapping 外的請求", err)
			}
		})
	}
}

func TestProductionAdapterFailsClosedForCancellationAndInvalidProcessOutput(t *testing.T) {
	repositoryRoot := fixtureRepository(t, `
import json, sys, time
arguments = sys.argv[1:]
if arguments == ["list"]:
    time.sleep(2)
    print(json.dumps({"schema_version":"1","tool":"strategy","command":"list","run_id":"late","timestamp":"2026-08-09T00:00:00+08:00","status":"ok","data":{},"evidence":[],"warnings":[],"error":None}, separators=(",", ":")))
    raise SystemExit(0)
if arguments == ["data", "status", "--product", "TMF"]:
    print("not json")
    raise SystemExit(4)
raise SystemExit(2)
`)
	runner, err := toolclient.NewProductionAdapter(repositoryRoot)
	if err != nil {
		t.Fatalf("NewProductionAdapter() error = %v", err)
	}

	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	if _, err := runner.Run(ctx, toolclient.Strategy, "list"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("Run() cancellation error = %v", err)
	}
	if _, err := runner.Run(context.Background(), toolclient.Market, "data", "status", "--product", "TMF"); !errors.Is(err, toolclient.ErrContract) {
		t.Fatalf("Run() invalid stdout error = %v", err)
	}
}

func TestProductionAdapterRejectsOversizedOutput(t *testing.T) {
	repositoryRoot := fixtureRepository(t, `
import sys
if sys.argv[1:] == ["summary", "--product", "TMF", "--session", "day"]:
    print("x" * (1024 * 1024 + 1))
    raise SystemExit(0)
raise SystemExit(2)
`)
	runner, err := toolclient.NewProductionAdapter(repositoryRoot)
	if err != nil {
		t.Fatalf("NewProductionAdapter() error = %v", err)
	}
	if _, err := runner.Run(context.Background(), toolclient.Market, "summary", "--product", "TMF", "--session", "day"); !errors.Is(err, toolclient.ErrContract) {
		t.Fatalf("Run() oversized stdout error = %v", err)
	}
}

func TestProductionAdapterForcesUTF8AndRejectsInvalidProcessBytes(t *testing.T) {
	t.Setenv("PYTHONUTF8", "0")
	t.Setenv("PythonIOEncoding", "cp1252")
	repositoryRoot := fixtureRepository(t, `
import json, os, sys
arguments = sys.argv[1:]
if arguments == ["list"]:
    print(json.dumps({"schema_version":"1","tool":"strategy","command":"list","run_id":"utf8","timestamp":"2026-08-09T00:00:00+08:00","status":"ok","data":{"pythonutf8":os.environ.get("PYTHONUTF8"),"pythonioencoding":os.environ.get("PYTHONIOENCODING"),"stdout_encoding":sys.stdout.encoding},"evidence":[],"warnings":[],"error":None}, separators=(",", ":")))
    raise SystemExit(0)
if arguments == ["data", "status", "--product", "TMF"]:
    sys.stdout.buffer.write(b"\xff")
    raise SystemExit(0)
if arguments == ["show", "--id", "alpha", "--version", "1"]:
    sys.stderr.buffer.write(b"\xff")
    print(json.dumps({"schema_version":"1","tool":"strategy","command":"show","run_id":"stderr","timestamp":"2026-08-09T00:00:00+08:00","status":"ok","data":{},"evidence":[],"warnings":[],"error":None}, separators=(",", ":")))
    raise SystemExit(0)
raise SystemExit(2)
`)
	runner, err := toolclient.NewProductionAdapter(repositoryRoot)
	if err != nil {
		t.Fatalf("NewProductionAdapter() error = %v", err)
	}

	result, err := runner.Run(context.Background(), toolclient.Strategy, "list")
	if err != nil {
		t.Fatalf("Run(list) error = %v", err)
	}
	data := result.Envelope.Data.(map[string]any)
	if data["pythonutf8"] != "1" || data["pythonioencoding"] != "utf-8" || !strings.HasPrefix(strings.ToLower(data["stdout_encoding"].(string)), "utf-8") {
		t.Fatalf("Python UTF-8 環境未被固定：%#v", data)
	}
	if _, err := runner.Run(context.Background(), toolclient.Market, "data", "status", "--product", "TMF"); !errors.Is(err, toolclient.ErrContract) {
		t.Fatalf("Run() 無效 stdout error = %v", err)
	}
	if _, err := runner.Run(context.Background(), toolclient.Strategy, "show", "--id", "alpha", "--version", "1"); !errors.Is(err, toolclient.ErrContract) {
		t.Fatalf("Run() 無效 stderr error = %v", err)
	}
}

func TestProductionAdapterPreventsPythonBytecodeInFixtureRepository(t *testing.T) {
	repositoryRoot := fixtureRepository(t, `
import fixture_dependency
import json, sys
if sys.argv[1:] == ["list"]:
    print(json.dumps({"schema_version":"1","tool":"strategy","command":"list","run_id":"readonly","timestamp":"2026-08-09T00:00:00+08:00","status":"ok","data":{"dependency":fixture_dependency.VALUE},"evidence":[],"warnings":[],"error":None}, separators=(",", ":")))
    raise SystemExit(0)
raise SystemExit(2)
`)
	runner, err := toolclient.NewProductionAdapter(repositoryRoot)
	if err != nil {
		t.Fatalf("NewProductionAdapter() error = %v", err)
	}
	if _, err := runner.Run(context.Background(), toolclient.Strategy, "list"); err != nil {
		t.Fatalf("Run() error = %v", err)
	}
	if err := assertNoPythonBytecode(repositoryRoot); err != nil {
		t.Fatal(err)
	}
}

func TestProductionAdapterRunsOnlyFixedResearchDryRunEvaluation(t *testing.T) {
	repositoryRoot := fixtureRepository(t, `
import json, os, sys
arguments = sys.argv[1:]
expected = ["evaluate", "--id", "alpha", "--version", "1", "--data", "TMF", "--config", "workspace/configs/alpha.yaml", "--as-of", "2026-08-09", "--purpose", "research", "--dry-run"]
if arguments == expected:
    if os.path.exists(os.path.join(os.getcwd(), "workspace", "signals")):
        print("signal artifact directory exists", file=sys.stderr)
        raise SystemExit(2)
    print(json.dumps({"schema_version":"1","tool":"strategy","command":"evaluate","run_id":"evaluate-1","timestamp":"2026-08-09T00:00:00+08:00","status":"ok","data":{"purpose":"research","dry_run":True},"evidence":[],"warnings":[],"error":None}, separators=(",", ":")))
    raise SystemExit(0)
print("unexpected arguments: " + repr(arguments), file=sys.stderr)
raise SystemExit(2)
`)
	configPath := filepath.Join(repositoryRoot, "workspace", "configs", "alpha.yaml")
	if err := os.MkdirAll(filepath.Dir(configPath), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(configPath, []byte("frozen: true\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	strategyPath := filepath.Join(repositoryRoot, "strategies", "library", "alpha", "1.yaml")
	if err := os.MkdirAll(filepath.Dir(strategyPath), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(strategyPath, []byte("id: alpha\nversion: '1'\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	runner, err := toolclient.NewProductionAdapter(repositoryRoot)
	if err != nil {
		t.Fatalf("NewProductionAdapter() error = %v", err)
	}
	result, err := runner.Evaluate(context.Background(), toolclient.StrategyEvaluateRequest{
		StrategyID: "alpha", StrategyVersion: "1", Product: "TMF", ConfigPath: "workspace/configs/alpha.yaml", AsOf: "2026-08-09",
	})
	if err != nil {
		t.Fatalf("Evaluate() error = %v", err)
	}
	if result.ExitCode != 0 || result.Envelope.Command != "evaluate" || result.Envelope.Data.(map[string]any)["purpose"] != "research" {
		t.Fatalf("Evaluate() result = %#v", result)
	}

	for name, call := range map[string]func() error{
		"設定路徑離開 repository": func() error {
			_, err := runner.Evaluate(context.Background(), toolclient.StrategyEvaluateRequest{StrategyID: "alpha", StrategyVersion: "1", Product: "TMF", ConfigPath: "../alpha.yaml", AsOf: "2026-08-09"})
			return err
		},
		"設定路徑為絕對路徑": func() error {
			_, err := runner.Evaluate(context.Background(), toolclient.StrategyEvaluateRequest{StrategyID: "alpha", StrategyVersion: "1", Product: "TMF", ConfigPath: configPath, AsOf: "2026-08-09"})
			return err
		},
		"策略定義必須位於 repository": func() error {
			_, err := runner.Evaluate(context.Background(), toolclient.StrategyEvaluateRequest{StrategyID: "missing", StrategyVersion: "1", Product: "TMF", ConfigPath: "workspace/configs/alpha.yaml", AsOf: "2026-08-09"})
			return err
		},
		"拒絕非 research purpose": func() error {
			_, err := runner.Run(context.Background(), toolclient.Strategy, "evaluate", "--id", "alpha", "--version", "1", "--data", "TMF", "--config", "workspace/configs/alpha.yaml", "--as-of", "2026-08-09", "--purpose", "paper", "--dry-run")
			return err
		},
		"拒絕遺漏 dry run": func() error {
			_, err := runner.Run(context.Background(), toolclient.Strategy, "evaluate", "--id", "alpha", "--version", "1", "--data", "TMF", "--config", "workspace/configs/alpha.yaml", "--as-of", "2026-08-09", "--purpose", "research")
			return err
		},
		"拒絕額外參數": func() error {
			_, err := runner.Run(context.Background(), toolclient.Strategy, "evaluate", "--id", "alpha", "--version", "1", "--data", "TMF", "--config", "workspace/configs/alpha.yaml", "--as-of", "2026-08-09", "--purpose", "research", "--dry-run", "--output", "signal.json")
			return err
		},
	} {
		t.Run(name, func(t *testing.T) {
			if err := call(); !errors.Is(err, toolclient.ErrConfiguration) {
				t.Fatalf("受限 evaluate 應拒絕，error = %v", err)
			}
		})
	}
}

func fixtureRepository(t *testing.T, program string) string {
	t.Helper()
	if _, err := os.Stat(pythonExecutable(t)); err != nil {
		t.Skipf("Python 不可用，無法驗證既有 Python CLI 相容 Adapter：%v", err)
	}
	root := t.TempDir()
	for _, tool := range []string{"strategy", "market"} {
		path := filepath.Join(root, "tools", tool, "bin")
		if err := os.MkdirAll(path, 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(path, tool+".py"), []byte(strings.TrimSpace(program)), 0o600); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(path, "fixture_dependency.py"), []byte("VALUE = 'fixture'\n"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

func assertNoPythonBytecode(root string) error {
	return filepath.Walk(root, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		if info.IsDir() && info.Name() == "__pycache__" {
			return fmt.Errorf("fixture repository 產生 __pycache__：%s", path)
		}
		if !info.IsDir() && strings.EqualFold(filepath.Ext(info.Name()), ".pyc") {
			return fmt.Errorf("fixture repository 產生 .pyc：%s", path)
		}
		return nil
	})
}

func pythonExecutable(t *testing.T) string {
	t.Helper()
	path, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	_ = path
	for _, candidate := range []string{"python", "python.exe"} {
		if resolved, err := lookPath(candidate); err == nil {
			return resolved
		}
	}
	t.Skip("找不到 Python")
	return ""
}

func lookPath(name string) (string, error) {
	for _, directory := range filepath.SplitList(os.Getenv("PATH")) {
		candidate := filepath.Join(directory, name)
		if info, err := os.Stat(candidate); err == nil && !info.IsDir() {
			return candidate, nil
		}
	}
	return "", fmt.Errorf("%s 不在 PATH", name)
}

func envelope(tool, command, status string, evidence, warnings []any) string {
	return fmt.Sprintf(`{"schema_version":"1","tool":%q,"command":%q,"run_id":"run","timestamp":"2026-08-09T00:00:00+08:00","status":%q,"data":{},"evidence":%s,"warnings":%s,"error":null}`,
		tool, command, status, array(evidence), array(warnings))
}

func array(values []any) string {
	if values == nil {
		return "null"
	}
	return "[]"
}

func TestProductionAdapterRunsOnlyFixedShadowFillShape(t *testing.T) {
	repositoryRoot := fixtureRepository(t, `
import json, sys
arguments = sys.argv[1:]
expected = ["shadow-fill", "--id", "alpha", "--version", "1", "--signal-artifact", "workspace/signals/2026-10-29/sig-01234567890123456789.json", "--session-evidence", "workspace/data/market/session-evidence/tmf-2026-10-29-rel.json"]
if arguments == expected:
    print(json.dumps({"schema_version":"1","tool":"strategy","command":"shadow-fill","run_id":"shadow-1","timestamp":"2026-10-30T07:45:00+08:00","status":"ok","data":{"strategy_id":"alpha","fill":{"status":"no_entry"}},"evidence":[],"warnings":[],"error":None}, separators=(",", ":")))
    raise SystemExit(0)
print("unexpected arguments: " + repr(arguments), file=sys.stderr)
raise SystemExit(2)
`)
	for _, relative := range []string{"strategies/library/alpha/1.yaml", "workspace/signals/2026-10-29/sig-01234567890123456789.json", "workspace/data/market/session-evidence/tmf-2026-10-29-rel.json", "workspace/configs/outside.json"} {
		path := filepath.Join(repositoryRoot, filepath.FromSlash(relative))
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte("{}\n"), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	runner, err := toolclient.NewProductionAdapter(repositoryRoot)
	if err != nil {
		t.Fatalf("NewProductionAdapter() error = %v", err)
	}
	request := toolclient.StrategyShadowFillRequest{StrategyID: "alpha", StrategyVersion: "1", SignalArtifactPath: "workspace/signals/2026-10-29/sig-01234567890123456789.json", SessionEvidencePath: "workspace/data/market/session-evidence/tmf-2026-10-29-rel.json"}
	result, err := runner.ShadowFill(context.Background(), request)
	if err != nil {
		t.Fatalf("ShadowFill() error = %v", err)
	}
	if result.ExitCode != 0 || result.Envelope.Command != "shadow-fill" {
		t.Fatalf("ShadowFill() result = %#v", result)
	}
	for name, call := range map[string]func() error{
		"Artifact 必須在 workspace/signals": func() error {
			r := request
			r.SignalArtifactPath = "workspace/configs/outside.json"
			_, err := runner.ShadowFill(context.Background(), r)
			return err
		},
		"Session Evidence 必須在受治理目錄": func() error {
			r := request
			r.SessionEvidencePath = "workspace/configs/outside.json"
			_, err := runner.ShadowFill(context.Background(), r)
			return err
		},
		"路徑離開 repository": func() error {
			r := request
			r.SignalArtifactPath = "../signals/x.json"
			_, err := runner.ShadowFill(context.Background(), r)
			return err
		},
		"策略定義必須存在": func() error {
			r := request
			r.StrategyID = "missing"
			_, err := runner.ShadowFill(context.Background(), r)
			return err
		},
		"拒絕額外參數": func() error {
			_, err := runner.Run(context.Background(), toolclient.Strategy, "shadow-fill", "--id", "alpha", "--version", "1", "--signal-artifact", request.SignalArtifactPath, "--session-evidence", request.SessionEvidencePath, "--output", "x.json")
			return err
		},
	} {
		t.Run(name, func(t *testing.T) {
			if err := call(); !errors.Is(err, toolclient.ErrConfiguration) {
				t.Fatalf("受限 shadow-fill 應拒絕，error = %v", err)
			}
		})
	}
}
