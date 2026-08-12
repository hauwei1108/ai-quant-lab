package contractprobe_test

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

type envelope struct {
	SchemaVersion string         `json:"schema_version"`
	Tool          string         `json:"tool"`
	Command       string         `json:"command"`
	RunID         string         `json:"run_id"`
	Timestamp     string         `json:"timestamp"`
	Status        string         `json:"status"`
	Data          map[string]any `json:"data"`
	Evidence      []any          `json:"evidence"`
	Warnings      []any          `json:"warnings"`
	Error         any            `json:"error"`
}

func TestContractprobeRejectsInvalidArgumentMatrixWithSingleEnvelope(t *testing.T) {
	cases := [][]string{
		nil,
		{"strategy"},
		{"strategy", "unknown"},
		{"strategy", "list", "--id", "x"},
		{"strategy", "show", "--id", "x"},
		{"strategy", "show", "--id", "x", "--id", "x", "--version", "1.0.0"},
		{"strategy", "show", "--id", "x", "--version", "1.0.0", "--unknown", "v"},
		{"market"},
		{"market", "status"},
		{"market", "status", "--product", "TX", "--product", "TX"},
		{"market", "summary", "--product", "TMF"},
		{"market", "summary", "--product", "TMF", "--session", "day", "--session", "day"},
		{"market", "summary", "--product", "TMF", "--session", "bad"},
	}
	for _, args := range cases {
		t.Run(strings.Join(args, "_"), func(t *testing.T) {
			got, stderr, exitCode := runProbe(t, args...)
			if stderr != "" {
				t.Fatalf("stderr must be empty: %q", stderr)
			}
			if exitCode != 2 {
				t.Fatalf("exit code = %d, want 2", exitCode)
			}
			assertSingleEnvelope(t, got, "error")
		})
	}
}

func TestContractprobeBlackBoxReadOnlyContracts(t *testing.T) {
	root := repositoryRoot(t)
	beforeDiff := trackedDiff(t, root)
	beforeCache := pythonCacheFiles(t, root)
	cases := []struct {
		name  string
		args  []string
		check func(*testing.T, envelope)
	}{
		{
			name: "strategy_list",
			args: []string{"strategy", "list"},
			check: func(t *testing.T, got envelope) {
				if got.Data["operation"] != "strategy_list" {
					t.Fatalf("operation = %#v", got.Data["operation"])
				}
				strategies, ok := got.Data["strategies"].([]any)
				if !ok {
					t.Fatalf("strategies = %#v", got.Data["strategies"])
				}
				if count, ok := got.Data["count"].(float64); !ok || int(count) != len(strategies) {
					t.Fatalf("count = %#v", got.Data["count"])
				}
			},
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			stdout, stderr, exitCode := runProbe(t, tc.args...)
			if stderr != "" || exitCode != 0 {
				t.Fatalf("stderr=%q exit=%d", stderr, exitCode)
			}
			got := assertSingleEnvelope(t, stdout, "ok")
			tc.check(t, got)
		})
	}
	if afterDiff := trackedDiff(t, root); afterDiff != beforeDiff {
		t.Fatalf("tracked worktree changed: before=%q after=%q", beforeDiff, afterDiff)
	}
	if afterCache := pythonCacheFiles(t, root); !sameStrings(beforeCache, afterCache) {
		t.Fatalf("Python cache files changed: before=%v after=%v", beforeCache, afterCache)
	}
}

func TestContractprobeFailsClosedWithoutCurrentStrategyOrMarketData(t *testing.T) {
	for _, tc := range []struct {
		name string
		args []string
	}{
		{"strategy_show", []string{"strategy", "show", "--id", "retired-strategy", "--version", "0.1.0"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			stdout, stderr, exitCode := runProbe(t, tc.args...)
			if stderr != "" || exitCode != 4 {
				t.Fatalf("stderr=%q exit=%d stdout=%s", stderr, exitCode, stdout)
			}
			got := assertSingleEnvelope(t, stdout, "error")
			if got.Error == nil {
				t.Fatalf("missing fail-closed error: %#v", got)
			}
		})
	}
}

func TestContractprobeMarketReadsCurrentDataOrFailsClosedWhenAbsent(t *testing.T) {
	for _, tc := range []struct {
		name string
		args []string
	}{
		{"market_status", []string{"market", "status", "--product", "TMF"}},
		{"market_summary", []string{"market", "summary", "--product", "TMF", "--session", "day"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			stdout, stderr, exitCode := runProbe(t, tc.args...)
			if stderr != "" || (exitCode != 0 && exitCode != 4) {
				t.Fatalf("stderr=%q exit=%d stdout=%s", stderr, exitCode, stdout)
			}
			status := "ok"
			if exitCode == 4 {
				status = "error"
			}
			got := assertSingleEnvelope(t, stdout, status)
			if exitCode == 0 {
				assertTopLevelEvidence(t, got)
			} else if got.Error == nil {
				t.Fatalf("missing fail-closed error: %#v", got)
			}
		})
	}
}

