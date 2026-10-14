package opsruntime

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func TestDailyRehearsalRefusesExistingAuthorityAndInvalidBindings(t *testing.T) {
	source, at := dailyStoreFixture(t)
	ctx := context.Background()
	decision, value := dailyAcceptedFixture(t, at)
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: decision.TradingDate, Phase: agentpaper.PhasePremarket, OperationalReleaseID: "daily-release", Selection: agentpaper.DailySelectionSource{Mode: "ai"}, Simulation: true, LiveEffect: "none"}
	value.InputBytes, _ = json.Marshal(input)
	digest := sha256.Sum256(value.InputBytes)
	decision.Binding.InputSnapshotSHA256 = hex.EncodeToString(digest[:])
	value.DecisionBytes, _ = json.Marshal(decision)
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: input.TradingDate, Phase: input.Phase, Action: "cash", Rationale: "Isolated test.", InputSHA256: decision.Binding.InputSnapshotSHA256}
	value.ProposalBytes, _ = json.Marshal(proposal)
	if err := source.RecordDailyRehearsalInput(ctx, source, value, at); err == nil {
		t.Fatal("source authority accepted rehearsal write")
	}
	private, err := Open(ctx, OpenConfig{Path: filepath.Join(t.TempDir(), "private.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	defer private.Close()
	if err = private.InitializePortfolioRehearsalRelease(ctx, PortfolioRehearsalReleaseInput{ReleaseID: "portfolio-rehearsal-existing", ContextPath: "workspace/context/private.json", ContextSHA256: decision.Binding.InputSnapshotSHA256, At: at}); err != nil {
		t.Fatal(err)
	}
	if err = private.RecordDailyRehearsalInput(ctx, source, value, at); err == nil {
		t.Fatal("target with existing release accepted rehearsal write")
	}
	private.Close()
	private, err = Open(ctx, OpenConfig{Path: filepath.Join(t.TempDir(), "empty.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	defer private.Close()
	broken := value
	broken.InputBytes = append([]byte(" "), value.InputBytes...)
	if err = private.RecordDailyRehearsalInput(ctx, source, broken, at); err == nil {
		t.Fatal("mismatched bytes accepted")
	}
	broken = value
	badDecision := decision
	badDecision.Binding.TaskContextSHA256 = hex.EncodeToString(digest[:])
	broken.DecisionBytes, _ = json.Marshal(badDecision)
	if err = private.RecordDailyRehearsalInput(ctx, source, broken, at); err == nil {
		t.Fatal("mismatched Context accepted")
	}
	var rejectedEvents int
	if err = private.db.QueryRow("SELECT count(*) FROM runtime_events").Scan(&rejectedEvents); err != nil || rejectedEvents != 0 {
		t.Fatal("rejected bytes changed target")
	}
	if err = private.RecordDailyRehearsalInput(ctx, source, value, at); err != nil {
		t.Fatal(err)
	}
	if err = private.RecordDailyRehearsalInput(ctx, source, value, at); err == nil {
		t.Fatal("nonempty rehearsal database overwritten")
	}
	var count int
	if err = private.db.QueryRow("SELECT count(*) FROM releases").Scan(&count); err != nil || count != 0 {
		t.Fatal("release authority was copied")
	}
	if err = source.db.QueryRow("SELECT count(*) FROM runtime_events").Scan(&count); err != nil || count != 0 {
		t.Fatal("source timeline was changed")
	}
}
