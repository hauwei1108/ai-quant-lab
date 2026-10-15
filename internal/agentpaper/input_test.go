package agentpaper

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

func TestInputSnapshotAndDecisionBindingFailClosed(t *testing.T) {
	root := t.TempDir()
	strategy := writeInputStrategy(t, root)
	marketPath := "workspace/data/market/finmind/TaiwanFuturesDaily/TMF/latest.jsonl"
	marketContent := []byte("{}\n")
	writeInputFile(t, root, marketPath, marketContent)
	now := time.Date(2026, time.August, 21, 8, 12, 0, 0, taipeiLocation())
	snapshot := InputSnapshot{
		SchemaVersion: 2, TradingDate: "2026-08-21", Phase: PhasePremarket,
		IssuedAt: now.Add(-time.Minute), ExpiresAt: now.Add(9 * time.Minute),
		OperationalReleaseID: "agent-paper-release-1", ExactImageDigest: "example.invalid/aiql@sha256:" + testSHA,
		TaskContextSHA256: testSHA, Strategy: strategy, MarketBundleSHA256: testSHA,
		MarketRoots:      inputEvidenceRoots(t, root),
		Position:         PaperPosition{Verified: true, AsOf: now.Add(-time.Minute), Contracts: 0, IdentifiersRedacted: true},
		NewRiskPermitted: true, Simulation: true, LiveEffect: "none",
	}
	if err := ValidateInputSnapshot(root, snapshot, now); err != nil {
		t.Fatalf("valid snapshot rejected: %v", err)
	}
	if err := ValidateInputSnapshot(root, snapshot, now.Add(6*time.Minute)); err != nil {
		t.Fatalf("unexpired snapshot was rejected only because its captured position aged: %v", err)
	}
	forgedPositionTime := snapshot
	forgedPositionTime.Position.AsOf = snapshot.IssuedAt.Add(6 * time.Minute)
	if err := ValidateInputSnapshot(root, forgedPositionTime, now.Add(6*time.Minute)); err == nil {
		t.Fatal("position captured outside the snapshot issuance window was accepted")
	}
	decision := Decision{TradingDate: snapshot.TradingDate, Phase: snapshot.Phase, Action: ActionEnter, IssuedAt: now, Binding: InputBinding{OperationalReleaseID: snapshot.OperationalReleaseID, TaskContextSHA256: snapshot.TaskContextSHA256, InputSnapshotSHA256: testSHA}}
	if err := ValidateDecisionInput(snapshot, testSHA, decision); err != nil {
		t.Fatalf("valid binding rejected: %v", err)
	}

	tampered := snapshot
	tampered.Position.Contracts = 1
	if err := ValidateInputSnapshot(root, tampered, now); err == nil {
		t.Fatal("premarket position was allowed to open more risk")
	}
	decision.Binding.InputSnapshotSHA256 = inputDigest([]byte("other"))
	if err := ValidateDecisionInput(snapshot, testSHA, decision); err == nil {
		t.Fatal("decision bound to another snapshot was accepted")
	}
	missingRoot := snapshot
	missingRoot.MarketRoots = missingRoot.MarketRoots[:1]
	if ValidateInputSnapshot(root, missingRoot, now) == nil {
		t.Fatal("missing required dataset was accepted")
	}
	wrongCount := snapshot
	wrongCount.MarketRoots = append([]MarketEvidenceRoot(nil), snapshot.MarketRoots...)
	wrongCount.MarketRoots[0].FileCount++
	if ValidateInputSnapshot(root, wrongCount, now) == nil {
		t.Fatal("forged dataset count was accepted")
	}
	writeInputFile(t, root, marketPath, []byte("{\"changed\":true}\n"))
	if ValidateInputSnapshot(root, snapshot, now) == nil {
		t.Fatal("changed data was accepted")
	}
	writeInputFile(t, root, marketPath, marketContent)
	writeInputFile(t, root, "workspace/data/market/finmind/TaiwanFuturesDaily/TMF/new.jsonl", marketContent)
	if ValidateInputSnapshot(root, snapshot, now) == nil {
		t.Fatal("new unbound data was accepted")
	}
	if err := os.Remove(filepath.Join(root, filepath.FromSlash(marketPath))); err != nil {
		t.Fatal(err)
	}
	if ValidateInputSnapshot(root, snapshot, now) == nil {
		t.Fatal("removed bound data was accepted")
	}
}

