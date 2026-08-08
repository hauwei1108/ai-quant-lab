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
	envelope := contract.NewEnvelope("report", "audit", "2026-08-08T00:00:00+08:00", "run-1", "error", map[string]any{}, []map[string]any{}, []any{}, map[string]any{"code": "missing_command"}, "")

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
		t.Fatal("tool_version must remain optional")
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
