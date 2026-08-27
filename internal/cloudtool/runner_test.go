package cloudtool

import (
	"bytes"
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"runtime"
	"testing"
)

func TestDecodeAcceptsKnownToolWithoutShellParsing(t *testing.T) {
	encoded := base64.RawURLEncoding.EncodeToString([]byte(`{"schema_version":1,"tool":"backtest","arguments":["run","--config","configs/a b.yaml"]}`))
	request, err := Decode(encoded)
	if err != nil {
		t.Fatal(err)
	}
	if request.Tool != "backtest" || request.Arguments[2] != "configs/a b.yaml" {
		t.Fatalf("request=%+v", request)
	}
}

func TestDecodeAcceptsRegisteredDailyPaperEntry(t *testing.T) {
	encoded := base64.RawURLEncoding.EncodeToString([]byte(`{"schema_version":1,"tool":"paper","arguments":["daily","--input","workspace/paper-daily.json","--db","workspace/runtime/paper.sqlite3"]}`))
	request, err := Decode(encoded)
	if err != nil {
		t.Fatal(err)
	}
	if request.Tool != "paper" || request.Arguments[0] != "daily" {
		t.Fatalf("request=%+v", request)
	}
}

func TestDecodeRejectsUnknownToolTrailingJSONAndNUL(t *testing.T) {
	for _, content := range []string{
		`{"schema_version":1,"tool":"shell","arguments":["whoami"]}`,
		`{"schema_version":1,"tool":"market","arguments":["status"]}{}`,
		"{\"schema_version\":1,\"tool\":\"market\",\"arguments\":[\"bad\\u0000arg\"]}",
	} {
		encoded := base64.RawURLEncoding.EncodeToString([]byte(content))
		if _, err := Decode(encoded); err == nil {
			t.Fatalf("accepted request: %s", content)
		}
	}
}

func TestRunRefusesPaperAndLiveEnvironments(t *testing.T) {
	root := fakeRepository(t)
	runner, err := New(root, pythonExecutable())
	if err != nil {
		t.Fatal(err)
	}
	for _, environment := range []string{"paper", "live", "operational"} {
		code, runErr := runner.Run(context.Background(), environment, Request{SchemaVersion: 1, Tool: "market", Arguments: []string{"status"}}, &bytes.Buffer{}, &bytes.Buffer{})
		if code != 1 || runErr != ErrEnvironment {
			t.Fatalf("environment=%s code=%d err=%v", environment, code, runErr)
		}
	}
}

func TestRunRejectsLegacyPaperArgumentsAtRegisteredToolBoundary(t *testing.T) {
	runner, err := New(fakeRepository(t), pythonExecutable())
	if err != nil {
		t.Fatal(err)
	}
	code, err := runner.Run(context.Background(), "development", Request{SchemaVersion: 1, Tool: "paper", Arguments: []string{"run-paper", "--input", "workspace/legacy.json"}}, &bytes.Buffer{}, &bytes.Buffer{})
	if code != 2 || err != ErrRequest {
		t.Fatalf("code=%d err=%v", code, err)
	}
}

func fakeRepository(t *testing.T) string {
	t.Helper()
	root := t.TempDir()
	for _, relative := range toolScripts {
		path := filepath.Join(root, filepath.FromSlash(relative))
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte("import sys\nprint(sys.argv[1:])\n"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	return root
}

func pythonExecutable() string {
	if runtime.GOOS == "windows" {
		return "python"
	}
	return "python3"
}