func TestIntradayInputAllowsOnlyHoldOrFlattenAndRequiresSameDayPremarket(t *testing.T) {
	root := t.TempDir()
	strategy := writeInputStrategy(t, root)
	marketPath := "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL/latest.jsonl"
	content := []byte("{}\n")
	writeInputFile(t, root, marketPath, content)
	now := time.Date(2026, time.August, 21, 11, 1, 0, 0, taipeiLocation())
	snapshot := InputSnapshot{
		SchemaVersion: 2, TradingDate: "2026-08-21", Phase: PhaseIntraday,
		IssuedAt: now.Add(-time.Minute), ExpiresAt: now.Add(4 * time.Minute),
		OperationalReleaseID: "agent-paper-release-1", ExactImageDigest: "example.invalid/aiql@sha256:" + testSHA,
		TaskContextSHA256: testSHA, Strategy: strategy, MarketBundleSHA256: testSHA,
		MarketRoots: inputEvidenceRoots(t, root), PremarketDecisionSHA256: testSHA,
		Position:         PaperPosition{Verified: true, AsOf: now.Add(-time.Minute), Contracts: -1, IdentifiersRedacted: true},
		IntradayQuote:    MarketQuote{Verified: true, Contract: "TMFR1", DeliveryMonth: "202608", ObservedAt: now.Add(-time.Minute), Open: 45000, High: 45100, Low: 44900, Last: 45050},
		NewRiskPermitted: false, Simulation: true, LiveEffect: "none",
	}
	if err := ValidateInputSnapshot(root, snapshot, now); err != nil {
		t.Fatalf("valid intraday snapshot rejected: %v", err)
	}
	for _, test := range []struct {
		name, reason string
		mutate       func(*InputSnapshot)
	}{
		{"binding", "intraday input binding", func(s *InputSnapshot) { s.PremarketDecisionSHA256 = "" }},
		{"identity", "intraday quote identity", func(s *InputSnapshot) { s.IntradayQuote.Verified = false }},
		{"stale", "intraday quote freshness", func(s *InputSnapshot) { s.IntradayQuote.ObservedAt = now.Add(-6 * time.Minute) }},
		{"future", "intraday quote freshness", func(s *InputSnapshot) { s.IntradayQuote.ObservedAt = now.Add(time.Second) }},
		{"prices", "intraday quote prices", func(s *InputSnapshot) { s.IntradayQuote.Low = 0 }},
	} {
		t.Run(test.name, func(t *testing.T) {
			invalid := snapshot
			test.mutate(&invalid)
			err := ValidateInputSnapshot(root, invalid, now)
			if !errors.Is(err, ErrInvalidDecision) || !strings.Contains(err.Error(), test.reason) {
				t.Fatalf("rejection lost its category: %v", err)
			}
		})
	}
	binding := InputBinding{OperationalReleaseID: snapshot.OperationalReleaseID, TaskContextSHA256: snapshot.TaskContextSHA256, InputSnapshotSHA256: testSHA, PremarketDecisionSHA256: testSHA}
	if err := ValidateDecisionInput(snapshot, testSHA, Decision{TradingDate: snapshot.TradingDate, Phase: PhaseIntraday, Action: ActionHold, Side: SideSell, IssuedAt: now, Binding: binding}); err != nil {
		t.Fatalf("hold rejected: %v", err)
	}
	if err := ValidateDecisionInput(snapshot, testSHA, Decision{TradingDate: snapshot.TradingDate, Phase: PhaseIntraday, Action: ActionHold, Side: SideBuy, IssuedAt: now, Binding: binding}); err == nil {
		t.Fatal("hold opposite to the verified Paper position was accepted")
	}
	snapshot.PremarketDecisionSHA256 = ""
	if err := ValidateInputSnapshot(root, snapshot, now); err == nil {
		t.Fatal("intraday snapshot without premarket binding was accepted")
	}
}

func TestDecisionMustBeIssuedWhileItsInputSnapshotIsFresh(t *testing.T) {
	now := time.Date(2026, time.August, 21, 8, 15, 0, 0, taipeiLocation())
	snapshot := InputSnapshot{
		SchemaVersion: 2, TradingDate: "2026-08-21", Phase: PhasePremarket,
		IssuedAt: now.Add(-5 * time.Minute), ExpiresAt: now,
		OperationalReleaseID: "agent-paper-release-1", TaskContextSHA256: testSHA,
	}
	decision := Decision{
		TradingDate: snapshot.TradingDate, Phase: snapshot.Phase, Action: ActionCash,
		IssuedAt: now,
		Binding:  InputBinding{OperationalReleaseID: snapshot.OperationalReleaseID, TaskContextSHA256: snapshot.TaskContextSHA256, InputSnapshotSHA256: testSHA},
	}
	if err := ValidateDecisionInput(snapshot, testSHA, decision); err == nil {
		t.Fatal("decision issued after the input expired was accepted")
	}
}