func assertTopLevelEvidence(t *testing.T, got envelope) {
	t.Helper()
	if len(got.Evidence) == 0 {
		t.Fatalf("missing top-level evidence: %#v", got)
	}
	if _, exists := got.Data["evidence"]; exists {
		t.Fatalf("data must not duplicate top-level evidence: %#v", got.Data)
	}
}

func runProbe(t *testing.T, args ...string) (string, string, int) {
	t.Helper()
	root := repositoryRoot(t)
	command := exec.Command(probeBinary(t, root), args...)
	command.Dir = root
	var stdout, stderr bytes.Buffer
	command.Stdout = &stdout
	command.Stderr = &stderr
	err := command.Run()
	if err == nil {
		return stdout.String(), stderr.String(), 0
	}
	var exitError *exec.ExitError
	if errors.As(err, &exitError) {
		return stdout.String(), stderr.String(), exitError.ExitCode()
	}
	t.Fatalf("run contractprobe: %v", err)
	return "", "", 0
}

var (
	probeBuildOnce sync.Once
	probePath      string
	probeBuildErr  error
)

func probeBinary(t *testing.T, root string) string {
	t.Helper()
	probeBuildOnce.Do(func() {
		probePath = filepath.Join(os.TempDir(), "ai-quant-lab-contractprobe-test.exe")
		command := exec.Command("go", "build", "-o", probePath, "./cmd/contractprobe")
		command.Dir = root
		probeBuildErr = command.Run()
	})
	if probeBuildErr != nil {
		t.Fatalf("build contractprobe: %v", probeBuildErr)
	}
	return probePath
}

func assertSingleEnvelope(t *testing.T, stdout string, expectedStatus string) envelope {
	t.Helper()
	got, err := decodeSingleEnvelope(stdout)
	if err != nil {
		t.Fatalf("stdout is not one JSON envelope: %q: %v", stdout, err)
	}
	if got.SchemaVersion != "1" || got.Tool != "contractprobe" || got.Status != expectedStatus || len(got.RunID) != 32 || got.Timestamp == "" {
		t.Fatalf("invalid envelope: %#v", got)
	}
	if _, err := json.Marshal(got.Data); err != nil {
		t.Fatalf("data is not JSON: %v", err)
	}
	parsed, err := time.Parse(time.RFC3339, got.Timestamp)
	if err != nil || parsed.Format("-07:00") != "+08:00" {
		t.Fatalf("timestamp must be RFC3339 Asia/Taipei: %q (%v)", got.Timestamp, err)
	}
	return got
}

func TestDecodeSingleEnvelopeRejectsTrailingJSONAndGarbage(t *testing.T) {
	valid := `{"schema_version":"1","tool":"contractprobe","command":"x","run_id":"00000000000000000000000000000000","timestamp":"2026-08-09T09:00:00+08:00","status":"ok","data":{},"evidence":[],"warnings":[],"error":null}`
	for _, suffix := range []string{"{}", " trailing"} {
		if _, err := decodeSingleEnvelope(valid + suffix); err == nil {
			t.Fatalf("trailing suffix %q accepted", suffix)
		}
	}
}

func decodeSingleEnvelope(stdout string) (envelope, error) {
	decoder := json.NewDecoder(strings.NewReader(stdout))
	decoder.DisallowUnknownFields()
	var got envelope
	if err := decoder.Decode(&got); err != nil {
		return envelope{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return envelope{}, fmt.Errorf("trailing output: %w", err)
	}
	return got, nil
}

func repositoryRoot(t *testing.T) string {
	t.Helper()
	directory, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for {
		if _, err := os.Stat(filepath.Join(directory, "go.mod")); err == nil {
			return directory
		}
		parent := filepath.Dir(directory)
		if parent == directory {
			t.Fatal("repository root not found")
		}
		directory = parent
	}
}

func trackedDiff(t *testing.T, root string) string {
	t.Helper()
	command := exec.Command("git", "diff", "--binary", "HEAD", "--")
	command.Dir = root
	output, err := command.Output()
	if err != nil {
		t.Fatal(err)
	}
	return string(output)
}

func pythonCacheFiles(t *testing.T, root string) []string {
	t.Helper()
	var files []string
	err := filepath.WalkDir(filepath.Join(root, "tools"), func(path string, entry os.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if (entry.IsDir() && entry.Name() == "__pycache__") || strings.HasSuffix(entry.Name(), ".pyc") {
			files = append(files, path)
		}
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	return files
}

func sameStrings(left, right []string) bool {
	if len(left) != len(right) {
		return false
	}
	for index := range left {
		if left[index] != right[index] {
			return false
		}
	}
	return true
}
