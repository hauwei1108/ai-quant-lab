package dashboard

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"os"
	"path/filepath"
	"testing"
)

func TestResearchSummaryIsReadOnlyVerifiedAndSeparateFromLive(t *testing.T) {
	path := filepath.Join(t.TempDir(), "research.sqlite3")
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if _, err = db.Exec("CREATE TABLE research_trials (run_id TEXT,created_at TEXT,payload TEXT,sha256 TEXT)"); err != nil {
		t.Fatal(err)
	}
	payload := `{"run_id":"trial-1","created_at":"2026-09-08T01:00:00Z","strategy_id":"example","strategy_version":"0.1.0","sample":{"start":"2025-01-01","end":"2025-12-31"},"net_pnl_points":20,"authority_effect":"none"}`
	digest := sha256.Sum256([]byte(payload))
	if _, err = db.Exec("INSERT INTO research_trials VALUES (?,?,?,?)", "trial-1", "2026-09-08", payload, hex.EncodeToString(digest[:])); err != nil {
		t.Fatal(err)
	}
	reader := Reader{mode: ModePaper, researchDBPath: path}
	view := reader.researchTrials(context.Background())
	if view.Status != "available" || len(view.Trials) != 1 || *view.Trials[0].NetPNLPoints != 20 {
		t.Fatalf("research=%+v", view)
	}
	reader.mode = ModeLive
	if view = reader.researchTrials(context.Background()); view.Status != "unavailable" || len(view.Trials) != 0 {
		t.Fatal("Live read the research source")
	}
	reader.mode = ModePaper
	if _, err = db.Exec("UPDATE research_trials SET sha256='tampered'"); err != nil {
		t.Fatal(err)
	}
	if view = reader.researchTrials(context.Background()); view.Status != "integrity_failed" || len(view.Trials) != 0 {
		t.Fatal("corrupted summary was presented as research")
	}
}

func TestStrategyLibraryUsesCurrentStateAndOnlyVersionedMetadata(t *testing.T) {
	root := t.TempDir()
	definition := filepath.Join(root, "strategies/library/example/0.1.0.yaml")
	state := filepath.Join(root, "strategies/state/example/0.1.0.json")
	for _, path := range []string{definition, state} {
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(definition, []byte("candidate:\n  strategy_id: example\n  version: 0.1.0\n  stage: idea\n  hypothesis: A frozen test hypothesis\n  market:\n    product: TMF\n    session: day\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(state, []byte(`{"strategy_id":"example","version":"0.1.0","stage":"experimental_paper"}`), 0600); err != nil {
		t.Fatal(err)
	}
	reader := Reader{repositoryRoot: root}
	library := reader.strategyLibrary()
	if len(library) != 1 || library[0].Stage != "experimental_paper" || library[0].RoundTripCostPoints != nil {
		t.Fatalf("library=%+v", library)
	}
}