func TestInputRuntimeRequiresTheExactCapturedImage(t *testing.T) {
	digest := "example.invalid/aiql@sha256:" + testSHA
	snapshot := InputSnapshot{ExactImageDigest: digest}
	if err := ValidateInputRuntime(snapshot, digest); err != nil {
		t.Fatal(err)
	}
	if err := ValidateInputRuntime(snapshot, "other.invalid/aiql@sha256:"+testSHA); err == nil {
		t.Fatal("snapshot captured by another image was accepted")
	}
}

func TestMarketFingerprintRejectsLinkedAncestor(t *testing.T) {
	root, external := t.TempDir(), t.TempDir()
	writeInputFile(t, external, "TaiwanFuturesDaily/TMF/data.jsonl", []byte("{}\n"))
	parent := filepath.Join(root, "workspace", "data", "market")
	if err := os.MkdirAll(parent, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(external, filepath.Join(parent, "finmind")); err != nil {
		if runtime.GOOS == "windows" {
			t.Skipf("Windows symlink creation unavailable: %v", err)
		}
		t.Fatal(err)
	}
	if _, err := FingerprintMarketRoot(root, "workspace/data/market/finmind/TaiwanFuturesDaily/TMF"); err == nil {
		t.Fatal("dataset reached through a linked ancestor was accepted")
	}
}

func TestMarketFingerprintBindsBackupSnapshots(t *testing.T) {
	root := t.TempDir()
	relative := "workspace/data/market/finmind/TaiwanFuturesDaily/TX"
	writeInputFile(t, root, relative+"/primary.jsonl", []byte("{}\n"))
	before, err := FingerprintMarketRoot(root, relative)
	if err != nil {
		t.Fatal(err)
	}
	backup := relative + "/providers/taifex/2026-10-06.jsonl"
	writeInputFile(t, root, backup, []byte("{\"close\":50000}\n"))
	after, err := FingerprintMarketRoot(root, relative)
	if err != nil {
		t.Fatal(err)
	}
	if after.FileCount != before.FileCount+1 || after.SHA256 == before.SHA256 {
		t.Fatal("backup data missing from canonical capture fingerprint")
	}
	writeInputFile(t, root, backup, []byte("{\"close\":50001}\n"))
	changed, err := FingerprintMarketRoot(root, relative)
	if err != nil {
		t.Fatal(err)
	}
	if changed.SHA256 == after.SHA256 {
		t.Fatal("changed backup did not invalidate capture")
	}
}

func writeInputStrategy(t *testing.T, root string) StrategyBinding {
	t.Helper()
	definition := []byte("candidate:\n  strategy_id: tmf-foreign-options-agreement-only\n")
	state := []byte(`{"strategy_id":"tmf-foreign-options-agreement-only","version":"0.1.0","stage":"experimental_paper"}`)
	writeInputFile(t, root, "strategies/library/tmf-foreign-options-agreement-only/0.1.0.yaml", definition)
	writeInputFile(t, root, "strategies/state/tmf-foreign-options-agreement-only/0.1.0.json", state)
	return StrategyBinding{ID: "tmf-foreign-options-agreement-only", Version: "0.1.0", Stage: "experimental_paper", DefinitionSHA256: inputDigest(definition), StateSHA256: inputDigest(state)}
}

func writeInputFile(t *testing.T, root, relative string, content []byte) {
	t.Helper()
	path := filepath.Join(root, filepath.FromSlash(relative))
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, content, 0o600); err != nil {
		t.Fatal(err)
	}
}

func inputDigest(content []byte) string {
	value := sha256.Sum256(content)
	return hex.EncodeToString(value[:])
}

func inputEvidenceRoots(t *testing.T, root string) []MarketEvidenceRoot {
	t.Helper()
	result := []MarketEvidenceRoot{}
	for _, relative := range []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF", "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL"} {
		if _, err := os.Stat(filepath.Join(root, filepath.FromSlash(relative))); os.IsNotExist(err) {
			writeInputFile(t, root, relative+"/fixture.jsonl", []byte("{}\n"))
		}
		item, err := FingerprintMarketRoot(root, relative)
		if err != nil {
			t.Fatal(err)
		}
		result = append(result, item)
	}
	return result
}
