package paperday

import (
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func TestCodexLastMessageMustMatchExactDecisionFile(t *testing.T) {
	directory := t.TempDir()
	decisionPath := filepath.Join(directory, "paper-decision.json")
	lastPath := filepath.Join(directory, "codex-result.json")
	decision := []byte(`{"action":"cash"}`)
	if err := os.WriteFile(decisionPath, decision, 0o600); err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(decision)
	result := map[string]any{"status": "decision_ready", "phase": "premarket", "envelope_b64": base64.StdEncoding.EncodeToString(decision), "sha256": hex.EncodeToString(digest[:])}
	raw, _ := json.Marshal(result)
	if err := os.WriteFile(lastPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := validateCodexLastMessage(lastPath, decisionPath, agentpaper.PhasePremarket); err != nil {
		t.Fatal(err)
	}
	result["sha256"] = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	raw, _ = json.Marshal(result)
	if err := os.WriteFile(lastPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := validateCodexLastMessage(lastPath, decisionPath, agentpaper.PhasePremarket); err == nil {
		t.Fatal("digest mismatch accepted")
	}
}
