package contract_test

import (
	"bytes"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/cli"
	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/evidence"
	"github.com/hauwei1108/ai-quant-lab/internal/provenance"
)

func TestEnvelopeKeepsTheExistingJSONContract(t *testing.T) {
	envelope := contract.NewEnvelope(contract.EnvelopeInput{
		Tool:      "report",
		Command:   "audit",
		Timestamp: "2026-08-08T00:00:00+08:00",
		RunID:     "run-1",
		Status:    "error",
		Data:      map[string]any{},
		Evidence:  []map[string]any{},
		Warnings:  []any{},
		Error:     map[string]any{"code": "missing_command"},
	})

	encoded, err := cli.EncodeJSON(envelope)
	if err != nil {
		t.Fatalf("EncodeJSON() error = %v", err)
	}
	var payload map[string]any
	if err := json.Unmarshal(encoded, &payload); err != nil {
		t.Fatalf("JSON is invalid: %v", err)
	}
	if payload["schema_version"] != "1" || payload["tool"] != "report" || payload["status"] != "error" {
		t.Fatalf("envelope identity changed: %#v", payload)
	}
	for _, key := range []string{"command", "run_id", "timestamp", "data", "evidence", "warnings", "error"} {
		if _, ok := payload[key]; !ok {
			t.Fatalf("missing contract field %q", key)
		}
	}
	if _, ok := payload["tool_version"]; ok {
		t.Fatal("ToolVersion 為 nil 時必須省略")
	}
}

func TestEnvelopeKeepsExplicitEmptyToolVersion(t *testing.T) {
	emptyVersion := ""
	envelope := contract.NewEnvelope(contract.EnvelopeInput{
		Tool:        "report",
		Command:     "audit",
		Timestamp:   "2026-08-08T00:00:00+08:00",
		RunID:       "run-2",
		Status:      "ok",
		Data:        map[string]any{},
		Evidence:    []map[string]any{},
		Warnings:    []any{},
		Error:       nil,
		ToolVersion: &emptyVersion,
	})
	encoded, err := cli.EncodeJSON(envelope)
	if err != nil {
		t.Fatalf("EncodeJSON() error = %v", err)
	}
	var payload map[string]any
	if err := json.Unmarshal(encoded, &payload); err != nil {
		t.Fatalf("JSON is invalid: %v", err)
	}
	if value, ok := payload["tool_version"]; !ok || value != "" {
		t.Fatalf("明確空字串的 tool_version 必須保留，got %#v", payload)
	}
}

func TestCLIResultCarriesExitCodeAndOnlyWritesCompactJSONToStdout(t *testing.T) {
	for _, testCase := range []struct {
		name   string
		result cli.Result
		code   int
	}{
		{name: "成功", result: cli.Success(map[string]any{"status": "ok"}), code: 0},
		{name: "缺少命令", result: cli.UsageError(map[string]any{"status": "error"}), code: 2},
		{name: "執行期失敗", result: cli.RuntimeFailure(map[string]any{"status": "error"}), code: 6},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			var stdout bytes.Buffer
			if err := cli.WriteJSON(&stdout, testCase.result); err != nil {
				t.Fatalf("WriteJSON() error = %v", err)
			}
			if testCase.result.ExitCode != testCase.code {
				t.Fatalf("ExitCode = %d, want %d", testCase.result.ExitCode, testCase.code)
			}
			if stdout.String() != `{"status":"`+map[string]string{"成功": "ok", "缺少命令": "error", "執行期失敗": "error"}[testCase.name]+`"}` {
				t.Fatalf("stdout 必須只含 compact JSON，got %q", stdout.String())
			}
		})
	}
}

func TestImmutablePublicationReplaysIdenticalBytesAndRejectsConflicts(t *testing.T) {
	path := filepath.Join(t.TempDir(), "artifact.json")
	first, err := evidence.PublishImmutable(path, []byte("same"))
	if err != nil {
		t.Fatalf("first PublishImmutable() error = %v", err)
	}
	if first.Replayed {
		t.Fatal("first immutable publication must not be a replay")
	}
	replay, err := evidence.PublishImmutable(path, []byte("same"))
	if err != nil {
		t.Fatalf("replay PublishImmutable() error = %v", err)
	}
	if !replay.Replayed || replay.SHA256 != first.SHA256 {
		t.Fatalf("unexpected replay result: %#v", replay)
	}
	_, err = evidence.PublishImmutable(path, []byte("different"))
	var artifactErr *evidence.ArtifactError
	if !errors.As(err, &artifactErr) || artifactErr.Kind != evidence.Conflict {
		t.Fatalf("conflicting publication error = %v, want conflict ArtifactError", err)
	}
	content, err := os.ReadFile(path)
	if err != nil || !bytes.Equal(content, []byte("same")) {
		t.Fatalf("existing immutable bytes changed: %q, %v", content, err)
	}
}

func TestByteSnapshotDoesNotExposeMutableContent(t *testing.T) {
	path := filepath.Join(t.TempDir(), "snapshot.json")
	original := []byte(`{"stable":true}`)
	if err := os.WriteFile(path, original, 0o600); err != nil {
		t.Fatalf("WriteFile() error = %v", err)
	}
	snapshot, err := evidence.ReadSnapshot(path)
	if err != nil {
		t.Fatalf("ReadSnapshot() error = %v", err)
	}
	callerCopy := snapshot.Content()
	callerCopy[0] = 'X'
	if got := snapshot.Content(); !bytes.Equal(got, original) {
		t.Fatalf("Snapshot 內容遭呼叫端修改：%q", got)
	}
	if snapshot.SHA256 != evidence.DigestBytes(original) {
		t.Fatalf("Snapshot SHA-256 被破壞：%s", snapshot.SHA256)
	}
}

func TestCanonicalJSONIgnoresMapKeyInsertionOrder(t *testing.T) {
	first, err := evidence.CanonicalJSON(map[string]any{"b": 2, "a": 1})
	if err != nil {
		t.Fatalf("first CanonicalJSON() error = %v", err)
	}
	second, err := evidence.CanonicalJSON(map[string]any{"a": 1, "b": 2})
	if err != nil {
		t.Fatalf("second CanonicalJSON() error = %v", err)
	}
	if !bytes.Equal(first, second) || string(first) != `{"a":1,"b":2}` {
		t.Fatalf("canonical JSON 不穩定：%q / %q", first, second)
	}
	if evidence.DigestBytes(first) != evidence.DigestBytes(second) {
		t.Fatal("canonical JSON 的 SHA-256 必須一致")
	}
}

func TestArtifactReferenceFailsClosedOnMalformedInput(t *testing.T) {
	valid := map[string]any{"path": "workspace/evidence.json", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}
	reference, err := provenance.ParseArtifactReference(valid)
	if err != nil {
		t.Fatalf("ParseArtifactReference(valid) error = %v", err)
	}
	if !provenance.DigestMatches(reference, valid["sha256"].(string)) {
		t.Fatal("DigestMatches() rejected an exact digest")
	}
	if _, err := provenance.ParseArtifactReference(map[string]any{"path": "workspace/evidence.json", "sha256": "bad"}); err == nil {
		t.Fatal("malformed reference must fail closed")
	}
}
